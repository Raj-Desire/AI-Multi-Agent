from datetime import datetime
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, ConfigDict, Field
from app.models.prospect import Prospect


class LeadKPISummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    total_leads: int = 0
    interested: int = 0
    callback_requested: int = 0
    needs_follow_up: int = 0
    not_interested: int = 0
    no_answer: int = 0
    avg_lead_score: float = 0.0
    avg_call_duration_seconds: int = 0

    # Comparison metrics (% change vs previous period, null if not comparable)
    total_leads_change_pct: Optional[float] = None
    interested_change_pct: Optional[float] = None
    callback_change_pct: Optional[float] = None
    needs_follow_up_change_pct: Optional[float] = None
    not_interested_change_pct: Optional[float] = None
    no_answer_change_pct: Optional[float] = None

    period_label: str = "Last 7 Days"
    comparison_label: Optional[str] = "vs Previous 7 Days"


class LeadTrendPoint(BaseModel):
    date: str  # YYYY-MM-DD or HH:00
    display_label: str  # e.g. "Sep 1" or "10:00 AM"
    total_leads: int = 0
    interested: int = 0
    callback_requested: int = 0
    needs_follow_up: int = 0
    not_interested: int = 0
    no_answer: int = 0


class LeadTrendsResponse(BaseModel):
    metric: str
    points: List[LeadTrendPoint]
    total_data_points: int


class LeadOutcomeDistributionItem(BaseModel):
    outcome: str
    count: int
    percentage: float
    color_hint: str


class LeadOutcomeDistributionResponse(BaseModel):
    total_analyzed_calls: int
    distribution: List[LeadOutcomeDistributionItem]


class CampaignLeadStat(BaseModel):
    campaign_id: str
    campaign_name: str
    created_by_name: Optional[str] = None
    status: str = "active"
    total_leads: int = 0
    interested: int = 0
    callback_requested: int = 0
    needs_follow_up: int = 0
    not_interested: int = 0
    no_answer: int = 0
    conversion_rate: float = 0.0
    last_lead_at: Optional[datetime] = None


class AgentLeadStat(BaseModel):
    agent_id: str
    agent_name: str
    total_calls: int = 0
    interested_leads: int = 0
    callback_leads: int = 0
    avg_lead_score: float = 0.0


class UserLeadStat(BaseModel):
    """What one user of the organization did: calls placed, talk time, campaigns run and the leads they produced."""
    user_id: str
    user_name: str                      # the part of the user's email before the "@"
    total_calls: int = 0
    connected_calls: int = 0
    total_talk_seconds: int = 0
    campaigns_count: int = 0
    interested_leads: int = 0
    callback_leads: int = 0
    avg_lead_score: float = 0.0


class LeadListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    prospect_id: str
    full_name: str
    company: Optional[str] = None
    phone_number: str
    email: Optional[str] = None
    campaign_id: Optional[str] = None
    campaign_name: Optional[str] = None
    agent_id: Optional[str] = None
    agent_name: Optional[str] = None
    called_by_name: Optional[str] = None   # the user of the organization who placed this call
    business_outcome: str
    interest_level: str
    lead_score: int
    last_call_id: Optional[str] = None
    last_call_at: Optional[datetime] = None
    last_call_duration: int = 0
    next_action: Optional[str] = None
    prospect_status: str
    callback_datetime: Optional[str] = None
    # Booked meeting or call-back from the calendar: UTC "YYYY-MM-DDTHH:MM:SSZ", its zone and kind (meeting | callback)
    meeting_at: Optional[str] = None
    meeting_timezone: Optional[str] = None
    meeting_type: Optional[str] = None
    score_label: Optional[str] = None
    tier_label: Optional[str] = None
    tier_color: Optional[str] = None      # the organisation's own word for this score, when it set tiers
    goal_status: Optional[str] = None      # achieved | partial | not_achieved: did the agent reach ITS goal
    call_source: Optional[str] = None      # Campaign | Agent dialer
    call_status: Optional[str] = None      # completed, busy, no-answer, ...
    analytics_status: Optional[str] = None  # ready | pending | unavailable
    summary: Optional[str] = None
    tags: List[str] = Field(default_factory=list)


class LeadListPaginationResponse(BaseModel):
    items: List[LeadListItem]
    total: int
    page: int
    page_size: int
    total_pages: int
    has_next: bool = False
    has_prev: bool = False


class CallbackListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    prospect_id: str
    full_name: str
    company: Optional[str] = None
    phone_number: str
    email: Optional[str] = None
    campaign_id: Optional[str] = None
    campaign_name: Optional[str] = None
    requested_datetime: Optional[str] = None
    requested_at_utc: Optional[str] = None  # the same moment as UTC "YYYY-MM-DDTHH:MM:SSZ", when it could be read
    called_by_name: Optional[str] = None
    last_call_id: Optional[str] = None
    last_call_at: Optional[datetime] = None
    summary: Optional[str] = None
    next_action: Optional[str] = None
    business_outcome: str
    interest_level: str
    lead_score: int
    prospect_status: str


class CallbackListPaginationResponse(BaseModel):
    items: List[CallbackListItem]
    total: int
    page: int
    page_size: int
    total_pages: int


