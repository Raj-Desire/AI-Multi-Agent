import React, { useState } from "react";
import { CampaignLeadStat, AgentLeadStat, QualificationTier } from "../../types";
import {
  Search,
  X,
  Download,
  SlidersHorizontal,
  Sliders,
  FileSpreadsheet
} from "lucide-react";
import { Button } from "../ui/Button";
import { useAuth } from "../../context/AuthContext";
import { hasPermission } from "../../utils/permissions";

export interface UserFilterOption {
  user_id: string;
  user_name: string;
}

export interface LeadFilterState {
  search: string;
  dateRange: string;
  customStart: string;
  customEnd: string;
  campaignId: string;
  outcome: string;
  interestLevel: string;
  scoreRange: string;
  agentId: string;
  /** The user who placed the calls (user id), or "all" */
  calledBy: string;
  prospectStatus: string;
  followUp: string;
  selectedTiers?: string[]; // Array of selected tier names
}

interface LeadFilterBarProps {
  filters: LeadFilterState;
  onFilterChange: (newFilters: Partial<LeadFilterState>) => void;
  onResetFilters: () => void;
  campaigns: CampaignLeadStat[];
  agents: AgentLeadStat[];
  users: UserFilterOption[];
  qualificationTiers?: QualificationTier[];
  onExportCsv: () => void;
  isExporting: boolean;
  onOpenExecutiveReport?: () => void;
  onOpenRuleEditor?: () => void;
}

