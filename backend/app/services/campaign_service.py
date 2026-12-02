import asyncio
import logging
import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any, Tuple
from fastapi import HTTPException

from zoneinfo import ZoneInfo

from app.core.dependencies import TenantContext
from app.models.campaign import (
    Campaign,
    CampaignMember,
    CampaignEvent,
    CampaignStatus,
    CampaignMemberStatus,
    CampaignEventType,
    CampaignCallingConfig,
    CampaignSchedule,
    CampaignStats,
)
from app.schemas.campaign import (
    CreateCampaignRequest,
    UpdateCampaignRequest,
    ProspectSelectionFilter,
)
from app.repositories.campaign_repository import (
    CampaignRepository,
    CampaignMemberRepository,
    CampaignEventRepository,
)
from app.repositories.agent_repository import AgentRepository
from app.repositories.twilio_repository import TwilioRepository
from app.repositories.prospect_repository import ProspectRepository
from app.repositories.call_repository import CallRepository
from app.services.prospect_service import normalize_phone

logger = logging.getLogger("campaign_service")

# Centralized Retryable vs Terminal Outcomes
RETRYABLE_OUTCOMES = {"no_answer", "no-answer", "busy", "failed", "temporary_error", "voicemail", "initiated"}


def resolve_campaign_dial_number(
    raw_phone: Optional[str],
    normalized_phone: Optional[str],
    caller_phone_number: Optional[str],
) -> str:
    """Fix 10-digit numbers that lacked a '+' and defaulted to +1 when dialing from an Indian (+91) caller ID."""
    raw = (raw_phone or "").strip()
    caller = (caller_phone_number or "").strip()
    digits = "".join(c for c in raw if c.isdigit())
    if raw and not raw.startswith("+") and len(digits) == 10 and caller.startswith("+91"):
        if not normalized_phone or normalized_phone == f"+1{digits}":
            return f"+91{digits}"
    return normalized_phone or normalize_phone(raw_phone)
TERMINAL_OUTCOMES = {"connected", "interested", "not_interested", "qualified", "converted", "do_not_contact", "dnc", "invalid", "callback_requested"}