class LeadHighlightEvidence(BaseModel):
    icon: str = "check"
    text: str


class LeadDetailResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # Prospect Info
    prospect: Prospect
    campaign_id: Optional[str] = None
    campaign_name: Optional[str] = None

    # Latest AI Intelligence
    latest_call_id: Optional[str] = None
    latest_call_at: Optional[datetime] = None
    business_outcome: str
    interest_level: str
    lead_score: int
    summary: Optional[str] = None
    intent: Optional[str] = None
    sentiment: Optional[str] = None
    key_insights: List[str] = Field(default_factory=list)
    key_requirements: List[str] = Field(default_factory=list)
    customer_questions: List[str] = Field(default_factory=list)
    objections: List[str] = Field(default_factory=list)
    important_info: Optional[str] = None
    call_details: List[Dict[str, str]] = Field(default_factory=list)  # facts the agent captured, e.g. date of birth
    next_action: Optional[str] = None
    callback_datetime: Optional[str] = None
    agent_id: Optional[str] = None
    agent_name: Optional[str] = None
    called_by_name: Optional[str] = None
    score_label: Optional[str] = None
    tier_label: Optional[str] = None
    tier_color: Optional[str] = None
    goal_status: Optional[str] = None
    goal_summary: Optional[str] = None
    call_source: Optional[str] = None       # Campaign | Agent dialer
    call_status: Optional[str] = None
    call_duration: int = 0
    analytics_status: Optional[str] = None
    meeting_at: Optional[str] = None
    meeting_timezone: Optional[str] = None

    # "Why this lead is highlighted" synthesized evidence
    highlight_reasons: List[LeadHighlightEvidence] = Field(default_factory=list)

    # Full Turn-by-Turn Transcript
    transcript: List[Dict[str, Any]] = Field(default_factory=list)

    # Past Call History
    call_history: List[Dict[str, Any]] = Field(default_factory=list)


class LeadActionRequest(BaseModel):
    status: Optional[str] = None
    next_follow_up_at: Optional[str] = None
    callback_datetime: Optional[str] = None
    note: Optional[str] = None
    tags: Optional[List[str]] = None
    assigned_owner: Optional[str] = None


# -------------------------------------------------------------
# Cohort Analytics Models
# -------------------------------------------------------------
class CohortStageMetrics(BaseModel):
    interval_index: int  # 0 = initial period, 1 = +1 week/day, 2 = +2, etc.
    interval_label: str  # e.g., "Week 0", "Week 1", "Day 0"
    engaged_count: int = 0
    engaged_pct: float = 0.0
    qualified_count: int = 0
    qualified_pct: float = 0.0
    callback_count: int = 0
    callback_pct: float = 0.0
    converted_count: int = 0
    converted_pct: float = 0.0


class CohortGroup(BaseModel):
    cohort_key: str  # YYYY-MM-DD or YYYY-WW or Month name
    cohort_label: str  # Formatted display label (e.g. "Week of Sep 08")
    initial_prospects: int = 0
    stages: List[CohortStageMetrics] = Field(default_factory=list)


class CohortAnalyticsResponse(BaseModel):
    group_by: str  # "week" or "month" or "day"
    total_cohorts: int = 0
    total_tracked_prospects: int = 0
    overall_qualification_rate: float = 0.0
    overall_conversion_rate: float = 0.0
    cohorts: List[CohortGroup] = Field(default_factory=list)


# -------------------------------------------------------------
# Custom Lead Qualification Rules Models
# -------------------------------------------------------------
class SignalRule(BaseModel):
    id: str
    phrase: str
    weight: int = 10  # Score delta (+/-)
    category: str = "buying_intent"  # "buying_intent", "decision_maker", "budget_approved", "objection", "negative"


class ScoreTier(BaseModel):
    min_score: int = Field(ge=0, le=100)
    label: str = Field(min_length=1, max_length=40)


class QualificationTier(BaseModel):
    id: str
    name: str = Field(min_length=1, max_length=50)
    min_score: int = Field(ge=0, le=100, default=0)
    color: str = Field(default="emerald")  # emerald, teal, blue, indigo, purple, amber, orange, rose, slate
    description: Optional[str] = None
    is_fallback: bool = False  # Catches everything below the lowest threshold


class LeadQualificationRules(BaseModel):
    organization_id: str
    qualification_threshold: int = 70
    warm_threshold: int = 40
    cold_threshold: int = 20
    qualification_tiers: Optional[List[QualificationTier]] = None
    positive_signals: List[SignalRule] = Field(default_factory=list)
    negative_signals: List[SignalRule] = Field(default_factory=list)
    auto_qualify_on_budget_approval: bool = True
    auto_tag_qualified_leads: bool = True
    qualification_tag: str = "AI-Qualified"
    # The organisation's own words for score ranges, e.g. 85 -> "Booked", 60 -> "Promising". Empty = platform words.
    score_tiers: List[ScoreTier] = Field(default_factory=list)
    # The organisation's own scoring instructions, given to the model with each agent's instructions
    scoring_guidance: str = Field(default="", max_length=1500)
    updated_at: Optional[str] = None
    updated_by: Optional[str] = None

