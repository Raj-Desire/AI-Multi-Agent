import time
from app.schemas.call import slim_call_dict
import asyncio
import math
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, Query, HTTPException, Request, status
from app.services.activity_log_service import log_action
from app.core.permissions import require_permission, require_scope
from app.core.dependencies import TenantContext, get_tenant_context, get_current_user, tenant_context_from_user
from app.schemas.common import ApiResponse
from app.schemas.campaign import (
    CreateCampaignRequest,
    UpdateCampaignRequest,
    AddCampaignMembersRequest,
    CampaignResponse,
    CampaignPaginationResponse,
    CampaignMemberResponse,
    CampaignMemberListResponse,
    CampaignEventResponse,
    CampaignStats,
    RetryRemainingRequest,
)
from app.services.campaign_service import CampaignService
from app.services.campaign_dialer import campaign_dialer_engine
from app.repositories.campaign_repository import (
    CampaignRepository,
    CampaignMemberRepository,
    CampaignEventRepository,
)
from app.repositories.agent_repository import AgentRepository
from app.repositories.twilio_repository import TwilioRepository
from app.repositories.prospect_repository import ProspectRepository
from app.repositories.call_repository import CallRepository

async def _enforce_campaign_scope(
    campaign_id: Optional[str] = None,
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> None:
    """Router-wide: a user limited to "Own Only" may only open, edit or run campaigns they created."""
    if not campaign_id:
        return
    from app.core.permissions import get_scope, owns
    scope = get_scope(current_user, "campaigns")
    if scope == "none":
        raise HTTPException(status_code=403, detail="Permission denied: access to campaigns is disabled for your account.")
    if scope == "own":
        campaign = await campaign_service.get_campaign(tenant_context_from_user(current_user), campaign_id)
        if not owns(current_user, campaign.created_by_user_id, campaign.created_by):
            raise HTTPException(status_code=403, detail="Permission denied: you can only access campaigns you created.")


router = APIRouter(prefix="/campaigns", tags=["Campaigns & Outbound Dialer"], dependencies=[Depends(_enforce_campaign_scope)])

campaign_repo = CampaignRepository()
member_repo = CampaignMemberRepository()
event_repo = CampaignEventRepository()
agent_repo = AgentRepository()
twilio_repo = TwilioRepository()
prospect_repo = ProspectRepository()
call_repo = CallRepository()

campaign_service = CampaignService(
    campaign_repo=campaign_repo,
    member_repo=member_repo,
    event_repo=event_repo,
    agent_repo=agent_repo,
    twilio_repo=twilio_repo,
    prospect_repo=prospect_repo,
    call_repo=call_repo
)


def get_campaign_service() -> CampaignService:
    return campaign_service


@router.post("", response_model=ApiResponse[CampaignResponse], status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_permission("campaigns", "create"))])
async def create_campaign(
    payload: CreateCampaignRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    service: CampaignService = Depends(get_campaign_service)
):
    """Creates a new outbound campaign with selected prospects and calling rules."""
    import re
    trimmed_name = (payload.name or "").strip()
    if not trimmed_name or not re.match(r"^[A-Za-z]", trimmed_name):
        raise HTTPException(
            status_code=400,
            detail="Campaign name must start with an alphabet letter (A-Z)."
        )
    # list_campaigns returns an (items, total) tuple, not a dict.
    existing_items, _total = await service.list_campaigns(ctx, search=trimmed_name, page=1, page_size=50)
    if any(((c.get("name") if isinstance(c, dict) else getattr(c, "name", "")) or "").strip().lower() == trimmed_name.lower() for c in existing_items):
        raise HTTPException(
            status_code=409,
            detail="Campaign name must be unique. A campaign with this name already exists."
        )

    # Organization Campaign Creation Quota Check
    if ctx.role != "superadmin":
        from app.services.credit_service import credit_service
        can_create = await credit_service.can_create_campaign(ctx.organization_id)
        if not can_create:
            raise HTTPException(
                status_code=403,
                detail="Campaign creation limit reached for your organization's subscription plan. Please contact your platform administrator."
            )

    campaign = await service.create_campaign(ctx, payload)
    return ApiResponse.ok(CampaignResponse.model_validate(campaign))


