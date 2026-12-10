import io
import re
import csv
import asyncio
import time
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional, Tuple

from app.core.dependencies import TenantContext
from app.models.call import Call
from app.models.prospect import Prospect, ProspectStatus
from app.models.campaign import Campaign
from app.repositories.call_repository import CallRepository
from app.repositories.prospect_repository import ProspectRepository
from app.repositories.campaign_repository import CampaignRepository
from app.repositories.agent_repository import AgentRepository
from app.schemas.lead_intelligence import (
    LeadKPISummary,
    LeadTrendPoint,
    LeadTrendsResponse,
    LeadOutcomeDistributionItem,
    LeadOutcomeDistributionResponse,
    CampaignLeadStat,
    AgentLeadStat,
    UserLeadStat,
    LeadListItem,
    LeadListPaginationResponse,
    CallbackListItem,
    CallbackListPaginationResponse,
    LeadHighlightEvidence,
    LeadDetailResponse,
    LeadActionRequest,
    CohortAnalyticsResponse,
    CohortGroup,
    CohortStageMetrics,
    LeadQualificationRules,
    SignalRule,
    QualificationTier
)

logger = logging.getLogger("lead_intelligence_service")

# Global tenant store for custom lead qualification rules
_LEAD_RULES_STORE: Dict[str, Dict[str, Any]] = {}



def normalize_outcome_bucket(
    raw_outcome: Optional[str],
    score: Optional[int] = None,
    qualification_threshold: int = 70,
    warm_threshold: int = 40
) -> str:
    """
    Normalizes raw call outcome strings into standard categories:
    Interested (Hot), Callback Requested, Information Requested (Warm), No Answer (Cold).
    Dynamically adheres to organization qualification thresholds:
    - If score is below warm_threshold and not an explicit callback, it classifies as Cold / No Answer.
    - If score is >= qualification_threshold, it classifies as Interested.
    """
    if not raw_outcome and score is None:
        return "No Answer"

    o = (raw_outcome or "").strip().lower().replace("-", " ").replace("_", " ")

    if "callback" in o:
        return "Callback Requested"

    if "transfer" in o:
        return "Transferred to Specialist"

    # Explicit opt-outs and failures are always Cold
    if any(k in o for k in ["not interested", "dnc", "do not", "busy", "failed", "unreachable"]):
        return "No Answer"

    # When score is present, enforce the tenant's qualification rules thresholds
    if score is not None:
        if score >= qualification_threshold:
            return "Interested"
        elif score >= warm_threshold:
            return "Information Requested"
        else:
            return "No Answer"

    if "information" in o or "detail" in o or "asked" in o or "follow" in o:
        return "Information Requested"
    if "interested" in o or "warm" in o or "highly" in o or "qualified" in o or "converted" in o or "positive" in o:
        return "Interested"

    # All remaining outcomes go to No Answer
    return "No Answer"


NO_OUTREACH_HINTS = ("no further", "no action", "not required", "do not contact", "do not call", "dnc", "mark contact")


def infer_prospect_status(call: Any, bucket: str) -> str:
    """CRM status for a contact that has no prospect record, from what happened on the call. (Every such contact
    used to be reported as "Interested", so the "Interested" status filter returned no-answer calls.)"""
    raw = str(call.business_outcome or call.outcome or "").strip().lower().replace("_", " ").replace("-", " ")
    if "do not" in raw or "dnc" in raw:
        return "Do Not Contact"
    if "not interested" in raw:
        return "Not Interested"
    if bucket == "Callback Requested":
        return "Callback Requested"
    if bucket == "Interested":
        return "Interested"
    return "Contacted"


def follow_up_state(bucket: str, has_scheduled_time: bool) -> str:
    """One definition of follow-up for the whole page; every lead is in exactly one state:
      scheduled       a call-back time or a meeting is booked
      needs_follow_up a hot / warm lead (interested, wants information, or asked for a call back) with nothing booked yet
      none            nothing to chase: not interested, do-not-call, voicemail or never answered
    """
    if has_scheduled_time:
        return "scheduled"
    if bucket in ("Interested", "Information Requested", "Callback Requested"):
        return "needs_follow_up"
    return "none"


def search_matches(
    query: str,
    name: Optional[str] = None,
    phone: Optional[str] = None,
    email: Optional[str] = None,
    company: Optional[str] = None,
    campaign_name: Optional[str] = None,
    agent_name: Optional[str] = None,
    summary: Optional[str] = None,
) -> bool:
    """Search by contact name, company, email, phone, campaign, agent, or summary.
    Performs case-insensitive matching and alphanumeric normalization so that
    e.g. 'Test 3', 'test3', 'Test3', 'TEST 3', 'test 3' match interchangeably across all records.
    Phone search also strips non-digits so '+91 90236 71902' matches '9023671902'.
    """
    q = (query or "").strip()
    if not q:
        return True

    q_lower = q.lower()
    norm_q = re.sub(r"[^a-z0-9]", "", q_lower)
    digits_q = re.sub(r"\D", "", q)

    fields = [name, phone, email, company, campaign_name, agent_name, summary]
    for field in fields:
        if not field:
            continue
        f_lower = field.lower()
        # 1. Direct or partial substring match (case-insensitive)
        if q_lower in f_lower:
            return True
        # 2. Normalized alphanumeric match (handles spaces, hyphens e.g. 'Test 3' vs 'test3')
        if norm_q:
            norm_f = re.sub(r"[^a-z0-9]", "", f_lower)
            if norm_q in norm_f:
                return True
        # 3. Phone digits match
        if len(digits_q) >= 3:
            digits_f = re.sub(r"\D", "", field)
            if digits_q in digits_f:
                return True

    return False


def matches_campaign_filter(call_campaign_id: Optional[str], filter_campaign_id: Optional[str]) -> bool:
    if not filter_campaign_id or filter_campaign_id == "all":
        return True
    cid = (call_campaign_id or "").strip()
    if filter_campaign_id == "ai_dialer":
        return not bool(cid)
    if filter_campaign_id == "all_campaigns":
        return bool(cid)
    return cid == filter_campaign_id


def is_callback_call(call: Any) -> bool:
    """An agreed call-back (not a meeting: meetings are shown in the calendar)."""
    return str((getattr(call, "analytics", None) or {}).get("scheduled_type") or "").lower() == "callback"


def bucket_for_call(
    call: Any,
    score: Optional[int] = None,
    qualification_threshold: int = 70,
    warm_threshold: int = 40,
) -> str:
    """The outcome bucket of one call. Every count and list (cards, tabs, chart, rows) uses this single rule,
    so the numbers on the page always agree."""
    if is_callback_call(call):
        return "Callback Requested"
    return normalize_outcome_bucket(
        call.business_outcome or call.outcome,
        score=score,
        qualification_threshold=qualification_threshold,
        warm_threshold=warm_threshold,
    )


def qualification_tier_for(score: Optional[int], rules: Any) -> Tuple[Optional[str], Optional[str]]:
    """Returns (tier_name, tier_color) based on organization qualification tiers (max 5).
    Falls back to score_label or default classification."""
    if score is None:
        return None, None
    q_tiers = getattr(rules, "qualification_tiers", None) or []
    if q_tiers:
        # Sort non-fallback tiers by min_score descending
        active_tiers = [t for t in q_tiers if not getattr(t, "is_fallback", False)]
        active_tiers.sort(key=lambda t: getattr(t, "min_score", 0), reverse=True)
        for t in active_tiers:
            if score >= getattr(t, "min_score", 0):
                return getattr(t, "name", None), getattr(t, "color", "emerald")
        # Lowest fallback tier
        fallback = next((t for t in q_tiers if getattr(t, "is_fallback", False)), None)
        if fallback:
            return getattr(fallback, "name", None), getattr(fallback, "color", "slate")

    # If no custom qualification_tiers, fallback to standard thresholds
    q_thresh = getattr(rules, "qualification_threshold", 70) if rules else 70
    w_thresh = getattr(rules, "warm_threshold", 40) if rules else 40
    if score >= q_thresh:
        return "Qualified (Hot)", "emerald"
    elif score >= w_thresh:
        return "Warm Interested", "amber"
    else:
        return "Cold Lead", "slate"


def score_label_for(score: Optional[int], rules: Any) -> Optional[str]:
    """The organisation's own word for a score (highest tier whose minimum the score reaches), or None."""
    tiers = getattr(rules, "score_tiers", None) or []
    if score is None or not tiers:
        return None
    reached = [t for t in tiers if score >= t.min_score]
    return max(reached, key=lambda t: t.min_score).label if reached else None


def normalize_interest_level(
    raw_level: Optional[str],
    score: Optional[int] = None,
    outcome: Optional[str] = None,
    qualification_threshold: int = 70,
    warm_threshold: int = 40
) -> str:
    """Normalizes interest level respecting organization qualification thresholds and call outcome."""
    norm_o = normalize_outcome_bucket(outcome or raw_level)

    # Explicit callback intent
    if norm_o == "Callback Requested":
        return "Callback"

    # If a score is available, prioritize rules-based qualification status
    if score is not None:
        if score >= qualification_threshold:
            return "Interested"  # High qualification / Hot
        elif score >= warm_threshold:
            return "Warm Interested"  # Warm engagement / Asked Details
        else:
            return "No Answer"  # Cold or Unqualified

    if norm_o in ["Interested", "Qualified", "Transferred to Specialist"]:
        return "Interested"
    if norm_o in ["Information Requested", "Asked Details", "Warm Interested"]:
        return "Warm Interested"
    return "No Answer"


def is_high_value_outcome(outcome: str) -> bool:
    norm = normalize_outcome_bucket(outcome)
    return norm in [
        "Interested",
        "Callback Requested",
        "Information Requested",
        "Transferred to Specialist",
    ]


