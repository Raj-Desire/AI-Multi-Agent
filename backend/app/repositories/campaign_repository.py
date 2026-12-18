import re
import asyncio
import time
import uuid
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any, Tuple
from app.core.cosmos import (
    get_campaigns_container,
    get_campaign_members_container,
    get_campaign_events_container,
)
from app.models.campaign import (
    Campaign,
    CampaignMember,
    CampaignEvent,
    CampaignStatus,
    CampaignMemberStatus,
    CampaignEventType,
)

_CAMPAIGN_CACHE: Dict[str, Tuple[List[Campaign], float]] = {}
CAMPAIGN_CACHE_TTL_SECONDS = 120.0

_CAMPAIGNS_MEM_STORE: Dict[str, Campaign] = {}
_CAMPAIGN_MEMBERS_MEM_STORE: Dict[str, CampaignMember] = {}
_CAMPAIGN_EVENTS_MEM_STORE: List[CampaignEvent] = []


def _invalidate_campaign_cache(org_id: Optional[str] = None):
    if org_id and org_id in _CAMPAIGN_CACHE:
        del _CAMPAIGN_CACHE[org_id]
    else:
        _CAMPAIGN_CACHE.clear()


class CampaignRepository:
    def __init__(self):
        self._memory_store = _CAMPAIGNS_MEM_STORE

    async def get_by_id(self, organization_id: str, campaign_id: str) -> Optional[Campaign]:
        def _sync_get():
            mem_item = self._memory_store.get(campaign_id)
            if mem_item and (mem_item.organization_id == organization_id or organization_id == "global"):
                return mem_item

            container = get_campaigns_container()
            if not container:
                return None

            # 1 RU point read when organization_id is known and not global
            if organization_id and organization_id != "global":
                try:
                    item = container.read_item(item=campaign_id, partition_key=organization_id)
                    c = Campaign.model_validate(item)
                    self._memory_store[c.id] = c
                    return c
                except Exception:
                    pass

            # Fallback query
            if organization_id == "global":
                query = "SELECT * FROM c WHERE c.id = @id"
                params = [{"name": "@id", "value": campaign_id}]
                try:
                    items = list(container.query_items(query=query, parameters=params, enable_cross_partition_query=True))
                    if items:
                        c = Campaign.model_validate(items[0])
                        self._memory_store[c.id] = c
                        return c
                except Exception as e:
                    print(f"[CampaignRepository Error] get_by_id: {e}")
            return None

        return await asyncio.to_thread(_sync_get)

    async def list_by_org(
        self,
        organization_id: str,
        search: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
        sort_by: str = "created_at",
        sort_order: str = "desc",
        owner_ids: Optional[set] = None,
    ) -> Tuple[List[Campaign], int]:
        def _sync_list():
            container = get_campaigns_container()
            all_dict: Dict[str, Campaign] = {
                c.id: c for c in self._memory_store.values() if c.organization_id == organization_id
            }

            if container:
                query = "SELECT * FROM c WHERE c.organization_id = @organization_id"
                params = [{"name": "@organization_id", "value": organization_id}]
                try:
                    items = list(container.query_items(
                        query=query,
                        parameters=params,
                        partition_key=organization_id,
                        enable_cross_partition_query=False
                    ))
                    for item in items:
                        c = Campaign.model_validate(item)
                        all_dict[c.id] = c
                except Exception as e:
                    print(f"[CampaignRepository Error] list_by_org: {e}")

            all_campaigns = list(all_dict.values())

            filtered = all_campaigns
            if owner_ids is not None:
                filtered = [c for c in filtered if c.created_by_user_id in owner_ids or c.created_by in owner_ids]
            if search and search.strip():
                s = search.strip()
                s_lower = s.lower()
                norm_s = re.sub(r"[^a-z0-9]", "", s_lower)
                filtered = [
                    c for c in filtered
                    if (
                        s_lower in (c.name or "").lower()
                        or (norm_s and norm_s in re.sub(r"[^a-z0-9]", "", (c.name or "").lower()))
                    )
                ]

            if status and status.strip() and status.lower() != "all":
                st = status.strip().lower()
                filtered = [
                    c for c in filtered
                    if str(getattr(c.status, "value", c.status)).lower() == st
                ]

            # Sorting
            reverse = (sort_order.lower() == "desc")
            if sort_by == "name":
                filtered.sort(key=lambda x: (x.name or "").lower(), reverse=reverse)
            elif sort_by == "status":
                filtered.sort(key=lambda x: str(getattr(x.status, "value", x.status)), reverse=reverse)
            elif sort_by == "total_prospects":
                filtered.sort(key=lambda x: x.stats.total_prospects, reverse=reverse)
            else:  # default to created_at
                filtered.sort(key=lambda x: x.created_at or datetime.min.replace(tzinfo=timezone.utc), reverse=reverse)

            total_count = len(filtered)
            start_idx = (page - 1) * page_size
            end_idx = start_idx + page_size
            paginated = filtered[start_idx:end_idx]

            return paginated, total_count

        return await asyncio.to_thread(_sync_list)

    async def list_active_campaigns(self) -> List[Campaign]:
        """Returns all campaigns that are currently RUNNING or SCHEDULED across all tenants for dialer polling."""
        def _sync_active():
            now_ts = time.time()
            if "__active_campaigns__" in _CAMPAIGN_CACHE:
                cached_list, cached_time = _CAMPAIGN_CACHE["__active_campaigns__"]
                if now_ts - cached_time < CAMPAIGN_CACHE_TTL_SECONDS:
                    return cached_list

            container = get_campaigns_container()
            all_dict: Dict[str, Campaign] = {
                c.id: c for c in self._memory_store.values()
                if c.status in [CampaignStatus.RUNNING, CampaignStatus.SCHEDULED, "running", "scheduled"]
            }

            if container:
                query = "SELECT * FROM c WHERE c.status IN ('running', 'scheduled')"
                try:
                    items = list(container.query_items(query=query, enable_cross_partition_query=True))
                    # The database is the source of truth: a campaign stopped/paused by another worker process
                    # may still look RUNNING in this process's memory, so only trust what the database returns.
                    all_dict = {}
                    for item in items:
                        c = Campaign.model_validate(item)
                        all_dict[c.id] = c
                except Exception as e:
                    print(f"[CampaignRepository Error] list_active_campaigns: {e}")

            active_list = list(all_dict.values())
            _CAMPAIGN_CACHE["__active_campaigns__"] = (active_list, now_ts)
            return active_list

        return await asyncio.to_thread(_sync_active)

    async def get_fresh_status(self, organization_id: str, campaign_id: str) -> Optional[str]:
        """Reads the campaign status straight from the database (bypassing the in-memory copy) and refreshes the
        in-memory copy. Used by the dialer so a Stop/Pause made anywhere takes effect immediately."""
        def _sync_fresh():
            container = get_campaigns_container()
            if container:
                try:
                    item = container.read_item(item=campaign_id, partition_key=organization_id)
                    c = Campaign.model_validate(item)
                    self._memory_store[c.id] = c
                    return str(getattr(c.status, "value", c.status)).lower()
                except Exception as e:
                    print(f"[CampaignRepository Error] get_fresh_status: {e}")
            mem = self._memory_store.get(campaign_id)
            return str(getattr(mem.status, "value", mem.status)).lower() if mem else None

        return await asyncio.to_thread(_sync_fresh)

    async def save(self, campaign: Campaign) -> Campaign:
        def _sync_save():
            self._memory_store[campaign.id] = campaign
            _invalidate_campaign_cache(campaign.organization_id)
            _invalidate_campaign_cache("__active_campaigns__")
            container = get_campaigns_container()
            if container:
                try:
                    doc = campaign.model_dump(mode="json")
                    container.upsert_item(body=doc)
                except Exception as e:
                    print(f"[CampaignRepository Error] save: {e}")
            return campaign

        return await asyncio.to_thread(_sync_save)

    async def delete(self, organization_id: str, campaign_id: str) -> bool:
        def _sync_delete():
            if campaign_id in self._memory_store:
                del self._memory_store[campaign_id]
            _invalidate_campaign_cache(organization_id)
            _invalidate_campaign_cache("__active_campaigns__")
            container = get_campaigns_container()
            if container:
                try:
                    container.delete_item(item=campaign_id, partition_key=organization_id)
                except Exception as e:
                    print(f"[CampaignRepository Error] delete: {e}")
            _invalidate_campaign_cache(organization_id)
            return True

        return await asyncio.to_thread(_sync_delete)