@router.get("", response_model=ApiResponse[CampaignPaginationResponse])
async def list_campaigns(
    search: Optional[str] = None,
    status: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    sort_by: str = Query(default="created_at"),
    sort_order: str = Query(default="desc"),
    ctx: TenantContext = Depends(get_tenant_context),
    scope: str = Depends(require_scope("campaigns")),
    current_user: Dict[str, Any] = Depends(get_current_user),
    service: CampaignService = Depends(get_campaign_service)
):
    """Lists campaigns for the authenticated organization with filtering and pagination."""
    owner_ids = ({current_user["id"], current_user.get("email")} - {None, ""}) if scope == "own" else None
    items, total = await service.list_campaigns(
        ctx=ctx,
        search=search,
        status=status,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
        owner_ids=owner_ids,
    )
    total_pages = max(1, math.ceil(total / page_size))
    # Older campaigns may store a user id instead of an email: resolve those within this organization only
    from app.services.user_names import org_user_name_index
    from app.core.display_name import resolve_user_name
    name_index = await org_user_name_index(ctx.organization_id)
    responses = [CampaignResponse.model_validate(c) for c in items]
    for r in responses:
        r.created_by_name = resolve_user_name(r.created_by_user_id or r.created_by, name_index)
    return ApiResponse.ok(
        CampaignPaginationResponse(
            items=responses,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            has_next=page < total_pages,
            has_prev=page > 1
        )
    )


_LAST_STATS_REFRESH: Dict[str, float] = {}
STATS_REFRESH_MIN_INTERVAL_SECONDS = 10.0


@router.get("/{campaign_id}", response_model=ApiResponse[CampaignResponse])
async def get_campaign(
    campaign_id: str,
    ctx: TenantContext = Depends(get_tenant_context),
    service: CampaignService = Depends(get_campaign_service)
):
    """Retrieves single campaign details and real-time statistics."""
    campaign = await service.get_campaign(ctx, campaign_id)
    # Refresh live statistics, throttled: call outcome events already recalculate stats as they
    # happen, so frequent dashboard polling must not trigger a full recalculation every time.
    now_ts = time.monotonic()
    if now_ts - _LAST_STATS_REFRESH.get(campaign_id, 0.0) >= STATS_REFRESH_MIN_INTERVAL_SECONDS:
        _LAST_STATS_REFRESH[campaign_id] = now_ts
        await service.recalculate_campaign_stats(campaign_id)
        campaign = await service.get_campaign(ctx, campaign_id)
    return ApiResponse.ok(CampaignResponse.model_validate(campaign))


@router.put("/{campaign_id}", response_model=ApiResponse[CampaignResponse], dependencies=[Depends(require_permission("campaigns", "update"))])
async def update_campaign(
    campaign_id: str,
    payload: UpdateCampaignRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    service: CampaignService = Depends(get_campaign_service)
):
    """Updates campaign parameters (name, description, calling window, concurrency)."""
    campaign = await service.update_campaign(ctx, campaign_id, payload)
    return ApiResponse.ok(CampaignResponse.model_validate(campaign))


@router.delete("/{campaign_id}", response_model=ApiResponse[Dict[str, Any]], dependencies=[Depends(require_permission("campaigns", "delete"))])
async def delete_campaign(
    campaign_id: str,
    ctx: TenantContext = Depends(get_tenant_context),
    service: CampaignService = Depends(get_campaign_service)
):
    """Campaign deletion is permanently disabled to prevent data loss. Campaigns must be stopped instead."""
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Campaigns cannot be deleted to preserve compliance records, call history, and lead intelligence. Please use 'Stop Campaign' instead."
    )


