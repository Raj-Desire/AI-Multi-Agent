import React, { useState, useEffect, useCallback, useRef } from "react";
import { useSearchParams } from "react-router-dom";
import { fetchApi, getAuthHeaders, authenticateSocket } from "../../api-client";
import { fetchWithCache, hasCached, clearSwrCache } from "../../utils/swrCache";
import { invalidateApiCache } from "../../api-client";
import { useAuth } from "../../context/AuthContext";
import {
  LeadKPISummary,
  LeadTrendsResponse,
  LeadOutcomeDistributionResponse,
  CampaignLeadStat,
  AgentLeadStat,
  UserLeadStat,
  LeadListItem,
  LeadListPaginationResponse,
  CallbackListItem,
  CallbackListPaginationResponse,
  VoiceTelemetryEvent
} from "../../types";
import { LeadKpiSection } from "./LeadKpiSection";
import { LeadFilterBar, LeadFilterState } from "./LeadFilterBar";
import { LeadTrendsChart } from "./LeadTrendsChart";
import { LeadOutcomeDistribution } from "./LeadOutcomeDistribution";
import { CampaignPerformanceSection } from "./CampaignPerformanceSection";
import { AgentPerformanceSection } from "./AgentPerformanceSection";
import { UserPerformanceSection } from "./UserPerformanceSection";
import { LeadTable } from "./LeadTable";
import { CalendarView } from "./CalendarView";
import { CallbackRequestsView } from "./CallbackRequestsView";
import { LeadDetailDrawer } from "./LeadDetailDrawer";
import { ExecutiveReportExportModal } from "./ExecutiveReportExportModal";
import { LeadQualificationRuleEditorModal } from "./LeadQualificationRuleEditorModal";
import {
  Sparkles,
  Flame,
  PhoneForwarded,
  BarChart3,
  Users,
  RefreshCw,
  Radio,
  Download,
  AlertCircle,
  HelpCircle,
  Megaphone,
  CheckCircle2,
  TrendingUp,
  ArrowRight,
  CalendarDays
} from "lucide-react";
import { Button } from "../ui/Button";
import { toast } from "sonner";

const INITIAL_FILTERS: LeadFilterState = {
  search: "",
  dateRange: "all",
  customStart: "",
  customEnd: "",
  campaignId: "all",
  outcome: "all",
  interestLevel: "all",
  scoreRange: "all",
  agentId: "all",
  calledBy: "all",
  prospectStatus: "all",
  followUp: "all",
  selectedTiers: [],
};

