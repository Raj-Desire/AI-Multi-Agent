export type UserRole = 'superadmin' | 'admin' | 'user';

export type ViewScope = "none" | "own" | "all";

export interface UserPermissions {
  lead_intelligence?: {
    view_scope?: ViewScope;
  };
  agents?: {
    view?: boolean;
    create?: boolean;
    update?: boolean;
    delete?: boolean;
  };
  campaigns?: {
    view_scope?: ViewScope;
    create?: boolean;
    update?: boolean;
    delete?: boolean;
  };
}

export interface AuthUser {
  id: string;
  username: string;
  email: string;
  role: UserRole;
  organization_id?: string;
  org_name?: string;
  permissions?: UserPermissions;
}

export interface UserSummary {
  id: string;
  username: string;
  email: string;
  role: UserRole;
  organization_id?: string;
  org_name?: string;
  is_active: boolean;
  created_at: string;
  permissions?: UserPermissions;
}

export interface OrganizationSummary {
  organization_id: string;
  org_name: string;
  admin_count: number;
  user_count: number;
  total_members: number;
  is_active: boolean;
  admins: { id: string; username: string; email: string; is_active?: boolean }[];
  created_at: string;
}

export interface PlatformOverviewMetrics {
  total_organizations: number;
  total_superadmins: number;
  total_admins: number;
  total_users: number;
  total_accounts: number;
}

export interface OrgCostUsage {
  organization_id: string;
  org_name: string;
  is_active: boolean;
  total_calls: number;
  completed_calls: number;
  failed_calls: number;
  duration_seconds: number;
  billed_minutes: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  tts_characters: number;
  telephony_cost: number;
  stt_cost: number;
  llm_cost: number;
  tts_cost: number;
  total_cost: number;
  suggested_billed: number;
  margin: number;
  model_usage?: Record<string, {
    model: string;
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
    cost: number;
    calls_count: number;
  }>;
}

export interface ModelUsageStat {
  model: string;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  cost: number;
  calls_count: number;
}

export interface VoiceUsageStat {
  voice: string;
  display_name?: string;
  rate_per_1k: number;
  characters: number;
  cost: number;
  calls_count: number;
}

export interface PlatformCostSummary {
  total_organizations: number;
  total_calls: number;
  total_duration_minutes: number;
  total_tokens: number;
  total_infrastructure_cost: number;
  suggested_client_revenue: number;
  projected_gross_profit: number;
  gross_margin_percentage: number;
  cost_by_service: {
    telephony: number;
    stt: number;
    llm: number;
    tts: number;
  };
  pricing_rates: {
    telephony_per_min: number;
    stt_per_min: number;
    tts_rates_per_1k?: Record<string, number>;
    llm_rates_per_1k?: Record<string, { input: number; output: number }>;
    tts_per_1k_chars?: number;
    markup_multiplier: number;
  };
  models_usage?: ModelUsageStat[];
  voices_usage?: VoiceUsageStat[];
}

export interface VoiceEngineAccountTelemetry {
  connected: boolean;
  balance?: number | null;
  currency: string;
  project_name?: string | null;
  project_id?: string | null;
  requires_billing_scope?: boolean;
  message?: string | null;
}

export interface SonicCreditsTelemetry {
  connected: boolean;
  remaining_credits?: number | null;
  remaining_agent_cents?: number | null;
  remaining_agent_dollars?: number | null;
  as_of?: string | null;
  message?: string | null;
}

export interface DailyPlatformExpense {
  date: string;
  total_calls: number;
  billed_minutes: number;
  total_tokens: number;
  tts_characters: number;
  telephony_cost: number;
  stt_cost: number;
  llm_cost: number;
  tts_cost: number;
  total_cost: number;
}

export interface PlatformCreditsResponse {
  days: number;
  voice_engine: VoiceEngineAccountTelemetry;
  sonic_credits: SonicCreditsTelemetry;
  daily_expenses: DailyPlatformExpense[];
}

export interface SuperAdminCostTelemetryResponse {
  time_range: string;
  summary: PlatformCostSummary;
  organizations: OrgCostUsage[];
  voice_engine?: VoiceEngineAccountTelemetry;
  sonic_credits?: SonicCreditsTelemetry;
  daily_expenses?: DailyPlatformExpense[];
}

export interface TwilioConfig {
  account_sid: string;
  auth_token_masked: string;
  phone_number: string;
  twiml_app_sid?: string | null;
  api_key_sid?: string | null;
  api_key_secret_masked?: string | null;
  public_base_url?: string | null;
  inbound_forward_mode?: "global" | "per_number" | "disabled";
  inbound_forward_global_number?: string | null;
  inbound_forward_mapping?: Record<string, string>;
  default_agent_id?: string | null;
  inbound_agent_mapping?: Record<string, string>;
  status: string;
}

export type TelephonyProvider = "twilio" | "plivo";
export type TelephonyMarket = "domestic" | "international" | "both";

export interface TelephonyNumberOption {
  number: string;
  provider: TelephonyProvider;
}

/** Customer-facing name of a market (domestic = India, carried by one provider; international by another). */
export const MARKET_LABELS: Record<TelephonyMarket, string> = {
  domestic: "Domestic",
  international: "International",
  both: "Both (choose per call)",
};
export const PROVIDER_MARKET_LABEL: Record<TelephonyProvider, string> = { plivo: "Domestic", twilio: "International" };