@router.post("/{campaign_id}/start", response_model=ApiResponse[CampaignResponse], dependencies=[Depends(require_permission("campaigns", "update"))])
async def start_campaign(
    campaign_id: str,
    request: Request,
    ctx: TenantContext = Depends(get_tenant_context),
    service: CampaignService = Depends(get_campaign_service)
):
    """Starts or activates a campaign."""
    from app.services.credit_service import credit_service
    auth_check = await credit_service.check_call_authorization(ctx.organization_id)
    if not auth_check.get("allowed", False):
        raise HTTPException(
            status_code=402,
            detail=auth_check.get("reason", "You have reached your allocated organization calling limit. Please contact your workspace administrator to top up your account.")
        )
    from app.voice_stack.client_factory import ensure_org_may_place_calls
    await ensure_org_may_place_calls(ctx.organization_id)
    campaign = await service.start_campaign(ctx, campaign_id)
    await log_action(request, ctx, f"started campaign '{campaign.name}'")
    # Trigger immediate dialer evaluation
    asyncio.create_task(campaign_dialer_engine.tick())
    return ApiResponse.ok(CampaignResponse.model_validate(campaign))


@router.post("/{campaign_id}/pause", response_model=ApiResponse[CampaignResponse], dependencies=[Depends(require_permission("campaigns", "update"))])
async def pause_campaign(
    campaign_id: str,
    ctx: TenantContext = Depends(get_tenant_context),
    service: CampaignService = Depends(get_campaign_service)
):
    """Pauses an active campaign. In-flight calls will complete normally."""
    campaign = await service.pause_campaign(ctx, campaign_id)
    return ApiResponse.ok(CampaignResponse.model_validate(campaign))


@router.post("/{campaign_id}/resume", response_model=ApiResponse[CampaignResponse], dependencies=[Depends(require_permission("campaigns", "update"))])
async def resume_campaign(
    campaign_id: str,
    request: Request,
    ctx: TenantContext = Depends(get_tenant_context),
    service: CampaignService = Depends(get_campaign_service)
):
    """Resumes a paused campaign."""
    from app.services.credit_service import credit_service
    auth_check = await credit_service.check_call_authorization(ctx.organization_id)
    if not auth_check.get("allowed", False):
        raise HTTPException(
            status_code=402,
            detail=auth_check.get("reason", "You have reached your allocated organization calling limit. Please contact your workspace administrator to top up your account.")
        )
    from app.voice_stack.client_factory import ensure_org_may_place_calls
    await ensure_org_may_place_calls(ctx.organization_id)
    campaign = await service.resume_campaign(ctx, campaign_id)
    await log_action(request, ctx, f"resumed campaign '{campaign.name}'")
    asyncio.create_task(campaign_dialer_engine.tick())
    return ApiResponse.ok(CampaignResponse.model_validate(campaign))


@router.post("/{campaign_id}/stop", response_model=ApiResponse[CampaignResponse], dependencies=[Depends(require_permission("campaigns", "update"))])
async def stop_campaign(
    campaign_id: str,
    ctx: TenantContext = Depends(get_tenant_context),
    service: CampaignService = Depends(get_campaign_service)
):
    """Permanently stops a campaign."""
    campaign = await service.stop_campaign(ctx, campaign_id)
    return ApiResponse.ok(CampaignResponse.model_validate(campaign))


@router.post("/{campaign_id}/retry-remaining", response_model=ApiResponse[Dict[str, Any]], dependencies=[Depends(require_permission("campaigns", "update"))])
async def retry_remaining_contacts(
    campaign_id: str,
    payload: RetryRemainingRequest,
    request: Request,
    ctx: TenantContext = Depends(get_tenant_context),
    service: CampaignService = Depends(get_campaign_service)
):
    """Re-queues remaining unreached/retryable contacts on the same campaign with a new calling window."""
    from app.services.credit_service import credit_service
    auth_check = await credit_service.check_call_authorization(ctx.organization_id)
    if not auth_check.get("allowed", False):
        raise HTTPException(
            status_code=402,
            detail=auth_check.get("reason", "You have reached your allocated organization calling limit. Please contact your workspace administrator to top up your account.")
        )
    from app.voice_stack.client_factory import ensure_org_may_place_calls
    await ensure_org_may_place_calls(ctx.organization_id)
    campaign, requeued_count = await service.retry_remaining_contacts(ctx, campaign_id, payload)
    await log_action(request, ctx, f"re-queued {requeued_count} remaining contacts in campaign '{campaign.name}'")
    return ApiResponse.ok({
        "campaign": CampaignResponse.model_validate(campaign),
        "requeued_count": requeued_count,
    })