def parse_date_range(
    date_range_preset: Optional[str],
    custom_start: Optional[str] = None,
    custom_end: Optional[str] = None
) -> Tuple[datetime, datetime, Optional[datetime], Optional[datetime], str, Optional[str]]:
    """
    Returns (start_dt, end_dt, prev_start_dt, prev_end_dt, period_label, comparison_label).
    All datetimes in UTC timezone.
    """
    now = datetime.now(timezone.utc)
    preset = (date_range_preset or "all").lower()

    if preset == "today":
        start = datetime(now.year, now.month, now.day, 0, 0, 0, tzinfo=timezone.utc)
        end = now
        prev_start = start - timedelta(days=1)
        prev_end = start
        return start, end, prev_start, prev_end, "Today", "vs Yesterday"

    elif preset == "yesterday":
        yest_start = datetime(now.year, now.month, now.day, 0, 0, 0, tzinfo=timezone.utc) - timedelta(days=1)
        yest_end = datetime(now.year, now.month, now.day, 0, 0, 0, tzinfo=timezone.utc)
        prev_start = yest_start - timedelta(days=1)
        prev_end = yest_start
        return yest_start, yest_end, prev_start, prev_end, "Yesterday", "vs Day Before"

    elif preset in ["7d", "last_7_days", "7_days"]:
        start = now - timedelta(days=7)
        end = now
        prev_start = start - timedelta(days=7)
        prev_end = start
        return start, end, prev_start, prev_end, "Last 7 Days", "vs Previous 7 Days"

    elif preset in ["30d", "last_30_days", "30_days"]:
        start = now - timedelta(days=30)
        end = now
        prev_start = start - timedelta(days=30)
        prev_end = start
        return start, end, prev_start, prev_end, "Last 30 Days", "vs Previous 30 Days"

    elif preset in ["this_month", "month"]:
        start = datetime(now.year, now.month, 1, 0, 0, 0, tzinfo=timezone.utc)
        end = now
        # Previous month
        if now.month == 1:
            prev_start = datetime(now.year - 1, 12, 1, 0, 0, 0, tzinfo=timezone.utc)
            prev_end = datetime(now.year, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
        else:
            prev_start = datetime(now.year, now.month - 1, 1, 0, 0, 0, tzinfo=timezone.utc)
            prev_end = start
        return start, end, prev_start, prev_end, "This Month", "vs Previous Month"

    elif preset in ["previous_month", "last_month"]:
        if now.month == 1:
            start = datetime(now.year - 1, 12, 1, 0, 0, 0, tzinfo=timezone.utc)
            end = datetime(now.year, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
            prev_start = datetime(now.year - 1, 11, 1, 0, 0, 0, tzinfo=timezone.utc)
            prev_end = start
        else:
            start = datetime(now.year, now.month - 1, 1, 0, 0, 0, tzinfo=timezone.utc)
            end = datetime(now.year, now.month, 1, 0, 0, 0, tzinfo=timezone.utc)
            if now.month == 2:
                prev_start = datetime(now.year - 1, 12, 1, 0, 0, 0, tzinfo=timezone.utc)
            else:
                prev_start = datetime(now.year, now.month - 2, 1, 0, 0, 0, tzinfo=timezone.utc)
            prev_end = start
        return start, end, prev_start, prev_end, "Previous Month", "vs Month Prior"

    elif preset in ["all", "all_time"]:
        start = datetime.min.replace(tzinfo=timezone.utc)
        end = datetime.max.replace(tzinfo=timezone.utc)
        return start, end, None, None, "All Time", None

    elif preset == "custom" and custom_start and custom_end:
        try:
            start = datetime.fromisoformat(custom_start)
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone.utc)
            end = datetime.fromisoformat(custom_end)
            if end.tzinfo is None:
                end = end.replace(tzinfo=timezone.utc)
            delta = end - start
            prev_start = start - delta
            prev_end = start
            return start, end, prev_start, prev_end, "Custom Range", "vs Previous Period"
        except Exception:
            pass

    # Default fallback: All Time
    start = datetime.min.replace(tzinfo=timezone.utc)
    end = datetime.max.replace(tzinfo=timezone.utc)
    return start, end, None, None, "All Time", None


class LeadIntelligenceService:
    def __init__(
        self,
        call_repo: Optional[CallRepository] = None,
        prospect_repo: Optional[ProspectRepository] = None,
        campaign_repo: Optional[CampaignRepository] = None,
        agent_repo: Optional[AgentRepository] = None,
    ):
        self.call_repo = call_repo or CallRepository()
        self.prospect_repo = prospect_repo or ProspectRepository()
        self.campaign_repo = campaign_repo or CampaignRepository()
        self.agent_repo = agent_repo or AgentRepository()
        self._org_data_cache: Dict[str, Dict[str, Any]] = {}
        # Stale-while-revalidate: data younger than the fresh TTL is served as is; older (or invalidated)
        # data up to the max-stale age is served instantly while a single background refresh runs.
        self._cache_ttl_seconds: float = 60.0
        self._max_stale_seconds: float = 900.0
        self._org_locks: Dict[str, asyncio.Lock] = {}
        self._refresh_tasks: Dict[str, asyncio.Task] = {}
        self._org_versions: Dict[str, int] = {}
        self._appointment_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
        from app.core.cache_events import register_listener
        register_listener(self._on_data_changed)

    async def _own_calls_only(self, ctx: TenantContext, calls: List[Call]) -> List[Call]:
        """Calls placed by the restricted user (stored as their id, or as the email older calls kept)."""
        if not getattr(ctx, "restrict_calls_to_user", None):
            return calls
        from app.services.user_names import org_user_directory
        from app.core.display_name import canonical_user_id
        id_by_key, _ = await org_user_directory(ctx.organization_id)
        me = canonical_user_id(getattr(ctx, "restrict_calls_to_user", None), id_by_key)
        return [c for c in calls if canonical_user_id(c.user_id, id_by_key) == me]

    async def _get_all_org_data(self, ctx: TenantContext, force_refresh: bool = False):
        calls, prospects, campaigns = await self._get_all_org_data_raw(ctx, force_refresh)
        if not getattr(ctx, "restrict_calls_to_user", None):
            return calls, prospects, campaigns
        calls = await self._own_calls_only(ctx, calls)
        # Only the contacts and campaigns this user has actually called stay visible
        pids = {c.prospect_id for c in calls if c.prospect_id}
        cids = {c.campaign_id for c in calls if c.campaign_id}
        return (
            calls,
            {k: v for k, v in prospects.items() if k in pids or getattr(v, "id", None) in pids},
            {k: v for k, v in campaigns.items() if k in cids},
        )

    async def _all_ai_calls(self, ctx: TenantContext) -> List[Call]:
        return await self._own_calls_only(ctx, await self._all_ai_calls_raw(ctx))

    async def _all_ai_calls_raw(self, ctx: TenantContext) -> List[Call]:
        """Every AI call of the tenant, including unscored ones (the cache is filled by _get_all_org_data)."""
        await self._get_all_org_data_raw(ctx)
        return (self._org_data_cache.get(ctx.organization_id) or {}).get("all_calls") or []

    async def _appointments_by_call(self, org_id: str) -> Dict[str, Any]:
        """Calendar bookings keyed by the call that created them, so each lead row can show its meeting day and time."""
        cached = self._appointment_cache.get(org_id)
        if cached and time.time() - cached[0] < 20.0:
            return cached[1]
        by_call: Dict[str, Any] = {}
        try:
            from app.repositories.appointment_repository import AppointmentRepository
            for a in await AppointmentRepository().list_range(org_id, "2000-01-01T00:00:00Z", "2100-01-01T00:00:00Z", limit=2000):
                if a.call_id and a.status != "cancelled":
                    by_call[a.call_id] = a
        except Exception as e:
            logger.warning(f"[LeadIntelligence] Could not load calendar bookings: {e}")
        self._appointment_cache[org_id] = (time.time(), by_call)
        return by_call

    def invalidate_cache(self, org_id: Optional[str] = None):
        """Hard invalidation: the next request waits for fresh data (used after explicit user changes)."""
        if org_id:
            self._org_data_cache.pop(org_id, None)
        else:
            self._org_data_cache.clear()

    def _on_data_changed(self, org_id: Optional[str] = None):
        """Calls/prospects changed: keep serving the cached copy instantly but refresh it in the background."""
        targets = [org_id] if org_id else list(self._org_data_cache.keys())
        for o in targets:
            self._org_versions[o] = self._org_versions.get(o, 0) + 1
            entry = self._org_data_cache.get(o)
            if entry:
                entry["stale"] = True

    async def _get_all_org_data_raw(
        self,
        ctx: TenantContext,
        force_refresh: bool = False
    ) -> Tuple[List[Call], Dict[str, Prospect], Dict[str, Campaign]]:
        """
        Returns this tenant's scored calls, prospects and campaigns.
        - Fresh cache: returned immediately.
        - Stale cache: returned immediately, refreshed once in the background (no waiting for the database).
        - No cache: concurrent requests share a single database load instead of each hitting the database.
        """
        org_id = ctx.organization_id
        entry = self._org_data_cache.get(org_id)

        if entry and not force_refresh:
            age = time.time() - entry["timestamp"]
            if age < self._cache_ttl_seconds and not entry.get("stale"):
                return entry["calls"], entry["prospects_dict"], entry["campaigns_dict"]
            if age < self._max_stale_seconds:
                self._schedule_background_refresh(ctx)
                return entry["calls"], entry["prospects_dict"], entry["campaigns_dict"]

        return await self._load_org_data_single_flight(ctx, force_refresh)

    def _schedule_background_refresh(self, ctx: TenantContext):
        org_id = ctx.organization_id
        task = self._refresh_tasks.get(org_id)
        if task and not task.done():
            return

        async def _refresh():
            try:
                await self._load_org_data_single_flight(ctx, force_refresh=True)
            except Exception as e:
                logger.warning(f"[LeadIntelligence] Background refresh failed for {org_id}: {e}")
            finally:
                self._refresh_tasks.pop(org_id, None)

        try:
            self._refresh_tasks[org_id] = asyncio.get_running_loop().create_task(_refresh())
        except RuntimeError:
            pass

    async def _load_org_data_single_flight(self, ctx: TenantContext, force_refresh: bool = False):
        org_id = ctx.organization_id
        lock = self._org_locks.setdefault(org_id, asyncio.Lock())
        async with lock:
            # Another request may have loaded it while we waited for the lock
            entry = self._org_data_cache.get(org_id)
            if (
                not force_refresh
                and entry
                and not entry.get("stale")
                and (time.time() - entry["timestamp"]) < self._cache_ttl_seconds
            ):
                return entry["calls"], entry["prospects_dict"], entry["campaigns_dict"]
            return await self._fetch_org_data(ctx)

    async def _fetch_org_data(
        self,
        ctx: TenantContext,
    ) -> Tuple[List[Call], Dict[str, Prospect], Dict[str, Campaign]]:
        """Loads calls, prospects and campaigns for the tenant from the database and caches them."""
        org_id = ctx.organization_id
        version_at_start = self._org_versions.get(org_id, 0)
        now = time.time()

        # 1. Fetch Calls
        # Reporting views: analytics are loaded, the bulky transcript and agent snapshot are not (see the detail view
        # and the call-back hydration below, which fetch them only where they are really needed).
        raw_calls = await self.call_repo.list_analytics_by_org(org_id)
        if not raw_calls and ctx.user_id and ctx.user_id != org_id:
            raw_calls = await self.call_repo.list_analytics_by_org(ctx.user_id)

        # Retain campaign calls plus AI-agent calls placed directly from the dialer/test-call path:
        # those have no campaign_id but are scored by post-call analytics and are real leads.
        def _is_scored_ai_call(c: Call) -> bool:
            if not getattr(c, "agent_id", None):
                return False
            if (c.campaign_id or "").strip():
                return True
            has_score = c.lead_score is not None or bool(c.analytics and c.analytics.get("lead_score") is not None)
            return has_score or getattr(c, "analytics_status", None) == "ready"

        calls = [c for c in raw_calls if (c.campaign_id and c.campaign_id.strip()) or _is_scored_ai_call(c)]
        # Every call an AI agent placed or took, scored or not (a no-answer or an unfinished analysis is still a call)
        all_ai_calls = [c for c in raw_calls if getattr(c, "agent_id", None) or (c.campaign_id and c.campaign_id.strip())]

        # Call-back scheduling reads the agent's time zone from the call's agent snapshot. Only call-back calls need it.
        callback_calls = [c for c in all_ai_calls if is_callback_call(c)]
        if callback_calls:
            await self.call_repo.hydrate_agent_snapshots(callback_calls)

        # 2. Fetch Prospects dictionary
        prospects_list, _ = await self.prospect_repo.list_by_org(org_id, page=1, page_size=10000)
        prospects_dict: Dict[str, Prospect] = {p.id: p for p in prospects_list}
        # Also index by phone for fast fallback
        prospects_by_phone: Dict[str, Prospect] = {p.phone_number: p for p in prospects_list}
        for p in prospects_list:
            if getattr(p, "normalized_phone", None):
                prospects_by_phone[p.normalized_phone] = p

        # 3. Fetch Campaigns dictionary
        campaigns_list, _ = await self.campaign_repo.list_by_org(org_id, page=1, page_size=1000)
        campaigns_dict: Dict[str, Campaign] = {c.id: c for c in campaigns_list}

        # Store in cache
        self._org_data_cache[org_id] = {
            "timestamp": time.time(),
            "calls": calls,
            "all_calls": all_ai_calls,
            "prospects_dict": prospects_dict,
            "campaigns_dict": campaigns_dict,
            # data changed while we were loading: serve it, but refresh again on the next request
            "stale": self._org_versions.get(org_id, 0) != version_at_start,
        }

        return calls, prospects_dict, campaigns_dict

    def _get_call_created_at(self, call: Call) -> datetime:
        dt = call.created_at
        if isinstance(dt, str):
            try:
                dt = datetime.fromisoformat(dt)
            except Exception:
                dt = datetime.now(timezone.utc)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt

    # -------------------------------------------------------------
    # 1. Top KPI Summary with Date Comparison
    # -------------------------------------------------------------
    async def get_summary_kpis(
        self,
        ctx: TenantContext,
        date_range: Optional[str] = "all",
        custom_start: Optional[str] = None,
        custom_end: Optional[str] = None,
        campaign_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        called_by: Optional[str] = None
    ) -> LeadKPISummary:
        calls, prospects_dict, campaigns_dict = await self._get_all_org_data(ctx)
        calls = await self._all_ai_calls(ctx) or calls
        by_user = await self._called_by_filter(ctx, called_by)
        if by_user:
            calls = [c for c in calls if by_user(c)]
        start_dt, end_dt, prev_start_dt, prev_end_dt, period_label, comp_label = parse_date_range(
            date_range, custom_start, custom_end
        )

        curr_calls: List[Call] = []
        prev_calls: List[Call] = []

        for c in calls:
            if not matches_campaign_filter(c.campaign_id, campaign_id):
                continue
            if agent_id and agent_id != "all" and c.agent_id != agent_id:
                continue

            cdt = self._get_call_created_at(c)
            if start_dt <= cdt <= end_dt:
                curr_calls.append(c)
            elif prev_start_dt and prev_end_dt and (prev_start_dt <= cdt < prev_end_dt):
                prev_calls.append(c)

        # Index latest call per unique prospect for current period
        latest_curr_by_prospect: Dict[str, Call] = {}
        total_duration = 0

        for c in curr_calls:
            dur = c.duration or 0
            total_duration += dur

            p_key = c.id  # every call is its own lead: the same number can show interest again in a new conversation
            if not p_key:
                continue
            existing = latest_curr_by_prospect.get(p_key)
            if not existing or self._get_call_created_at(c) > self._get_call_created_at(existing):
                latest_curr_by_prospect[p_key] = c

        # Retrieve organization qualification rules
        rules = await self.get_qualification_rules(ctx)
        qual_thresh = rules.qualification_threshold
        warm_thresh = rules.warm_threshold

        curr_total = len(latest_curr_by_prospect)
        curr_interested = 0
        curr_callback = 0
        curr_needs_follow_up = 0
        curr_no_answer = 0
        total_score = 0
        scored_calls = 0

        for p_key, c in latest_curr_by_prospect.items():
            sc = c.lead_score or (c.analytics.get("lead_score") if c.analytics else None)
            if sc is not None and sc > 0:
                total_score += sc
                scored_calls += 1

            outcome = bucket_for_call(
                c,
                score=sc,
                qualification_threshold=qual_thresh,
                warm_threshold=warm_thresh
            )
            if outcome == "Interested":
                curr_interested += 1
            elif outcome == "Callback Requested":
                curr_callback += 1
            elif outcome == "Information Requested":
                curr_needs_follow_up += 1
            else:
                curr_no_answer += 1

        # Index latest call per unique prospect for previous period
        latest_prev_by_prospect: Dict[str, Call] = {}
        for c in prev_calls:
            p_key = c.id  # every call is its own lead: the same number can show interest again in a new conversation
            if not p_key:
                continue
            existing = latest_prev_by_prospect.get(p_key)
            if not existing or self._get_call_created_at(c) > self._get_call_created_at(existing):
                latest_prev_by_prospect[p_key] = c

        prev_total = len(latest_prev_by_prospect)
        prev_interested = 0
        prev_callback = 0
        prev_needs_follow_up = 0
        prev_no_answer = 0

        for p_key, c in latest_prev_by_prospect.items():
            sc = c.lead_score or (c.analytics.get("lead_score") if c.analytics else None)
            outcome = bucket_for_call(
                c,
                score=sc,
                qualification_threshold=qual_thresh,
                warm_threshold=warm_thresh
            )
            if outcome == "Interested":
                prev_interested += 1
            elif outcome == "Callback Requested":
                prev_callback += 1
            elif outcome == "Information Requested":
                prev_needs_follow_up += 1
            else:
                prev_no_answer += 1

        def calc_pct_change(curr: int, prev: int) -> Optional[float]:
            # Only calculate percentage change if a previous comparative window exists and had baseline activity
            if not prev_start_dt or not prev_end_dt or date_range == "all":
                return None
            if prev > 0:
                return round(((curr - prev) / prev) * 100, 1)
            return None

        avg_score = round(total_score / scored_calls, 1) if scored_calls > 0 else 0.0
        avg_duration = round(total_duration / len(curr_calls)) if len(curr_calls) > 0 else 0

        return LeadKPISummary(
            total_leads=curr_total,
            interested=curr_interested,
            callback_requested=curr_callback,
            needs_follow_up=curr_needs_follow_up,
            not_interested=0,
            no_answer=curr_no_answer,
            avg_lead_score=avg_score,
            avg_call_duration_seconds=avg_duration,
            total_leads_change_pct=calc_pct_change(curr_total, prev_total),
            interested_change_pct=calc_pct_change(curr_interested, prev_interested),
            callback_change_pct=calc_pct_change(curr_callback, prev_callback),
            needs_follow_up_change_pct=calc_pct_change(curr_needs_follow_up, prev_needs_follow_up),
            not_interested_change_pct=None,
            no_answer_change_pct=calc_pct_change(curr_no_answer, prev_no_answer),
            period_label=period_label,
            comparison_label=comp_label
        )

    # -------------------------------------------------------------
    # 2. Main Analytics Chart: Lead Interest Over Time
    # -------------------------------------------------------------
    async def get_lead_trends(
        self,
        ctx: TenantContext,
        metric: Optional[str] = "all",  # "all" | "interested" | "callback" | "follow_up" | "not_interested" | "no_answer"
        date_range: Optional[str] = "all",
        custom_start: Optional[str] = None,
        custom_end: Optional[str] = None,
        campaign_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        called_by: Optional[str] = None
    ) -> LeadTrendsResponse:
        calls, _, _ = await self._get_all_org_data(ctx)
        by_user = await self._called_by_filter(ctx, called_by)
        if by_user:
            calls = [c for c in calls if by_user(c)]
        start_dt, end_dt, _, _, _, _ = parse_date_range(date_range, custom_start, custom_end)
        rules = await self.get_qualification_rules(ctx)
        qual_thresh = rules.qualification_threshold
        warm_thresh = rules.warm_threshold

        is_hourly = (date_range or "").lower() in ["today", "yesterday"]
        buckets: Dict[str, Dict[str, Any]] = {}

        # "All time" has no real bounds (year 1 .. year 9999). Building one bucket per day across that span took
        # ~40s and then crashed with an OverflowError, so clamp to the span that actually contains data and cap
        # the number of buckets for any very wide custom range.
        now_utc = datetime.now(timezone.utc)
        if start_dt.year < 2000 or end_dt.year > 3000:
            call_dates = [
                self._get_call_created_at(c) for c in calls
                if matches_campaign_filter(c.campaign_id, campaign_id)
                and not (agent_id and agent_id != "all" and c.agent_id != agent_id)
            ]
            start_dt = min(call_dates) if call_dates else now_utc - timedelta(days=30)
            start_dt = start_dt.replace(hour=0, minute=0, second=0, microsecond=0)
            end_dt = now_utc
        if is_hourly:
            if (end_dt - start_dt) > timedelta(hours=48):
                start_dt = end_dt - timedelta(hours=48)
        elif (end_dt - start_dt) > timedelta(days=366):
            start_dt = (end_dt - timedelta(days=366)).replace(hour=0, minute=0, second=0, microsecond=0)

        # Initialize time buckets so every interval appears even if 0
        if is_hourly:
            curr = start_dt
            while curr <= end_dt:
                key = curr.strftime("%Y-%m-%d %H:00")
                display = curr.strftime("%I %p").lstrip("0")
                buckets[key] = {
                    "display": display,
                    "total": 0,
                    "interested": 0,
                    "callback": 0,
                    "follow_up": 0,
                    "not_interested": 0,
                    "no_answer": 0
                }
                curr += timedelta(hours=1)
        else:
            curr = start_dt
            while curr <= end_dt:
                key = curr.strftime("%Y-%m-%d")
                display = curr.strftime("%b %d")
                buckets[key] = {
                    "display": display,
                    "total": 0,
                    "interested": 0,
                    "callback": 0,
                    "follow_up": 0,
                    "not_interested": 0,
                    "no_answer": 0
                }
                curr += timedelta(days=1)

        # Aggregate matching calls
        for c in calls:
            if not matches_campaign_filter(c.campaign_id, campaign_id):
                continue
            if agent_id and agent_id != "all" and c.agent_id != agent_id:
                continue

            cdt = self._get_call_created_at(c)
            if not (start_dt <= cdt <= end_dt):
                continue

            key = cdt.strftime("%Y-%m-%d %H:00" if is_hourly else "%Y-%m-%d")
            if key not in buckets:
                buckets[key] = {
                    "display": cdt.strftime("%I %p" if is_hourly else "%b %d"),
                    "total": 0,
                    "interested": 0,
                    "callback": 0,
                    "follow_up": 0,
                    "not_interested": 0,
                    "no_answer": 0
                }

            buckets[key]["total"] += 1
            sc = c.lead_score or (c.analytics.get("lead_score") if c.analytics else None)
            outcome = bucket_for_call(
                c,
                score=sc,
                qualification_threshold=qual_thresh,
                warm_threshold=warm_thresh
            )

            if outcome == "Interested":
                buckets[key]["interested"] += 1
            elif outcome == "Callback Requested":
                buckets[key]["callback"] += 1
            elif outcome == "Information Requested":
                buckets[key]["follow_up"] += 1
            else:
                buckets[key]["no_answer"] += 1

        points: List[LeadTrendPoint] = []
        for k in sorted(buckets.keys()):
            b = buckets[k]
            points.append(LeadTrendPoint(
                date=k,
                display_label=b["display"],
                total_leads=b["total"],
                interested=b["interested"],
                callback_requested=b["callback"],
                needs_follow_up=b["follow_up"],
                not_interested=b["not_interested"],
                no_answer=b["no_answer"]
            ))

        return LeadTrendsResponse(
            metric=metric or "all",
            points=points,
            total_data_points=len(points)
        )

    # -------------------------------------------------------------
    # 3. Outcome Distribution Visualization
    # -------------------------------------------------------------
    async def get_outcome_distribution(
        self,
        ctx: TenantContext,
        date_range: Optional[str] = "all",
        custom_start: Optional[str] = None,
        custom_end: Optional[str] = None,
        campaign_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        called_by: Optional[str] = None
    ) -> LeadOutcomeDistributionResponse:
        calls, _, _ = await self._get_all_org_data(ctx)
        calls = await self._all_ai_calls(ctx) or calls
        by_user = await self._called_by_filter(ctx, called_by)
        if by_user:
            calls = [c for c in calls if by_user(c)]
        start_dt, end_dt, _, _, _, _ = parse_date_range(date_range, custom_start, custom_end)
        rules = await self.get_qualification_rules(ctx)
        qual_thresh = rules.qualification_threshold
        warm_thresh = rules.warm_threshold

        counts: Dict[str, int] = {
            "Interested": 0,
            "Callback Requested": 0,
            "Information Requested": 0,
            "No Answer": 0,
        }

        # Index latest call per unique prospect in date range
        latest_by_prospect: Dict[str, Call] = {}
        for c in calls:
            if not matches_campaign_filter(c.campaign_id, campaign_id):
                continue
            if agent_id and agent_id != "all" and c.agent_id != agent_id:
                continue
            cdt = self._get_call_created_at(c)
            if not (start_dt <= cdt <= end_dt):
                continue
            p_key = c.id  # every call is its own lead: the same number can show interest again in a new conversation
            if not p_key:
                continue
            existing = latest_by_prospect.get(p_key)
            if not existing or self._get_call_created_at(c) > self._get_call_created_at(existing):
                latest_by_prospect[p_key] = c

        total = len(latest_by_prospect)
        for p_key, c in latest_by_prospect.items():
            sc = c.lead_score or (c.analytics.get("lead_score") if c.analytics else None)
            outcome = bucket_for_call(
                c,
                score=sc,
                qualification_threshold=qual_thresh,
                warm_threshold=warm_thresh
            )
            if outcome in counts:
                counts[outcome] += 1
            else:
                counts["No Answer"] += 1

        color_palette = {
            "Interested": "#10B981",         # Emerald green
            "Callback Requested": "#8B5CF6", # Purple
            "Information Requested": "#3B82F6", # Blue
            "No Answer": "#64748B",          # Slate
        }

        items: List[LeadOutcomeDistributionItem] = []
        for outcome, count in counts.items():
            if count > 0:
                pct = round((count / total) * 100, 1) if total > 0 else 0.0
                items.append(LeadOutcomeDistributionItem(
                    outcome=outcome,
                    count=count,
                    percentage=pct,
                    color_hint=color_palette.get(outcome, "#64748B")
                ))

        items.sort(key=lambda x: x.count, reverse=True)

        return LeadOutcomeDistributionResponse(
            total_analyzed_calls=total,
            distribution=items
        )

    # -------------------------------------------------------------
    # 4. Leads by Campaign Breakdown
    # -------------------------------------------------------------
    async def get_campaign_performance(
        self,
        ctx: TenantContext,
        date_range: Optional[str] = "all",
        custom_start: Optional[str] = None,
        custom_end: Optional[str] = None
    ) -> List[CampaignLeadStat]:
        calls, _, campaigns_dict = await self._get_all_org_data(ctx)
        start_dt, end_dt, _, _, _, _ = parse_date_range(date_range, custom_start, custom_end)
        rules = await self.get_qualification_rules(ctx)
        qual_thresh = rules.qualification_threshold
        warm_thresh = rules.warm_threshold

        stats_map: Dict[str, Dict[str, Any]] = {}

        # Pre-populate existing campaigns
        for cid, cmp in campaigns_dict.items():
            stats_map[cid] = {
                "name": cmp.name,
                "status": str(getattr(cmp.status, "value", cmp.status)),
                "total_leads": 0,
                "interested": 0,
                "callback": 0,
                "needs_follow_up": 0,
                "not_interested": 0,
                "no_answer": 0,
                "total_calls": 0,
                "last_lead_at": None
            }

        for c in calls:
            if not c.campaign_id:
                continue

            cdt = self._get_call_created_at(c)
            if not (start_dt <= cdt <= end_dt):
                continue

            cid = c.campaign_id
            if cid not in stats_map:
                cmp_obj = campaigns_dict.get(cid)
                stats_map[cid] = {
                    "name": cmp_obj.name if cmp_obj else f"Campaign {cid[:8]}",
                    "status": "completed",
                    "total_leads": 0,
                    "interested": 0,
                    "callback": 0,
                    "needs_follow_up": 0,
                    "not_interested": 0,
                    "no_answer": 0,
                    "total_calls": 0,
                    "last_lead_at": None
                }

            entry = stats_map[cid]
            entry["total_calls"] += 1
            sc = c.lead_score or (c.analytics.get("lead_score") if c.analytics else None)
            outcome = bucket_for_call(
                c,
                score=sc,
                qualification_threshold=qual_thresh,
                warm_threshold=warm_thresh
            )

            if is_high_value_outcome(outcome):
                entry["total_leads"] += 1
                if not entry["last_lead_at"] or cdt > entry["last_lead_at"]:
                    entry["last_lead_at"] = cdt

            if outcome == "Interested":
                entry["interested"] += 1
            elif outcome == "Callback Requested":
                entry["callback"] += 1
            elif outcome == "Information Requested":
                entry["needs_follow_up"] += 1
            else:
                entry["no_answer"] += 1

        from app.services.user_names import org_user_name_index
        from app.core.display_name import resolve_user_name
        name_index = await org_user_name_index(ctx.organization_id)

        result: List[CampaignLeadStat] = []
        for cid, data in stats_map.items():
            if data["total_calls"] > 0 or data["total_leads"] > 0:
                conv_rate = round((data["total_leads"] / data["total_calls"]) * 100, 1) if data["total_calls"] > 0 else 0.0
                cmp_obj = campaigns_dict.get(cid)
                creator = (getattr(cmp_obj, "created_by_user_id", None) or getattr(cmp_obj, "created_by", None)) if cmp_obj else None
                result.append(CampaignLeadStat(
                    campaign_id=cid,
                    campaign_name=data["name"],
                    created_by_name=resolve_user_name(creator, name_index) if creator else None,
                    status=data["status"],
                    total_leads=data["total_leads"],
                    interested=data["interested"],
                    warm_interested=data["needs_follow_up"],
                    callback_requested=data["callback"],
                    qualified=data["interested"],
                    converted=0,
                    conversion_rate=conv_rate,
                    last_lead_at=data["last_lead_at"]
                ))

        result.sort(key=lambda x: x.total_leads, reverse=True)
        return result

    # -------------------------------------------------------------
    # 5. Leads by AI Voice Agent Breakdown
    # -------------------------------------------------------------
    async def get_agent_performance(
        self,
        ctx: TenantContext,
        date_range: Optional[str] = "all",
        custom_start: Optional[str] = None,
        custom_end: Optional[str] = None
    ) -> List[AgentLeadStat]:
        calls, _, _ = await self._get_all_org_data(ctx)
        start_dt, end_dt, _, _, _, _ = parse_date_range(date_range, custom_start, custom_end)
        rules = await self.get_qualification_rules(ctx)
        qual_thresh = rules.qualification_threshold
        warm_thresh = rules.warm_threshold

        agents_map: Dict[str, Dict[str, Any]] = {}

        # Fetch currently active/valid agents from database to filter out deleted agents and deduplicate by name
        active_agents_list = await self.agent_repo.list_by_org(ctx.organization_id, include_global=True)
        active_agent_ids = {a.agent_id: a.name for a in active_agents_list if getattr(a, "status", "ACTIVE").upper() != "DELETED"}

        for c in calls:
            cdt = self._get_call_created_at(c)
            if not (start_dt <= cdt <= end_dt):
                continue

            agent_id = c.agent_id or "default_agent"
            agent_name = active_agent_ids.get(agent_id) or c.agent_name or "AI Voice Assistant"

            if agent_id not in agents_map:
                agents_map[agent_id] = {
                    "name": agent_name,
                    "total_calls": 0,
                    "interested": 0,
                    "callbacks": 0,
                    "total_score": 0,
                    "scored_calls": 0
                }

            entry = agents_map[agent_id]
            entry["total_calls"] += 1

            sc = c.lead_score or (c.analytics.get("lead_score") if c.analytics else None)
            outcome = bucket_for_call(
                c,
                score=sc,
                qualification_threshold=qual_thresh,
                warm_threshold=warm_thresh
            )
            if outcome == "Interested":
                entry["interested"] += 1
            if outcome == "Callback Requested":
                entry["callbacks"] += 1

            score = sc or 0
            if score > 0:
                entry["total_score"] += score
                entry["scored_calls"] += 1

        # Merge any duplicate agent_ids that share the same display name so no calls/leads are dropped
        merged_by_name: Dict[str, Dict[str, Any]] = {}
        for aid, data in agents_map.items():
            if data["total_calls"] <= 0:
                continue
            norm_name = data["name"].strip().lower()
            if norm_name not in merged_by_name:
                merged_by_name[norm_name] = {
                    "agent_id": aid,
                    "name": data["name"],
                    "total_calls": 0,
                    "interested": 0,
                    "callbacks": 0,
                    "total_score": 0,
                    "scored_calls": 0,
                }
            m = merged_by_name[norm_name]
            m["total_calls"] += data["total_calls"]
            m["interested"] += data["interested"]
            m["callbacks"] += data["callbacks"]
            m["total_score"] += data["total_score"]
            m["scored_calls"] += data["scored_calls"]

        result: List[AgentLeadStat] = []
        for m in merged_by_name.values():
            avg_score = round(m["total_score"] / m["scored_calls"], 1) if m["scored_calls"] > 0 else 0.0
            result.append(AgentLeadStat(
                agent_id=m["agent_id"],
                agent_name=m["name"],
                total_calls=m["total_calls"],
                interested_leads=m["interested"],
                callback_leads=m["callbacks"],
                avg_lead_score=avg_score
            ))

        result.sort(key=lambda x: x.interested_leads, reverse=True)
        return result

    async def _called_by_filter(self, ctx: TenantContext, called_by: Optional[str]):
        """A test for "was this call placed by that user?", or None when no user is selected ("all" or empty).
        A call's stored user (user id, or the email older calls stored) is first mapped to the organization's user,
        so every call of one person matches whichever form was stored, and no other organization's user ever matches."""
        if not called_by or called_by.strip().lower() == "all":
            return None
        from app.services.user_names import org_user_directory
        from app.core.display_name import canonical_user_id
        id_by_key, _ = await org_user_directory(ctx.organization_id)
        wanted = canonical_user_id(called_by, id_by_key)
        return lambda c: canonical_user_id(c.user_id, id_by_key) == wanted

    # -------------------------------------------------------------
    # 5b. Calls and leads per user of the organization
    # -------------------------------------------------------------
    async def get_user_performance(
        self,
        ctx: TenantContext,
        date_range: Optional[str] = "all",
        custom_start: Optional[str] = None,
        custom_end: Optional[str] = None
    ) -> List[UserLeadStat]:
        """How many calls each user of THIS organization made, with the leads those calls produced."""
        from app.services.user_names import org_user_directory
        from app.core.display_name import display_name, canonical_user_id

        calls, _, _ = await self._get_all_org_data(ctx)
        start_dt, end_dt, _, _, _, _ = parse_date_range(date_range, custom_start, custom_end)
        rules = await self.get_qualification_rules(ctx)

        # Only this organization's users: a call's user id (or the email an older call stored) maps to one real user,
        # and two users with the same name before the "@" are told apart by their email domain.
        id_by_key, name_by_id = await org_user_directory(ctx.organization_id)

        users_map: Dict[str, Dict[str, Any]] = {}
        for c in calls:
            cdt = self._get_call_created_at(c)
            if not (start_dt <= cdt <= end_dt):
                continue

            uid = canonical_user_id(c.user_id, id_by_key)
            raw = (c.user_id or "").strip()
            entry = users_map.setdefault(uid, {
                "name": name_by_id.get(uid) or display_name(raw or "system"),
                "total_calls": 0, "connected": 0, "talk": 0, "campaigns": set(),
                "interested": 0, "callbacks": 0, "total_score": 0, "scored_calls": 0,
            })
            entry["total_calls"] += 1
            duration = max(0, c.duration or 0)
            if duration > 0:
                entry["connected"] += 1
                entry["talk"] += duration
            if c.campaign_id:
                entry["campaigns"].add(c.campaign_id)

            sc = c.lead_score or (c.analytics.get("lead_score") if c.analytics else None)
            outcome = bucket_for_call(
                c, score=sc,
                qualification_threshold=rules.qualification_threshold,
                warm_threshold=rules.warm_threshold,
            )
            if outcome == "Interested":
                entry["interested"] += 1
            if outcome == "Callback Requested":
                entry["callbacks"] += 1
            if (sc or 0) > 0:
                entry["total_score"] += sc
                entry["scored_calls"] += 1

        result = [
            UserLeadStat(
                user_id=uid,
                user_name=d["name"],
                total_calls=d["total_calls"],
                connected_calls=d["connected"],
                total_talk_seconds=d["talk"],
                campaigns_count=len(d["campaigns"]),
                interested_leads=d["interested"],
                callback_leads=d["callbacks"],
                avg_lead_score=round(d["total_score"] / d["scored_calls"], 1) if d["scored_calls"] else 0.0,
            )
            for uid, d in users_map.items() if d["total_calls"] > 0
        ]
        result.sort(key=lambda x: (x.total_calls, x.interested_leads), reverse=True)
        return result

    # -------------------------------------------------------------
    # 6. Main High-Priority Lead Table with Multi-Filtering & Pagination
    # -------------------------------------------------------------
    async def list_leads(
        self,
        ctx: TenantContext,
        search: Optional[str] = None,
        date_range: Optional[str] = "all",
        custom_start: Optional[str] = None,
        custom_end: Optional[str] = None,
        campaign_id: Optional[str] = None,
        outcome: Optional[str] = None,
        interest_level: Optional[str] = None,
        qualification_tiers: Optional[str] = None,
        min_score: Optional[int] = None,
        max_score: Optional[int] = None,
        agent_id: Optional[str] = None,
        prospect_status: Optional[str] = None,
        follow_up: Optional[str] = None,
        only_high_value: bool = True,
        page: int = 1,
        page_size: int = 25,
        sort_by: str = "last_call_at",
        sort_order: str = "desc",
        group_by: str = "contact",
        called_by: Optional[str] = None
    ) -> LeadListPaginationResponse:
        calls, prospects_dict, campaigns_dict = await self._get_all_org_data(ctx)
        appointments = await self._appointments_by_call(ctx.organization_id)
        per_call = (group_by or "").lower() == "call"
        if per_call:
            calls = await self._all_ai_calls(ctx)
        by_user = await self._called_by_filter(ctx, called_by)
        if by_user:
            calls = [c for c in calls if by_user(c)]
        phone_index: Dict[str, Prospect] = {}
        for pr in prospects_dict.values():
            phone_index[pr.phone_number] = pr
            if getattr(pr, "normalized_phone", None):
                phone_index[pr.normalized_phone] = pr

        # Date, campaign and agent narrow the calls FIRST; the latest call per contact is then picked from what is
        # left. (Picking the latest call overall and filtering afterwards hid a contact from "Yesterday" or from a
        # campaign as soon as they had any newer call outside it.)
        scope_dated = bool(date_range and date_range != "all")
        scope_start, scope_end, _, _, _, _ = parse_date_range(date_range, custom_start, custom_end) if scope_dated else (None, None, None, None, "", None)
        calls = [
            c for c in calls
            if matches_campaign_filter(c.campaign_id, campaign_id)
            and not (agent_id and agent_id != "all" and c.agent_id != agent_id)
            and not (scope_dated and not (scope_start <= self._get_call_created_at(c) <= scope_end))
        ]

        # One row per contact: the latest call, except that a call with a booked meeting is kept ahead of later calls
        # without one, so a follow-up call never hides the booking.
        latest_calls_by_prospect: Dict[str, Call] = {}
        for c in calls:
            p_key = c.id if per_call else (c.prospect_id or c.to_number)
            if not p_key or not (c.prospect_id or c.to_number):
                continue
            existing = latest_calls_by_prospect.get(p_key)
            if not existing:
                latest_calls_by_prospect[p_key] = c
            else:
                rank = (c.id in appointments, self._get_call_created_at(c))
                ext_rank = (existing.id in appointments, self._get_call_created_at(existing))
                if rank > ext_rank:
                    latest_calls_by_prospect[p_key] = c

        # Date range limits
        has_date_filter = date_range and date_range != "all"
        start_dt, end_dt, _, _, _, _ = parse_date_range(date_range, custom_start, custom_end) if has_date_filter else (datetime.min.replace(tzinfo=timezone.utc), datetime.max.replace(tzinfo=timezone.utc), None, None, "", None)

        # Retrieve custom qualification rules for this organization
        rules = await self.get_qualification_rules(ctx)
        qual_thresh = rules.qualification_threshold
        warm_thresh = rules.warm_threshold

        lead_items: List[LeadListItem] = []

        # Who placed each call: names of THIS organization's users only
        from app.services.user_names import org_user_name_index
        from app.core.display_name import resolve_user_name
        name_index = await org_user_name_index(ctx.organization_id)

        # Iterate through calls/prospects with latest call
        for p_key, call_rec in latest_calls_by_prospect.items():
            call_dt = self._get_call_created_at(call_rec)

            # Resolve outcome & score
            score = call_rec.lead_score or (call_rec.analytics.get("lead_score") if call_rec.analytics else None) or 0
            norm_outcome = bucket_for_call(
                call_rec,
                score=score,
                qualification_threshold=qual_thresh,
                warm_threshold=warm_thresh
            )
            interest_lvl = normalize_interest_level(
                call_rec.interest_level or call_rec.classification,
                score=score,
                outcome=norm_outcome,
                qualification_threshold=qual_thresh,
                warm_threshold=warm_thresh
            )

            # High value filter check
            appt = appointments.get(call_rec.id)

            # A call with a booked meeting is always a high-value lead, whatever its outcome label says
            if only_high_value and not (outcome and outcome != "all"):
                if not is_high_value_outcome(norm_outcome) and not appt:
                    continue

            # Outcome filter check
            if outcome and outcome != "all":
                if norm_outcome.lower() != outcome.strip().lower():
                    continue

            # Interest level check
            if interest_level and interest_level != "all":
                if interest_lvl.lower() != interest_level.strip().lower():
                    continue

            # Qualification tier multi-filter check
            if qualification_tiers and qualification_tiers != "all":
                allowed_tiers = [t.strip().lower() for t in qualification_tiers.split(",") if t.strip()]
                curr_tier_name, _ = qualification_tier_for(score, rules)
                curr_name_lower = (curr_tier_name or "").lower()
                if not any(target in curr_name_lower or curr_name_lower in target for target in allowed_tiers):
                    continue

            # Score range check
            if min_score is not None and score < min_score:
                continue
            if max_score is not None and score > max_score:
                continue

            # Resolve prospect details
            p = prospects_dict.get(call_rec.prospect_id or "")
            if not p:
                # Try finding by phone
                p = phone_index.get(call_rec.to_number)

            p_id = p.id if p else (call_rec.prospect_id or f"temp_{call_rec.to_number}")
            # A call placed from the dialer has no prospect record: use the name the caller gave during the call, if any
            spoken_name = ((call_rec.analytics or {}).get("customer_name") or "").strip() if not p else ""
            p_name = p.full_name if p else (spoken_name or call_rec.to_number or "Contact")
            p_phone = p.phone_number if p else call_rec.to_number
            p_email = p.email if p else None
            p_company = p.company if p else (call_rec.analytics.get("company_name") if call_rec.analytics else None)
            p_status = str(getattr(p.status, "value", p.status)) if p else infer_prospect_status(call_rec, norm_outcome)
            p_tags = list(p.tags) if p else []

            # Prospect status check
            if prospect_status and prospect_status != "all":
                if p_status.lower() != prospect_status.strip().lower():
                    continue

            # Follow up status check
            if follow_up and follow_up != "all":
                if follow_up_state(norm_outcome, bool(call_rec.callback_datetime) or bool(appt)) != follow_up.strip().lower():
                    continue

            # Resolve Campaign & Agent names first so they can be searched
            cmp = campaigns_dict.get(call_rec.campaign_id or "")
            cmp_name = cmp.name if cmp else ("AI Dialer" if not call_rec.campaign_id else f"Campaign {call_rec.campaign_id[:8]}")
            agent_label = call_rec.agent_name or "AI Voice Assistant"

            # Search query check (name, phone, email, company, campaign, agent, summary)
            if search and search.strip():
                if not search_matches(
                    query=search,
                    name=p_name,
                    phone=p_phone,
                    email=p_email,
                    company=p_company,
                    campaign_name=cmp_name,
                    agent_name=agent_label,
                    summary=call_rec.summary or "",
                ):
                    continue

            lead_items.append(LeadListItem(
                prospect_id=p_id,
                full_name=p_name,
                company=p_company,
                phone_number=p_phone,
                email=p_email,
                campaign_id=call_rec.campaign_id,
                campaign_name=cmp_name,
                agent_id=call_rec.agent_id,
                agent_name=agent_label,
                called_by_name=resolve_user_name(call_rec.user_id, name_index),
                business_outcome=norm_outcome,
                interest_level=interest_lvl,
                lead_score=score,
                last_call_id=call_rec.id,
                last_call_at=call_dt,
                last_call_duration=call_rec.duration or 0,
                next_action=call_rec.next_action or "Follow up with prospect",
                prospect_status=p_status,
                callback_datetime=call_rec.callback_datetime,
                meeting_at=appt.start_at_utc if appt else None,
                meeting_timezone=appt.timezone if appt else None,
                meeting_type=appt.type if appt else None,
                score_label=score_label_for(score, rules),
                tier_label=qualification_tier_for(score, rules)[0],
                tier_color=qualification_tier_for(score, rules)[1],
                goal_status=(call_rec.analytics or {}).get("goal_status"),
                call_source="Campaign" if (call_rec.campaign_id or "").strip() else "Agent dialer",
                call_status=call_rec.status,
                analytics_status=call_rec.analytics_status,
                summary=call_rec.summary or "",
                tags=p_tags
            ))

        # Sorting
        reverse = (sort_order.lower() == "desc")
        if sort_by == "lead_score":
            lead_items.sort(key=lambda x: x.lead_score, reverse=reverse)
        elif sort_by == "name" or sort_by == "full_name":
            lead_items.sort(key=lambda x: x.full_name.lower(), reverse=reverse)
        elif sort_by == "campaign" or sort_by == "campaign_name":
            lead_items.sort(key=lambda x: (x.campaign_name or "").lower(), reverse=reverse)
        elif sort_by == "agent" or sort_by == "agent_name":
            lead_items.sort(key=lambda x: (x.agent_name or "").lower(), reverse=reverse)
        elif sort_by == "called_by" or sort_by == "called_by_name":
            lead_items.sort(key=lambda x: (x.called_by_name or "").lower(), reverse=reverse)
        elif sort_by == "outcome":
            lead_items.sort(key=lambda x: x.business_outcome.lower(), reverse=reverse)
        elif sort_by == "callback_datetime":
            lead_items.sort(key=lambda x: x.callback_datetime or "", reverse=reverse)
        elif sort_by == "meeting_at":
            lead_items.sort(key=lambda x: x.meeting_at or "", reverse=reverse)
        else:  # default last_call_at
            lead_items.sort(key=lambda x: x.last_call_at or datetime.min.replace(tzinfo=timezone.utc), reverse=reverse)

        total_count = len(lead_items)
        start_idx = (page - 1) * page_size
        end_idx = start_idx + page_size
        paginated = lead_items[start_idx:end_idx]
        total_pages = max(1, (total_count + page_size - 1) // page_size)

        return LeadListPaginationResponse(
            items=paginated,
            total=total_count,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            has_next=(page < total_pages),
            has_prev=(page > 1)
        )

    # -------------------------------------------------------------
    # 7. Dedicated Callback Requests View
    # -------------------------------------------------------------
    @staticmethod
    def _callback_time_utc(c: Any) -> Optional[str]:
        """The agreed call-back moment as UTC, from the analysed date and time or from the saved text. The text comes in
        several shapes (with an offset, with Z, or with no zone at all), which is why the page used to show them raw."""
        from app.services.appointment_time import agent_timezone, resolve_to_utc, to_utc_str
        from zoneinfo import ZoneInfo
        an = c.analytics or {}
        iana = an.get("scheduled_timezone") or agent_timezone(getattr(c, "agent_config_snapshot", None))
        try:
            if is_callback_call(c) and an.get("scheduled_date") and an.get("scheduled_time"):
                start = resolve_to_utc(an.get("scheduled_date"), an.get("scheduled_time"), iana)
                if start:
                    return to_utc_str(start)
            raw = (c.callback_datetime or "").strip()
            if raw:
                dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=ZoneInfo(iana))
                return to_utc_str(dt.astimezone(timezone.utc))
        except Exception:
            return None
        return None

    async def list_callbacks(
        self,
        ctx: TenantContext,
        search: Optional[str] = None,
        campaign_id: Optional[str] = None,
        page: int = 1,
        page_size: int = 25
    ) -> CallbackListPaginationResponse:
        calls, prospects_dict, campaigns_dict = await self._get_all_org_data(ctx)

        from app.services.user_names import org_user_name_index
        from app.core.display_name import resolve_user_name
        name_index = await org_user_name_index(ctx.organization_id)

        callback_items: List[CallbackListItem] = []
        for c in calls:
            outcome = bucket_for_call(c)
            if outcome != "Callback Requested":
                continue

            if not matches_campaign_filter(c.campaign_id, campaign_id):
                continue

            # Resolve prospect
            p = prospects_dict.get(c.prospect_id or "")
            if not p:
                p = next((pr for pr in prospects_dict.values() if pr.phone_number == c.to_number or getattr(pr, "normalized_phone", None) == c.to_number), None)

            p_id = p.id if p else (c.prospect_id or f"cal_{c.id}")
            p_name = p.full_name if p else (c.to_number or "Contact")
            p_phone = p.phone_number if p else c.to_number
            p_email = p.email if p else None
            p_company = p.company if p else (c.analytics.get("company_name") if c.analytics else None)
            p_status = str(getattr(p.status, "value", p.status)) if p else "Callback Requested"

            cmp = campaigns_dict.get(c.campaign_id or "")
            cmp_name = cmp.name if cmp else ("AI Dialer" if not c.campaign_id else f"Campaign {c.campaign_id[:8]}")
            agent_label = c.agent_name or "AI Voice Assistant"

            if search and search.strip():
                if not search_matches(
                    query=search,
                    name=p_name,
                    phone=p_phone,
                    email=p_email,
                    company=p_company,
                    campaign_name=cmp_name,
                    agent_name=agent_label,
                    summary=c.summary or "",
                ):
                    continue
            score = c.lead_score if c.lead_score is not None else ((c.analytics.get("lead_score") if c.analytics else None) or 0)

            callback_items.append(CallbackListItem(
                prospect_id=p_id,
                full_name=p_name,
                company=p_company,
                phone_number=p_phone,
                email=p_email,
                campaign_id=c.campaign_id,
                campaign_name=cmp_name,
                requested_datetime=c.callback_datetime or "Scheduled by customer",
                requested_at_utc=self._callback_time_utc(c),
                called_by_name=resolve_user_name(c.user_id, name_index),
                last_call_id=c.id,
                last_call_at=self._get_call_created_at(c),
                summary=c.summary or "Requested follow-up callback during voice call.",
                next_action=c.next_action or "Call back customer as requested",
                business_outcome=outcome,
                interest_level=normalize_interest_level(c.interest_level, score=score, outcome=outcome),
                lead_score=score,
                prospect_status=p_status
            ))

        callback_items.sort(key=lambda x: x.last_call_at or datetime.min.replace(tzinfo=timezone.utc), reverse=True)

        total_count = len(callback_items)
        start_idx = (page - 1) * page_size
        end_idx = start_idx + page_size
        paginated = callback_items[start_idx:end_idx]
        total_pages = max(1, (total_count + page_size - 1) // page_size)

        return CallbackListPaginationResponse(
            items=paginated,
            total=total_count,
            page=page,
            page_size=page_size,
            total_pages=total_pages
        )

    # -------------------------------------------------------------
    # 8. Lead Detail Experience (Drawer Data)
    # -------------------------------------------------------------
    async def get_lead_detail(
        self,
        ctx: TenantContext,
        prospect_id: str,
        call_id: Optional[str] = None
    ) -> LeadDetailResponse:
        calls, prospects_dict, campaigns_dict = await self._get_all_org_data(ctx)
        # Details and history cover every AI call, scored or not, so a dialer call or a no-answer is never missing
        calls = await self._all_ai_calls(ctx) or calls

        chosen_call = next((c for c in calls if c.id == call_id), None) if call_id else None
        # A lead without a prospect record is listed as "temp_<phone>"
        lookup_key = prospect_id[5:] if prospect_id.startswith("temp_") else prospect_id

        # 1. Resolve Prospect
        prospect = prospects_dict.get(prospect_id)
        if not prospect and chosen_call and chosen_call.prospect_id:
            prospect = prospects_dict.get(chosen_call.prospect_id)
        if not prospect and not prospect_id.startswith("temp_"):
            prospect = await self.prospect_repo.get_by_id(ctx.organization_id, prospect_id)
        if not prospect:
            # Check by phone or temporary ID
            for p in prospects_dict.values():
                if p.phone_number == lookup_key or getattr(p, "normalized_phone", None) == lookup_key:
                    prospect = p
                    break

        if not prospect:
            # Construct a synthetic prospect object from call records if standalone
            matched_call = chosen_call or next((c for c in calls if c.prospect_id == prospect_id or c.to_number == lookup_key), None)
            if matched_call:
                now = datetime.now(timezone.utc)
                spoken_name = ((matched_call.analytics or {}).get("customer_name") or "").strip()
                prospect = Prospect(
                    id=prospect_id,
                    organization_id=ctx.organization_id,
                    full_name=spoken_name or matched_call.to_number,
                    phone_number=matched_call.to_number,
                    normalized_phone=matched_call.to_number,
                    status=ProspectStatus.INTERESTED,
                    created_at=now,
                    updated_at=now
                )
            else:
                from fastapi import HTTPException
                raise HTTPException(status_code=404, detail="Lead / Prospect not found.")

        if getattr(ctx, "restrict_calls_to_user", None) and not any(
            c.prospect_id == prospect.id or c.to_number == prospect.phone_number for c in calls
        ):
            from fastapi import HTTPException
            raise HTTPException(status_code=403, detail="Permission denied: you can only open leads from your own calls.")

        # 2. Gather All Calls for this Prospect
        prospect_calls: List[Call] = []
        for c in calls:
            if c.prospect_id == prospect.id or c.to_number == prospect.phone_number or (getattr(prospect, "normalized_phone", None) and c.to_number == prospect.normalized_phone):
                prospect_calls.append(c)

        prospect_calls.sort(key=lambda x: self._get_call_created_at(x), reverse=True)

        # The call shown is the one the caller clicked; otherwise the one the list shows (a booked call ahead of later
        # calls without a booking), otherwise the latest.
        appointments = await self._appointments_by_call(ctx.organization_id)
        latest_call = None
        if chosen_call and chosen_call in prospect_calls:
            latest_call = chosen_call
        elif prospect_calls:
            latest_call = next((c for c in prospect_calls if c.id in appointments), prospect_calls[0])

        # 3. Resolve Campaign
        campaign_name = None
        campaign_id = latest_call.campaign_id if latest_call else None
        if campaign_id:
            cmp = campaigns_dict.get(campaign_id)
            campaign_name = cmp.name if cmp else f"Campaign {campaign_id[:8]}"

        # 4. Extract Analytics & Intelligence
        rules = await self.get_qualification_rules(ctx)
        score = (latest_call.lead_score if latest_call.lead_score is not None else ((latest_call.analytics or {}).get("lead_score") or 0)) if latest_call else 0
        outcome = normalize_outcome_bucket(
            latest_call.business_outcome or latest_call.outcome if latest_call else "Interested",
            score=score,
            qualification_threshold=rules.qualification_threshold,
            warm_threshold=rules.warm_threshold
        )
        if latest_call and is_callback_call(latest_call):
            outcome = "Callback Requested"
        interest_lvl = normalize_interest_level(
            latest_call.interest_level if latest_call else None,
            score=score,
            outcome=outcome,
            qualification_threshold=rules.qualification_threshold,
            warm_threshold=rules.warm_threshold
        )
        summary = latest_call.summary if latest_call else prospect.notes
        intent = latest_call.intent if latest_call else "Commercial Inquiry"
        sentiment = latest_call.sentiment if latest_call else "Positive"
        key_insights = latest_call.key_insights if latest_call and latest_call.key_insights else []
        key_requirements = latest_call.key_requirements if latest_call and latest_call.key_requirements else []
        customer_questions = latest_call.customer_questions if latest_call and latest_call.customer_questions else []
        objections = latest_call.objections if latest_call and latest_call.objections else []
        important_info = latest_call.important_info if latest_call else None
        call_details = (latest_call.call_details or []) if latest_call else []
        next_action = latest_call.next_action if latest_call else "Follow up with prospect"
        callback_dt = latest_call.callback_datetime if latest_call else (prospect.next_follow_up_at.isoformat() if prospect.next_follow_up_at else None)
        agent_id = latest_call.agent_id if latest_call else None
        agent_name = latest_call.agent_name if latest_call else "AI Voice Assistant"
        from app.services.user_names import org_user_name_index
        from app.core.display_name import resolve_user_name
        called_by_name = resolve_user_name(latest_call.user_id, await org_user_name_index(ctx.organization_id)) if latest_call else None

        # 5. Synthesize "Why this lead is highlighted" Evidence
        highlights: List[LeadHighlightEvidence] = []
        if is_high_value_outcome(outcome):
            highlights.append(LeadHighlightEvidence(icon="check", text=f"Customer responded with positive interest: {outcome}"))
        if key_requirements:
            for req in key_requirements[:2]:
                highlights.append(LeadHighlightEvidence(icon="sparkles", text=f"Key requirement noted: {req}"))
        if customer_questions:
            for q in customer_questions[:2]:
                highlights.append(LeadHighlightEvidence(icon="help", text=f"Customer asked: {q}"))
        if objections:
            for obj in objections[:1]:
                highlights.append(LeadHighlightEvidence(icon="shield", text=f"Discussed objection: {obj}"))
        if callback_dt:
            highlights.append(LeadHighlightEvidence(icon="calendar", text=f"Requested callback: {callback_dt}"))
        if score >= 70:
            highlights.append(LeadHighlightEvidence(icon="flame", text=f"High viability lead score: {score}/100"))
        if next_action and next_action.lower() not in ["none", "retry"]:
            highlights.append(LeadHighlightEvidence(icon="arrow", text=f"Recommended next action: {next_action}"))

        if not highlights:
            highlights.append(LeadHighlightEvidence(icon="check", text="Active customer response captured during AI voice call."))

        # 6. Transcript
        raw_transcript = latest_call.transcript if (latest_call and latest_call.transcript) else []
        if latest_call and not raw_transcript and (latest_call.transcript_turns or 0) > 0:
            # The org-wide list does not carry transcripts; fetch just this one call's.
            full_call = await self.call_repo.get_by_id(latest_call.id)
            raw_transcript = (full_call.transcript if full_call and full_call.transcript else [])

        # 7. Call History Summary
        history_list = []
        history_names = await org_user_name_index(ctx.organization_id)
        for c in prospect_calls:
            c_score = c.lead_score if c.lead_score is not None else (c.analytics or {}).get("lead_score")
            c_appt = appointments.get(c.id)
            history_list.append({
                "call_id": c.id,
                "created_at": self._get_call_created_at(c).isoformat(),
                "duration": c.duration or 0,
                "outcome": bucket_for_call(c, score=c_score),
                "summary": c.summary or "",
                "agent_name": c.agent_name or "AI Voice Assistant",
                "called_by_name": resolve_user_name(c.user_id, history_names),
                "campaign_id": c.campaign_id,
                "campaign_name": (campaigns_dict.get(c.campaign_id).name if c.campaign_id and campaigns_dict.get(c.campaign_id) else None),
                "source": "Campaign" if (c.campaign_id or "").strip() else "Agent dialer",
                "score": c_score,
                "interest_level": c.interest_level,
                "status": c.status,
                "analytics_status": c.analytics_status,
                "turns": c.transcript_turns if c.transcript_turns is not None else len(c.transcript or []),
                "meeting_at": c_appt.start_at_utc if c_appt else None,
                "meeting_timezone": c_appt.timezone if c_appt else None,
                "selected": bool(latest_call and c.id == latest_call.id),
            })

        return LeadDetailResponse(
            prospect=prospect,
            campaign_id=campaign_id,
            campaign_name=campaign_name,
            latest_call_id=latest_call.id if latest_call else None,
            latest_call_at=self._get_call_created_at(latest_call) if latest_call else None,
            business_outcome=outcome,
            interest_level=interest_lvl,
            lead_score=score,
            summary=summary,
            intent=intent,
            sentiment=sentiment,
            key_insights=key_insights,
            key_requirements=key_requirements,
            customer_questions=customer_questions,
            objections=objections,
            important_info=important_info,
            call_details=call_details,
            next_action=next_action,
            callback_datetime=callback_dt,
            agent_id=agent_id,
            agent_name=agent_name,
            called_by_name=called_by_name,
            score_label=score_label_for(score, rules),
            tier_label=qualification_tier_for(score, rules)[0],
            tier_color=qualification_tier_for(score, rules)[1],
            goal_status=(latest_call.analytics or {}).get("goal_status") if latest_call else None,
            goal_summary=(latest_call.analytics or {}).get("goal_summary") if latest_call else None,
            call_source=("Campaign" if (latest_call.campaign_id or "").strip() else "Agent dialer") if latest_call else None,
            call_status=latest_call.status if latest_call else None,
            call_duration=(latest_call.duration or 0) if latest_call else 0,
            analytics_status=latest_call.analytics_status if latest_call else None,
            meeting_at=appointments[latest_call.id].start_at_utc if latest_call and latest_call.id in appointments else None,
            meeting_timezone=appointments[latest_call.id].timezone if latest_call and latest_call.id in appointments else None,
            highlight_reasons=highlights,
            transcript=raw_transcript,
            call_history=history_list
        )

    # -------------------------------------------------------------
    # 9. Execute Lead Actions (Update Status, Callback, Notes, Tags)
    # -------------------------------------------------------------
    async def execute_lead_action(
        self,
        ctx: TenantContext,
        prospect_id: str,
        payload: LeadActionRequest
    ) -> Prospect:
        prospect = await self.prospect_repo.get_by_id(ctx.organization_id, prospect_id)
        if not prospect:
            from fastapi import HTTPException
            raise HTTPException(status_code=404, detail="Prospect not found.")

        now = datetime.now(timezone.utc)

        if payload.status:
            try:
                prospect.status = ProspectStatus(payload.status)
            except Exception:
                # Custom status or normalized match
                for ps in ProspectStatus:
                    if ps.value.lower() == payload.status.lower():
                        prospect.status = ps
                        break

        if payload.next_follow_up_at:
            try:
                dt = datetime.fromisoformat(payload.next_follow_up_at)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                prospect.next_follow_up_at = dt
            except Exception:
                pass

        if payload.note:
            if prospect.notes:
                prospect.notes = f"{prospect.notes}\n[{now.strftime('%Y-%m-%d %H:%M')}] {payload.note.strip()}"
            else:
                prospect.notes = f"[{now.strftime('%Y-%m-%d %H:%M')}] {payload.note.strip()}"

        if payload.tags is not None:
            prospect.tags = list(set(payload.tags))

        if payload.assigned_owner:
            prospect.assigned_owner = payload.assigned_owner

        prospect.updated_at = now
        prospect.updated_by = ctx.email or ctx.user_id

        saved = await self.prospect_repo.save(prospect)
        return saved

    # -------------------------------------------------------------
    # 10. CSV Export of Filtered Leads
    # -------------------------------------------------------------
    async def export_leads_csv(
        self,
        ctx: TenantContext,
        search: Optional[str] = None,
        date_range: Optional[str] = "all",
        custom_start: Optional[str] = None,
        custom_end: Optional[str] = None,
        campaign_id: Optional[str] = None,
        outcome: Optional[str] = None,
        interest_level: Optional[str] = None,
        qualification_tiers: Optional[str] = None,
        min_score: Optional[int] = None,
        max_score: Optional[int] = None,
        agent_id: Optional[str] = None,
        prospect_status: Optional[str] = None,
        follow_up: Optional[str] = None,
        only_high_value: Optional[bool] = None,
        called_by: Optional[str] = None
    ) -> str:
        # Determine whether to restrict to high value
        resolved_only_high_value = only_high_value if only_high_value is not None else (False if (outcome and outcome != "all") else True)

        # Fetch matching leads without pagination limit (up to 50,000)
        res = await self.list_leads(
            ctx=ctx,
            search=search,
            date_range=date_range,
            custom_start=custom_start,
            custom_end=custom_end,
            campaign_id=campaign_id,
            outcome=outcome,
            interest_level=interest_level,
            qualification_tiers=qualification_tiers,
            min_score=min_score,
            max_score=max_score,
            agent_id=agent_id,
            prospect_status=prospect_status,
            follow_up=follow_up,
            only_high_value=resolved_only_high_value,
            called_by=called_by,
            page=1,
            page_size=50000,
            sort_by="last_call_at",
            sort_order="desc"
        )

        output = io.StringIO()
        writer = csv.writer(output, quoting=csv.QUOTE_MINIMAL)

        def _safe(v):
            """Spreadsheet apps run cells starting with = + - @ as formulas; prefix them so values stay plain text."""
            if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
                return "'" + v
            return v

        headers = [
            "Prospect Name",
            "Company",
            "Phone Number",
            "Email",
            "Campaign",
            "AI Voice Agent",
            "Business Outcome",
            "Interest Level",
            "Lead Score",
            "Last Call Date (UTC)",
            "Call Duration (sec)",
            "Callback Requested",
            "Next Action",
            "Prospect Status",
            "Summary"
        ]
        writer.writerow(headers)

        for lead in res.items:
            writer.writerow([_safe(c) for c in [
                lead.full_name,
                lead.company or "",
                lead.phone_number,
                lead.email or "",
                lead.campaign_name or "",
                lead.agent_name or "",
                lead.business_outcome,
                lead.interest_level,
                lead.lead_score,
                lead.last_call_at.strftime("%Y-%m-%d %H:%M:%S") if lead.last_call_at else "",
                lead.last_call_duration,
                lead.callback_datetime or "",
                lead.next_action or "",
                lead.prospect_status,
                lead.summary or ""
            ]])

        return output.getvalue()

    # -------------------------------------------------------------
    # 10. Custom Date-Range Cohort Analytics
    # -------------------------------------------------------------
    async def get_cohort_analytics(
        self,
        ctx: TenantContext,
        group_by: str = "week",
        date_range: Optional[str] = "30d",
        custom_start: Optional[str] = None,
        custom_end: Optional[str] = None,
        campaign_id: Optional[str] = None
    ) -> CohortAnalyticsResponse:
        """
        Analyzes prospect cohorts grouped by their initial contact/call period,
        and tracks their subsequent qualification and conversion progression.
        """
        calls, prospects_dict, _ = await self._get_all_org_data(ctx)

        # Filter calls by campaign if specified
        if campaign_id and campaign_id != "all":
            calls = [c for c in calls if matches_campaign_filter(c.campaign_id, campaign_id)]

        # Parse date range filter for cohorts
        has_date_filter = date_range and date_range != "all"
        if has_date_filter:
            start_dt, end_dt, _, _, _, _ = parse_date_range(date_range, custom_start, custom_end)
        else:
            start_dt = datetime.min.replace(tzinfo=timezone.utc)
            end_dt = datetime.max.replace(tzinfo=timezone.utc)

        # 1. Group calls chronologically by prospect
        prospect_calls_map: Dict[str, List[Call]] = {}
        for c in calls:
            p_key = c.prospect_id or c.to_number
            if not p_key:
                continue
            if p_key not in prospect_calls_map:
                prospect_calls_map[p_key] = []
            prospect_calls_map[p_key].append(c)

        # Sort calls for each prospect by created_at ascending
        for p_key in prospect_calls_map:
            prospect_calls_map[p_key].sort(key=lambda x: self._get_call_created_at(x))

        # 2. Build cohorts based on prospect's first call date
        cohorts_map: Dict[str, Dict[str, Any]] = {}

        for p_key, p_calls in prospect_calls_map.items():
            first_call = p_calls[0]
            first_call_dt = self._get_call_created_at(first_call)

            if not (start_dt <= first_call_dt <= end_dt):
                continue

            # Determine cohort key based on grouping
            if group_by == "day":
                cohort_key = first_call_dt.strftime("%Y-%m-%d")
                cohort_label = first_call_dt.strftime("%b %d, %Y")
                interval_days = 1
            elif group_by == "month":
                cohort_key = first_call_dt.strftime("%Y-%m")
                cohort_label = first_call_dt.strftime("%B %Y")
                interval_days = 30
            else:  # default "week"
                # Monday of that week
                week_start = first_call_dt - timedelta(days=first_call_dt.weekday())
                cohort_key = week_start.strftime("%Y-%W")
                cohort_label = f"Week of {week_start.strftime('%b %d')}"
                interval_days = 7

            if cohort_key not in cohorts_map:
                cohorts_map[cohort_key] = {
                    "cohort_key": cohort_key,
                    "cohort_label": cohort_label,
                    "cohort_start_dt": first_call_dt,
                    "prospect_ids": set(),
                    "prospect_call_history": []
                }

            cohorts_map[cohort_key]["prospect_ids"].add(p_key)
            cohorts_map[cohort_key]["prospect_call_history"].append((first_call_dt, p_calls))

        # 3. For each cohort, compute stage progression across intervals (Interval 0 to 4)
        cohort_groups: List[CohortGroup] = []
        total_tracked = 0
        total_qualified = 0
        total_converted = 0

        # Sort cohorts by earliest cohort start date
        sorted_cohorts = sorted(cohorts_map.values(), key=lambda x: x["cohort_start_dt"])

        for ch in sorted_cohorts:
            initial_count = len(ch["prospect_ids"])
            if initial_count == 0:
                continue

            total_tracked += initial_count
            num_intervals = 4  # e.g., Week 0, Week 1, Week 2, Week 3

            stage_metrics: List[CohortStageMetrics] = []
            for i in range(num_intervals):
                inv_start_offset = timedelta(days=i * interval_days)
                inv_end_offset = timedelta(days=(i + 1) * interval_days)

                engaged_set = set()
                qualified_set = set()
                callback_set = set()
                converted_set = set()

                for initial_dt, p_calls in ch["prospect_call_history"]:
                    for call_obj in p_calls:
                        c_dt = self._get_call_created_at(call_obj)
                        # Check if call happened in this interval window relative to prospect initial call
                        time_since_first = c_dt - initial_dt
                        if inv_start_offset <= time_since_first < inv_end_offset:
                            p_id = call_obj.prospect_id or call_obj.to_number
                            norm_out = normalize_outcome_bucket(call_obj.business_outcome or call_obj.outcome)
                            score = call_obj.lead_score or (call_obj.analytics.get("lead_score") if call_obj.analytics else 0) or 0

                            if call_obj.duration > 15:
                                engaged_set.add(p_id)
                            if norm_out in ["Interested", "Qualified"] or score >= 70:
                                qualified_set.add(p_id)
                            if norm_out == "Callback Requested" or call_obj.callback_datetime:
                                callback_set.add(p_id)
                            if "converted" in (call_obj.business_outcome or "").lower() or (call_obj.analytics and call_obj.analytics.get("converted")):
                                converted_set.add(p_id)

                stage_label = f"{'Day' if group_by == 'day' else ('Month' if group_by == 'month' else 'Week')} {i}"
                eng_count = len(engaged_set)
                qual_count = len(qualified_set)
                cb_count = len(callback_set)
                conv_count = len(converted_set)

                stage_metrics.append(CohortStageMetrics(
                    interval_index=i,
                    interval_label=stage_label,
                    engaged_count=eng_count,
                    engaged_pct=round((eng_count / initial_count) * 100, 1),
                    qualified_count=qual_count,
                    qualified_pct=round((qual_count / initial_count) * 100, 1),
                    callback_count=cb_count,
                    callback_pct=round((cb_count / initial_count) * 100, 1),
                    converted_count=conv_count,
                    converted_pct=round((conv_count / initial_count) * 100, 1),
                ))

                if i == 0:
                    total_qualified += qual_count
                    total_converted += conv_count

            cohort_groups.append(CohortGroup(
                cohort_key=ch["cohort_key"],
                cohort_label=ch["cohort_label"],
                initial_prospects=initial_count,
                stages=stage_metrics
            ))

        overall_qual_rate = round((total_qualified / total_tracked) * 100, 1) if total_tracked > 0 else 0.0
        overall_conv_rate = round((total_converted / total_tracked) * 100, 1) if total_tracked > 0 else 0.0

        return CohortAnalyticsResponse(
            group_by=group_by,
            total_cohorts=len(cohort_groups),
            total_tracked_prospects=total_tracked,
            overall_qualification_rate=overall_qual_rate,
            overall_conversion_rate=overall_conv_rate,
            cohorts=cohort_groups
        )

    # -------------------------------------------------------------
    # 11. Custom Lead Qualification Rules Management
    # -------------------------------------------------------------
    def _get_default_rules(self, organization_id: str) -> LeadQualificationRules:
        return LeadQualificationRules(
            organization_id=organization_id,
            qualification_threshold=70,
            warm_threshold=40,
            cold_threshold=20,
            qualification_tiers=[
                QualificationTier(id="tier_hot", name="Qualified (Hot)", min_score=70, color="emerald", description="Leads scoring above this receive top priority and immediate CRM assignment.", is_fallback=False),
                QualificationTier(id="tier_warm", name="Warm Interested", min_score=40, color="amber", description="Leads with moderate engagement queued for proactive follow-up.", is_fallback=False),
                QualificationTier(id="tier_cold", name="Cold Lead", min_score=0, color="slate", description="Scores below warm threshold are classified as Cold.", is_fallback=True),
            ],
            positive_signals=[
                SignalRule(id="pos_1", phrase="budget approved", weight=25, category="budget_approved"),
                SignalRule(id="pos_2", phrase="decision maker", weight=20, category="decision_maker"),
                SignalRule(id="pos_3", phrase="send proposal", weight=15, category="buying_intent"),
                SignalRule(id="pos_4", phrase="pricing demo", weight=15, category="buying_intent"),
                SignalRule(id="pos_5", phrase="ready to purchase", weight=25, category="buying_intent"),
                SignalRule(id="pos_6", phrase="ready to buy", weight=25, category="buying_intent"),
            ],
            negative_signals=[
                SignalRule(id="neg_1", phrase="not interested", weight=30, category="negative"),
                SignalRule(id="neg_2", phrase="stop calling", weight=40, category="negative"),
                SignalRule(id="neg_3", phrase="no budget", weight=20, category="objection"),
                SignalRule(id="neg_4", phrase="competitor contract", weight=15, category="objection"),
                SignalRule(id="neg_5", phrase="too expensive", weight=15, category="objection"),
            ],
            auto_qualify_on_budget_approval=True,
            auto_tag_qualified_leads=True,
            qualification_tag="AI-Qualified",
            updated_at=datetime.now(timezone.utc).isoformat()
        )

    @staticmethod
    def _read_saved_rules(org_id: str) -> Optional[Dict[str, Any]]:
        try:
            from app.core.cosmos import get_lead_rules_container
            container = get_lead_rules_container()
            if not container:
                return None
            item = container.read_item(item=f"lead_rules_{org_id}", partition_key=org_id)
            return {k: v for k, v in item.items() if not k.startswith("_") and k != "id"}
        except Exception:
            return None

    @staticmethod
    def _write_saved_rules(org_id: str, data: Dict[str, Any]) -> None:
        try:
            from app.core.cosmos import get_lead_rules_container
            container = get_lead_rules_container()
            if container:
                container.upsert_item(body={**data, "id": f"lead_rules_{org_id}", "organization_id": org_id})
        except Exception as e:
            logger.warning(f"[LeadIntelligence] Could not save rules for {org_id} to the database: {e}")

    @staticmethod
    async def scoring_guidance_for_org(org_id: str) -> str:
        """The organisation's own scoring instructions (empty when none), without needing a service instance."""
        data = _LEAD_RULES_STORE.get(org_id) or await asyncio.to_thread(LeadIntelligenceService._read_saved_rules, org_id) or {}
        parts = [str(data.get("scoring_guidance") or "").strip()]
        # The signal phrases an organisation edited in its rules now count: they used to be saved but never read by scoring.
        # Only rules the organisation saved itself are used, not the platform's starter examples.
        if data.get("updated_by"):
            def _line(label: str, rows: Any) -> str:
                items = [f"\"{r.get('phrase')}\" ({int(r.get('weight', 0)):+d})" for r in (rows or []) if isinstance(r, dict) and r.get("phrase")]
                return f"{label}: " + ", ".join(items[:15]) if items else ""
            parts.append(_line("Signals that raise the result when the caller says something like them (only if they matter for this agent's goal)", data.get("positive_signals")))
            parts.append(_line("Signals that lower the result", data.get("negative_signals")))
        return "\n".join(p for p in parts if p)

    async def get_qualification_rules_for_org(self, org_id: str) -> LeadQualificationRules:
        """Rules by organisation id, for code that has no request context (post-call analysis)."""
        return await self.get_qualification_rules(TenantContext(organization_id=org_id, user_id="system", email="", role="admin"))

    async def get_qualification_rules(self, ctx: TenantContext) -> LeadQualificationRules:
        """Returns the active lead qualification scoring rules for the tenant organization."""
        org_id = ctx.organization_id
        if org_id in _LEAD_RULES_STORE:
            data = _LEAD_RULES_STORE[org_id]
            return LeadQualificationRules.model_validate(data)

        # Saved rules live in the database, so they survive a restart and are the same on every server
        saved = await asyncio.to_thread(self._read_saved_rules, org_id)
        if saved:
            try:
                rules = LeadQualificationRules.model_validate(saved)
                _LEAD_RULES_STORE[org_id] = rules.model_dump()
                return rules
            except Exception as e:
                logger.warning(f"[LeadIntelligence] Saved rules for {org_id} are unreadable, using defaults: {e}")

        default_rules = self._get_default_rules(org_id)
        _LEAD_RULES_STORE[org_id] = default_rules.model_dump()
        return default_rules

    async def save_qualification_rules(
        self,
        ctx: TenantContext,
        rules: LeadQualificationRules
    ) -> LeadQualificationRules:
        """Saves custom qualification rules, score weights and thresholds for the tenant."""
        org_id = ctx.organization_id
        rules.organization_id = org_id
        rules.updated_at = datetime.now(timezone.utc).isoformat()
        rules.updated_by = ctx.email

        # Sync top-level qualification_threshold and warm_threshold from qualification_tiers if provided
        if rules.qualification_tiers:
            # Enforce max 5, min 2 tiers
            if len(rules.qualification_tiers) > 5:
                rules.qualification_tiers = rules.qualification_tiers[:5]
            non_fallback = [t for t in rules.qualification_tiers if not t.is_fallback]
            non_fallback.sort(key=lambda t: t.min_score, reverse=True)
            if non_fallback:
                rules.qualification_threshold = non_fallback[0].min_score
                if len(non_fallback) > 1:
                    rules.warm_threshold = non_fallback[1].min_score
                else:
                    rules.warm_threshold = max(20, non_fallback[0].min_score // 2)

        _LEAD_RULES_STORE[org_id] = rules.model_dump()
        await asyncio.to_thread(self._write_saved_rules, org_id, rules.model_dump())
        # Immediately invalidate in-memory cached call aggregations so dashboard refreshes instantly
        self.invalidate_cache(org_id)
        logger.info(f"[LeadIntelligence] Saved qualification rules for tenant {org_id}")
        return rules