export interface PlivoConfig {
  auth_id: string;
  auth_token_masked: string;
  phone_number: string;
  application_id?: string | null;
  public_base_url?: string | null;
  inbound_forward_mode?: "global" | "per_number" | "disabled";
  inbound_forward_global_number?: string | null;
  inbound_forward_mapping?: Record<string, string>;
  default_agent_id?: string | null;
  inbound_agent_mapping?: Record<string, string>;
  escalation_alerts_enabled?: boolean;
  escalation_alert_email?: string | null;
  status: string;
}

export interface TwilioBalance {
  configured: boolean;
  account_sid?: string | null;
  balance?: string | null;
  currency?: string | null;
  error?: string | null;
  message?: string | null;
}

export interface SaveTwilioPayload {
  account_sid: string;
  auth_token: string;
  phone_number: string;
  twiml_app_sid?: string;
  api_key_sid?: string;
  api_key_secret?: string;
  public_base_url?: string;
  inbound_forward_mode?: "global" | "per_number" | "disabled";
  inbound_forward_global_number?: string;
  inbound_forward_mapping?: Record<string, string>;
  default_agent_id?: string;
  inbound_agent_mapping?: Record<string, string>;
}

export interface AutoSetupTwilioPayload {
  account_sid: string;
  auth_token: string;
  friendly_name?: string;
}

export interface AutoSetupTwilioResponse {
  account_sid: string;
  phone_numbers_found: number;
  phone_numbers: string[];
  twiml_app_sid: string;
  api_key_sid: string;
  voice_webhook_url: string;
  status: string;
  message: string;
}


export type UIStyle =
  | 'default'
  | 'minimal'
  | 'glassmorphism'
  | 'liquid_glass'
  | 'brutalism'
  | 'claymorphism'
  | 'neomorphism'
  | 'retro';

export type PalettePreset =
  | 'Original'
  | 'Dark'
  | 'Vivid'
  | 'Deep'
  | 'Muted'
  | 'Pastel'
  | 'Monochrome'
  | 'Complement'
  | 'Triadic'
  | 'Analogous'
  | 'Mono'
  | 'Spectrum';
export type BorderRadius = 'none' | 'sm' | 'md' | 'lg' | 'xl' | 'full';
export type UIDensity = 'compact' | 'comfortable' | 'spacious';
export type ColorMode = 'light' | 'dark' | 'system';
export type FontFamily = 'Inter' | 'Plus Jakarta Sans' | 'Outfit' | 'Roboto' | 'Poppins' | 'Space Grotesk';
export type FontScale = 'sm' | 'md' | 'lg';

export interface ThemeColors {
  primary: string;
  primary_hover?: string;
  secondary: string;
  accent: string;
  background: string;
  surface: string;
  sidebar: string;
  sidebar_text: string;
  heading?: string;
  text: string;
  text_muted: string;
  border: string;
  success: string;
  warning: string;
  danger: string;
  info: string;
}

export interface ThemeAppearance {
  ui_style: UIStyle;
  border_radius: BorderRadius;
  ui_density: UIDensity;
  color_mode: ColorMode;
}

export interface ThemeTypography {
  font_family: FontFamily;
  font_scale: FontScale;
}

export interface ThemeIdentity {
  org_name: string;
  logo_url?: string | null;
  logo_dark_url?: string | null;
  favicon_url?: string | null;
  show_nav_logo?: boolean;
  show_nav_title?: boolean;
}

export interface OrganizationThemeConfig {
  id?: string;
  organization_id: string;
  identity: ThemeIdentity;
  colors: ThemeColors;
  appearance: ThemeAppearance;
  typography: ThemeTypography;
  updated_at?: string;
  updated_by?: string;
}

export interface UserPreferences {
  color_mode: ColorMode;
  ui_density: UIDensity;
}

export interface AgentPersonality {
  professionalism: number;
  friendliness: number;
  empathy: number;
  patience: number;
  confidence: number;
  energy: number;
  assertiveness: number;
  humor: number;
  curiosity: number;
}

export interface AgentServiceItem {
  name: string;
  description: string;
  price?: string;
  enabled: boolean;
  priority: number;
}

export interface AgentVoiceConfig {
  provider: string;
  version?: string;
  model?: string;
  voice: string;
  language?: string;
  speed?: number;
  pitch?: number;
  volume?: number;
}

export interface AgentLanguageConfig {
  multilingual: boolean;
  primary: string;
  secondary: string[];
}

export interface AgentLLMConfig {
  provider: string;
  model: string;
  temperature: number;
  max_tokens?: number;
  reasoning_mode?: string;
}

export interface FewShotTurn {
  role: 'user' | 'assistant';
  content: string;
}

export interface FewShotExample {
  title: string;
  industry: 'real_estate' | 'healthcare' | 'b2b_tech' | 'automotive' | 'legal' | 'support' | 'general' | string;
  dialogue: FewShotTurn[];
}

export interface PronunciationRule {
  word: string;
  phonetic: string;
  category?: 'indian_places' | 'acronyms' | 'brand' | 'custom' | string;
}

export interface WorkflowBranch {
  condition_label: string;
  target_stage_id: string;
  keywords?: string[];
  description?: string;
}