@router.get("/{campaign_id}/statistics", response_model=ApiResponse[CampaignStats])
async def get_campaign_statistics(
    campaign_id: str,
    ctx: TenantContext = Depends(get_tenant_context),
    service: CampaignService = Depends(get_campaign_service)
):
    """Computes and returns fresh real-time aggregated campaign statistics."""
    await service.get_campaign(ctx, campaign_id)
    stats = await service.recalculate_campaign_stats(campaign_id)
    return ApiResponse.ok(stats)


@router.get("/{campaign_id}/members", response_model=ApiResponse[CampaignMemberListResponse])
async def list_campaign_members(
    campaign_id: str,
    status: Optional[str] = None,
    search: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: TenantContext = Depends(get_tenant_context),
    service: CampaignService = Depends(get_campaign_service)
):
    """Retrieves paginated campaign audience/queue members with status and outcome information."""
    items, total = await service.list_campaign_members(
        ctx=ctx,
        campaign_id=campaign_id,
        status=status,
        search=search,
        page=page,
        page_size=page_size
    )
    total_pages = max(1, math.ceil(total / page_size))
    return ApiResponse.ok(
        CampaignMemberListResponse(
            items=[CampaignMemberResponse.model_validate(m) for m in items],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages
        )
    )


@router.post("/{campaign_id}/members/add", response_model=ApiResponse[Dict[str, Any]], dependencies=[Depends(require_permission("campaigns", "update"))])
async def add_campaign_members(
    campaign_id: str,
    payload: AddCampaignMembersRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    service: CampaignService = Depends(get_campaign_service)
):
    """Adds more prospects into an existing campaign queue."""
    added_count = await service.add_prospects_to_campaign(
        ctx=ctx,
        campaign_id=campaign_id,
        filter_spec=payload.prospect_selection
    )
    return ApiResponse.ok({"added_count": added_count, "campaign_id": campaign_id})


@router.get("/{campaign_id}/events", response_model=ApiResponse[List[CampaignEventResponse]])
async def list_campaign_events(
    campaign_id: str,
    limit: int = Query(default=100, ge=1, le=200),
    ctx: TenantContext = Depends(get_tenant_context),
    service: CampaignService = Depends(get_campaign_service)
):
    """Returns audit activity and dispatch event log for the campaign."""
    events = await service.list_campaign_events(ctx, campaign_id, limit=limit)
    return ApiResponse.ok([CampaignEventResponse.model_validate(e) for e in events])


@router.get("/{campaign_id}/calls", response_model=ApiResponse[Dict[str, Any]])
async def list_campaign_calls(
    campaign_id: str,
    status: Optional[str] = None,
    outcome: Optional[str] = None,
    search: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: TenantContext = Depends(get_tenant_context),
    service: CampaignService = Depends(get_campaign_service)
):
    """Retrieves call intelligence history records specifically associated with this campaign."""
    items, total = await service.list_campaign_calls(
        ctx=ctx,
        campaign_id=campaign_id,
        status=status,
        outcome=outcome,
        search=search,
        page=page,
        page_size=page_size
    )
    total_pages = max(1, math.ceil(total / page_size))
    return ApiResponse.ok({
        "items": [slim_call_dict(c) if hasattr(c, "model_dump") else c for c in items],
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages
    })


@router.get("/{campaign_id}/active-calls", response_model=ApiResponse[List[Dict[str, Any]]])
async def get_campaign_active_calls(
    campaign_id: str,
    ctx: TenantContext = Depends(get_tenant_context),
    service: CampaignService = Depends(get_campaign_service)
):
    """Lists currently in-progress active voice calls for this campaign."""
    active_calls = await service.get_active_calls(ctx, campaign_id)
    return ApiResponse.ok(active_calls)