export function LeadFilterBar({
  filters,
  onFilterChange,
  onResetFilters,
  campaigns,
  agents,
  users,
  qualificationTiers,
  onExportCsv,
  isExporting,
  onOpenExecutiveReport,
  onOpenRuleEditor,
}: LeadFilterBarProps) {
  const { user, isAdmin } = useAuth();
  const canExport = hasPermission(user, "lead_intelligence", "export");

  const [showAdvanced, setShowAdvanced] = useState(false);
  const [localSearch, setLocalSearch] = useState(filters.search);

  // Synchronize local search if parent clears filter
  React.useEffect(() => {
    setLocalSearch(filters.search);
  }, [filters.search]);

  // Debounce search input by 300ms
  React.useEffect(() => {
    const handler = setTimeout(() => {
      if (localSearch !== filters.search) {
        onFilterChange({ search: localSearch });
      }
    }, 300);
    return () => clearTimeout(handler);
  }, [localSearch, filters.search, onFilterChange]);

  // Build active filter chips
  const activeChips: Array<{ id: string; label: string; onRemove: () => void }> = [];

  if (filters.search.trim()) {
    activeChips.push({
      id: "search",
      label: `Search: "${filters.search}"`,
      onRemove: () => onFilterChange({ search: "" }),
    });
  }
  if (filters.dateRange !== "all") {
    const dateLabels: Record<string, string> = {
      today: "Today",
      yesterday: "Yesterday",
      "7d": "Last 7 Days",
      "30d": "Last 30 Days",
      this_month: "This Month",
      previous_month: "Previous Month",
      custom: "Custom Date Range",
    };
    activeChips.push({
      id: "dateRange",
      label: dateLabels[filters.dateRange] || filters.dateRange,
      onRemove: () => onFilterChange({ dateRange: "all", customStart: "", customEnd: "" }),
    });
  }
  if (filters.campaignId !== "all" && filters.campaignId) {
    let cmpLabel = filters.campaignId;
    if (filters.campaignId === "ai_dialer") {
      cmpLabel = "AI Dialer";
    } else if (filters.campaignId === "all_campaigns") {
      cmpLabel = "All Campaigns (No Dialer)";
    } else {
      cmpLabel = campaigns.find((c) => c.campaign_id === filters.campaignId)?.campaign_name || filters.campaignId;
    }
    activeChips.push({
      id: "campaignId",
      label: `Campaign: ${cmpLabel}`,
      onRemove: () => onFilterChange({ campaignId: "all" }),
    });
  }
  if (filters.outcome !== "all" && filters.outcome) {
    activeChips.push({
      id: "outcome",
      label: `Outcome: ${filters.outcome}`,
      onRemove: () => onFilterChange({ outcome: "all" }),
    });
  }
  if (filters.interestLevel !== "all" && filters.interestLevel) {
    activeChips.push({
      id: "interestLevel",
      label: `Interest: ${filters.interestLevel}`,
      onRemove: () => onFilterChange({ interestLevel: "all" }),
    });
  }
  if (filters.scoreRange !== "all" && filters.scoreRange) {
    const scoreLabels: Record<string, string> = {
      "70_100": "Score 70–100 (High)",
      "40_69": "Score 40–69 (Moderate)",
      "0_39": "Score 0–39 (Low)",
    };
    activeChips.push({
      id: "scoreRange",
      label: scoreLabels[filters.scoreRange] || filters.scoreRange,
      onRemove: () => onFilterChange({ scoreRange: "all" }),
    });
  }
  if (filters.agentId !== "all" && filters.agentId) {
    const agName = agents.find((a) => a.agent_id === filters.agentId)?.agent_name || filters.agentId;
    activeChips.push({
      id: "agentId",
      label: `Agent: ${agName}`,
      onRemove: () => onFilterChange({ agentId: "all" }),
    });
  }
  if (filters.calledBy !== "all" && filters.calledBy) {
    const userName = users.find((u) => u.user_id === filters.calledBy)?.user_name || filters.calledBy;
    activeChips.push({
      id: "calledBy",
      label: `Called by: ${userName}`,
      onRemove: () => onFilterChange({ calledBy: "all" }),
    });
  }
  if (filters.prospectStatus !== "all" && filters.prospectStatus) {
    activeChips.push({
      id: "prospectStatus",
      label: `Status: ${filters.prospectStatus}`,
      onRemove: () => onFilterChange({ prospectStatus: "all" }),
    });
  }
  if (filters.followUp !== "all" && filters.followUp) {
    const fuLabels: Record<string, string> = {
      needs_follow_up: "Needs Follow-up",
      scheduled: "Call-back / Meeting Scheduled",
      none: "No Follow-up Needed",
    };
    activeChips.push({
      id: "followUp",
      label: fuLabels[filters.followUp] || filters.followUp,
      onRemove: () => onFilterChange({ followUp: "all" }),
    });
  }
  if (filters.selectedTiers && filters.selectedTiers.length > 0) {
    activeChips.push({
      id: "selectedTiers",
      label: `Tiers (${filters.selectedTiers.length}): ${filters.selectedTiers.join(", ")}`,
      onRemove: () => onFilterChange({ selectedTiers: [] }),
    });
  }

  return (
    <div className="space-y-2.5">
      {/* Outcome filtering lives in the cards and tabs above; this row only holds the report actions */}
      <div className="flex items-center justify-end gap-2 overflow-x-auto pb-1 scrollbar-thin">
        {/* Action Controls: Qualification Rules, Executive Summary Report, Export CSV */}
        <div className="shrink-0 flex items-center gap-2">
          {onOpenRuleEditor && isAdmin && (
            <Button
              variant="outline"
              size="sm"
              onClick={onOpenRuleEditor}
              leftIcon={<Sliders className="w-3.5 h-3.5 text-[var(--color-primary)]" />}
              className="cursor-pointer font-medium"
            >
              Qualification Rules
            </Button>
          )}

          {onOpenExecutiveReport && canExport && (
            <Button
              variant="outline"
              size="sm"
              onClick={onOpenExecutiveReport}
              leftIcon={<FileSpreadsheet className="w-3.5 h-3.5 text-emerald-500" />}
              className="cursor-pointer font-medium"
            >
              Executive Report (PDF/Excel)
            </Button>
          )}

          <Button
            variant="outline"
            size="sm"
            onClick={onExportCsv}
            disabled={isExporting || !canExport}
            title={canExport ? undefined : "Export is not enabled for your account"}
            leftIcon={<Download className="w-3.5 h-3.5" />}
            className="cursor-pointer font-medium"
          >
            {isExporting ? "Exporting..." : "Export CSV"}
          </Button>
        </div>
      </div>

      {/* Primary Filter Bar */}
      <div className="p-3 rounded-[var(--radius-main,0.5rem)] border border-[var(--color-border)] bg-[var(--color-surface)] shadow-2xs flex flex-wrap items-center justify-between gap-2.5">
        {/* Search Input */}
        <div className="relative flex-1 min-w-[220px] max-w-sm">
          <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-[var(--color-muted)]" />
          <input
            type="text"
            placeholder="Search prospect, company, phone, email..."
            value={localSearch}
            onChange={(e) => setLocalSearch(e.target.value)}
            className="w-full pl-9 pr-3 py-1.5 text-xs bg-[var(--color-background)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-text)] placeholder:text-[var(--color-muted)] focus:outline-none focus:ring-1 focus:ring-[var(--color-primary)]"
          />
          {localSearch && (
            <button
              onClick={() => {
                setLocalSearch("");
                onFilterChange({ search: "" });
              }}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[var(--color-muted)] hover:text-[var(--color-text)] cursor-pointer"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          )}
        </div>

        {/* Quick Dropdown Filters */}
        <div className="flex items-center gap-2 flex-wrap">
          {/* Date Range Dropdown */}
          <select
            value={filters.dateRange}
            onChange={(e) => onFilterChange({ dateRange: e.target.value })}
            className="px-2.5 py-1.5 text-xs bg-[var(--color-background)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-text)] font-medium focus:outline-none focus:ring-1 focus:ring-[var(--color-primary)] cursor-pointer"
          >
            <option value="all">Date: All Time</option>
            <option value="today">Date: Today</option>
            <option value="yesterday">Date: Yesterday</option>
            <option value="7d">Date: Last 7 Days</option>
            <option value="30d">Date: Last 30 Days</option>
            <option value="this_month">Date: This Month</option>
            <option value="previous_month">Date: Previous Month</option>
            <option value="custom">Date: Custom Range</option>
          </select>

          {/* Campaign Dropdown */}
          <select
            value={filters.campaignId}
            onChange={(e) => onFilterChange({ campaignId: e.target.value })}
            className="px-2.5 py-1.5 text-xs bg-[var(--color-background)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-text)] font-medium focus:outline-none focus:ring-1 focus:ring-[var(--color-primary)] cursor-pointer max-w-[180px] truncate"
          >
            <option value="all">Campaign: All</option>
            <option value="all_campaigns">Only Campaigns</option>
            <option value="ai_dialer">AI Dialer</option>
            {campaigns.map((cmp) => (
              <option key={cmp.campaign_id} value={cmp.campaign_id}>
                {cmp.campaign_name}
              </option>
            ))}
          </select>

          {/* Outcome & Lead Interest Dropdown */}
          <select
            value={filters.outcome}
            onChange={(e) => onFilterChange({ outcome: e.target.value, interestLevel: "all" })}
            className="px-2.5 py-1.5 text-xs bg-[var(--color-background)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-text)] font-medium focus:outline-none focus:ring-1 focus:ring-[var(--color-primary)] cursor-pointer"
          >
            <option value="all">Outcome: All</option>
            <option value="Interested">Interested (Hot)</option>
            <option value="Callback Requested">Callback Requested</option>
            <option value="Information Requested">Information Requested (Warm)</option>
            <option value="No Answer">No Answer (Cold)</option>
          </select>

          {/* Toggle More Filters */}
          <button
            type="button"
            onClick={() => setShowAdvanced(!showAdvanced)}
            className={`px-2.5 py-1.5 text-xs rounded-[var(--radius-main,0.375rem)] border flex items-center gap-1.5 transition-colors cursor-pointer ${
              showAdvanced
                ? "bg-[var(--color-primary)]/10 text-[var(--color-primary)] border-[var(--color-primary)]/30 font-semibold"
                : "bg-[var(--color-background)] border-[var(--color-border)] text-[var(--color-muted)] hover:text-[var(--color-text)]"
            }`}
          >
            <SlidersHorizontal className="w-3.5 h-3.5" />
            <span>{showAdvanced ? "Fewer Filters" : "More Filters"}</span>
          </button>
        </div>
      </div>

      {/* Collapsible Advanced Filters Bar */}
      {showAdvanced && (
        <div className="p-3.5 rounded-[var(--radius-main,0.5rem)] border border-[var(--color-border)] bg-[var(--color-surface)]/80 shadow-xs space-y-3 text-xs animate-in fade-in-50 duration-200">
          {/* Multi-Checkbox Qualification Parameter Tiers Filter */}
          {qualificationTiers && qualificationTiers.length > 0 && (
            <div className="p-2.5 rounded-md bg-[var(--color-background)] border border-[var(--color-border)] space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-bold text-[var(--color-heading)] flex items-center gap-1.5 uppercase tracking-wider">
                  <Sliders className="w-3.5 h-3.5 text-[var(--color-primary)]" />
                  Filter by Qualification Tiers (Multi-select)
                </span>
                {filters.selectedTiers && filters.selectedTiers.length > 0 && (
                  <button
                    type="button"
                    onClick={() => onFilterChange({ selectedTiers: [] })}
                    className="text-[11px] text-[var(--color-primary)] hover:underline cursor-pointer"
                  >
                    Clear Selected
                  </button>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {qualificationTiers.map((tier) => {
                  const isChecked = filters.selectedTiers?.includes(tier.name) ?? false;
                  return (
                    <label
                      key={tier.id}
                      className={`inline-flex items-center gap-2 px-2.5 py-1 rounded-md border text-xs cursor-pointer select-none transition-colors ${
                        isChecked
                          ? "bg-[var(--color-primary)]/10 text-[var(--color-primary)] border-[var(--color-primary)] font-semibold shadow-2xs"
                          : "bg-[var(--color-surface)] border-[var(--color-border)] text-[var(--color-text)] hover:border-[var(--color-border-hover,var(--color-border))]"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={isChecked}
                        onChange={(e) => {
                          const current = filters.selectedTiers || [];
                          const updated = e.target.checked
                            ? [...current, tier.name]
                            : current.filter((n) => n !== tier.name);
                          onFilterChange({ selectedTiers: updated });
                        }}
                        className="rounded text-[var(--color-primary)] focus:ring-0 cursor-pointer"
                      />
                      <span>{tier.name}</span>
                      <span className="text-[10px] opacity-70 font-mono">
                        {tier.is_fallback ? "< fallback" : `≥ ${tier.min_score}`}
                      </span>
                    </label>
                  );
                })}
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          {/* Lead Score Range */}
          <div>
            <label className="block text-[11px] font-semibold text-[var(--color-muted)] mb-1">
              Lead Score (0-100)
            </label>
            <select
              value={filters.scoreRange}
              onChange={(e) => onFilterChange({ scoreRange: e.target.value })}
              className="w-full px-2.5 py-1.5 text-xs bg-[var(--color-background)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-text)]"
            >
              <option value="all">All Scores</option>
              <option value="70_100">70–100 (High)</option>
              <option value="40_69">40–69 (Moderate)</option>
              <option value="0_39">0–39 (Low)</option>
            </select>
          </div>

          {/* AI Voice Agent */}
          <div>
            <label className="block text-[11px] font-semibold text-[var(--color-muted)] mb-1">
              AI Voice Agent
            </label>
            <select
              value={filters.agentId}
              onChange={(e) => onFilterChange({ agentId: e.target.value })}
              className="w-full px-2.5 py-1.5 text-xs bg-[var(--color-background)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-text)]"
            >
              <option value="all">All Agents</option>
              {/* Deduplicate agents by name defensively on frontend as well */}
              {Array.from(new Map(agents.map((ag) => [ag.agent_name.trim().toLowerCase(), ag])).values()).map((ag) => (
                <option key={ag.agent_id} value={ag.agent_id}>
                  {ag.agent_name}
                </option>
              ))}
            </select>
          </div>

          {/* Called by: the user of the organization who placed the calls (campaign calls count for the campaign's creator) */}
          <div>
            <label className="block text-[11px] font-semibold text-[var(--color-muted)] mb-1">
              Called by
            </label>
            <select
              value={filters.calledBy}
              onChange={(e) => onFilterChange({ calledBy: e.target.value })}
              className="w-full px-2.5 py-1.5 text-xs bg-[var(--color-background)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-text)]"
            >
              <option value="all">All Users</option>
              {users.map((u) => (
                <option key={u.user_id} value={u.user_id}>
                  {u.user_name}
                </option>
              ))}
            </select>
          </div>

          {/* Prospect CRM Status */}
          <div>
            <label className="block text-[11px] font-semibold text-[var(--color-muted)] mb-1">
              Prospect CRM Status
            </label>
            <select
              value={filters.prospectStatus}
              onChange={(e) => onFilterChange({ prospectStatus: e.target.value })}
              className="w-full px-2.5 py-1.5 text-xs bg-[var(--color-background)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-text)]"
            >
              <option value="all">All CRM Statuses</option>
              <option value="New">New</option>
              <option value="Contacted">Contacted</option>
              <option value="Connected">Connected</option>
              <option value="Interested">Interested</option>
              <option value="Callback Requested">Callback Requested</option>
              <option value="Qualified">Qualified</option>
              <option value="Converted">Converted</option>
              <option value="Not Interested">Not Interested</option>
              <option value="Do Not Contact">Do Not Call (DNC)</option>
              <option value="Invalid">Invalid Number</option>
            </select>
          </div>

          {/* Follow-up Action */}
          <div>
            <label className="block text-[11px] font-semibold text-[var(--color-muted)] mb-1">
              Follow-up Action
            </label>
            <select
              value={filters.followUp}
              onChange={(e) => onFilterChange({ followUp: e.target.value })}
              className="w-full px-2.5 py-1.5 text-xs bg-[var(--color-background)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-text)]"
            >
              <option value="all">All Follow-ups</option>
              <option value="needs_follow_up">Needs Follow-up (hot / warm, nothing booked)</option>
              <option value="scheduled">Scheduled (call-back or meeting booked)</option>
              <option value="none">No Follow-up Needed</option>
            </select>
          </div>

          {/* Custom Date Inputs if 'custom' dateRange is selected */}
          {filters.dateRange === "custom" && (
            <div className="sm:col-span-2 lg:col-span-4 grid grid-cols-1 sm:grid-cols-2 gap-3 pt-2 border-t border-[var(--color-border)]/60">
              <div>
                <label className="block text-[11px] font-semibold text-[var(--color-muted)] mb-1">
                  Start Date
                </label>
                <input
                  type="date"
                  value={filters.customStart}
                  onChange={(e) => onFilterChange({ customStart: e.target.value })}
                  className="w-full px-2.5 py-1.5 text-xs bg-[var(--color-background)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-text)]"
                />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-[var(--color-muted)] mb-1">
                  End Date
                </label>
                <input
                  type="date"
                  value={filters.customEnd}
                  onChange={(e) => onFilterChange({ customEnd: e.target.value })}
                  className="w-full px-2.5 py-1.5 text-xs bg-[var(--color-background)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-text)]"
                />
              </div>
            </div>
          )}
        </div>
      </div>
      )}

      {/* Active Filter Chips & Clear All */}
      {activeChips.length > 0 && (
        <div className="flex items-center gap-1.5 flex-wrap pt-0.5">
          <span className="text-[11px] text-[var(--color-muted)] mr-1">
            Active Filters ({activeChips.length}):
          </span>
          {activeChips.map((chip) => (
            <span
              key={chip.id}
              className="inline-flex items-center gap-1 text-[11px] font-medium px-2 py-0.5 rounded-full bg-[var(--color-primary)]/10 text-[var(--color-primary)] border border-[var(--color-primary)]/20"
            >
              <span>{chip.label}</span>
              <button
                type="button"
                onClick={chip.onRemove}
                className="hover:opacity-75 cursor-pointer ml-0.5"
              >
                <X className="w-3 h-3" />
              </button>
            </span>
          ))}

          <button
            type="button"
            onClick={onResetFilters}
            className="text-[11px] text-[var(--color-muted)] hover:text-rose-500 underline ml-2 cursor-pointer font-medium"
          >
            Clear all
          </button>
        </div>
      )}
    </div>
  );
}