export interface WorkflowStageNode {
  id: string;
  title: string;
  stage_type: 'greeting' | 'discovery' | 'qualification' | 'knowledge' | 'objection' | 'action' | 'closing' | 'escalation' | 'custom' | string;
  instruction: string;
  required_variables?: string[];
  key_points?: string[];
  branches?: WorkflowBranch[];
  order: number;
  is_terminal?: boolean;
}

export interface PromptVersionSnapshot {
  id: string;
  agent_id: string;
  organization_id: string;
  version: number;
  system_prompt?: string | null;
  greeting?: string | null;
  role?: string | null;
  objective?: string | null;
  workflow_stages?: WorkflowStageNode[];
  summary_of_changes?: string;
  created_at: string;
  created_by?: string | null;
}

export interface PromptTestCase {
  id: string;
  name: string;
  caller_utterance: string;
  expected_intent?: string;
  required_keywords?: string[];
  forbidden_keywords?: string[];
  max_sentences?: number;
  expected_sentiment?: string;
  description?: string;
}

export interface TestCaseAssertionResult {
  test_case_id: string;
  name: string;
  passed: boolean;
  caller_utterance: string;
  simulated_response: string;
  sentence_count: number;
  max_sentences_allowed: number;
  missing_required_keywords: string[];
  found_forbidden_keywords: string[];
  latency_ms: number;
  failure_reasons: string[];
}

export interface RegressionTestRunResponse {
  total_tests: number;
  passed_tests: number;
  failed_tests: number;
  pass_rate_percent: number;
  average_latency_ms: number;
  results: TestCaseAssertionResult[];
}

export interface AgentListenConfig {
  provider: string;
  model: string;
  language: string;
  endpointing?: number;
  endpointing_mode?: 'rapid' | 'balanced' | 'dictation' | 'adaptive';
  dictation_endpointing?: number;
  rapid_endpointing?: number;
  eot_threshold?: number;
  eager_eot?: boolean;
  keyterms?: string[];
}

export interface AgentRuntimeSettings {
  barge_in_enabled: boolean;
  interruption_sensitivity: number;
  turn_delay_ms?: number;
  silence_timeout: number;
  silence_reprompt_message?: string;
  silence_hangup_delay?: number;
  maximum_call_duration: number;
  conclusion_message?: string;
  customer_response_timeout?: number;
  retry_attempts?: number;
  auto_hangup_on_completion?: boolean;
  conversational_fillers_enabled?: boolean;
  filler_delay_seconds?: number;
  filler_phrases?: string[];
  backchanneling_enabled?: boolean;
  backchannel_interval_seconds?: number;
  backchannel_phrases?: string[];
  ambient_noise_filtering?: boolean;
  barge_in_min_speech_duration_ms?: number;
  graceful_resumption_enabled?: boolean;
}

export interface AgentGuardrails {
  allowed_actions: string[];
  restricted_actions: string[];
  disabled_restrictions?: string[];
  escalation_rules: string[];
  human_transfer_enabled?: boolean;
  human_transfer_phone_number?: string;
  human_transfer_whisper_message?: string;
  human_transfer_timeout_seconds?: number;
  human_transfer_fallback_action?: 'hangup' | 'voicemail' | 're_engage';
  human_transfer_fallback_message?: string;
}

export interface BusinessServiceItem {
  name: string;
  description?: string;
  pricing?: string;
  enabled: boolean;
}

export interface BusinessHours {
  days: string;
  hours: string;
  timezone: string;
  closed_on: string;
}

export interface CompanyFAQItem {
  question: string;
  answer: string;
  category?: string;
  enabled: boolean;
}

export interface AgentConfig {
  agent_id: string;
  organization_id: string;
  owner_user_id?: string;
  created_by?: string;
  updated_by?: string;
  name: string;
  description?: string;
  scope: 'GLOBAL' | 'ORGANIZATION';
  status: 'DRAFT' | 'ACTIVE' | 'INACTIVE' | 'ARCHIVED';
  version: number;
  role: string;
  objective: string;
  secondary_objectives?: string[];
  responsibilities?: string[];
  services?: AgentServiceItem[];
  skills?: string[];
  communication_style: string;
  greeting_style?: string;
  closing_style?: string;
  response_length: string;
  small_talk_level?: string;
  personality: AgentPersonality;
  voice: AgentVoiceConfig;
  voice_engine?: 'managed' | 'custom';
  llm: AgentLLMConfig;
  language?: AgentLanguageConfig;
  listen?: AgentListenConfig;
  runtime?: AgentRuntimeSettings;
  guardrails?: AgentGuardrails;
  greeting: string;
  /** Say the contact's name (from the contact list) in the greeting. Unset keeps the old placeholder-only behaviour. */
  speak_contact_name?: boolean | null;
  /** Where the name is said when the setting is on: after the opening word, or only where {{caller_name}} is placed */
  contact_name_placement?: 'auto' | 'placeholder';
  closing_message?: string;
  system_prompt?: string | null;
  include_business_knowledge?: boolean;
  knowledge_mode?: 'auto' | 'specific' | 'disabled';
  attached_document_ids?: string[];
  custom_knowledge?: string | null;
  pronunciation_rules?: PronunciationRule[];
  few_shot_examples?: FewShotExample[];
  workflow_stages?: WorkflowStageNode[];
  // Multi-Agent Orchestrator fields
  is_orchestrator?: boolean;
  orchestrator_config?: {
    child_agent_ids: string[];
    routing_strategy: 'intent' | 'sequential' | 'round_robin';
    intent_routing_rules: Array<{
      intent_keywords: string[];
      target_agent_id: string;
      target_agent_name: string;
      priority: number;
      transition_intro?: string;
      confidence_threshold?: number;
    }>;
    fallback_agent_id?: string;
    suppress_child_greeting?: boolean;
    handoff_summary_enabled?: boolean;
    shared_context_fields?: string[];
    auto_return_to_orchestrator?: boolean;
  };
  parent_orchestrator_id?: string;
  agent_entity_scope?: string;
  /** This agent's own hours/timezone; overrides the organization business profile */
  /** Business details this agent represents (per agent; no organization profile) */
  company_name?: string;
  company_phone?: string;
  company_email?: string;
  company_website?: string;
  office_address?: string;
  operating_hours?: {
    days?: string;
    hours?: string;
    timezone?: string;
    closed_on?: string;
  };
  created_at?: string;
  updated_at?: string;
}

