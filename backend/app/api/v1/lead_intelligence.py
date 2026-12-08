from typing import Optional, List, Dict, Any
from datetime import datetime, timezone
from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, Query, Request, Response
from app.services.activity_log_service import log_action
from app.core.dependencies import TenantContext, get_tenant_context, get_current_user
from app.core.permissions import require_permission, require_scope
from app.schemas.common import ApiResponse
from app.schemas.lead_intelligence import (
    LeadKPISummary,
    LeadTrendsResponse,
    LeadOutcomeDistributionResponse,
    CampaignLeadStat,
    AgentLeadStat,
    UserLeadStat,
    LeadListPaginationResponse,
    CallbackListPaginationResponse,
    LeadDetailResponse,
    LeadActionRequest,
    CohortAnalyticsResponse,
    LeadQualificationRules
)
from app.schemas.prospect import ProspectResponse
from app.services.lead_intelligence_service import LeadIntelligenceService
from app.services.appointment_service import AppointmentService
from fastapi import HTTPException

router = APIRouter(prefix="/lead-intelligence", tags=["Lead Intelligence"])

service = LeadIntelligenceService()


def get_lead_service() -> LeadIntelligenceService:
    return service


async def _scoped_ctx(
    ctx: TenantContext = Depends(get_tenant_context),
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> TenantContext:
    """Tenant context for every Lead Intelligence route: blocks "None" and narrows "Own Only" to the user's own calls."""
    from app.core.permissions import get_scope
    scope = get_scope(current_user, "lead_intelligence")
    if scope == "none":
        raise HTTPException(status_code=403, detail="Permission denied: access to lead_intelligence is disabled for your account.")
    if scope == "own":
        return ctx.model_copy(update={"restrict_calls_to_user": ctx.user_id})
    return ctx


def _enforce_lead_scope(scope: str, ctx: TenantContext, called_by: Optional[str]) -> Optional[str]:
    return ctx.user_id if scope == "own" else called_by



@router.get("/summary", response_model=ApiResponse[LeadKPISummary])
async def get_summary_kpis(
    date_range: Optional[str] = Query("all", description="Preset: all, today, yesterday, 7d, 30d, this_month, last_month, custom"),
    custom_start: Optional[str] = Query(None, description="ISO timestamp for custom start date"),
    custom_end: Optional[str] = Query(None, description="ISO timestamp for custom end date"),
    campaign_id: Optional[str] = Query(None, description="Filter by campaign ID or 'all'"),
    agent_id: Optional[str] = Query(None, description="Filter by AI voice agent ID or 'all'"),
    called_by: Optional[str] = Query(None, description="Filter by the user who placed the calls (user id) or 'all'"),
    ctx: TenantContext = Depends(_scoped_ctx),
    scope: str = Depends(require_scope("lead_intelligence")),
    lead_svc: LeadIntelligenceService = Depends(get_lead_service)
):
    """
    Returns organization-wide Lead KPI summary with period-over-period percentage comparison.
    """
    called_by = _enforce_lead_scope(scope, ctx, called_by)
    res = await lead_svc.get_summary_kpis(
        ctx=ctx,
        date_range=date_range,
        custom_start=custom_start,
        custom_end=custom_end,
        campaign_id=campaign_id,
        agent_id=agent_id,
        called_by=called_by
    )
    return ApiResponse.ok(res)


@router.get("/trends", response_model=ApiResponse[LeadTrendsResponse])
async def get_lead_trends(
    metric: Optional[str] = Query("all", description="Metric to plot: all, interested, warm, callback, qualified, converted"),
    date_range: Optional[str] = Query("all", description="Preset: all, today, yesterday, 7d, 30d, this_month, last_month, custom"),
    custom_start: Optional[str] = Query(None, description="ISO timestamp for custom start date"),
    custom_end: Optional[str] = Query(None, description="ISO timestamp for custom end date"),
    campaign_id: Optional[str] = Query(None, description="Filter by campaign ID or 'all'"),
    agent_id: Optional[str] = Query(None, description="Filter by AI voice agent ID or 'all'"),
    called_by: Optional[str] = Query(None, description="Filter by the user who placed the calls (user id) or 'all'"),
    ctx: TenantContext = Depends(_scoped_ctx),
    lead_svc: LeadIntelligenceService = Depends(get_lead_service)
):
    """
    Returns Lead Interest Over Time series for analytics charts.
    """
    res = await lead_svc.get_lead_trends(
        ctx=ctx,
        metric=metric,
        date_range=date_range,
        custom_start=custom_start,
        custom_end=custom_end,
        campaign_id=campaign_id,
        agent_id=agent_id,
        called_by=called_by
    )
    return ApiResponse.ok(res)


@router.get("/distribution", response_model=ApiResponse[LeadOutcomeDistributionResponse])
async def get_outcome_distribution(
    date_range: Optional[str] = Query("all", description="Preset: all, today, yesterday, 7d, 30d, this_month, last_month, custom"),
    custom_start: Optional[str] = Query(None, description="ISO timestamp for custom start date"),
    custom_end: Optional[str] = Query(None, description="ISO timestamp for custom end date"),
    campaign_id: Optional[str] = Query(None, description="Filter by campaign ID or 'all'"),
    agent_id: Optional[str] = Query(None, description="Filter by AI voice agent ID or 'all'"),
    called_by: Optional[str] = Query(None, description="Filter by the user who placed the calls (user id) or 'all'"),
    ctx: TenantContext = Depends(_scoped_ctx),
    lead_svc: LeadIntelligenceService = Depends(get_lead_service)
):
    """
    Returns the distribution of all call outcomes across the organization.
    """
    res = await lead_svc.get_outcome_distribution(
        ctx=ctx,
        date_range=date_range,
        custom_start=custom_start,
        custom_end=custom_end,
        campaign_id=campaign_id,
        agent_id=agent_id,
        called_by=called_by
    )
    return ApiResponse.ok(res)


@router.get("/campaigns", response_model=ApiResponse[List[CampaignLeadStat]])
async def get_campaign_performance(
    date_range: Optional[str] = Query("all", description="Preset: all, today, yesterday, 7d, 30d, this_month, last_month, custom"),
    custom_start: Optional[str] = Query(None, description="ISO timestamp for custom start date"),
    custom_end: Optional[str] = Query(None, description="ISO timestamp for custom end date"),
    ctx: TenantContext = Depends(_scoped_ctx),
    lead_svc: LeadIntelligenceService = Depends(get_lead_service)
):
    """
    Returns 'Leads by Campaign' comparative performance.
    """
    res = await lead_svc.get_campaign_performance(
        ctx=ctx,
        date_range=date_range,
        custom_start=custom_start,
        custom_end=custom_end
    )
    return ApiResponse.ok(res)


@router.get("/agents", response_model=ApiResponse[List[AgentLeadStat]])
async def get_agent_performance(
    date_range: Optional[str] = Query("all", description="Preset: all, today, yesterday, 7d, 30d, this_month, last_month, custom"),
    custom_start: Optional[str] = Query(None, description="ISO timestamp for custom start date"),
    custom_end: Optional[str] = Query(None, description="ISO timestamp for custom end date"),
    ctx: TenantContext = Depends(_scoped_ctx),
    lead_svc: LeadIntelligenceService = Depends(get_lead_service)
):
    """
    Returns 'Leads by AI Voice Agent' performance.
    """
    res = await lead_svc.get_agent_performance(
        ctx=ctx,
        date_range=date_range,
        custom_start=custom_start,
        custom_end=custom_end
    )
    return ApiResponse.ok(res)


@router.get("/users", response_model=ApiResponse[List[UserLeadStat]])
async def get_user_performance(
    date_range: Optional[str] = Query("all", description="Preset: all, today, yesterday, 7d, 30d, this_month, last_month, custom"),
    custom_start: Optional[str] = Query(None, description="ISO timestamp for custom start date"),
    custom_end: Optional[str] = Query(None, description="ISO timestamp for custom end date"),
    ctx: TenantContext = Depends(_scoped_ctx),
    lead_svc: LeadIntelligenceService = Depends(get_lead_service)
):
    """
    Returns 'Calls by User': how many calls each user of the organization made and the leads they produced.
    Every user of the organization can see every other user's numbers; other organizations are never included.
    """
    res = await lead_svc.get_user_performance(
        ctx=ctx,
        date_range=date_range,
        custom_start=custom_start,
        custom_end=custom_end
    )
    return ApiResponse.ok(res)


@router.get("/leads", response_model=ApiResponse[LeadListPaginationResponse])
async def list_leads(
    search: Optional[str] = Query(None, description="Search name, phone, email, company"),
    date_range: Optional[str] = Query("all", description="Preset: all, today, yesterday, 7d, 30d, this_month, last_month, custom"),
    custom_start: Optional[str] = Query(None, description="ISO timestamp for custom start date"),
    custom_end: Optional[str] = Query(None, description="ISO timestamp for custom end date"),
    campaign_id: Optional[str] = Query(None, description="Filter by campaign ID"),
    outcome: Optional[str] = Query(None, description="Filter by outcome"),
    interest_level: Optional[str] = Query(None, description="Filter by Hot, Warm, Cold"),
    qualification_tiers: Optional[str] = Query(None, description="Comma-separated tier names or IDs to filter by"),
    min_score: Optional[int] = Query(None, ge=0, le=100, description="Minimum lead score"),
    max_score: Optional[int] = Query(None, ge=0, le=100, description="Maximum lead score"),
    agent_id: Optional[str] = Query(None, description="Filter by AI agent"),
    called_by: Optional[str] = Query(None, description="Filter by the user who placed the call (user id) or 'all'"),
    prospect_status: Optional[str] = Query(None, description="Filter by prospect CRM status"),
    follow_up: Optional[str] = Query(None, description="Filter: needs_follow_up, scheduled, none"),
    only_high_value: bool = Query(True, description="Whether to default to valuable outcomes"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(25, ge=1, le=10000, description="Page size"),
    sort_by: str = Query("last_call_at", description="Sort field: last_call_at, lead_score, full_name, campaign_name, outcome, callback_datetime"),
    sort_order: str = Query("desc", description="Sort direction: asc or desc"),
    group_by: str = Query("contact", description="contact = one row per person (latest call); call = one row for every call"),
    ctx: TenantContext = Depends(_scoped_ctx),
    lead_svc: LeadIntelligenceService = Depends(get_lead_service)
):
    """
    Returns paginated, multi-filtered list of valuable leads across all campaigns.
    """
    res = await lead_svc.list_leads(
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
        only_high_value=only_high_value,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
        group_by=group_by,
        called_by=called_by
    )
    return ApiResponse.ok(res)


@router.get("/callbacks", response_model=ApiResponse[CallbackListPaginationResponse])
async def list_callbacks(
    search: Optional[str] = Query(None, description="Search name, phone, email, company"),
    campaign_id: Optional[str] = Query(None, description="Filter by campaign"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(25, ge=1, le=10000, description="Page size"),
    ctx: TenantContext = Depends(_scoped_ctx),
    lead_svc: LeadIntelligenceService = Depends(get_lead_service)
):
    """
    Returns dedicated list of callback requests.
    """
    res = await lead_svc.list_callbacks(
        ctx=ctx,
        search=search,
        campaign_id=campaign_id,
        page=page,
        page_size=page_size
    )
    return ApiResponse.ok(res)


@router.get("/calendar", response_model=ApiResponse[List[dict]])
async def list_calendar_events(
    start: datetime = Query(..., alias="from", description="Range start (ISO 8601)"),
    end: datetime = Query(..., alias="to", description="Range end (ISO 8601), max 62 days after start"),
    campaign_id: Optional[str] = Query(None),
    agent_id: Optional[str] = Query(None),
    type: Optional[str] = Query(None, pattern="^(meeting|callback)$"),
    status: Optional[str] = Query(None, pattern="^(scheduled|missed|cancelled)$"),
    ctx: TenantContext = Depends(_scoped_ctx),
):
    """Meetings and agreed call-backs for the caller's organization within a date range."""
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    try:
        rows = await AppointmentService().list_range(ctx, start, end, campaign_id, agent_id, type, status)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if ctx.restrict_calls_to_user:
        mine = {c.id for c in await service._all_ai_calls(ctx)}
        rows = [r for r in rows if r.get("call_id") in mine]
    return ApiResponse.ok(rows)


@router.get("/calendar/{appointment_id}", response_model=ApiResponse[dict])
async def get_calendar_event(
    appointment_id: str,
    ctx: TenantContext = Depends(_scoped_ctx),
):
    row = await AppointmentService().get(ctx, appointment_id)
    if not row:
        raise HTTPException(status_code=404, detail="Appointment not found.")
    if ctx.restrict_calls_to_user and row.get("call_id") not in {c.id for c in await service._all_ai_calls(ctx)}:
        raise HTTPException(status_code=403, detail="Permission denied: not your appointment.")
    return ApiResponse.ok(row)


class UpdateAppointmentStatusPayload(BaseModel):
    status: str = Field(..., description="Target status: 'completed', 'scheduled', or 'cancelled'")


@router.patch("/calendar/{appointment_id}/status", response_model=ApiResponse[dict])
async def update_calendar_event_status(
    appointment_id: str,
    payload: UpdateAppointmentStatusPayload,
    ctx: TenantContext = Depends(_scoped_ctx),
):
    if payload.status not in ("completed", "scheduled", "cancelled"):
        raise HTTPException(status_code=400, detail="Invalid status. Must be 'completed', 'scheduled', or 'cancelled'.")
    if ctx.restrict_calls_to_user:
        existing = await AppointmentService().get(ctx, appointment_id)
        if existing and existing.get("call_id") not in {c.id for c in await service._all_ai_calls(ctx)}:
            raise HTTPException(status_code=403, detail="Permission denied: not your appointment.")
    row = await AppointmentService().update_status(ctx, appointment_id, payload.status)
    if not row:
        raise HTTPException(status_code=404, detail="Appointment not found.")
    return ApiResponse.ok(row)


@router.get("/leads/{prospect_id}", response_model=ApiResponse[LeadDetailResponse])
async def get_lead_detail(
    prospect_id: str,
    call_id: Optional[str] = Query(None, description="Show this call's score, summary and transcript"),
    ctx: TenantContext = Depends(_scoped_ctx),
    lead_svc: LeadIntelligenceService = Depends(get_lead_service)
):
    """
    Returns comprehensive 360-degree Lead Intelligence detail for the drawer.
    Includes AI summary, key requirements, questions, objections, next action, 'Why highlighted' evidence, complete transcript turns, and call history.
    """
    res = await lead_svc.get_lead_detail(ctx=ctx, prospect_id=prospect_id, call_id=call_id)
    return ApiResponse.ok(res)


@router.post("/leads/{prospect_id}/action", response_model=ApiResponse[ProspectResponse])
async def execute_lead_action(
    prospect_id: str,
    payload: LeadActionRequest,
    ctx: TenantContext = Depends(_scoped_ctx),
    lead_svc: LeadIntelligenceService = Depends(get_lead_service)
):
    """
    Updates lead CRM status, notes, callback schedule, tags, or assigned owner.
    """
    if ctx.restrict_calls_to_user:
        _, mine, _ = await lead_svc._get_all_org_data(ctx)
        if prospect_id not in mine:
            raise HTTPException(status_code=403, detail="Permission denied: you can only update leads from your own calls.")
    res = await lead_svc.execute_lead_action(ctx=ctx, prospect_id=prospect_id, payload=payload)
    return ApiResponse.ok(ProspectResponse.model_validate(res))


@router.get("/export", dependencies=[Depends(require_permission("lead_intelligence", "export"))])
async def export_leads_csv(
    request: Request,
    search: Optional[str] = Query(None),
    date_range: Optional[str] = Query("all"),
    custom_start: Optional[str] = Query(None),
    custom_end: Optional[str] = Query(None),
    campaign_id: Optional[str] = Query(None),
    outcome: Optional[str] = Query(None),
    interest_level: Optional[str] = Query(None),
    qualification_tiers: Optional[str] = Query(None, description="Comma-separated tier names or IDs to filter by"),
    min_score: Optional[int] = Query(None),
    max_score: Optional[int] = Query(None),
    agent_id: Optional[str] = Query(None),
    called_by: Optional[str] = Query(None),
    prospect_status: Optional[str] = Query(None),
    follow_up: Optional[str] = Query(None),
    only_high_value: Optional[bool] = Query(None),
    ctx: TenantContext = Depends(_scoped_ctx),
    lead_svc: LeadIntelligenceService = Depends(get_lead_service)
):
    """
    Exports every lead matching the filters (all pages, not just the one on screen) to CSV.
    """
    csv_data = await lead_svc.export_leads_csv(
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
        only_high_value=only_high_value,
        called_by=called_by
    )
    await log_action(request, ctx, "exported lead intelligence report (CSV)")
    filename = f"lead_intelligence_export_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename={filename}"
        }
    )


@router.get("/cohorts", response_model=ApiResponse[CohortAnalyticsResponse])
async def get_cohort_analytics(
    group_by: Optional[str] = Query("week", description="Grouping dimension: day, week, month"),
    date_range: Optional[str] = Query("30d", description="Preset: 7d, 30d, this_month, last_month, all, custom"),
    custom_start: Optional[str] = Query(None, description="ISO timestamp for custom start date"),
    custom_end: Optional[str] = Query(None, description="ISO timestamp for custom end date"),
    campaign_id: Optional[str] = Query(None, description="Filter by campaign ID or 'all'"),
    ctx: TenantContext = Depends(_scoped_ctx),
    lead_svc: LeadIntelligenceService = Depends(get_lead_service)
):
    """
    Returns custom date-range cohort analytics grouping prospects by acquisition/first-contact date
    and tracking qualification and conversion progression over time.
    """
    res = await lead_svc.get_cohort_analytics(
        ctx=ctx,
        group_by=group_by or "week",
        date_range=date_range,
        custom_start=custom_start,
        custom_end=custom_end,
        campaign_id=campaign_id,
    )
    return ApiResponse.ok(res)


@router.get("/qualification-rules", response_model=ApiResponse[LeadQualificationRules])
async def get_qualification_rules(
    ctx: TenantContext = Depends(_scoped_ctx),
    lead_svc: LeadIntelligenceService = Depends(get_lead_service)
):
    """
    Returns organization-level lead qualification rules, thresholds, and signal weights.
    """
    res = await lead_svc.get_qualification_rules(ctx=ctx)
    return ApiResponse.ok(res)


@router.put("/qualification-rules", response_model=ApiResponse[LeadQualificationRules])
async def update_qualification_rules(
    payload: LeadQualificationRules,
    ctx: TenantContext = Depends(_scoped_ctx),
    lead_svc: LeadIntelligenceService = Depends(get_lead_service)
):
    """
    Updates organization-level lead qualification rules, scoring weights, and automatic triggers.
    Restricted to organization administrators.
    """
    if ctx.role.lower() not in ["admin", "superadmin", "owner"]:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=403,
            detail="Permission denied: Only organization administrators can modify qualification rules."
        )

    res = await lead_svc.save_qualification_rules(ctx=ctx, rules=payload)
    return ApiResponse.ok(res)

