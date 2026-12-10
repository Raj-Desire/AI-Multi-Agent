import React from "react";
import { LeadListItem } from "../../types";
import {
  Bot,
  Sparkles,
  PhoneForwarded,
  HelpCircle,
  PhoneOff,
  ArrowUpDown,
  ArrowUp,
  ArrowDown,
  ChevronLeft,
  ChevronRight,
  Phone,
  ArrowRight
} from "lucide-react";
import { Button } from "../ui/Button";
import { Tooltip } from "../ui/Tooltip";

interface LeadTableProps {
  leads: LeadListItem[];
  total: number;
  page: number;
  pageSize: number;
  totalPages: number;
  isLoading: boolean;
  sortBy: string;
  sortOrder: "asc" | "desc";
  onSortChange: (field: string) => void;
  onPageChange: (newPage: number) => void;
  onSelectLead: (lead: LeadListItem) => void;
  onResetFilters: () => void;
  onQuickCall?: (phoneNumber: string) => void;
  qualificationThreshold?: number;
  warmThreshold?: number;
  highlightedCallId?: string | null;
  highlightedProspectId?: string | null;
}

export function LeadTable({
  leads,
  total,
  page,
  pageSize,
  totalPages,
  isLoading,
  sortBy,
  sortOrder,
  onSortChange,
  onPageChange,
  onSelectLead,
  onResetFilters,
  onQuickCall,
  qualificationThreshold = 70,
  warmThreshold = 40,
  highlightedCallId,
  highlightedProspectId,
}: LeadTableProps) {
  const getOutcomeBadge = (outcome: string) => {
    const o = outcome.toLowerCase();
    if (o.includes("callback")) {
      return (
        <span className="inline-flex items-center gap-1 text-[11px] font-semibold px-2 py-0.5 rounded-full bg-purple-500/10 text-purple-600 dark:text-purple-400 border border-purple-500/20">
          <PhoneForwarded className="w-3 h-3" />
          <span>Callback</span>
        </span>
      );
    }
    if (o.includes("transfer")) {
      return (
        <span className="inline-flex items-center gap-1 text-[11px] font-semibold px-2 py-0.5 rounded-full bg-[var(--color-primary-light)] text-[var(--color-primary)] border border-[var(--color-primary-ring)]">
          <PhoneForwarded className="w-3 h-3" />
          <span>Transferred to Specialist</span>
        </span>
      );
    }
    if (o.includes("information") || o.includes("detail") || o.includes("follow")) {
      return (
        <span className="inline-flex items-center gap-1 text-[11px] font-semibold px-2 py-0.5 rounded-full bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20">
          <HelpCircle className="w-3 h-3" />
          <span>Requested</span>
        </span>
      );
    }
    if (o.includes("interested") || o.includes("positive") || o.includes("warm") || o.includes("qualified") || o.includes("converted")) {
      return (
        <span className="inline-flex items-center gap-1 text-[11px] font-semibold px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20">
          <Sparkles className="w-3 h-3" />
          <span>Interested</span>
        </span>
      );
    }
    // All other outcomes go to No Answer
    return (
      <span className="inline-flex items-center gap-1 text-[11px] font-medium px-2 py-0.5 rounded-full bg-slate-500/10 text-slate-600 dark:text-slate-400 border border-slate-500/20">
        <PhoneOff className="w-3 h-3" />
        <span>No Answer</span>
      </span>
    );
  };


  const getTierColorClass = (colorName?: string) => {
    switch (colorName) {
      case "emerald":
        return { bar: "bg-emerald-500", text: "text-emerald-600 dark:text-emerald-400", bg: "bg-emerald-500/10", border: "border-emerald-500/20" };
      case "teal":
        return { bar: "bg-teal-500", text: "text-teal-600 dark:text-teal-400", bg: "bg-teal-500/10", border: "border-teal-500/20" };
      case "blue":
        return { bar: "bg-blue-500", text: "text-blue-600 dark:text-blue-400", bg: "bg-blue-500/10", border: "border-blue-500/20" };
      case "indigo":
        return { bar: "bg-indigo-500", text: "text-indigo-600 dark:text-indigo-400", bg: "bg-indigo-500/10", border: "border-indigo-500/20" };
      case "purple":
        return { bar: "bg-purple-500", text: "text-purple-600 dark:text-purple-400", bg: "bg-purple-500/10", border: "border-purple-500/20" };
      case "amber":
        return { bar: "bg-amber-500", text: "text-amber-600 dark:text-amber-400", bg: "bg-amber-500/10", border: "border-amber-500/20" };
      case "orange":
        return { bar: "bg-orange-500", text: "text-orange-600 dark:text-orange-400", bg: "bg-orange-500/10", border: "border-orange-500/20" };
      case "rose":
        return { bar: "bg-rose-500", text: "text-rose-600 dark:text-rose-400", bg: "bg-rose-500/10", border: "border-rose-500/20" };
      case "slate":
      default:
        return { bar: "bg-slate-500", text: "text-slate-600 dark:text-slate-400", bg: "bg-slate-500/10", border: "border-slate-500/20" };
    }
  };

  const getScoreMeter = (score: number, tierColor?: string | null) => {
    let color = "bg-rose-500";
    if (tierColor) {
      color = getTierColorClass(tierColor).bar;
    } else if (score >= qualificationThreshold) {
      color = "bg-emerald-500";
    } else if (score >= warmThreshold) {
      color = "bg-blue-500";
    } else if (score > 0) {
      color = "bg-amber-500";
    } else {
      color = "bg-[var(--color-border)]";
    }

    return (
      <div className="flex items-center gap-2">
        <div className="w-12 h-1.5 bg-[var(--color-border)] rounded-full overflow-hidden">
          <div
            style={{ width: `${Math.min(score, 100)}%` }}
            className={`h-full ${color} rounded-full`}
          />
        </div>
        <span className="font-mono font-bold text-xs text-[var(--color-heading)]">
          {score}
        </span>
      </div>
    );
  };

  const renderLastCallTime = (isoString?: string | null) => {
    if (!isoString) {
      return <span className="text-[var(--color-muted)] italic text-[11px]">—</span>;
    }
    try {
      const d = new Date(isoString);
      const datePart = d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
      const timePart = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

      return (
        <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-[var(--color-surface)] border border-[var(--color-border)]/70 text-[11px] shadow-2xs group-hover:border-[var(--color-border)] transition-colors">
          <span className="font-medium text-[var(--color-heading)]">{datePart}</span>
          <span className="text-[10px] text-[var(--color-muted)] font-mono">{timePart}</span>
        </span>
      );
    } catch {
      return <span className="text-[var(--color-muted)] text-[11px]">{isoString}</span>;
    }
  };

  // Booked meeting or call-back, shown in the time zone it was agreed in (the stored time is UTC)
  const formatMeeting = (lead: LeadListItem) => {
    if (!lead.meeting_at) return null;
    try {
      const d = new Date(lead.meeting_at);
      const zone = lead.meeting_timezone || undefined;
      const day = d.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short", timeZone: zone });
      const time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit", timeZone: zone, timeZoneName: "short" });
      return `${lead.meeting_type === "callback" ? "Call back" : "Meeting"} ${day}, ${time}`;
    } catch {
      return lead.meeting_at;
    }
  };

  return (
    <div className="rounded-[var(--radius-main,0.5rem)] border border-[var(--color-border)] bg-[var(--color-surface)] shadow-2xs overflow-hidden flex flex-col">
      {/* Table Top Header Info */}
      <div className="px-4 py-3 border-b border-[var(--color-border)] flex items-center justify-between gap-3 bg-[var(--color-surface)]">
        <div className="flex items-center gap-2">
          <span className="text-xs font-bold text-[var(--color-heading)]">
            Priority Leads
          </span>
          <span className="text-xs px-2 py-0.5 rounded-full bg-[var(--color-primary)]/10 text-[var(--color-primary)] font-semibold font-mono">
            {total} {total === 1 ? "Lead" : "Leads"}
          </span>
        </div>

        <div className="text-xs text-[var(--color-muted)]">
          Page {page} of {totalPages}
        </div>
      </div>

      {/* Main Table Content */}
      {isLoading ? (
        <div className="space-y-2 p-4">
          {[1, 2, 3, 4, 5].map((i) => (
            <div key={i} className="h-12 bg-[var(--color-border)]/40 rounded animate-pulse" />
          ))}
        </div>
      ) : leads.length === 0 ? (
        <div className="py-16 px-4 text-center flex flex-col items-center justify-center space-y-3">
          <div className="w-12 h-12 rounded-full bg-[var(--color-border)]/40 flex items-center justify-center text-[var(--color-muted)]">
            <Sparkles className="w-6 h-6" />
          </div>
          <div className="space-y-1 max-w-sm">
            <h4 className="text-sm font-bold text-[var(--color-heading)]">
              No matching campaign leads found
            </h4>
            <p className="text-xs text-[var(--color-muted)] leading-relaxed">
              Once AI voice agent campaigns generate prospective interest, callback requests, or information requests,
              they will be automatically organized here.
            </p>
          </div>
          <Button variant="outline" size="sm" onClick={onResetFilters} className="cursor-pointer">
            Reset Filters
          </Button>
        </div>
      ) : (
        <div className="overflow-x-auto scrollbar-thin">
          <table className="w-full text-xs text-left border-collapse">
            <thead>
              <tr className="border-b border-[var(--color-border)] text-[var(--color-muted)] font-semibold bg-[var(--color-background)]/60">
                <th
                  onClick={() => onSortChange("name")}
                  className="py-3 px-4 cursor-pointer hover:text-[var(--color-text)] transition-colors"
                >
                  <div className="flex items-center gap-1">
                    <span>Prospect</span>
                    {sortBy === "name" ? (sortOrder === "desc" ? <ArrowDown className="w-3 h-3 text-[var(--color-primary)]" aria-label="Sorted descending" /> : <ArrowUp className="w-3 h-3 text-[var(--color-primary)]" aria-label="Sorted ascending" />) : <ArrowUpDown className="w-3 h-3 opacity-60" />}
                  </div>
                </th>
                <th
                  onClick={() => onSortChange("campaign")}
                  className="py-3 px-3 cursor-pointer hover:text-[var(--color-text)] transition-colors"
                >
                  <div className="flex items-center gap-1">
                    <span>Campaign</span>
                    {sortBy === "campaign" ? (sortOrder === "desc" ? <ArrowDown className="w-3 h-3 text-[var(--color-primary)]" aria-label="Sorted descending" /> : <ArrowUp className="w-3 h-3 text-[var(--color-primary)]" aria-label="Sorted ascending" />) : <ArrowUpDown className="w-3 h-3 opacity-60" />}
                  </div>
                </th>
                <th
                  onClick={() => onSortChange("agent")}
                  className="py-3 px-3 cursor-pointer hover:text-[var(--color-text)] transition-colors"
                >
                  <div className="flex items-center gap-1">
                    <span>Agent</span>
                    {sortBy === "agent" ? (sortOrder === "desc" ? <ArrowDown className="w-3 h-3 text-[var(--color-primary)]" aria-label="Sorted descending" /> : <ArrowUp className="w-3 h-3 text-[var(--color-primary)]" aria-label="Sorted ascending" />) : <ArrowUpDown className="w-3 h-3 opacity-60" />}
                  </div>
                </th>
                <th
                  onClick={() => onSortChange("called_by")}
                  className="py-3 px-3 cursor-pointer hover:text-[var(--color-text)] transition-colors"
                >
                  <div className="flex items-center gap-1">
                    <span className="whitespace-nowrap">Called by</span>
                    {sortBy === "called_by" ? (sortOrder === "desc" ? <ArrowDown className="w-3 h-3 text-[var(--color-primary)]" aria-label="Sorted descending" /> : <ArrowUp className="w-3 h-3 text-[var(--color-primary)]" aria-label="Sorted ascending" />) : <ArrowUpDown className="w-3 h-3 opacity-60" />}
                  </div>
                </th>
                <th className="py-3 px-3">Outcome</th>
                <th className="py-3 px-3">Qualification Tier</th>
                <th
                  onClick={() => onSortChange("lead_score")}
                  className="py-3 px-3 cursor-pointer hover:text-[var(--color-text)] transition-colors"
                >
                  <div className="flex items-center gap-1">
                    <span>Score</span>
                    {sortBy === "lead_score" ? (sortOrder === "desc" ? <ArrowDown className="w-3 h-3 text-[var(--color-primary)]" aria-label="Sorted descending" /> : <ArrowUp className="w-3 h-3 text-[var(--color-primary)]" aria-label="Sorted ascending" />) : <ArrowUpDown className="w-3 h-3 opacity-60" />}
                  </div>
                </th>
                <th
                  onClick={() => onSortChange("last_call_at")}
                  className="py-3 px-3 cursor-pointer hover:text-[var(--color-text)] transition-colors"
                >
                  <div className="flex items-center gap-1">
                    <span>Last Call</span>
                    {sortBy === "last_call_at" ? (sortOrder === "desc" ? <ArrowDown className="w-3 h-3 text-[var(--color-primary)]" aria-label="Sorted descending" /> : <ArrowUp className="w-3 h-3 text-[var(--color-primary)]" aria-label="Sorted ascending" />) : <ArrowUpDown className="w-3 h-3 opacity-60" />}
                  </div>
                </th>
                <th className="py-3 px-3">Next Action</th>
                <th className="py-3 px-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--color-border)]/60">
              {leads.map((lead, idx) => {
                // Highlight exactly the one call that was asked for; the contact id is only a fallback when no call is given.
                const isHighlighted = highlightedCallId
                  ? lead.last_call_id === highlightedCallId
                  : Boolean(highlightedProspectId && lead.prospect_id === highlightedProspectId);
                return (
                  <tr
                    key={lead.last_call_id || lead.prospect_id}
                    id={`lead-row-${lead.last_call_id || lead.prospect_id}`}
                    onClick={() => onSelectLead(lead)}
                    style={{ animationDelay: `${Math.min(idx * 35, 350)}ms` }}
                    className={`animate-row-rise transition-[background-color,box-shadow] duration-500 ease-out cursor-pointer group ${
                      isHighlighted
                        ? "bg-[var(--color-primary)]/10 shadow-[inset_3px_0_0_var(--color-primary)]"
                        : "hover:bg-[var(--color-surface-hover,var(--color-border)/20)]"
                    }`}
                  >
                  {/* Prospect Name & Phone/Email */}
                  <td className="py-3 px-4">
                    <div className="space-y-0.5">
                      <div className="font-semibold text-[var(--color-heading)] text-xs flex items-center gap-1.5 group-hover:text-[var(--color-primary)] transition-colors">
                        <span>{lead.full_name}</span>
                      </div>
                      <div className="text-[11px] text-[var(--color-muted)] font-mono whitespace-nowrap">
                        {lead.phone_number}
                      </div>
                    </div>
                  </td>


                  {/* Campaign */}
                  <td className="py-3 px-3">
                    <span className="inline-block max-w-[150px] truncate text-xs text-[var(--color-text)] font-medium">
                      {lead.campaign_name && lead.campaign_name !== "Direct Inbound/Outbound" ? lead.campaign_name : "AI Dialer"}
                    </span>
                  </td>

                  {/* Agent */}
                  <td className="py-3 px-3">
                    <Tooltip
                      position="top"
                      maxWidth={260}
                      content={
                        <div className="space-y-0.5 text-left">
                          <span className="text-[10px] text-[var(--color-muted)] font-medium block">Voice Agent</span>
                          <span className="font-semibold text-xs text-[var(--color-heading)] block">
                            {lead.agent_name || "Voice Assistant"}
                          </span>
                        </div>
                      }
                    >
                      <span className="inline-flex items-center gap-1.5 text-xs text-[var(--color-heading)] font-medium cursor-help">
                        <span className="w-5 h-5 rounded-full bg-[var(--color-primary)]/10 text-[var(--color-primary)] flex items-center justify-center shrink-0">
                          <Bot className="w-3 h-3" />
                        </span>
                        <span className="truncate max-w-[190px]">
                          {lead.agent_name || "Voice Assistant"}
                        </span>
                      </span>
                    </Tooltip>
                  </td>

                  {/* Called by: the user of the organization who placed the call */}
                  <td className="py-3 px-3">
                    <span
                      className="inline-flex items-center gap-1.5 text-xs text-[var(--color-heading)] font-medium"
                      title={lead.called_by_name ? `Called by ${lead.called_by_name}` : undefined}
                    >
                      <span className="w-5 h-5 rounded-full bg-[var(--color-primary)]/10 text-[var(--color-primary)] flex items-center justify-center shrink-0 text-[10px] font-bold uppercase">
                        {(lead.called_by_name || "?").charAt(0)}
                      </span>
                      <span className="truncate max-w-[130px]">{lead.called_by_name || "Unknown user"}</span>
                    </span>
                  </td>

                  {/* Outcome */}
                  <td className="py-3 px-3">{getOutcomeBadge(lead.business_outcome)}</td>

                  {/* Qualification Parameter / Tier */}
                  <td className="py-3 px-3 whitespace-nowrap">
                    {lead.tier_label ? (
                      <span className={`inline-flex items-center gap-1.5 text-[11px] font-semibold px-2.5 py-1 rounded-full ${getTierColorClass(lead.tier_color || "").bg} ${getTierColorClass(lead.tier_color || "").text} border ${getTierColorClass(lead.tier_color || "").border} shadow-2xs`}>
                        <span className={`w-1.5 h-1.5 rounded-full ${getTierColorClass(lead.tier_color || "").bar}`} />
                        <span>{lead.tier_label}</span>
                      </span>
                    ) : lead.score_label ? (
                      <span className="inline-flex items-center gap-1 text-[11px] font-semibold px-2 py-0.5 rounded-full bg-slate-500/10 text-slate-600 dark:text-slate-400 border border-slate-500/20">
                        {lead.score_label}
                      </span>
                    ) : (
                      <span className="text-[11px] text-[var(--color-muted)] italic">—</span>
                    )}
                  </td>

                  {/* Lead Score */}
                  <td className="py-3 px-3">
                    {getScoreMeter(lead.lead_score, lead.tier_color)}
                  </td>

                  {/* Last Call */}
                  <td className="py-3 px-3 text-[var(--color-muted)] text-[11px] whitespace-nowrap">
                    {renderLastCallTime(lead.last_call_at)}
                  </td>

                  {/* Next Action */}
                  <td className="py-3 px-3">
                    {lead.next_action || lead.summary ? (
                      <Tooltip
                        position="top"
                        maxWidth={320}
                        content={
                          <div className="space-y-1.5 text-left">
                            <div className="font-semibold text-[var(--color-heading)] text-xs flex items-center gap-1">
                              <span>Next Action:</span>
                              <span className="font-normal text-[var(--color-text)]">
                                {lead.next_action || "Follow up with prospect"}
                              </span>
                            </div>
                            {lead.summary && (
                              <div className="pt-1 border-t border-[var(--color-border)]/60 text-[11px] text-[var(--color-muted)] leading-relaxed">
                                <span className="font-medium text-[var(--color-heading)] block mb-0.5">Call Summary:</span>
                                {lead.summary}
                              </div>
                            )}
                            {formatMeeting(lead) && (
                              <div className="pt-1 border-t border-[var(--color-border)]/60 text-[10px] text-[var(--color-primary)] font-medium">
                                {formatMeeting(lead)}
                              </div>
                            )}
                          </div>
                        }
                      >
                        <span className="block max-w-[240px] line-clamp-2 break-words text-xs font-medium text-[var(--color-heading)] cursor-help">
                          {lead.next_action || "Follow up with prospect"}
                        </span>
                      </Tooltip>
                    ) : (
                      <span className="inline-block max-w-[200px] truncate text-xs font-medium text-[var(--color-heading)]">
                        Follow up with prospect
                      </span>
                    )}
                    {formatMeeting(lead) && (
                      <span className="mt-1 flex w-fit items-center gap-1 rounded-full border border-[var(--color-border)] bg-[var(--color-background)] px-2 py-0.5 text-[11px] font-medium text-[var(--color-heading)] whitespace-nowrap">
                        {formatMeeting(lead)}
                      </span>
                    )}
                  </td>


                  {/* Quick Action Button */}
                  <td
                    className="py-3 px-3 text-right"
                    onClick={(e) => e.stopPropagation()}
                  >
                    <div className="flex items-center justify-end gap-1.5">
                      {onQuickCall && (
                        <button
                          type="button"
                          onClick={() => onQuickCall(lead.phone_number)}
                          className="p-1.5 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] text-[var(--color-muted)] hover:text-[var(--color-primary)] hover:border-[var(--color-primary)] bg-[var(--color-background)] transition-colors cursor-pointer"
                          title={`Call ${lead.full_name}`}
                        >
                          <Phone className="w-3.5 h-3.5" />
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => onSelectLead(lead)}
                        className="px-2.5 py-1 text-xs font-medium rounded-[var(--radius-main,0.375rem)] bg-[var(--color-primary)]/10 text-[var(--color-primary)] hover:bg-[var(--color-primary)]/20 transition-colors cursor-pointer flex items-center gap-1"
                      >
                        <span>View</span>
                        <ArrowRight className="w-3 h-3" />
                      </button>
                    </div>
                  </td>
                </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {/* Pagination Footer */}
      {totalPages > 1 && (
        <div className="px-4 py-3 border-t border-[var(--color-border)] flex items-center justify-between gap-2 bg-[var(--color-surface)] text-xs text-[var(--color-muted)]">
          <div>
            Showing {(page - 1) * pageSize + 1} to {Math.min(page * pageSize, total)} of {total} leads
          </div>

          <div className="flex items-center gap-1">
            <button
              onClick={() => onPageChange(page - 1)}
              disabled={page <= 1}
              className="p-1.5 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] disabled:opacity-40 disabled:cursor-not-allowed hover:bg-[var(--color-background)] cursor-pointer"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
            <span className="px-2 font-mono font-semibold text-[var(--color-heading)]">
              {page} / {totalPages}
            </span>
            <button
              onClick={() => onPageChange(page + 1)}
              disabled={page >= totalPages}
              className="p-1.5 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] disabled:opacity-40 disabled:cursor-not-allowed hover:bg-[var(--color-background)] cursor-pointer"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