@router.get("/{campaign_id}/cost-estimate", response_model=ApiResponse[Dict[str, Any]])
async def get_campaign_cost_estimate(
    campaign_id: str,
    ctx: TenantContext = Depends(get_tenant_context),
    service: CampaignService = Depends(get_campaign_service)
):
    """Returns line-type breakdown (VoIP / Mobile / Local) and estimated per-minute PSTN cost for campaign contacts."""
    campaign = await service.get_campaign(ctx, campaign_id)
    members = await service.member_repo.get_all_by_campaign(campaign_id)
    numbers = [m.normalized_phone or m.phone_number for m in members if (m.normalized_phone or m.phone_number)]
    caller_number = campaign.calling_config.caller_phone_number if campaign.calling_config else None
    from app.services.number_pricing_service import NumberPricingService
    pricing_svc = NumberPricingService(twilio_repo=twilio_repo)
    result = await pricing_svc.estimate_numbers(ctx.organization_id, numbers, caller_number=caller_number)
    return ApiResponse.ok(result)


@router.post("/{campaign_id}/dial-now", response_model=ApiResponse[Dict[str, Any]], dependencies=[Depends(require_permission("campaigns", "update"))])
async def trigger_dial_now(
    campaign_id: str,
    ctx: TenantContext = Depends(get_tenant_context),
    service: CampaignService = Depends(get_campaign_service)
):
    """Manually triggers an immediate dialer tick for this campaign."""
    from app.services.credit_service import credit_service
    auth_check = await credit_service.check_call_authorization(ctx.organization_id)
    if not auth_check.get("allowed", False):
        raise HTTPException(
            status_code=402,
            detail=auth_check.get("reason", "You have reached your allocated organization calling limit. Please contact your workspace administrator to top up your account.")
        )
    from app.voice_stack.client_factory import ensure_org_may_place_calls
    await ensure_org_may_place_calls(ctx.organization_id)
    campaign = await service.get_campaign(ctx, campaign_id)
    await campaign_dialer_engine.process_campaign(campaign)
    stats = await service.recalculate_campaign_stats(campaign_id)
    return ApiResponse.ok({"status": "dispatched", "stats": stats})


from fastapi import WebSocket, WebSocketDisconnect
from app.voice.events import telemetry_broadcaster

# Separate router: the REST router's HTTP-bearer dependencies cannot run on a WebSocket, so the stream authenticates itself.
ws_router = APIRouter(prefix="/campaigns", tags=["Campaigns & Outbound Dialer"])


@ws_router.websocket("/{campaign_id}/stream")
async def campaign_events_websocket(websocket: WebSocket, campaign_id: str):
    """Real-time WebSocket stream for campaign live status and execution updates (first message must be an auth message)."""
    from app.voice.ws_auth import authenticate_socket, release_stream_slot, stream_slot
    from app.core.permissions import get_scope, owns
    user = await authenticate_socket(websocket)
    if not user:
        return
    allowed = False
    try:
        campaign = await campaign_service.get_campaign(tenant_context_from_user(user), campaign_id)  # org-scoped lookup
        scope = get_scope(user, "campaigns")
        allowed = scope == "all" or owns(user, campaign.created_by_user_id, campaign.created_by)
    except Exception:
        allowed = user.get("role") == "superadmin"
    if not allowed or not stream_slot(user["id"]):
        await websocket.send_json({"type": "error", "message": "Not found", "fatal": True})
        await websocket.close(code=1008)
        return
    q = await telemetry_broadcaster.subscribe(f"campaign_{campaign_id}")
    recv_task = asyncio.create_task(websocket.receive_text())
    try:
        while True:
            get_task = asyncio.create_task(q.get())
            done, _ = await asyncio.wait({get_task, recv_task}, return_when=asyncio.FIRST_COMPLETED)
            if recv_task in done:
                get_task.cancel()
                recv_task.result()  # raises WebSocketDisconnect when the client is gone
                recv_task = asyncio.create_task(websocket.receive_text())
                continue
            await websocket.send_json(get_task.result())
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        recv_task.cancel()
        release_stream_slot(user["id"])
        await telemetry_broadcaster.unsubscribe(f"campaign_{campaign_id}", q)