class CampaignService:
    def __init__(
        self,
        campaign_repo: Optional[CampaignRepository] = None,
        member_repo: Optional[CampaignMemberRepository] = None,
        event_repo: Optional[CampaignEventRepository] = None,
        agent_repo: Optional[AgentRepository] = None,
        twilio_repo: Optional[TwilioRepository] = None,
        prospect_repo: Optional[ProspectRepository] = None,
        call_repo: Optional[CallRepository] = None,
    ):
        self.campaign_repo = campaign_repo or CampaignRepository()
        self.member_repo = member_repo or CampaignMemberRepository()
        self.event_repo = event_repo or CampaignEventRepository()
        self.agent_repo = agent_repo or AgentRepository()
        self.twilio_repo = twilio_repo or TwilioRepository()
        self.prospect_repo = prospect_repo or ProspectRepository()
        self.call_repo = call_repo or CallRepository()

    # -------------------------------------------------------------
    # Validations
    # -------------------------------------------------------------
    def _validate_schedule(self, schedule: CampaignSchedule):
        """Validates calling window times and timezone."""
        clean_tz = schedule.timezone.strip() if schedule.timezone else "UTC"
        if "(" in clean_tz and ")" in clean_tz:
            # Extract IANA tz e.g. "(UTC+05:30) Asia/Kolkata (Asia)" -> "Asia/Kolkata"
            parts = clean_tz.split(" ")
            for p in parts:
                if "/" in p:
                    clean_tz = p.strip("()")
                    break
        try:
            ZoneInfo(clean_tz)
            schedule.timezone = clean_tz
        except Exception:
            schedule.timezone = "UTC"

        try:
            start_parts = [int(p) for p in schedule.calling_start_time.split(":")]
            end_parts = [int(p) for p in schedule.calling_end_time.split(":")]
            start_mins = start_parts[0] * 60 + start_parts[1]
            end_mins = end_parts[0] * 60 + end_parts[1]
            if start_mins >= end_mins:
                # Default to safe window if inverted
                schedule.calling_start_time = "09:00"
                schedule.calling_end_time = "18:00"
        except Exception:
            schedule.calling_start_time = "09:00"
            schedule.calling_end_time = "18:00"

        if not schedule.calling_days:
            schedule.calling_days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]

        # Start / end dates: a campaign runs every selected day from the start date through the end date (inclusive)
        for field_name, label in (("start_date", "Start date"), ("end_date", "End date")):
            raw = getattr(schedule, field_name)
            cleaned = raw.strip() if isinstance(raw, str) else raw
            if not cleaned:
                setattr(schedule, field_name, None)
                continue
            try:
                datetime.strptime(cleaned, "%Y-%m-%d")
            except ValueError:
                raise HTTPException(status_code=400, detail=f"{label} must be a valid date (YYYY-MM-DD).")
            setattr(schedule, field_name, cleaned)
        if schedule.start_date and schedule.end_date and schedule.end_date < schedule.start_date:
            raise HTTPException(status_code=400, detail="End date cannot be earlier than the start date.")
        if schedule.end_date:
            today_local = datetime.now(ZoneInfo(schedule.timezone)).strftime("%Y-%m-%d")
            if schedule.end_date < today_local:
                raise HTTPException(status_code=400, detail=f"End date {schedule.end_date} has already passed in the campaign timezone ({schedule.timezone}).")

    async def _validate_agent_and_caller(self, org_id: str, calling_config: CampaignCallingConfig):
        """Validates AI Agent and Twilio Caller ID ownership."""
        # 1. Agent verification
        if calling_config.agent_id:
            agent = await self.agent_repo.get_by_id(org_id, calling_config.agent_id)
            if not agent:
                agent = await self.agent_repo.get_by_id("global", calling_config.agent_id)
            if not agent:
                logger.warning(f"Voice agent '{calling_config.agent_id}' not found, fallback to default.")
        else:
            calling_config.agent_id = "agt_receptionist_default"

        # 2. Twilio phone number verification
        if calling_config.caller_phone_number:
            tw_cfg = await self.twilio_repo.get_by_org(org_id)
            if tw_cfg and tw_cfg.phone_number:
                configured_numbers = [n.strip() for n in tw_cfg.phone_number.split(",") if n.strip()]
                target_norm = normalize_phone(calling_config.caller_phone_number)
                is_matched = any(
                    normalize_phone(cn) == target_norm or cn == calling_config.caller_phone_number
                    for cn in configured_numbers
                )
                if not is_matched and configured_numbers:
                    logger.warning(f"Caller '{calling_config.caller_phone_number}' not strictly in configured Twilio numbers.")

    # -------------------------------------------------------------
    # State Machine Transitions
    # -------------------------------------------------------------
    def _validate_state_transition(self, current_status: CampaignStatus, target_status: CampaignStatus):
        """
        Enforces strict state machine transition rules:
        Draft     -> Scheduled, Running, Stopped
        Scheduled -> Running, Paused, Stopped
        Running   -> Paused, Completed, Stopped, Failed
        Paused    -> Running, Stopped
        Completed -> (Terminal - no direct resume without cloning/restart)
        Stopped   -> (Terminal)
        Failed    -> Draft, Stopped
        """
        curr = str(getattr(current_status, "value", current_status)).lower()
        target = str(getattr(target_status, "value", target_status)).lower()

        allowed_transitions = {
            "draft": {"scheduled", "running", "stopped"},
            "scheduled": {"running", "paused", "stopped"},
            "running": {"paused", "completed", "stopped", "failed"},
            "paused": {"running", "stopped"},
            "failed": {"draft", "stopped", "running"},
            "completed": set(),
            "stopped": set(),
        }

        if target not in allowed_transitions.get(curr, set()):
            raise HTTPException(
                status_code=400,
                detail=f"Invalid state transition: Cannot change campaign status from '{curr.upper()}' to '{target.upper()}'. Only valid transitions: {', '.join(allowed_transitions.get(curr, [])) or 'None (Terminal state)'}"
            )

    # -------------------------------------------------------------
    # Audience Resolution
    # -------------------------------------------------------------
    async def _resolve_prospects_for_campaign(
        self,
        org_id: str,
        filter_spec: ProspectSelectionFilter
    ) -> List[Any]:
        """Resolves target prospects from selection criteria."""
        all_prospects, _ = await self.prospect_repo.list_by_org(
            organization_id=org_id,
            page=1,
            page_size=10000
        )

        selected = []
        if filter_spec.select_all:
            selected = all_prospects
        elif filter_spec.prospect_ids:
            id_set = set(filter_spec.prospect_ids)
            selected = [p for p in all_prospects if p.id in id_set]
        elif filter_spec.tags or filter_spec.statuses or filter_spec.sources:
            selected = all_prospects
            if filter_spec.tags:
                tag_set = {t.lower() for t in filter_spec.tags}
                selected = [
                    p for p in selected
                    if (p.group_name and p.group_name.strip().lower() in tag_set)
                    or any(t.lower() in tag_set for t in (p.tags or []))
                ]
            if filter_spec.statuses:
                status_set = {s.lower() for s in filter_spec.statuses}
                selected = [p for p in selected if str(getattr(p.status, "value", p.status)).lower() in status_set]
            if filter_spec.sources:
                source_set = {s.lower() for s in filter_spec.sources}
                selected = [p for p in selected if str(getattr(p.source, "value", p.source)).lower() in source_set]
        else:
            selected = all_prospects

        # DNC filtering
        if filter_spec.exclude_dnc:
            selected = [p for p in selected if not getattr(p, "is_dnc", False) and str(getattr(p.status, "value", p.status)).lower() != "do not contact"]

        return selected

    # -------------------------------------------------------------
    # CRUD Operations
    # -------------------------------------------------------------
    async def create_campaign(
        self,
        ctx: TenantContext,
        payload: CreateCampaignRequest
    ) -> Campaign:
        # 1. Validations
        self._validate_schedule(payload.schedule)
        await self._validate_agent_and_caller(ctx.organization_id, payload.calling_config)

        # 2. Resolve audience
        prospects = await self._resolve_prospects_for_campaign(ctx.organization_id, payload.prospect_selection)
        if not prospects and payload.start_immediately:
            raise HTTPException(
                status_code=400,
                detail="Selected audience contains 0 eligible prospects. Please select contacts or contact groups to launch."
            )

        campaign_id = f"cmp_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)

        # Determine initial status
        initial_status = CampaignStatus.DRAFT
        if payload.start_immediately:
            # Check if schedule specifies a future start date
            if payload.schedule.start_date:
                today_str = now.astimezone(ZoneInfo(payload.schedule.timezone)).strftime("%Y-%m-%d")
                if payload.schedule.start_date > today_str:
                    initial_status = CampaignStatus.SCHEDULED
                else:
                    initial_status = CampaignStatus.RUNNING
            else:
                initial_status = CampaignStatus.RUNNING

        # 3. Create Campaign Members
        members: List[CampaignMember] = []
        caller_num = payload.calling_config.caller_phone_number if payload.calling_config else None
        for p in prospects:
            norm_phone = resolve_campaign_dial_number(
                p.phone_number,
                getattr(p, "normalized_phone", None),
                caller_num,
            )
            if not norm_phone:
                continue

            member = CampaignMember(
                id=f"cmpm_{uuid.uuid4().hex[:12]}",
                campaign_id=campaign_id,
                organization_id=ctx.organization_id,
                prospect_id=p.id,
                prospect_name=p.full_name or f"{p.first_name or ''} {p.last_name or ''}".strip() or "Unknown Contact",
                phone_number=p.phone_number,
                normalized_phone=norm_phone,
                status=CampaignMemberStatus.QUEUED,
                attempts=0,
                created_at=now,
                updated_at=now
            )
            members.append(member)

        if not members:
            raise HTTPException(status_code=400, detail="None of the selected prospects have valid phone numbers.")

        await self.member_repo.save_bulk(members)

        # 4. Create Campaign Document
        initial_stats = CampaignStats(
            total_prospects=len(members),
            queued=len(members)
        )

        campaign = Campaign(
            id=campaign_id,
            organization_id=ctx.organization_id,
            name=payload.name.strip(),
            description=payload.description.strip() if payload.description else None,
            status=initial_status,
            calling_config=payload.calling_config,
            schedule=payload.schedule,
            stats=initial_stats,
            created_at=now,
            updated_at=now,
            created_by=ctx.email or ctx.user_id,
            created_by_user_id=ctx.user_id,
            updated_by=ctx.email or ctx.user_id
        )

        saved = await self.campaign_repo.save(campaign)

        # 5. Log Events
        await self.event_repo.log_event(
            organization_id=ctx.organization_id,
            campaign_id=campaign_id,
            event_type=CampaignEventType.CREATED,
            message=f"Campaign '{campaign.name}' created with {len(members)} queued prospects.",
            details={"initial_status": initial_status.value, "prospect_count": len(members)}
        )

        try:
            from app.services.campaign_dialer import campaign_dialer_engine
            campaign_dialer_engine.notify_schedule_changed()
            if initial_status == CampaignStatus.RUNNING:
                asyncio.create_task(campaign_dialer_engine.process_campaign(saved))
        except Exception as de:
            logger.warning(f"Failed to notify dialer engine: {de}")

        return saved

    async def get_campaign(self, ctx: TenantContext, campaign_id: str) -> Campaign:
        campaign = await self.campaign_repo.get_by_id(ctx.organization_id, campaign_id)
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found.")
        return campaign

    async def list_campaigns(
        self,
        ctx: TenantContext,
        search: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
        sort_by: str = "created_at",
        sort_order: str = "desc"
    ) -> Tuple[List[Campaign], int]:
        return await self.campaign_repo.list_by_org(
            organization_id=ctx.organization_id,
            search=search,
            status=status,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_order=sort_order
        )

    async def update_campaign(
        self,
        ctx: TenantContext,
        campaign_id: str,
        payload: UpdateCampaignRequest
    ) -> Campaign:
        campaign = await self.get_campaign(ctx, campaign_id)

        reopen_after_extend = False
        if str(getattr(campaign.status, "value", campaign.status)).lower() == "completed" and payload.schedule is not None:
            # Completed only because its end date passed? Then extending the schedule continues the unfinished contacts.
            members_now = await self.member_repo.get_all_by_campaign(campaign_id)
            reopen_after_extend = any(
                str(getattr(m.status, "value", m.status)).lower() in ("queued", "retrying") for m in members_now
            )
        if campaign.status in [CampaignStatus.COMPLETED, CampaignStatus.STOPPED] and not reopen_after_extend:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot edit campaign in {str(campaign.status).upper()} state."
            )

        if payload.name is not None:
            campaign.name = payload.name.strip()
        if payload.description is not None:
            campaign.description = payload.description.strip() if payload.description else None

        if payload.calling_config is not None:
            await self._validate_agent_and_caller(ctx.organization_id, payload.calling_config)
            campaign.calling_config = payload.calling_config

        if payload.schedule is not None:
            self._validate_schedule(payload.schedule)
            campaign.schedule = payload.schedule
            if reopen_after_extend:
                campaign.status = CampaignStatus.RUNNING
                campaign.completed_at = None

        campaign.updated_at = datetime.now(timezone.utc)
        campaign.updated_by = ctx.email or ctx.user_id

        saved = await self.campaign_repo.save(campaign)
        await self.event_repo.log_event(
            organization_id=ctx.organization_id,
            campaign_id=campaign_id,
            event_type=CampaignEventType.UPDATED,
            message=f"Campaign '{campaign.name}' configuration was updated."
        )
        try:
            from app.services.campaign_dialer import campaign_dialer_engine
            campaign_dialer_engine.notify_schedule_changed()
        except Exception:
            pass
        return saved

    async def delete_campaign(self, ctx: TenantContext, campaign_id: str) -> bool:
        campaign = await self.get_campaign(ctx, campaign_id)
        if campaign.status == CampaignStatus.RUNNING:
            raise HTTPException(
                status_code=400,
                detail="Cannot delete an actively running campaign. Please stop the campaign first."
            )

        await self.member_repo.delete_by_campaign(ctx.organization_id, campaign_id)
        await self.campaign_repo.delete(ctx.organization_id, campaign_id)
        try:
            from app.services.campaign_dialer import campaign_dialer_engine
            campaign_dialer_engine.notify_schedule_changed()
        except Exception:
            pass
        return True

    # -------------------------------------------------------------
    # Lifecycle Control Actions
    # -------------------------------------------------------------
    async def start_campaign(self, ctx: TenantContext, campaign_id: str) -> Campaign:
        campaign = await self.get_campaign(ctx, campaign_id)
        if campaign.status != CampaignStatus.RUNNING:
            self._validate_state_transition(campaign.status, CampaignStatus.RUNNING)

        # Refresh stats and verify queue is not empty
        await self.recalculate_campaign_stats(campaign_id)
        members = await self.member_repo.get_all_by_campaign(campaign_id)
        pending = [
            m for m in members
            if str(getattr(m.status, "value", m.status)).lower() in ["queued", "retrying", "calling"]
        ]
        if not pending:
            raise HTTPException(
                status_code=400,
                detail="Cannot start campaign: All prospects have already completed or exhausted retry attempts."
            )

        if campaign.status != CampaignStatus.RUNNING:
            campaign.status = CampaignStatus.RUNNING
            campaign.updated_at = datetime.now(timezone.utc)
            campaign.updated_by = ctx.email or ctx.user_id
            saved = await self.campaign_repo.save(campaign)

            await self.event_repo.log_event(
                organization_id=ctx.organization_id,
                campaign_id=campaign_id,
                event_type=CampaignEventType.STARTED,
                message=f"Campaign '{campaign.name}' started by {ctx.email or ctx.user_id}."
            )
            try:
                from app.services.campaign_dialer import campaign_dialer_engine
                campaign_dialer_engine.notify_schedule_changed()
                asyncio.create_task(campaign_dialer_engine.process_campaign(saved))
            except Exception as de:
                logger.warning(f"Failed to auto-dispatch on start: {de}")
            return saved

        try:
            from app.services.campaign_dialer import campaign_dialer_engine
            campaign_dialer_engine.notify_schedule_changed()
            asyncio.create_task(campaign_dialer_engine.process_campaign(campaign))
        except Exception:
            pass
        return campaign

    async def pause_campaign(self, ctx: TenantContext, campaign_id: str) -> Campaign:
        campaign = await self.get_campaign(ctx, campaign_id)
        self._validate_state_transition(campaign.status, CampaignStatus.PAUSED)

        campaign.status = CampaignStatus.PAUSED
        campaign.updated_at = datetime.now(timezone.utc)
        campaign.updated_by = ctx.email or ctx.user_id
        saved = await self.campaign_repo.save(campaign)

        await self.event_repo.log_event(
            organization_id=ctx.organization_id,
            campaign_id=campaign_id,
            event_type=CampaignEventType.PAUSED,
            message=f"Campaign '{campaign.name}' was paused. In-flight calls will complete; no new calls will be placed."
        )
        try:
            from app.services.campaign_dialer import campaign_dialer_engine
            campaign_dialer_engine.notify_schedule_changed()
        except Exception:
            pass
        return saved

    async def resume_campaign(self, ctx: TenantContext, campaign_id: str) -> Campaign:
        campaign = await self.get_campaign(ctx, campaign_id)
        self._validate_state_transition(campaign.status, CampaignStatus.RUNNING)

        campaign.status = CampaignStatus.RUNNING
        campaign.updated_at = datetime.now(timezone.utc)
        campaign.updated_by = ctx.email or ctx.user_id
        saved = await self.campaign_repo.save(campaign)

        await self.event_repo.log_event(
            organization_id=ctx.organization_id,
            campaign_id=campaign_id,
            event_type=CampaignEventType.RESUMED,
            message=f"Campaign '{campaign.name}' resumed."
        )
        try:
            from app.services.campaign_dialer import campaign_dialer_engine
            campaign_dialer_engine.notify_schedule_changed()
            asyncio.create_task(campaign_dialer_engine.process_campaign(saved))
        except Exception:
            pass
        return saved

    async def stop_campaign(self, ctx: TenantContext, campaign_id: str) -> Campaign:
        campaign = await self.get_campaign(ctx, campaign_id)
        self._validate_state_transition(campaign.status, CampaignStatus.STOPPED)

        campaign.status = CampaignStatus.STOPPED
        campaign.stopped_at = datetime.now(timezone.utc)
        campaign.updated_at = datetime.now(timezone.utc)
        campaign.updated_by = ctx.email or ctx.user_id
        saved = await self.campaign_repo.save(campaign)

        await self.event_repo.log_event(
            organization_id=ctx.organization_id,
            campaign_id=campaign_id,
            event_type=CampaignEventType.STOPPED,
            message=f"Campaign '{campaign.name}' was stopped."
        )
        try:
            from app.services.campaign_dialer import campaign_dialer_engine
            campaign_dialer_engine.notify_schedule_changed()
        except Exception:
            pass
        return saved

    # -------------------------------------------------------------
    # Campaign Members & Queue
    # -------------------------------------------------------------
    async def list_campaign_members(
        self,
        ctx: TenantContext,
        campaign_id: str,
        status: Optional[str] = None,
        search: Optional[str] = None,
        page: int = 1,
        page_size: int = 25
    ) -> Tuple[List[CampaignMember], int]:
        await self.get_campaign(ctx, campaign_id)
        return await self.member_repo.list_by_campaign(
            organization_id=ctx.organization_id,
            campaign_id=campaign_id,
            status=status,
            search=search,
            page=page,
            page_size=page_size
        )

    async def add_prospects_to_campaign(
        self,
        ctx: TenantContext,
        campaign_id: str,
        filter_spec: ProspectSelectionFilter
    ) -> int:
        campaign = await self.get_campaign(ctx, campaign_id)
        if campaign.status in [CampaignStatus.COMPLETED, CampaignStatus.STOPPED]:
            raise HTTPException(
                status_code=400,
                detail="Cannot add prospects to a completed or stopped campaign."
            )

        prospects = await self._resolve_prospects_for_campaign(ctx.organization_id, filter_spec)
        existing_members = await self.member_repo.get_all_by_campaign(campaign_id)
        existing_pids = {m.prospect_id for m in existing_members}

        new_members: List[CampaignMember] = []
        now = datetime.now(timezone.utc)

        caller_num = campaign.calling_config.caller_phone_number if campaign.calling_config else None
        for p in prospects:
            if p.id in existing_pids:
                continue
            norm_phone = resolve_campaign_dial_number(
                p.phone_number,
                getattr(p, "normalized_phone", None),
                caller_num,
            )
            if not norm_phone:
                continue

            member = CampaignMember(
                id=f"cmpm_{uuid.uuid4().hex[:12]}",
                campaign_id=campaign_id,
                organization_id=ctx.organization_id,
                prospect_id=p.id,
                prospect_name=p.full_name or f"{p.first_name or ''} {p.last_name or ''}".strip() or "Unknown Contact",
                phone_number=p.phone_number,
                normalized_phone=norm_phone,
                status=CampaignMemberStatus.QUEUED,
                attempts=0,
                created_at=now,
                updated_at=now
            )
            new_members.append(member)

        if new_members:
            await self.member_repo.save_bulk(new_members)
            await self.recalculate_campaign_stats(campaign_id)
            await self.event_repo.log_event(
                organization_id=ctx.organization_id,
                campaign_id=campaign_id,
                event_type=CampaignEventType.MEMBERS_ADDED,
                message=f"Added {len(new_members)} new prospects to campaign.",
                details={"added_count": len(new_members)}
            )

        return len(new_members)

    async def list_campaign_events(
        self,
        ctx: TenantContext,
        campaign_id: str,
        limit: int = 100
    ) -> List[CampaignEvent]:
        await self.get_campaign(ctx, campaign_id)
        return await self.event_repo.list_by_campaign(ctx.organization_id, campaign_id, limit=limit)

    # -------------------------------------------------------------
    # Stats & Metrics Recalculation
    # -------------------------------------------------------------
    async def recalculate_campaign_stats(self, campaign_id: str) -> CampaignStats:
        members = await self.member_repo.get_all_by_campaign(campaign_id)
        # Needed by the per-member call lookup below (previously referenced before assignment,
        # which raised NameError that was silently swallowed). Re-fetched fresh before saving.
        campaign = await self.campaign_repo.get_by_id("global", campaign_id)
        stats = CampaignStats()
        stats.total_prospects = len(members)

        total_duration = 0
        call_count_with_duration = 0

        # Auto-sync rich outcome and true call ID from call records. Only members whose stored outcome
        # can still be improved are looked up (concurrently), and only changed members are saved.
        weak_outcomes = ["no_answer", "no answer", "failed", "unanswered", "completed", ""]
        org_id = campaign.organization_id if campaign else "global"
        fallback_calls: Optional[List[Any]] = None
        fallback_lock = asyncio.Lock()
        lookup_gate = asyncio.Semaphore(8)

        async def _sync_member(m) -> bool:
            nonlocal fallback_calls
            needs_lookup = (
                (not m.last_call_id and m.prospect_id and (m.attempts or 0) > 0)
                or (m.last_call_id and (m.last_call_outcome or "").lower() in weak_outcomes)
            )
            if not needs_lookup:
                return False
            try:
                async with lookup_gate:
                    call_rec = None
                    if m.last_call_id:
                        call_rec = await self.call_repo.get_by_id(m.last_call_id)
                    if not call_rec and m.prospect_id:
                        async with fallback_lock:
                            if fallback_calls is None:
                                fallback_calls = await self.call_repo.list_by_org(org_id)
                        call_rec = next((c for c in fallback_calls if c.campaign_id == campaign_id and (c.prospect_id == m.prospect_id or c.to_number == m.phone_number)), None)
                if not call_rec:
                    return False

                changed = False
                if m.last_call_id != call_rec.id:
                    m.last_call_id = call_rec.id
                    changed = True
                has_spoke = bool((call_rec.transcript and len(call_rec.transcript) > 0) or (call_rec.duration and call_rec.duration > 0))
                rich_outcome = call_rec.business_outcome or call_rec.outcome
                if has_spoke and rich_outcome and rich_outcome.lower() not in ["no_answer", "no answer", "failed", "busy", "unanswered"]:
                    if (m.last_call_outcome or "").lower() in weak_outcomes and m.last_call_outcome != rich_outcome:
                        m.last_call_outcome = rich_outcome
                        m.last_call_duration = max(m.last_call_duration or 0, call_rec.duration or 0)
                        if m.status in [CampaignMemberStatus.UNANSWERED, CampaignMemberStatus.FAILED]:
                            m.status = CampaignMemberStatus.COMPLETED
                        changed = True
                return changed
            except Exception:
                return False

        sync_results = await asyncio.gather(*[_sync_member(m) for m in members])
        changed_members = [m for m, changed in zip(members, sync_results) if changed]
        if changed_members:
            try:
                await self.member_repo.save_bulk(changed_members)
            except Exception:
                pass

        for m in members:
            st = str(getattr(m.status, "value", m.status)).lower()
            if st == "queued":
                stats.queued += 1
            elif st == "calling":
                stats.calling += 1
            elif st == "retrying":
                stats.retrying += 1
            elif st == "unanswered":
                stats.unanswered += 1
            elif st == "completed":
                stats.completed += 1
            elif st in ["failed", "skipped_invalid"]:
                stats.failed += 1
            elif st == "skipped_dnc":
                stats.dnc += 1

            # Outcome tallies
            raw_outcome = (m.last_call_outcome or "").lower().replace("-", "_").replace(" ", "_")
            has_connected = bool((m.last_call_duration and m.last_call_duration > 0) or ("connected" in raw_outcome) or (raw_outcome in ["interested", "warm_interested", "highly_interested", "qualified", "converted", "follow_up_required", "information_requested", "completed"]))

            if has_connected:
                stats.connected += 1
            elif any(w in raw_outcome for w in ["no_answer", "not_answer", "not_answered", "unanswered"]):
                stats.no_answer += 1
            elif "busy" in raw_outcome:
                stats.busy += 1
            elif "voicemail" in raw_outcome:
                stats.voicemail += 1

            # Positive interest funnel metrics
            is_positive_interest = False
            if "callback" in raw_outcome:
                stats.callbacks += 1
                is_positive_interest = True
            if "warm_interested" in raw_outcome:
                stats.warm_interested += 1
                is_positive_interest = True
            elif "highly_interested" in raw_outcome:
                stats.highly_interested += 1
                is_positive_interest = True
            elif "interested" in raw_outcome and "not" not in raw_outcome:
                is_positive_interest = True

            if "qualified" in raw_outcome:
                stats.qualified += 1
                is_positive_interest = True
            if "converted" in raw_outcome:
                stats.converted += 1
                is_positive_interest = True
            if "follow_up" in raw_outcome:
                stats.follow_up_required += 1
                is_positive_interest = True
            if "information_requested" in raw_outcome:
                stats.information_requested += 1
                is_positive_interest = True

            if is_positive_interest:
                stats.interested += 1

            if "not_interested" in raw_outcome:
                stats.not_interested += 1
            if raw_outcome in ["dnc", "do_not_contact"]:
                stats.dnc += 1

            if m.last_call_duration and m.last_call_duration > 0:
                total_duration += m.last_call_duration
                call_count_with_duration += 1

        if stats.total_prospects > 0:
            terminal_count = stats.completed + stats.unanswered + stats.failed + stats.dnc
            stats.completion_rate = round((terminal_count / stats.total_prospects) * 100.0, 1)
            stats.connection_rate = round((stats.connected / stats.total_prospects) * 100.0, 1)

        if call_count_with_duration > 0:
            stats.avg_duration_seconds = int(total_duration / call_count_with_duration)

        # Update Campaign record
        campaign = await self.campaign_repo.get_by_id("global", campaign_id)
        if campaign:
            campaign.stats = stats
            # Auto-complete campaign ONLY if every single prospect is in a final terminal state
            if stats.total_prospects > 0 and stats.queued == 0 and stats.calling == 0 and stats.retrying == 0:
                if campaign.status == CampaignStatus.RUNNING:
                    campaign.status = CampaignStatus.COMPLETED
                    campaign.completed_at = datetime.now(timezone.utc)
                    await self.event_repo.log_event(
                        organization_id=campaign.organization_id,
                        campaign_id=campaign.id,
                        event_type=CampaignEventType.COMPLETED,
                        message=f"Campaign '{campaign.name}' has completed. All {stats.total_prospects} prospects processed."
                    )
            await self.campaign_repo.save(campaign)

        return stats

    # -------------------------------------------------------------
    # Outcome Recording & Retry Calculation
    # -------------------------------------------------------------
    async def record_call_outcome(
        self,
        campaign_id: str,
        member_id: str,
        call_id: Optional[str],
        duration: int,
        outcome: Optional[str] = None,
        is_success: bool = True,
        error: Optional[str] = None,
        callback_at: Optional[datetime] = None
    ) -> Optional[CampaignMember]:
        member = await self.member_repo.get_by_id("global", member_id)
        if not member:
            logger.warning(f"[CampaignService] Member {member_id} not found for outcome sync.")
            return None

        campaign = await self.campaign_repo.get_by_id("global", campaign_id)
        if not campaign:
            return None

        # A call-back is already scheduled for this member. Every call that ends is reported more than once (provider
        # webhook, media-stream close, stale-call sweep); a later report of the same call must not undo the schedule.
        # New calls only start after the dialer clears callback_at, so this can never swallow a real new outcome.
        if callback_at is None and member.callback_at is not None and str(getattr(member.status, "value", member.status)).lower() == "retrying":
            logger.info(f"[CampaignService] Member {member_id} has a call-back scheduled for {member.callback_at}; ignoring duplicate outcome '{outcome}'.")
            return member

        clean_outcome = (outcome or ("connected" if (is_success and duration > 0) else "failed")).lower()
        now = datetime.now(timezone.utc)

        member.last_call_id = call_id
        member.last_call_outcome = outcome or clean_outcome
        member.last_call_duration = duration
        member.last_error = error
        member.live_phase = None
        member.last_attempt_at = now
        member.updated_at = now

        if callback_at is not None:
            return await self._schedule_callback(campaign, member, call_id, duration, callback_at, now)

        max_attempts = campaign.calling_config.max_attempts_per_prospect
        retry_delay = campaign.calling_config.retry_delay_minutes

        # Check if outcome is terminal vs retryable
        norm_outcome = clean_outcome.replace("-", "_").replace(" ", "_")
        is_terminal = any(term in norm_outcome for term in ["connected", "interested", "not_interested", "qualified", "converted", "dnc", "do_not_contact", "invalid", "completed", "follow_up"])
        if is_success:
            is_terminal = True

        if is_terminal or member.attempts >= max_attempts:
            if norm_outcome in ["dnc", "do_not_contact"]:
                member.status = CampaignMemberStatus.SKIPPED_DNC
            elif norm_outcome in ["invalid", "invalid_number"]:
                member.status = CampaignMemberStatus.SKIPPED_INVALID
            elif not is_success and member.attempts >= max_attempts:
                if any(k in norm_outcome for k in ["busy", "no_answer", "canceled", "unanswered", "voicemail"]):
                    member.status = CampaignMemberStatus.UNANSWERED
                else:
                    member.status = CampaignMemberStatus.FAILED
            else:
                member.status = CampaignMemberStatus.COMPLETED
            member.next_attempt_at = None

            await self.event_repo.log_event(
                organization_id=campaign.organization_id,
                campaign_id=campaign_id,
                event_type=CampaignEventType.CALL_COMPLETED,
                message=f"Call to {member.prospect_name} ({member.phone_number}) finished. Outcome: {member.last_call_outcome}, Final Status: {member.status.value}",
                details={"member_id": member.id, "call_id": call_id, "duration": duration, "attempts": member.attempts}
            )
        else:
            # Schedule Retry
            member.status = CampaignMemberStatus.RETRYING
            effective_delay = max(1, retry_delay) if retry_delay > 0 else 15
            member.next_attempt_at = now + timedelta(minutes=effective_delay)
            await self.event_repo.log_event(
                organization_id=campaign.organization_id,
                campaign_id=campaign_id,
                event_type=CampaignEventType.RETRY_SCHEDULED,
                message=f"Call to {member.prospect_name} ({member.phone_number}) resulted in '{member.last_call_outcome}'. Retry attempt #{member.attempts + 1} scheduled for {member.next_attempt_at.strftime('%Y-%m-%d %H:%M:%S UTC')}.",
                details={"member_id": member.id, "next_attempt_at": member.next_attempt_at.isoformat(), "attempts": member.attempts}
            )

        await self.member_repo.save(member)
        await self.recalculate_campaign_stats(campaign_id)
        return member

    async def _schedule_callback(self, campaign, member, call_id, duration, callback_at, now):
        """The customer asked to be called back: re-queue this member for exactly that time, without spending
        one of the campaign's retry attempts (a call-back is a promise, not a failed attempt)."""
        if callback_at.tzinfo is None:
            callback_at = callback_at.replace(tzinfo=timezone.utc)
        end_date = campaign.schedule.end_date
        if end_date:
            try:
                callback_day = callback_at.astimezone(ZoneInfo(campaign.schedule.timezone or "UTC")).strftime("%Y-%m-%d")
            except Exception:
                callback_day = callback_at.strftime("%Y-%m-%d")
            if callback_day > end_date:
                # The campaign stops calling after its end date, so a later call-back is recorded but not scheduled
                member.last_call_outcome = "callback_requested"
                member.status = CampaignMemberStatus.COMPLETED
                member.next_attempt_at = None
                member.callback_at = None
                await self.member_repo.save(member)
                await self.event_repo.log_event(
                    organization_id=campaign.organization_id,
                    campaign_id=campaign.id,
                    event_type=CampaignEventType.CALL_COMPLETED,
                    message=f"{member.prospect_name} asked to be called back on {callback_day}, after the campaign end date ({end_date}). The call-back was not scheduled.",
                    details={"member_id": member.id, "call_id": call_id, "callback_at": callback_at.isoformat(), "reason": "callback_after_end_date"}
                )
                await self.recalculate_campaign_stats(campaign.id)
                return member
        member.last_call_outcome = "callback_requested"
        member.status = CampaignMemberStatus.RETRYING
        member.next_attempt_at = callback_at
        member.callback_at = callback_at
        member.attempts = max(0, member.attempts - 1)
        member.last_error = None
        await self.member_repo.save(member)

        # The provider webhook may have finished the call first and the campaign auto-completed: reopen it
        if str(getattr(campaign.status, "value", campaign.status)).lower() == "completed":
            campaign.status = CampaignStatus.RUNNING
            campaign.completed_at = None
            await self.campaign_repo.save(campaign)

        try:
            tz = ZoneInfo(campaign.schedule.timezone or "UTC")
        except Exception:
            tz = timezone.utc
        when = callback_at.astimezone(tz).strftime("%d %b %I:%M %p").lstrip("0")
        await self.event_repo.log_event(
            organization_id=campaign.organization_id,
            campaign_id=campaign.id,
            event_type=CampaignEventType.RETRY_SCHEDULED,
            message=f"{member.prospect_name} ({member.phone_number}) asked to be called back. Call-back scheduled for {when} ({campaign.schedule.timezone}).",
            details={"member_id": member.id, "call_id": call_id, "callback_at": callback_at.isoformat(), "reason": "customer_requested_callback"}
        )
        await self.recalculate_campaign_stats(campaign.id)
        try:
            from app.services.campaign_dialer import campaign_dialer_engine
            campaign_dialer_engine.notify_schedule_changed()  # wake the dialer so it re-plans around the new time
        except Exception:
            pass
        return member

    # -------------------------------------------------------------
    # Campaign Call History & Live Active Calls
    # -------------------------------------------------------------
    async def list_campaign_calls(
        self,
        ctx: TenantContext,
        campaign_id: str,
        status: Optional[str] = None,
        outcome: Optional[str] = None,
        search: Optional[str] = None,
        page: int = 1,
        page_size: int = 25
    ) -> Tuple[List[Any], int]:
        """Returns single-source-of-truth call records for this campaign."""
        await self.get_campaign(ctx, campaign_id)
        all_calls = await self.call_repo.list_summaries_by_org(ctx.organization_id)
        raw_campaign_calls = [c for c in all_calls if c.campaign_id == campaign_id]

        # Deduplicate calls by call_sid (if available) or id, prioritizing richer intelligence records
        deduped_map: Dict[str, Any] = {}
        for c in raw_campaign_calls:
            key = c.call_sid if c.call_sid else c.id
            if key not in deduped_map:
                deduped_map[key] = c
            else:
                existing = deduped_map[key]
                # Determine which has more detailed intelligence (summary, transcript, or higher duration)
                has_rich_existing = bool(existing.summary or (existing.transcript and len(existing.transcript) > 0) or existing.business_outcome not in [None, "", "completed", "connected"])
                has_rich_new = bool(c.summary or (c.transcript and len(c.transcript) > 0) or c.business_outcome not in [None, "", "completed", "connected"])
                if has_rich_new and not has_rich_existing:
                    deduped_map[key] = c
                elif has_rich_new and has_rich_existing:
                    if len(c.transcript or []) > len(existing.transcript or []):
                        deduped_map[key] = c

        campaign_calls = list(deduped_map.values())

        # Apply Filters
        filtered = []
        for c in campaign_calls:
            if status and status != "all":
                if (c.status or "").lower() != status.lower():
                    continue
            if outcome and outcome != "all":
                c_out = (c.business_outcome or c.outcome or "").lower()
                if outcome.lower() not in c_out:
                    continue
            if search and search.strip():
                query = search.strip().lower()
                match = (
                    query in (c.to_number or "").lower()
                    or query in (c.from_number or "").lower()
                    or query in (c.agent_name or "").lower()
                    or query in (c.summary or "").lower()
                    or query in (c.intent or "").lower()
                )
                if not match:
                    continue
            filtered.append(c)

        filtered.sort(key=lambda x: getattr(x, "created_at", datetime.min), reverse=True)
        total = len(filtered)
        start_idx = (page - 1) * page_size
        items = filtered[start_idx : start_idx + page_size]
        return items, total

    async def get_active_calls(self, ctx: TenantContext, campaign_id: str) -> List[Dict[str, Any]]:
        """Returns in-flight active calls currently in progress for this campaign."""
        await self.get_campaign(ctx, campaign_id)
        from app.voice.session import active_sessions
        active_list = []
        now = datetime.now(timezone.utc)
        for s in active_sessions._sessions.values():
            if s.campaign_id == campaign_id and (s.organization_id == ctx.organization_id or ctx.role == "superadmin"):
                # Duration counts from pickup (stream connected), not from when the number was dialed
                dur = int((now - s.connected_at).total_seconds()) if s.connected_at else 0
                active_list.append({
                    "call_session_id": s.call_session_id,
                    "twilio_call_sid": s.twilio_call_sid,
                    "prospect_id": s.prospect_id,
                    "phone_number": s.destination_number,
                    "agent_id": s.agent_id,
                    "agent_name": s.agent_name,
                    "status": s.status,
                    "direction": s.direction,
                    "duration": dur,
                    "turn_count": s.turn_count,
                    "started_at": s.started_at.isoformat() if s.started_at else None,
                    "connected_at": s.connected_at.isoformat() if s.connected_at else None
                })
        return active_list