export function LeadIntelligenceView() {
  const { user } = useAuth();
  const [searchParams] = useSearchParams();
  const urlCallId = searchParams.get("call_id") || searchParams.get("callId") || null;
  const urlProspectId = searchParams.get("prospect_id") || searchParams.get("prospectId") || null;
  // The detail drawer opens only when asked for (?drawer=true); arriving from the dialer just highlights the row.
  const autoDrawer = searchParams.get("drawer") === "true";
  // Cache entries are scoped per organization so one tenant's data is never shown to another
  const cacheScope = user?.organization_id || "default";

  // Navigation View Tab: "all_leads" | "interested" | "callbacks" | "analytics" | "cohorts"
  const [activeTab, setActiveTab] = useState<"all_leads" | "interested" | "callbacks" | "calendar" | "analytics">("all_leads");

  // Filter State
  const [filters, setFilters] = useState<LeadFilterState>(INITIAL_FILTERS);

  // Data States
  const [summary, setSummary] = useState<LeadKPISummary | null>(null);
  const [trends, setTrends] = useState<LeadTrendsResponse | null>(null);
  const [distribution, setDistribution] = useState<LeadOutcomeDistributionResponse | null>(null);
  const [campaigns, setCampaigns] = useState<CampaignLeadStat[]>([]);
  const [agents, setAgents] = useState<AgentLeadStat[]>([]);
  const [userStats, setUserStats] = useState<UserLeadStat[]>([]);
  const [knownUsers, setKnownUsers] = useState<Record<string, string>>({});
  const userFilterOptions = Object.entries(knownUsers)
    .map(([user_id, user_name]) => ({ user_id, user_name }))
    .sort((a, b) => a.user_name.localeCompare(b.user_name));

  // Leads Table State
  const [leads, setLeads] = useState<LeadListItem[]>([]);
  const [leadsTotal, setLeadsTotal] = useState<number>(0);
  const [leadsPage, setLeadsPage] = useState<number>(1);
  const [leadsPageSize] = useState<number>(20);
  const [leadsTotalPages, setLeadsTotalPages] = useState<number>(1);
  const [leadsSortBy, setLeadsSortBy] = useState<string>("lead_score");
  const [leadsSortOrder, setLeadsSortOrder] = useState<"asc" | "desc">("desc");

  // Callback Queue State
  const [callbacks, setCallbacks] = useState<CallbackListItem[]>([]);
  const [callbacksTotal, setCallbacksTotal] = useState<number>(0);
  const [callbacksPage, setCallbacksPage] = useState<number>(1);
  const [callbacksTotalPages, setCallbacksTotalPages] = useState<number>(1);

  // Active Trend Metric
  const [trendMetric, setTrendMetric] = useState<string>("all");

  // Loading States
  const [isLoadingSummary, setIsLoadingSummary] = useState<boolean>(true);
  const [isLoadingLeads, setIsLoadingLeads] = useState<boolean>(true);
  const [isLoadingTrends, setIsLoadingTrends] = useState<boolean>(true);
  const [isLoadingCallbacks, setIsLoadingCallbacks] = useState<boolean>(false);
  const [isRefreshing, setIsRefreshing] = useState<boolean>(false);
  const [isExporting, setIsExporting] = useState<boolean>(false);

  // Detail Drawer State
  const [calendarRefreshKey, setCalendarRefreshKey] = useState(0);
  const [selectedProspectId, setSelectedProspectId] = useState<string | null>(null);
  const [selectedCallId, setSelectedCallId] = useState<string | null>(null);
  const [highlightedCallId, setHighlightedCallId] = useState<string | null>(null);
  const [highlightedProspectId, setHighlightedProspectId] = useState<string | null>(null);
  // "call": one row for every call (any agent, dialer or campaign); "contact": one row per person (latest call)
  const [leadsGroupBy, setLeadsGroupBy] = useState<"call" | "contact">("call");
  const [isDrawerOpen, setIsDrawerOpen] = useState<boolean>(false);

  // Sync with URL parameters when redirected from AI Dialer or other views
  useEffect(() => {
    if (urlCallId || urlProspectId) {
      if (urlCallId) setHighlightedCallId(urlCallId);
      // One call is one row: highlight by call id. The contact id would light up every call of that person.
      if (!urlCallId && urlProspectId) setHighlightedProspectId(urlProspectId);
      if (autoDrawer) {
        setSelectedCallId(urlCallId);
        setSelectedProspectId(urlProspectId || (urlCallId ? `temp_${urlCallId}` : null));
        setIsDrawerOpen(true);
      }
    }
  }, [urlCallId, urlProspectId, autoDrawer]);

  // Bring the highlighted row into view once it is in the table, then let the highlight fade after about 2 seconds.
  const highlightTargetId = highlightedCallId || highlightedProspectId;
  const highlightRowLoaded = Boolean(
    highlightTargetId && leads.some((l) => (highlightedCallId ? l.last_call_id === highlightedCallId : l.prospect_id === highlightedProspectId))
  );
  useEffect(() => {
    if (!highlightTargetId || !highlightRowLoaded) return;
    const scrollTimer = setTimeout(() => {
      document.getElementById(`lead-row-${highlightTargetId}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
    }, 150);
    const fadeTimer = setTimeout(() => {
      setHighlightedCallId(null);
      setHighlightedProspectId(null);
    }, 2200);
    return () => {
      clearTimeout(scrollTimer);
      clearTimeout(fadeTimer);
    };
  }, [highlightTargetId, highlightRowLoaded]);

  // Modal States
  const [isExecutiveReportOpen, setIsExecutiveReportOpen] = useState<boolean>(false);
  const [isRuleEditorOpen, setIsRuleEditorOpen] = useState<boolean>(false);
  const [qualificationRules, setQualificationRules] = useState<any | null>(null);

  // Real-time WebSocket connection
  const wsRef = useRef<WebSocket | null>(null);
  const [isWsConnected, setIsWsConnected] = useState<boolean>(false);


  // -------------------------------------------------------------
  // Data Fetching
  // -------------------------------------------------------------
  // -------------------------------------------------------------
  // Data Fetching Optimization: Tab-scoped & low query rate
  // -------------------------------------------------------------
  const loadSummary = useCallback(async () => {
    setIsLoadingSummary(true);
    try {
      const params = new URLSearchParams();
      params.set("date_range", filters.dateRange || "all");
      if (filters.customStart) params.set("custom_start", filters.customStart);
      if (filters.customEnd) params.set("custom_end", filters.customEnd);
      if (filters.campaignId !== "all") params.set("campaign_id", filters.campaignId);
      if (filters.agentId !== "all") params.set("agent_id", filters.agentId);
      if (filters.calledBy !== "all") params.set("called_by", filters.calledBy);

      const queryStr = params.toString() ? `?${params.toString()}` : "";

      const k = (path: string) => `${cacheScope}:${path}`;
      const sumUrl = `/lead-intelligence/summary${queryStr}`;
      const cmpUrl = `/lead-intelligence/campaigns${queryStr}`;
      const agUrl = `/lead-intelligence/agents${queryStr}`;
      const usrUrl = `/lead-intelligence/users${queryStr}`;
      const rulesUrl = "/lead-intelligence/qualification-rules";
      // Show cached KPIs instantly on revisit; fresh data replaces them as soon as it arrives
      if (hasCached(k(sumUrl))) setIsLoadingSummary(false);

      await Promise.all([
        fetchWithCache<LeadKPISummary>(k(sumUrl), () => fetchApi<LeadKPISummary>(sumUrl).catch(() => null), (d) => setSummary(d)),
        fetchWithCache<CampaignLeadStat[]>(k(cmpUrl), () => fetchApi<CampaignLeadStat[]>(cmpUrl).catch(() => null), (d) => Array.isArray(d) && setCampaigns(d)),
        fetchWithCache<AgentLeadStat[]>(k(agUrl), () => fetchApi<AgentLeadStat[]>(agUrl).catch(() => null), (d) => Array.isArray(d) && setAgents(d)),
        fetchWithCache<UserLeadStat[]>(k(usrUrl), () => fetchApi<UserLeadStat[]>(usrUrl).catch(() => null), (d) => {
          if (!Array.isArray(d)) return;
          setUserStats(d);
          setKnownUsers((prev) => ({ ...prev, ...Object.fromEntries(d.map((u) => [u.user_id, u.user_name])) }));
        }),
        fetchWithCache<any>(k(rulesUrl), () => fetchApi<any>(rulesUrl).catch(() => null), (d) => setQualificationRules(d)),
      ]);
    } catch (err) {
      console.error("Failed to load lead summary:", err);
    } finally {
      setIsLoadingSummary(false);
    }
  }, [filters.dateRange, filters.customStart, filters.customEnd, filters.campaignId, filters.agentId, filters.calledBy, cacheScope]);

  const loadAnalyticsDetails = useCallback(async () => {
    setIsLoadingTrends(true);
    try {
      const params = new URLSearchParams();
      params.set("date_range", filters.dateRange || "all");
      if (filters.customStart) params.set("custom_start", filters.customStart);
      if (filters.customEnd) params.set("custom_end", filters.customEnd);
      if (filters.campaignId !== "all") params.set("campaign_id", filters.campaignId);
      if (filters.agentId !== "all") params.set("agent_id", filters.agentId);
      if (filters.calledBy !== "all") params.set("called_by", filters.calledBy);

      const queryStr = params.toString() ? `?${params.toString()}` : "";

      const trendParams = new URLSearchParams(params);
      trendParams.set("metric", trendMetric);
      const distUrl = `/lead-intelligence/distribution${queryStr}`;
      const trendUrl = `/lead-intelligence/trends?${trendParams.toString()}`;
      if (hasCached(`${cacheScope}:${distUrl}`) && hasCached(`${cacheScope}:${trendUrl}`)) setIsLoadingTrends(false);

      await Promise.all([
        fetchWithCache<LeadOutcomeDistributionResponse>(`${cacheScope}:${distUrl}`, () => fetchApi<LeadOutcomeDistributionResponse>(distUrl).catch(() => null), (d) => setDistribution(d)),
        fetchWithCache<LeadTrendsResponse>(`${cacheScope}:${trendUrl}`, () => fetchApi<LeadTrendsResponse>(trendUrl).catch(() => null), (d) => setTrends(d)),
      ]);
    } catch (err) {
      console.error("Failed to load analytics details:", err);
    } finally {
      setIsLoadingTrends(false);
    }
  }, [filters.dateRange, filters.customStart, filters.customEnd, filters.campaignId, filters.agentId, filters.calledBy, trendMetric, cacheScope]);

  const loadLeads = useCallback(async () => {
    setIsLoadingLeads(true);
    try {
      const params = new URLSearchParams({
        page: leadsPage.toString(),
        page_size: leadsPageSize.toString(),
        sort_by: leadsSortBy,
        sort_order: leadsSortOrder,
      });

      if (filters.search.trim()) params.set("search", filters.search.trim());
      params.set("date_range", filters.dateRange || "all");
      if (filters.customStart) params.set("custom_start", filters.customStart);
      if (filters.customEnd) params.set("custom_end", filters.customEnd);
      if (filters.campaignId !== "all") params.set("campaign_id", filters.campaignId);
      if (filters.outcome !== "all") params.set("outcome", filters.outcome);
      if (filters.interestLevel !== "all") params.set("interest_level", filters.interestLevel);
      if (filters.agentId !== "all") params.set("agent_id", filters.agentId);
      if (filters.calledBy !== "all") params.set("called_by", filters.calledBy);
      if (filters.prospectStatus !== "all") params.set("prospect_status", filters.prospectStatus);
      if (filters.followUp !== "all") params.set("follow_up", filters.followUp);
      if (filters.selectedTiers && filters.selectedTiers.length > 0) {
        params.set("qualification_tiers", filters.selectedTiers.join(","));
      }

      if (filters.scoreRange === "70_100" || filters.scoreRange === "81_100") {
        params.set("min_score", "70");
        params.set("max_score", "100");
      } else if (filters.scoreRange === "40_69" || filters.scoreRange === "61_80") {
        params.set("min_score", "40");
        params.set("max_score", "69");
      } else if (filters.scoreRange === "0_39" || filters.scoreRange === "0_30" || filters.scoreRange === "31_60") {
        params.set("min_score", "0");
        params.set("max_score", "39");
      }

      // only_high_value is only enforced if the user is explicitly on the "interested" tab and hasn't selected another outcome
      const isOnlyHighValue = activeTab === "interested" && filters.outcome === "all";
      params.set("only_high_value", isOnlyHighValue ? "true" : "false");
      params.set("group_by", leadsGroupBy);

      const leadsUrl = `/lead-intelligence/leads?${params.toString()}`;
      const leadsKey = `${cacheScope}:${leadsUrl}`;
      if (hasCached(leadsKey)) setIsLoadingLeads(false);
      await fetchWithCache<LeadListPaginationResponse>(
        leadsKey,
        () => fetchApi<LeadListPaginationResponse>(leadsUrl).catch(() => null),
        (res) => {
          const items = res.items || [];
          setLeads(items);
          setLeadsTotal(res.total || 0);
          setLeadsTotalPages(res.total_pages || 1);

          // If arriving via urlCallId, resolve the real prospect_id from matching lead item
          if (urlCallId) {
            const matched = items.find((l) => l.last_call_id === urlCallId);
            if (matched && autoDrawer) {
              setSelectedProspectId(matched.prospect_id);
            }
          }
        }
      );
    } catch (err) {
      console.error("Failed to load leads list:", err);
    } finally {
      setIsLoadingLeads(false);
    }
  }, [
    leadsPage,
    leadsPageSize,
    leadsSortBy,
    leadsSortOrder,
    filters.search,
    filters.dateRange,
    filters.customStart,
    filters.customEnd,
    filters.campaignId,
    filters.outcome,
    filters.interestLevel,
    filters.scoreRange,
    filters.agentId,
    filters.calledBy,
    filters.prospectStatus,
    filters.followUp,
    filters.selectedTiers,
    activeTab,
    leadsGroupBy,
    cacheScope,
    urlCallId,
    autoDrawer,
  ]);

  const loadCallbacks = useCallback(async () => {
    setIsLoadingCallbacks(true);
    try {
      const params = new URLSearchParams({
        page: callbacksPage.toString(),
        page_size: "20",
      });
      if (filters.search.trim()) params.set("search", filters.search.trim());
      if (filters.campaignId !== "all") params.set("campaign_id", filters.campaignId);

      const cbUrl = `/lead-intelligence/callbacks?${params.toString()}`;
      const cbKey = `${cacheScope}:${cbUrl}`;
      if (hasCached(cbKey)) setIsLoadingCallbacks(false);
      await fetchWithCache<CallbackListPaginationResponse>(
        cbKey,
        () => fetchApi<CallbackListPaginationResponse>(cbUrl).catch(() => null),
        (res) => {
          setCallbacks(res.items || []);
          setCallbacksTotal(res.total || 0);
          setCallbacksTotalPages(res.total_pages || 1);
        }
      );
    } catch (err) {
      console.error("Failed to load callbacks:", err);
    } finally {
      setIsLoadingCallbacks(false);
    }
  }, [callbacksPage, filters.search, filters.campaignId, cacheScope]);

  // Initial and reactive load: Summary is always loaded
  useEffect(() => {
    loadSummary();
  }, [loadSummary]);

  // Load Leads when on 'all_leads' or 'interested' tab
  useEffect(() => {
    if (activeTab === "all_leads" || activeTab === "interested") {
      loadLeads();
    }
  }, [activeTab, loadLeads]);

  // Load Analytics only when on 'analytics' tab
  useEffect(() => {
    if (activeTab === "analytics") {
      loadAnalyticsDetails();
    }
  }, [activeTab, loadAnalyticsDetails]);

  // Load Callbacks only when on 'callbacks' tab
  useEffect(() => {
    if (activeTab === "callbacks") {
      loadCallbacks();
    }
  }, [activeTab, loadCallbacks]);

  const handleManualRefresh = async () => {
    setIsRefreshing(true);
    try {
      clearSwrCache(cacheScope);
      invalidateApiCache("/lead-intelligence");
      const promises: Promise<any>[] = [loadSummary()];
      if (activeTab === "all_leads" || activeTab === "interested") promises.push(loadLeads());
      if (activeTab === "analytics") promises.push(loadAnalyticsDetails());
      if (activeTab === "callbacks") promises.push(loadCallbacks());
      await Promise.all(promises);
      toast.success("Lead intelligence synchronized.");
    } finally {
      setIsRefreshing(false);
    }
  };

  // -------------------------------------------------------------
  // Real-Time WebSocket Telemetry
  // -------------------------------------------------------------
  useEffect(() => {
    if (!user) return;
    const orgId = user.organization_id || "default";
    const rawApiBase = import.meta.env.VITE_API_BASE_URL || `http://${window.location.hostname}:8000/api/v1`;
    const wsUrl = rawApiBase.replace(/^http/, "ws").replace(/\/api\/v1\/?$/, "") + `/api/v1/voice/telemetry/org_${orgId}`;

    let socket: WebSocket | null = null;

    try {
      socket = new WebSocket(wsUrl);
    authenticateSocket(socket);
      wsRef.current = socket;

      socket.onopen = () => {
        setIsWsConnected(true);
      };

      socket.onmessage = (event) => {
        try {
          const data: VoiceTelemetryEvent = JSON.parse(event.data);
          if (data.event_type === "CallEnded" || data.event_type === "LeadIntelligenceUpdated") {
            const outcome = data.payload?.business_outcome || data.payload?.outcome || "";
            const leadScore = data.payload?.lead_score || 0;
            const prospectName = data.payload?.prospect_name || data.payload?.customer_name || "A prospective lead";
            const campaignName = data.payload?.campaign_name || "an active campaign";

            // If valuable outcome, notify user
            if (
              outcome.toLowerCase().includes("interested") ||
              outcome.toLowerCase().includes("callback") ||
              outcome.toLowerCase().includes("qualified") ||
              leadScore >= 70
            ) {
              toast.success(`New Lead Detected: ${prospectName}`, {
                description: `${outcome} from ${campaignName} (Lead Score: ${leadScore}/100)`,
                action: {
                  label: "View Lead",
                  onClick: () => {
                    // A call placed from the dialer has no prospect record: the call id opens it just the same
                    const target = data.payload?.prospect_id || data.payload?.call_id;
                    if (target) {
                      setSelectedProspectId(target);
                      setSelectedCallId(data.payload?.call_id || null);
                      setIsDrawerOpen(true);
                    }
                  },
                },
              });
            }

            // Silently refresh data
            loadSummary();
            if (activeTab === "analytics") loadAnalyticsDetails();
            loadLeads();
            if (activeTab === "callbacks") loadCallbacks();
            if (activeTab === "calendar") setCalendarRefreshKey((k) => k + 1);
          }
        } catch (e) {
          console.error("Error parsing telemetry event:", e);
        }
      };

      socket.onclose = () => {
        setIsWsConnected(false);
      };

      socket.onerror = () => {
        setIsWsConnected(false);
      };
    } catch (err) {
      console.warn("WebSocket could not connect:", err);
    }

    return () => {
      if (socket) {
        socket.close();
      }
    };
  }, [user, loadSummary, loadAnalyticsDetails, loadLeads, loadCallbacks, activeTab]);

  // -------------------------------------------------------------
  // Filter Handlers
  // -------------------------------------------------------------
  const handleFilterChange = (newPartial: Partial<LeadFilterState>) => {
    setFilters((prev) => ({ ...prev, ...newPartial }));
    setLeadsPage(1);
    setCallbacksPage(1);
  };

  const handleResetFilters = () => {
    setFilters(INITIAL_FILTERS);
    setLeadsPage(1);
    setCallbacksPage(1);
  };

  const handleSelectOutcomeFilter = (outcome: string) => {
    handleFilterChange({ outcome });
    if (outcome === "Interested") {
      setActiveTab("interested");
    } else {
      setActiveTab("all_leads");
    }
  };

  const handleSelectCampaign = (campaignId: string) => {
    handleFilterChange({ campaignId });
    if (activeTab !== "all_leads" && activeTab !== "interested") {
      setActiveTab("all_leads");
    }
  };

  const handleSelectUser = (calledBy: string) => {
    handleFilterChange({ calledBy });
    if (activeTab !== "all_leads" && activeTab !== "interested") {
      setActiveTab("all_leads");
    }
  };

  const handleSelectAgent = (agentId: string) => {
    handleFilterChange({ agentId });
    if (activeTab !== "all_leads" && activeTab !== "interested") {
      setActiveTab("all_leads");
    }
  };

  // -------------------------------------------------------------
  // Export CSV
  // -------------------------------------------------------------
  const handleExportCsv = async () => {
    setIsExporting(true);
    try {
      const params = new URLSearchParams();
      if (filters.search.trim()) params.set("search", filters.search.trim());
      if (filters.dateRange !== "all") params.set("date_range", filters.dateRange);
      if (filters.customStart) params.set("custom_start", filters.customStart);
      if (filters.customEnd) params.set("custom_end", filters.customEnd);
      if (filters.campaignId !== "all") params.set("campaign_id", filters.campaignId);
      if (filters.outcome !== "all") params.set("outcome", filters.outcome);
      if (filters.interestLevel !== "all") params.set("interest_level", filters.interestLevel);
      if (filters.agentId !== "all") params.set("agent_id", filters.agentId);
      if (filters.calledBy !== "all") params.set("called_by", filters.calledBy);
      if (filters.prospectStatus !== "all") params.set("prospect_status", filters.prospectStatus);
      if (filters.followUp !== "all") params.set("follow_up", filters.followUp);
      if (filters.selectedTiers && filters.selectedTiers.length > 0) {
        params.set("qualification_tiers", filters.selectedTiers.join(","));
      }
      if (filters.scoreRange === "70_100" || filters.scoreRange === "81_100") {
        params.set("min_score", "70");
        params.set("max_score", "100");
      } else if (filters.scoreRange === "40_69" || filters.scoreRange === "61_80") {
        params.set("min_score", "40");
        params.set("max_score", "69");
      } else if (filters.scoreRange === "0_39" || filters.scoreRange === "0_30" || filters.scoreRange === "31_60") {
        params.set("min_score", "0");
        params.set("max_score", "39");
      }

      const isOnlyHighValue = activeTab === "interested" && filters.outcome === "all";
      params.set("only_high_value", isOnlyHighValue ? "true" : "false");

      const resp = await fetch(`/api/v1/lead-intelligence/export?${params.toString()}`, {
        headers: getAuthHeaders(),
      });

      if (!resp.ok) throw new Error("Export failed");

      const blob = await resp.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `lead_intelligence_export_${new Date().toISOString().slice(0, 10)}.csv`;
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);

      toast.success("Lead intelligence exported to CSV.");
    } catch (err) {
      toast.error("Failed to export CSV.");
    } finally {
      setIsExporting(false);
    }
  };

  return (
    <div className="space-y-5 text-left animate-in fade-in-50 duration-200">
      {/* Top Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-[var(--color-border)]">
        <div>
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-[var(--color-primary)]/10 text-[var(--color-primary)] flex items-center justify-center">
              <Sparkles className="w-4 h-4" />
            </div>
            <div>
              <h1 className="text-lg sm:text-xl font-bold text-[var(--color-heading)] tracking-tight">
                Lead Intelligence
              </h1>
              <p className="text-xs text-[var(--color-muted)]">
                Organization-wide command center for interested prospects, callback requests, and AI conversation outcomes.
              </p>
            </div>
          </div>
        </div>

        {/* Status Indicators & Refresh */}
        <div className="flex items-center gap-2 self-start sm:self-auto">
          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[var(--color-surface)] border border-[var(--color-border)] text-[11px] text-[var(--color-muted)]">
            <Radio className={`w-3 h-3 ${isWsConnected ? "text-emerald-500 animate-pulse" : "text-[var(--color-muted)]"}`} />
            <span>{isWsConnected ? "Live Telemetry Active" : "Polling Sync"}</span>
          </div>

          <Button
            variant="outline"
            size="sm"
            onClick={handleManualRefresh}
            disabled={isRefreshing}
            leftIcon={<RefreshCw className={`w-3.5 h-3.5 ${isRefreshing ? "animate-spin" : ""}`} />}
            className="cursor-pointer font-medium"
          >
            Refresh
          </Button>
        </div>
      </div>

      {/* TOP KPI SECTION (Always visible) */}
      <LeadKpiSection
        summary={summary}
        isLoading={isLoadingSummary}
        selectedOutcomeFilter={filters.outcome}
        onSelectOutcomeFilter={handleSelectOutcomeFilter}
      />

      {/* Navigation View Tabs */}
      <div className="flex items-center justify-between gap-2 border-b border-[var(--color-border)] pt-1">
        <div className="flex items-center gap-1 overflow-x-auto scrollbar-none">
          <button
            onClick={() => {
              setActiveTab("all_leads");
              handleFilterChange({ outcome: "all" });
            }}
            className={`py-2 px-3.5 text-xs font-semibold border-b-2 transition-all cursor-pointer flex items-center gap-1.5 whitespace-nowrap ${
              activeTab === "all_leads"
                ? "border-[var(--color-primary)] text-[var(--color-primary)]"
                : "border-transparent text-[var(--color-muted)] hover:text-[var(--color-text)]"
            }`}
          >
            <Users className="w-3.5 h-3.5" />
            <span>All Leads ({summary && summary.total_leads > 0 ? summary.total_leads : leadsTotal})</span>
          </button>

          <button
            onClick={() => {
              setActiveTab("interested");
              handleFilterChange({ outcome: "Interested" });
            }}
            className={`py-2 px-3.5 text-xs font-semibold border-b-2 transition-all cursor-pointer flex items-center gap-1.5 whitespace-nowrap ${
              activeTab === "interested"
                ? "border-[var(--color-primary)] text-[var(--color-primary)]"
                : "border-transparent text-[var(--color-muted)] hover:text-[var(--color-text)]"
            }`}
          >
            <Sparkles className="w-3.5 h-3.5" />
            <span>Interested Leads ({summary?.interested ?? 0})</span>
          </button>

          <button
            onClick={() => {
              setActiveTab("callbacks");
              handleFilterChange({ outcome: "Callback Requested" });
            }}
            className={`py-2 px-3.5 text-xs font-semibold border-b-2 transition-all cursor-pointer flex items-center gap-1.5 whitespace-nowrap ${
              activeTab === "callbacks"
                ? "border-[var(--color-primary)] text-[var(--color-primary)]"
                : "border-transparent text-[var(--color-muted)] hover:text-[var(--color-text)]"
            }`}
          >
            <PhoneForwarded className="w-3.5 h-3.5" />
            <span>Callback Requests ({summary?.callback_requested || 0})</span>
          </button>

          <button
            onClick={() => {
              setActiveTab("calendar");
              handleFilterChange({ outcome: "all" });
            }}
            className={`py-2 px-3.5 text-xs font-semibold border-b-2 transition-all cursor-pointer flex items-center gap-1.5 whitespace-nowrap ${
              activeTab === "calendar"
                ? "border-[var(--color-primary)] text-[var(--color-primary)]"
                : "border-transparent text-[var(--color-muted)] hover:text-[var(--color-text)]"
            }`}
          >
            <CalendarDays className="w-3.5 h-3.5" />
            <span>Calendar</span>
          </button>

          <button
            onClick={() => {
              setActiveTab("analytics");
              handleFilterChange({ outcome: "all" });
            }}
            className={`py-2 px-3.5 text-xs font-semibold border-b-2 transition-all cursor-pointer flex items-center gap-1.5 whitespace-nowrap ${
              activeTab === "analytics"
                ? "border-[var(--color-primary)] text-[var(--color-primary)]"
                : "border-transparent text-[var(--color-muted)] hover:text-[var(--color-text)]"
            }`}
          >
            <BarChart3 className="w-3.5 h-3.5" />
            <span>Campaign Analytics &amp; Trends</span>
          </button>

        </div>
      </div>

      {/* TAB 1 & TAB 2: LEADS (ALL LEADS & INTERESTED LEADS) */}
      {(activeTab === "all_leads" || activeTab === "interested") && (
        <div className="space-y-4">
          {/* Filter Bar */}
          <LeadFilterBar
            filters={filters}
            onFilterChange={handleFilterChange}
            onResetFilters={handleResetFilters}
            campaigns={campaigns}
            agents={agents}
            users={userFilterOptions}
            qualificationTiers={qualificationRules?.qualification_tiers || []}
            onExportCsv={handleExportCsv}
            isExporting={isExporting}
            onOpenExecutiveReport={() => setIsExecutiveReportOpen(true)}
            onOpenRuleEditor={() => setIsRuleEditorOpen(true)}
          />


          <div className="flex items-center justify-between gap-3 flex-wrap text-xs text-[var(--color-muted)]">
            <span>
              {leadsGroupBy === "call"
                ? "Every call is listed with its agent, score and transcript."
                : "One row per person, showing their latest call (a booked call stays on top)."}
            </span>
            <div className="inline-flex rounded-md border border-[var(--color-border)] overflow-hidden">
              {([["call", "Every call"], ["contact", "One row per person"]] as const).map(([value, label]) => (
                <button
                  key={value}
                  onClick={() => { setLeadsGroupBy(value); setLeadsPage(1); }}
                  className={`px-3 py-1.5 font-semibold cursor-pointer transition-colors ${
                    leadsGroupBy === value
                      ? "bg-[var(--color-primary)] text-white"
                      : "bg-[var(--color-surface)] text-[var(--color-muted)] hover:text-[var(--color-text)]"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          {/* Main Lead Table */}
          <LeadTable
            leads={leads}
            total={leadsTotal}
            page={leadsPage}
            pageSize={leadsPageSize}
            totalPages={leadsTotalPages}
            isLoading={isLoadingLeads}
            sortBy={leadsSortBy}
            sortOrder={leadsSortOrder}
            highlightedCallId={highlightedCallId}
            highlightedProspectId={highlightedProspectId}
            onSortChange={(field) => {
              if (leadsSortBy === field) {
                setLeadsSortOrder(leadsSortOrder === "desc" ? "asc" : "desc");
              } else {
                setLeadsSortBy(field);
                setLeadsSortOrder("desc");
              }
            }}
            onPageChange={(p) => setLeadsPage(p)}
            onSelectLead={(lead) => {
              setSelectedProspectId(lead.prospect_id);
              setSelectedCallId(lead.last_call_id || null);
              setIsDrawerOpen(true);
            }}
            onResetFilters={handleResetFilters}
            qualificationThreshold={qualificationRules?.qualification_threshold ?? 70}
            warmThreshold={qualificationRules?.warm_threshold ?? 40}
          />
        </div>
      )}

      {/* TAB 2: CALLBACK REQUESTS */}
      {activeTab === "callbacks" && (
        <div className="space-y-4">
          <CallbackRequestsView
            callbacks={callbacks}
            total={callbacksTotal}
            page={callbacksPage}
            pageSize={20}
            totalPages={callbacksTotalPages}
            isLoading={isLoadingCallbacks}
            onPageChange={(p) => setCallbacksPage(p)}
            onSelectProspect={(pid, callId) => {
              setSelectedProspectId(pid);
              setSelectedCallId(callId || null);
              setIsDrawerOpen(true);
            }}
          />
        </div>
      )}

      {/* CALENDAR: meetings and agreed call-backs captured from calls */}
      {activeTab === "calendar" && (
        <CalendarView
          campaigns={campaigns}
          agents={agents}
          refreshKey={calendarRefreshKey}
          onSelectProspect={(pid, callId) => {
            setSelectedProspectId(pid);
            setSelectedCallId(callId || null);
            setIsDrawerOpen(true);
          }}
        />
      )}

      {/* TAB 3: ANALYTICS, CHARTS & CAMPAIGN PERFORMANCE */}
      {activeTab === "analytics" && (
        <div className="space-y-5">
          {/* Main Lead Trends Chart */}
          <LeadTrendsChart
            trends={trends}
            isLoading={isLoadingTrends}
            activeMetric={trendMetric}
            onMetricChange={(m) => setTrendMetric(m)}
          />

          {/* Two-Column Analytics: Outcome Distribution & AI Agent Performance */}
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
            <LeadOutcomeDistribution
              data={distribution}
              isLoading={isLoadingSummary}
              selectedOutcomeFilter={filters.outcome}
              onSelectOutcomeFilter={handleSelectOutcomeFilter}
            />

            <AgentPerformanceSection
              agents={agents}
              isLoading={isLoadingSummary}
              selectedAgentId={filters.agentId}
              onSelectAgent={handleSelectAgent}
            />
          </div>

          {/* Leads by Campaign Performance Section */}
          <CampaignPerformanceSection
            campaigns={campaigns}
            isLoading={isLoadingSummary}
            selectedCampaignId={filters.campaignId}
            onSelectCampaign={handleSelectCampaign}
          />

          {/* Calls by User: how many calls each person in the organization made */}
          <UserPerformanceSection
            users={userStats}
            isLoading={isLoadingSummary}
            selectedUserId={filters.calledBy}
            onSelectUser={handleSelectUser}
          />
        </div>
      )}


      {/* Lead Detail Drawer Modal */}
      <LeadDetailDrawer
        prospectId={selectedProspectId}
        callId={selectedCallId}
        isOpen={isDrawerOpen}
        onClose={() => {
          setIsDrawerOpen(false);
          setSelectedProspectId(null);
          setSelectedCallId(null);
        }}
        onLeadUpdated={() => {
          loadSummary();
          if (activeTab === "analytics") loadAnalyticsDetails();
          loadLeads();
          if (activeTab === "callbacks") loadCallbacks();
        }}
      />

      {/* Executive Report Export Modal (PDF / Excel) */}
      <ExecutiveReportExportModal
        isOpen={isExecutiveReportOpen}
        onClose={() => setIsExecutiveReportOpen(false)}
        summary={summary}
        campaigns={campaigns}
        agents={agents}
        users={userFilterOptions}
        leads={leads}
        filters={filters}
        activeTab={activeTab}
        dateRangeLabel={summary?.period_label || filters.dateRange}
        qualificationTiers={qualificationRules?.qualification_tiers || []}
      />

      {/* Custom Lead Qualification Rule Editor Modal */}
      <LeadQualificationRuleEditorModal
        isOpen={isRuleEditorOpen}
        onClose={() => setIsRuleEditorOpen(false)}
        onRulesUpdated={() => {
          loadSummary();
          loadLeads();
        }}
      />
    </div>
  );
}

export default LeadIntelligenceView;