export interface AvailableAgentsResponse {
  my_agents: AgentConfig[];
  default_agents: AgentConfig[];
}

export interface ConversationTurnMessage {
  id?: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  timestamp?: string;
  stt_latency_ms?: number;
  llm_latency_ms?: number;
  tts_latency_ms?: number;
  turn_latency_ms?: number;
}

export interface CallRecord {
  id: string;
  organization_id: string;
  user_id: string;
  twilio_configuration_id: string;
  call_sid: string | null;
  from_number: string;
  to_number: string;
  duration: number;
  prompt?: string;
  status: string;
  prospect_id?: string;
  campaign_id?: string;
  agent_id?: string;
  agent_version?: number;
  agent_name?: string;
  agent_scope?: string;
  voice_engine?: string | null;
  agent_config_snapshot?: Partial<AgentConfig> | Record<string, any>;
  transcript?: ConversationTurnMessage[];
  outcome?: string;
  business_outcome?: string;
  summary?: string;
  key_insights?: string[];
  key_requirements?: string[];
  customer_questions?: string[];
  objections?: string[];
  important_info?: string;
  next_action?: string;
  intent?: string;
  sentiment?: string;
  lead_score?: number;
  interest_level?: string;
  classification?: string;
  callback_datetime?: string;
  analytics_status?: string;
  analytics?: Record<string, any>;
  latency_metrics?: Record<string, any>;
  error_information?: Record<string, any>;
  created_at: string;
  updated_at: string;
}

export interface VoiceTelemetryEvent {
  event_type: string;
  call_session_id: string;
  organization_id: string;
  agent_id?: string;
  twilio_call_sid?: string;
  timestamp: string;
  payload: Record<string, any>;
}

export interface VoiceRuleItem {
  id: string;
  category_id: string;
  category_name: string;
  title: string;
  summary: string;
  rule_directive: string;
  example: string;
  enabled: boolean;
  icon?: string;
}

export interface VoiceRuleCategory {
  id: string;
  name: string;
  description: string;
  icon: string;
  rules: VoiceRuleItem[];
}

export interface VoiceRulesResponse {
  total_rules: number;
  enabled_rules: number;
  categories: VoiceRuleCategory[];
  updated_at?: string;
}

// -------------------------------------------------------------
// Prospect & Contact Management Types
// -------------------------------------------------------------
export type ProspectStatus =
  | "New"
  | "Contacted"
  | "Connected"
  | "Interested"
  | "Not Interested"
  | "Callback Requested"
  | "Qualified"
  | "Converted"
  | "Do Not Contact"
  | "Invalid";

export type ProspectSource =
  | "Manual"
  | "CSV Import"
  | "API"
  | "Web Form"
  | "Campaign"
  | "Inbound Call"
  | "Other";

export interface Prospect {
  id: string;
  organization_id: string;
  first_name?: string;
  last_name?: string;
  full_name: string;
  phone_number: string;
  normalized_phone: string;
  email?: string;
  alternate_phone?: string;
  company?: string;
  job_title?: string;
  industry?: string;
  website?: string;
  status: ProspectStatus;
  source: ProspectSource;
  group_name?: string;
  tags: string[];
  notes?: string;
  assigned_owner?: string;
  custom_fields: Record<string, any>;
  last_contacted_at?: string;
  next_follow_up_at?: string;
  total_calls: number;
  successful_calls: number;
  failed_calls: number;
  last_call_id?: string;
  last_call_outcome?: string;
  is_dnc: boolean;
  created_at: string;
  updated_at: string;
  created_by?: string;
  updated_by?: string;
}