_CAMPAIGN_MEMBERS_CACHE: Dict[str, Tuple[List[CampaignMember], float]] = {}
CAMPAIGN_MEMBERS_CACHE_TTL_SECONDS = 5.0

_CAMPAIGN_IN_FLIGHT_CACHE: Dict[str, Tuple[int, float]] = {}
CAMPAIGN_IN_FLIGHT_CACHE_TTL_SECONDS = 3.0


def _invalidate_campaign_members_cache(campaign_id: Optional[str] = None):
    if campaign_id:
        if campaign_id in _CAMPAIGN_MEMBERS_CACHE:
            del _CAMPAIGN_MEMBERS_CACHE[campaign_id]
        if campaign_id in _CAMPAIGN_IN_FLIGHT_CACHE:
            del _CAMPAIGN_IN_FLIGHT_CACHE[campaign_id]
    else:
        _CAMPAIGN_MEMBERS_CACHE.clear()
        _CAMPAIGN_IN_FLIGHT_CACHE.clear()


class CampaignMemberRepository:
    def __init__(self):
        self._memory_store = _CAMPAIGN_MEMBERS_MEM_STORE

    async def get_by_id(self, organization_id: str, member_id: str) -> Optional[CampaignMember]:
        def _sync_get():
            mem_item = self._memory_store.get(member_id)
            if mem_item and (mem_item.organization_id == organization_id or organization_id == "global"):
                return mem_item

            container = get_campaign_members_container()
            if not container:
                return None

            # 1 RU point read when organization_id is known
            if organization_id and organization_id != "global":
                try:
                    item = container.read_item(item=member_id, partition_key=organization_id)
                    m = CampaignMember.model_validate(item)
                    self._memory_store[m.id] = m
                    return m
                except Exception:
                    pass

            if organization_id == "global":
                query = "SELECT * FROM c WHERE c.id = @id"
                params = [{"name": "@id", "value": member_id}]
                try:
                    items = list(container.query_items(query=query, parameters=params, enable_cross_partition_query=True))
                    if items:
                        m = CampaignMember.model_validate(items[0])
                        self._memory_store[m.id] = m
                        return m
                except Exception as e:
                    print(f"[CampaignMemberRepository Error] get_by_id: {e}")
            return None

        return await asyncio.to_thread(_sync_get)

    async def get_by_campaign_and_prospect(self, campaign_id: str, prospect_id: str, organization_id: Optional[str] = None) -> Optional[CampaignMember]:
        def _sync_get():
            for m in self._memory_store.values():
                if m.campaign_id == campaign_id and m.prospect_id == prospect_id:
                    return m

            container = get_campaign_members_container()
            if not container:
                return None

            query = "SELECT * FROM c WHERE c.campaign_id = @campaign_id AND c.prospect_id = @prospect_id"
            params = [
                {"name": "@campaign_id", "value": campaign_id},
                {"name": "@prospect_id", "value": prospect_id}
            ]
            try:
                if organization_id and organization_id != "global":
                    # Members are partitioned by organization: stay inside one partition instead of fanning out
                    items = list(container.query_items(query=query, parameters=params, partition_key=organization_id))
                else:
                    items = list(container.query_items(query=query, parameters=params, enable_cross_partition_query=True))
                if items:
                    m = CampaignMember.model_validate(items[0])
                    self._memory_store[m.id] = m
                    return m
            except Exception as e:
                print(f"[CampaignMemberRepository Error] get_by_campaign_and_prospect: {e}")
            return None

        return await asyncio.to_thread(_sync_get)

    async def list_by_campaign(
        self,
        organization_id: str,
        campaign_id: str,
        status: Optional[str] = None,
        search: Optional[str] = None,
        page: int = 1,
        page_size: int = 25
    ) -> Tuple[List[CampaignMember], int]:
        def _sync_list():
            all_members = self._get_cached_or_queried_members(campaign_id, organization_id)

            filtered = all_members
            if status and status.strip() and status.lower() != "all":
                st = status.strip().lower().replace("-", "_").replace(" ", "_")

                def _matches_member_filter(m: CampaignMember) -> bool:
                    m_st = str(getattr(m.status, "value", m.status)).lower()
                    raw_out = (m.last_call_outcome or "").lower().replace("-", "_").replace(" ", "_")
                    non_conn = (
                        "no_answer", "not_answer", "not_answered", "unanswered",
                        "busy", "voicemail", "failed", "canceled",
                        "dnc", "do_not_contact", "do_not_call", "invalid", "invalid_number",
                    )
                    has_conn = (not any(w in raw_out for w in non_conn)) and bool(
                        (m.last_call_duration and m.last_call_duration > 0)
                        or ("connected" in raw_out)
                        or ("callback" in raw_out)
                        or ("follow_up" in raw_out)
                        or ("asked_details" in raw_out)
                        or ("information_requested" in raw_out)
                        or ("transferred" in raw_out)
                        or ("minimal_engagement" in raw_out)
                        or ("not_interested" in raw_out)
                        or (raw_out in ("interested", "warm_interested", "highly_interested", "qualified", "converted", "completed"))
                    )
                    if st in ("unanswered", "no_answer"):
                        return m_st == "unanswered" or (
                            (not has_conn) and any(w in raw_out for w in ("no_answer", "not_answer", "not_answered", "unanswered"))
                        )
                    if st == "failed":
                        return m_st in ("failed", "skipped_invalid") or (
                            (not has_conn) and any(w in raw_out for w in ("failed", "canceled", "invalid"))
                        )
                    if st in ("skipped_dnc", "dnc"):
                        return m_st == "skipped_dnc" or raw_out in ("dnc", "do_not_contact", "do_not_call")
                    if st == "connected":
                        return has_conn
                    if st == "interested":
                        return (
                            ("warm_interested" in raw_out)
                            or ("highly_interested" in raw_out)
                            or ("interested" in raw_out and "not" not in raw_out)
                            or ("qualified" in raw_out)
                            or ("converted" in raw_out)
                        )
                    if st in ("callbacks", "callback"):
                        return "callback" in raw_out
                    if st in ("voicemail_busy", "busy_voicemail"):
                        return (not has_conn) and ("busy" in raw_out or "voicemail" in raw_out)
                    return m_st == st

                filtered = [m for m in filtered if _matches_member_filter(m)]

            if search and search.strip():
                s = search.strip().lower()
                filtered = [
                    m for m in filtered
                    if (s in m.prospect_name.lower()) or (s in m.phone_number)
                ]

            filtered.sort(key=lambda x: x.created_at or datetime.min.replace(tzinfo=timezone.utc))

            total_count = len(filtered)
            start_idx = (page - 1) * page_size
            end_idx = start_idx + page_size
            return filtered[start_idx:end_idx], total_count

        return await asyncio.to_thread(_sync_list)

    def _get_cached_or_queried_members(self, campaign_id: str, organization_id: Optional[str] = None) -> List[CampaignMember]:
        now_ts = time.time()
        if campaign_id in _CAMPAIGN_MEMBERS_CACHE:
            cached_list, cached_time = _CAMPAIGN_MEMBERS_CACHE[campaign_id]
            if now_ts - cached_time < CAMPAIGN_MEMBERS_CACHE_TTL_SECONDS:
                if organization_id and organization_id != "global":
                    return [m for m in cached_list if m.organization_id == organization_id]
                return cached_list

        container = get_campaign_members_container()
        all_dict: Dict[str, CampaignMember] = {
            m.id: m for m in self._memory_store.values()
            if m.campaign_id == campaign_id
        }

        if container:
            if organization_id and organization_id != "global":
                query = "SELECT * FROM c WHERE c.campaign_id = @campaign_id AND c.organization_id = @organization_id"
                params = [
                    {"name": "@campaign_id", "value": campaign_id},
                    {"name": "@organization_id", "value": organization_id}
                ]
                try:
                    items = list(container.query_items(
                        query=query,
                        parameters=params,
                        partition_key=organization_id,
                        enable_cross_partition_query=False
                    ))
                    for item in items:
                        m = CampaignMember.model_validate(item)
                        all_dict[m.id] = m
                        self._memory_store[m.id] = m
                except Exception as e:
                    print(f"[CampaignMemberRepository Error] _get_cached_or_queried_members: {e}")
            else:
                query = "SELECT * FROM c WHERE c.campaign_id = @campaign_id"
                params = [{"name": "@campaign_id", "value": campaign_id}]
                try:
                    items = list(container.query_items(query=query, parameters=params, enable_cross_partition_query=True))
                    for item in items:
                        m = CampaignMember.model_validate(item)
                        all_dict[m.id] = m
                        self._memory_store[m.id] = m
                except Exception as e:
                    print(f"[CampaignMemberRepository Error] _get_cached_or_queried_members: {e}")

        members_list = list(all_dict.values())
        _CAMPAIGN_MEMBERS_CACHE[campaign_id] = (members_list, now_ts)
        return members_list

    async def get_all_by_campaign(self, campaign_id: str) -> List[CampaignMember]:
        def _sync_all():
            return self._get_cached_or_queried_members(campaign_id)

        return await asyncio.to_thread(_sync_all)

    async def get_next_eligible_members(self, campaign_id: str, limit: int = 10) -> List[CampaignMember]:
        """
        Retrieves members in QUEUED status or RETRYING status whose next_attempt_at has arrived.
        Uses in-memory store and cached results to prevent hammering the database on idle loops.
        """
        def _sync_eligible():
            now = datetime.now(timezone.utc)
            all_members = self._get_cached_or_queried_members(campaign_id)

            eligible = []
            for m in all_members:
                st = str(getattr(m.status, "value", m.status)).lower()
                if st == "queued":
                    eligible.append(m)
                elif st == "retrying":
                    if m.next_attempt_at:
                        next_dt = m.next_attempt_at if m.next_attempt_at.tzinfo else m.next_attempt_at.replace(tzinfo=timezone.utc)
                        if next_dt <= now:
                            eligible.append(m)

            def _sort_key(x: CampaignMember):
                if not x.next_attempt_at:
                    return datetime.min.replace(tzinfo=timezone.utc)
                return x.next_attempt_at if x.next_attempt_at.tzinfo else x.next_attempt_at.replace(tzinfo=timezone.utc)

            eligible.sort(key=_sort_key)
            return eligible[:limit]

        return await asyncio.to_thread(_sync_eligible)

    async def count_in_flight_calls(self, campaign_id: str) -> int:
        def _sync_count():
            now_ts = time.time()
            if campaign_id in _CAMPAIGN_IN_FLIGHT_CACHE:
                cached_cnt, cached_time = _CAMPAIGN_IN_FLIGHT_CACHE[campaign_id]
                if now_ts - cached_time < CAMPAIGN_IN_FLIGHT_CACHE_TTL_SECONDS:
                    return cached_cnt

            in_mem = sum(1 for m in self._memory_store.values() if m.campaign_id == campaign_id and str(getattr(m.status, "value", m.status)).lower() == "calling")
            container = get_campaign_members_container()
            if container:
                query = "SELECT VALUE COUNT(1) FROM c WHERE c.campaign_id = @campaign_id AND c.status = 'calling'"
                params = [{"name": "@campaign_id", "value": campaign_id}]
                try:
                    # Single-partition query when the campaign's organization is known (members are partitioned by organization)
                    _camp = _CAMPAIGNS_MEM_STORE.get(campaign_id)
                    if _camp and _camp.organization_id:
                        items = list(container.query_items(query=query, parameters=params, partition_key=_camp.organization_id, enable_cross_partition_query=False))
                    else:
                        items = list(container.query_items(query=query, parameters=params, enable_cross_partition_query=True))
                    if items:
                        in_mem = int(items[0])
                except Exception:
                    pass

            _CAMPAIGN_IN_FLIGHT_CACHE[campaign_id] = (in_mem, now_ts)
            return in_mem

        return await asyncio.to_thread(_sync_count)

    async def save(self, member: CampaignMember) -> CampaignMember:
        def _sync_save():
            self._memory_store[member.id] = member
            _invalidate_campaign_members_cache(member.campaign_id)
            container = get_campaign_members_container()
            if container:
                try:
                    doc = member.model_dump(mode="json")
                    container.upsert_item(body=doc)
                except Exception as e:
                    print(f"[CampaignMemberRepository Error] save: {e}")
            _invalidate_campaign_members_cache(member.campaign_id)
            return member

        return await asyncio.to_thread(_sync_save)

    async def save_bulk(self, members: List[CampaignMember]) -> List[CampaignMember]:
        def _sync_save_bulk():
            container = get_campaign_members_container()
            affected_campaigns = set()
            for m in members:
                self._memory_store[m.id] = m
                affected_campaigns.add(m.campaign_id)
                if container:
                    try:
                        doc = m.model_dump(mode="json")
                        container.upsert_item(body=doc)
                    except Exception as e:
                        print(f"[CampaignMemberRepository Error] save_bulk: {e}")
            for c_id in affected_campaigns:
                _invalidate_campaign_members_cache(c_id)
            return members

        return await asyncio.to_thread(_sync_save_bulk)

    async def delete_by_campaign(self, organization_id: str, campaign_id: str) -> int:
        def _sync_delete_by_campaign():
            to_delete = [
                m_id for m_id, m in self._memory_store.items()
                if m.campaign_id == campaign_id
            ]
            for m_id in to_delete:
                del self._memory_store[m_id]

            container = get_campaign_members_container()
            count = len(to_delete)
            if container:
                query = "SELECT c.id FROM c WHERE c.campaign_id = @campaign_id AND c.organization_id = @organization_id"
                params = [
                    {"name": "@campaign_id", "value": campaign_id},
                    {"name": "@organization_id", "value": organization_id}
                ]
                try:
                    items = list(container.query_items(query=query, parameters=params, partition_key=organization_id, enable_cross_partition_query=False))
                    for it in items:
                        container.delete_item(item=it["id"], partition_key=organization_id)
                        count += 1
                except Exception as e:
                    print(f"[CampaignMemberRepository Error] delete_by_campaign: {e}")
            return count

        return await asyncio.to_thread(_sync_delete_by_campaign)


class CampaignEventRepository:
    def __init__(self):
        self._memory_store = _CAMPAIGN_EVENTS_MEM_STORE

    async def log_event(
        self,
        organization_id: str,
        campaign_id: str,
        event_type: CampaignEventType,
        message: str,
        details: Optional[Dict[str, Any]] = None
    ) -> CampaignEvent:
        def _sync_log():
            event = CampaignEvent(
                id=f"cmpevt_{uuid.uuid4().hex[:12]}",
                campaign_id=campaign_id,
                organization_id=organization_id,
                event_type=event_type,
                message=message,
                details=details,
                timestamp=datetime.now(timezone.utc)
            )
            self._memory_store.append(event)
            container = get_campaign_events_container()
            if container:
                try:
                    doc = event.model_dump(mode="json")
                    container.create_item(body=doc)
                except Exception as e:
                    print(f"[CampaignEventRepository Error] log_event: {e}")
            return event

        return await asyncio.to_thread(_sync_log)

    async def list_by_campaign(self, organization_id: str, campaign_id: str, limit: int = 100) -> List[CampaignEvent]:
        def _sync_list():
            container = get_campaign_events_container()
            events = [
                e for e in self._memory_store
                if e.campaign_id == campaign_id and (e.organization_id == organization_id or organization_id == "global")
            ]

            if container:
                query = "SELECT TOP @limit * FROM c WHERE c.campaign_id = @campaign_id AND c.organization_id = @organization_id ORDER BY c.timestamp DESC"
                params = [
                    {"name": "@limit", "value": limit},
                    {"name": "@campaign_id", "value": campaign_id},
                    {"name": "@organization_id", "value": organization_id}
                ]
                try:
                    items = list(container.query_items(query=query, parameters=params, partition_key=organization_id, enable_cross_partition_query=False))
                    loaded = [CampaignEvent.model_validate(it) for it in items]
                    # Merge unique by ID
                    event_map = {e.id: e for e in events}
                    for le in loaded:
                        event_map[le.id] = le
                    events = list(event_map.values())
                except Exception as e:
                    print(f"[CampaignEventRepository Error] list_by_campaign: {e}")

            events.sort(key=lambda x: x.timestamp or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
            return events[:limit]

        return await asyncio.to_thread(_sync_list)