export interface ProspectPaginationResponse {
  items: Prospect[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  has_next: boolean;
  has_prev: boolean;
}

export interface ProspectFilterParams {
  search?: string;
  status?: string;
  tag?: string;
  source?: string;
  group_name?: string;
  assigned_owner?: string;
  page?: number;
  page_size?: number;
  sort_by?: string;
  sort_order?: "asc" | "desc";
}

export interface DistinctGroupsResponse {
  groups: string[];
}

export interface CSVValidateRowDetail {
  row_number: number;
  is_valid: boolean;
  errors: string[];
  is_duplicate: boolean;
  duplicate_type?: string;
  data: Record<string, any>;
}

export interface CSVValidateResponse {
  total_rows: number;
  valid_count: number;
  invalid_count: number;
  duplicate_count: number;
  sample_rows: CSVValidateRowDetail[];
  all_errors: Array<{
    row: number;
    phone: string;
    errors: string[];
  }>;
}

export interface CSVImportSummaryResponse {
  total_rows: number;
  imported_count: number;
  updated_count: number;
  skipped_count: number;
  invalid_count: number;
  errors: Array<{
    row: number;
    phone: string;
    reason: string;
  }>;
}

// ------------------------------------------------------------------
// Campaign & Automated Outbound Dialer Domain Types
// ------------------------------------------------------------------

export type CampaignStatus =
  | "draft"
  | "scheduled"
  | "running"
  | "paused"
  | "completed"
  | "stopped"
  | "failed";

export type CampaignMemberStatus =
  | "queued"
  | "calling"
  | "completed"
  | "retrying"
  | "unanswered"
  | "failed"
  | "skipped_dnc"
  | "skipped_invalid";

export type CampaignEventType =
  | "created"
  | "updated"
  | "started"
  | "paused"
  | "resumed"
  | "stopped"
  | "completed"
  | "failed"
  | "call_dispatched"
  | "call_completed"
  | "retry_scheduled"
  | "members_added";

export interface CampaignCallingConfig {
  agent_id: string;
  caller_phone_number: string;
  max_concurrent_calls: number;
  max_attempts_per_prospect: number;
  retry_delay_minutes: number;
  call_timeout_seconds: number;
}

export interface CampaignSchedule {
  start_date?: string | null;
  end_date?: string | null;
  calling_days: string[];
  calling_start_time: string;
  calling_end_time: string;
  timezone: string;
}

export type BusinessOutcome =
  | "Highly Interested"
  | "Interested"
  | "Warm Interested"
  | "Callback Requested"
  | "Follow-up Required"
  | "Information Requested"
  | "Qualified"
  | "Converted"
  | "Not Interested"
  | "Do Not Contact"
  | "Voicemail"
  | "No Answer"
  | "Failed";

export interface ActiveCampaignCall {
  call_session_id: string;
  twilio_call_sid?: string;
  prospect_id?: string;
  phone_number: string;
  agent_id?: string;
  agent_name?: string;
  status: string;
  direction: string;
  duration: number;
  turn_count: number;
  started_at?: string;
  connected_at?: string | null;
}

export interface CampaignStats {
  total_prospects: number;
  queued: number;
  calling: number;
  retrying: number;
  unanswered?: number;
  completed: number;
  connected: number;
  failed: number;
  no_answer: number;
  busy: number;
  voicemail: number;
  callbacks: number;
  interested: number;
  warm_interested?: number;
  highly_interested?: number;
  not_interested: number;
  qualified?: number;
  converted?: number;
  follow_up_required?: number;
  information_requested?: number;
  dnc: number;
  connection_rate: number;
  completion_rate: number;
  avg_duration_seconds: number;
}

export interface Campaign {
  id: string;
  organization_id: string;
  name: string;
  description?: string | null;
  status: CampaignStatus;
  calling_config: CampaignCallingConfig;
  schedule: CampaignSchedule;
  stats: CampaignStats;
  last_dispatched_at?: string | null;
  completed_at?: string | null;
  stopped_at?: string | null;
  failure_reason?: string | null;
  created_at: string;
  updated_at: string;
  created_by?: string | null;
  created_by_user_id?: string | null;
  /** The creator's name as shown in the portal: the part of their email before the "@" */
  created_by_name?: string | null;
  updated_by?: string | null;
}

export interface CampaignMember {
  id: string;
  campaign_id: string;
  organization_id: string;
  prospect_id: string;
  prospect_name: string;
  phone_number: string;
  normalized_phone: string;
  status: CampaignMemberStatus;
  attempts: number;
  last_attempt_at?: string | null;
  next_attempt_at?: string | null;
  last_call_id?: string | null;
  last_call_outcome?: string | null;
  last_call_duration: number;
  last_error?: string | null;
  live_phase?: string | null;
  callback_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface CampaignEvent {
  id: string;
  campaign_id: string;
  organization_id: string;
  event_type: CampaignEventType;
  message: string;
  details?: Record<string, any> | null;
  timestamp: string;
}

export interface ProspectSelectionFilter {
  select_all?: boolean;
  prospect_ids?: string[];
  tags?: string[];
  statuses?: string[];
  sources?: string[];
  exclude_dnc?: boolean;
}

export interface CreateCampaignPayload {
  name: string;
  description?: string;
  calling_config: CampaignCallingConfig;
  schedule: CampaignSchedule;
  prospect_selection: ProspectSelectionFilter;
  start_immediately?: boolean;
}

export interface UpdateCampaignPayload {
  name?: string;
  description?: string;
  calling_config?: Partial<CampaignCallingConfig>;
  schedule?: Partial<CampaignSchedule>;
}

export interface CampaignPaginationResponse {
  items: Campaign[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  has_next: boolean;
  has_prev: boolean;
}

export interface CampaignMemberListResponse {
  items: CampaignMember[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

// ------------------------------------------------------------------
// Lead Intelligence Domain Types
// ------------------------------------------------------------------

export interface LeadKPISummary {
  total_leads: number;
  interested: number;
  callback_requested: number;
  needs_follow_up: number;
  not_interested: number;
  no_answer: number;
  avg_lead_score: number;
  avg_call_duration_seconds: number;
  total_leads_change_pct?: number | null;
  interested_change_pct?: number | null;
  callback_change_pct?: number | null;
  needs_follow_up_change_pct?: number | null;
  not_interested_change_pct?: number | null;
  no_answer_change_pct?: number | null;
  period_label: string;
  comparison_label?: string | null;
}

export interface LeadTrendPoint {
  date: string;
  display_label: string;
  total_leads: number;
  interested: number;
  callback_requested: number;
  needs_follow_up: number;
  not_interested: number;
  no_answer: number;
}

export interface LeadTrendsResponse {
  metric: string;
  points: LeadTrendPoint[];
  total_data_points: number;
}

export interface LeadOutcomeDistributionItem {
  outcome: string;
  count: number;
  percentage: number;
  color_hint: string;
}

export interface LeadOutcomeDistributionResponse {
  total_analyzed_calls: number;
  distribution: LeadOutcomeDistributionItem[];
}

export interface CampaignLeadStat {
  campaign_id: string;
  campaign_name: string;
  created_by_name?: string | null;
  status: string;
  total_leads: number;
  interested: number;
  callback_requested: number;
  needs_follow_up: number;
  not_interested: number;
  no_answer: number;
  conversion_rate: number;
  last_lead_at?: string | null;
}

export interface AgentLeadStat {
  agent_id: string;
  agent_name: string;
  total_calls: number;
  interested_leads: number;
  callback_leads: number;
  avg_lead_score: number;
}

/** What one user of the organization did: calls placed, talk time, campaigns run and the leads they produced. */
export interface UserLeadStat {
  user_id: string;
  user_name: string;
  total_calls: number;
  connected_calls: number;
  total_talk_seconds: number;
  campaigns_count: number;
  interested_leads: number;
  callback_leads: number;
  avg_lead_score: number;
}

export interface LeadListItem {
  prospect_id: string;
  full_name: string;
  company?: string | null;
  phone_number: string;
  email?: string | null;
  campaign_id?: string | null;
  campaign_name?: string | null;
  agent_id?: string | null;
  agent_name?: string | null;
  /** The user of the organization who placed this call (name before the "@" of their email) */
  called_by_name?: string | null;
  business_outcome: string;
  interest_level: string;
  lead_score: number;
  last_call_id?: string | null;
  last_call_at?: string | null;
  last_call_duration: number;
  next_action?: string | null;
  prospect_status: string;
  callback_datetime?: string | null;
  meeting_at?: string | null;
  meeting_timezone?: string | null;
  meeting_type?: string | null;
  score_label?: string | null;
  tier_label?: string | null;
  tier_color?: string | null;
  goal_status?: string | null;
  call_source?: string | null;
  call_status?: string | null;
  analytics_status?: string | null;
  summary?: string | null;
  tags: string[];
}

export interface LeadListPaginationResponse {
  items: LeadListItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  has_next: boolean;
  has_prev: boolean;
}

export interface CallbackListItem {
  prospect_id: string;
  full_name: string;
  company?: string | null;
  phone_number: string;
  email?: string | null;
  campaign_id?: string | null;
  campaign_name?: string | null;
  requested_datetime?: string | null;
  requested_at_utc?: string | null;
  last_call_id?: string | null;
  last_call_at?: string | null;
  summary?: string | null;
  next_action?: string | null;
  business_outcome: string;
  interest_level: string;
  lead_score: number;
  prospect_status: string;
}

export interface CallbackListPaginationResponse {
  items: CallbackListItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface LeadHighlightEvidence {
  icon: string;
  text: string;
}

export interface LeadDetailResponse {
  prospect: Prospect;
  campaign_id?: string | null;
  campaign_name?: string | null;
  called_by_name?: string | null;
  latest_call_id?: string | null;
  latest_call_at?: string | null;
  business_outcome: string;
  interest_level: string;
  lead_score: number;
  summary?: string | null;
  intent?: string | null;
  sentiment?: string | null;
  key_insights: string[];
  key_requirements: string[];
  customer_questions: string[];
  objections: string[];
  important_info?: string | null;
  call_details?: { label: string; value: string }[];
  next_action?: string | null;
  callback_datetime?: string | null;
  agent_id?: string | null;
  agent_name?: string | null;
  score_label?: string | null;
  tier_label?: string | null;
  tier_color?: string | null;
  goal_status?: string | null;
  goal_summary?: string | null;
  call_source?: string | null;
  call_status?: string | null;
  call_duration?: number;
  analytics_status?: string | null;
  meeting_at?: string | null;
  meeting_timezone?: string | null;
  highlight_reasons: LeadHighlightEvidence[];
  transcript: ConversationTurnMessage[];
  call_history: Array<{
    call_id: string;
    created_at: string;
    duration: number;
    outcome: string;
    summary: string;
    agent_name?: string;
    called_by_name?: string | null;
    campaign_id?: string;
    campaign_name?: string | null;
    source?: string;
    score?: number | null;
    interest_level?: string | null;
    status?: string | null;
    analytics_status?: string | null;
    turns?: number;
    meeting_at?: string | null;
    meeting_timezone?: string | null;
    selected?: boolean;
  }>;
}

export interface LeadActionRequest {
  status?: string;
  next_follow_up_at?: string;
  callback_datetime?: string;
  note?: string;
  tags?: string[];
  assigned_owner?: string;
}

export interface CohortStageMetrics {
  interval_index: number;
  interval_label: string;
  engaged_count: number;
  engaged_pct: number;
  qualified_count: number;
  qualified_pct: number;
  callback_count: number;
  callback_pct: number;
  converted_count: number;
  converted_pct: number;
}

export interface CohortGroup {
  cohort_key: string;
  cohort_label: string;
  initial_prospects: number;
  stages: CohortStageMetrics[];
}

export interface CohortAnalyticsResponse {
  group_by: string;
  total_cohorts: number;
  total_tracked_prospects: number;
  overall_qualification_rate: number;
  overall_conversion_rate: number;
  cohorts: CohortGroup[];
}

export interface SignalRule {
  id: string;
  phrase: string;
  weight: number;
  category: "buying_intent" | "decision_maker" | "budget_approved" | "objection" | "negative";
}

export interface QualificationTier {
  id: string;
  name: string;
  min_score: number;
  color: string; // "emerald" | "teal" | "blue" | "indigo" | "purple" | "amber" | "orange" | "rose" | "slate"
  description?: string;
  is_fallback?: boolean;
}

export interface LeadQualificationRules {
  organization_id: string;
  qualification_threshold: number;
  warm_threshold: number;
  cold_threshold: number;
  qualification_tiers?: QualificationTier[];
  positive_signals: SignalRule[];
  negative_signals: SignalRule[];
  auto_qualify_on_budget_approval: boolean;
  auto_tag_qualified_leads: boolean;
  qualification_tag: string;
  score_tiers?: ScoreTier[];
  scoring_guidance?: string;
  updated_at?: string;
  updated_by?: string;
}

export interface ScoreTier {
  min_score: number;
  label: string;
}


export interface KnowledgeDocument {
  id: string;
  organization_id: string;
  filename: string;
  file_type: 'pdf' | 'docx' | 'txt';
  file_size_bytes: number;
  title: string;
  category: string;
  description?: string | null;
  total_chunks: number;
  total_characters: number;
  status: 'indexed' | 'indexing' | 'failed';
  error_message?: string | null;
  uploaded_by: string;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeSearchResult {
  chunk_id: string;
  document_id: string;
  document_title: string;
  category: string;
  content: string;
  similarity_score: number;
  chunk_index: number;
}

export interface KnowledgeSearchResponse {
  query: string;
  results: KnowledgeSearchResult[];
  latency_ms: number;
  total_results: number;
}

// -------------------------------------------------------------
// Direct Twilio Account Native Usage & Credit Telemetry
// -------------------------------------------------------------
export interface TwilioUsageRecordItem {
  category: string;
  description?: string;
  count?: string;
  count_unit?: string | null;
  usage?: string;
  usage_unit?: string | null;
  price: number;
  price_unit: string;
  start_date?: string | null;
  end_date?: string | null;
  is_fixed_recurring: boolean;
}

export interface TwilioPhoneNumberDetail {
  phone_number: string;
  friendly_name?: string | null;
  country_code: string;
  country_name: string;
  flag_emoji: string;
  number_type: string;
  monthly_rental_usd: number;
  capabilities: {
    voice: boolean;
    sms: boolean;
    mms: boolean;
  };
  date_created?: string | null;
}

export interface TwilioFixedChargesSummary {
  total_fixed_cost: number;
  phone_numbers_cost: number;
  active_numbers_count: number;
  phone_numbers: TwilioPhoneNumberDetail[];
  details: TwilioUsageRecordItem[];
}

export interface TwilioDirectAccountUsageResponse {
  configured: boolean;
  organization_id?: string;
  org_name?: string;
  account_sid?: string;
  friendly_name?: string;
  currency: string;
  current_balance?: number | null;
  time_range: string;
  start_date?: string | null;
  end_date?: string | null;
  total_spend: number;
  fixed_recurring_spend: number;
  variable_usage_spend: number;
  fixed_charges: TwilioFixedChargesSummary;
  phone_numbers: TwilioPhoneNumberDetail[];
  records: TwilioUsageRecordItem[];
  error?: string | null;
  message?: string | null;
}

export interface TwilioConfiguredOrg {
  organization_id: string;
  org_name: string;
  account_sid: string;
  phone_number: string;
  status: string;
}

export interface TwilioRecordingInventory {
  total_count: number;
  older_than_28_days: number;
  newer_than_28_days: number;
  total_minutes: number;
  older_minutes: number;
  account_sid?: string;
  error?: string;
}

export interface TwilioPurgeResponse {
  success: boolean;
  deleted_count: number;
  freed_minutes: number;
  threshold_days: number;
  message: string;
  error?: string;
}
export interface EscalationAlertConfig {
  organization_id?: string;
  enabled: boolean;
  recipient_email: string;
  mail_sender?: string;
  graph_configured: boolean;
  sender?: string;
}

// ============================================================================
// Organization Credits, Resource Counters & Usage Tracking
// ============================================================================

export type CreditHealthStatus = 'healthy' | 'warning' | 'critical' | 'exhausted';

export interface OrgCreditStatus {
  organization_id: string;
  org_name: string;
  plan_name: string;
  total_credits_minutes: number;
  used_minutes: number;
  remaining_minutes: number;
  usage_percentage: number;
  status: CreditHealthStatus;
  is_credit_enforced: boolean;
  credit_exhausted_action: 'block' | 'warn_only';
  low_credit_threshold_pct: number;
  /** Block mode: no new call starts when fewer than this many minutes are left (running calls are not affected) */
  min_balance_to_call_minutes?: number;
  deduction_mode?: 'flexible' | 'fixed';
  fixed_pulse_seconds?: number;
  period_start?: string;
  period_end?: string;
  max_agents_allowed?: number;
  max_campaigns_allowed?: number;
  updated_at?: string;
}

export interface ResourceCounters {
  total_agents: number;
  max_agents_allowed?: number;
  total_campaigns: number;
  max_campaigns_allowed?: number;
  total_calls_count: number;
  total_billed_minutes: number;
}

export interface DailyUsageMetric {
  date_key: string;
  total_seconds: number;
  total_minutes: number;
  total_tokens: number;
  call_count: number;
}

export interface LedgerItem {
  id: string;
  call_id: string;
  call_sid?: string;
  duration_seconds: number;
  credits_consumed_minutes: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost_usd: number;
  balance_before_seconds: number;
  balance_after_seconds: number;
  agent_name?: string;
  campaign_id?: string;
  date_key: string;
  created_at: string;
}

export interface CreditAuditLog {
  id: string;
  organization_id: string;
  action: 'assign' | 'add' | 'deduct' | 'reset' | 'plan_change' | 'toggle_enforcement';
  previous_total_minutes: number;
  new_total_minutes: number;
  delta_minutes: number;
  previous_used_seconds: number;
  new_used_seconds: number;
  assigned_by_user: string;
  reason?: string;
  created_at: string;
}

export interface OrgDashboardPayload extends OrgCreditStatus {
  counters: ResourceCounters;
  daily_metrics: DailyUsageMetric[];
  recent_ledger: LedgerItem[];
  projected_depletion_date?: string;
}

export interface SuperAdminOrgCreditItem extends OrgCreditStatus {
  total_agents: number;
  total_campaigns: number;
  total_calls: number;
  last_assigned_by?: string;
  last_assigned_at?: string;
}



export interface CalendarEvent {
  id: string;
  type: "meeting" | "callback";
  status: "scheduled" | "missed" | "cancelled" | "completed";
  start_at_utc: string;
  end_at_utc: string;
  timezone: string;
  title: string;
  prospect_id?: string | null;
  prospect_name?: string | null;
  phone?: string | null;
  email?: string | null;
  company?: string | null;
  campaign_id?: string | null;
  campaign_name?: string | null;
  agent_id?: string | null;
  agent_name?: string | null;
  call_id?: string | null;
  summary?: string | null;
  next_action?: string | null;
  history: { at: string; event: string; [k: string]: any }[];
}

// ---- Per-organization voice credentials (masked views; key values are never returned by the API) ----
export type VoiceEngineId = "aura" | "cartesia";
export type VoiceAccessId = "both" | "aura" | "cartesia";
export type KeySlotName = "engine" | "tts";

export interface KeySlotView {
  key_hint: string;
  status: "valid" | "invalid" | "unverified";
  source: "own" | "imported" | null;
  last_verified_at: string | null;
  configured: boolean;
}

/** Superadmin view of the organization's own language model settings. The key is never returned, only a hint. */
export interface LlmConfigView {
  configured: boolean;
  endpoint: string;
  deployment: string;
  api_version: string;
  key_hint: string;
  has_key: boolean;
  status: "valid" | "invalid" | "unverified";
  last_verified_at: string | null;
}

export interface LlmCheck {
  ok: boolean;
  message: string;
}

export interface VoiceProfile {
  /** Agents of this organization pick their speaking voice from the Indic voice list. */
  indic_voice?: boolean;
  organization_id?: string;
  org_name?: string;
  configured: boolean;
  tts_engine: VoiceEngineId | null;
  voice_access?: VoiceAccessId;
  credential_mode: "platform" | "own";
  allow_org_edit: boolean;
  /** Voice plan of the organization: "managed" = Standard, "custom" = Economy. */
  voice_engine?: "managed" | "custom";
  custom_pipeline_allowed?: boolean;
  engine: KeySlotView;
  tts: KeySlotView;
  /** Superadmin routes only. */
  llm?: LlmConfigView;
  /** Result of the last Verify call (verify route only). */
  llm_check?: LlmCheck;
  /** Indic voice stack (superadmin routes only): the per-part choice and the status of its key. */
  stack?: {
    preset?: string;
    stt: { provider: "default" | "sarvam"; model?: string; language?: string; silence_ms?: number };
    llm: { provider: "azure" | "sarvam"; model?: string };
    tts: { provider: "default" | "sarvam"; model?: string; voice?: string; language?: string };
  } | null;
  indic?: KeySlotView;
  /** Result of the last key check when a key was saved or verified. */
  indic_check?: "valid" | "invalid" | "no_credits" | "unreachable";
  /** Result of "Import from superadmin" (import route only). */
  import_report?: { imported: string[]; llm_message: string | null };
  /** Organization route only: status flags without any detail. */
  llm_configured?: boolean;
  llm_verified?: boolean;
}
