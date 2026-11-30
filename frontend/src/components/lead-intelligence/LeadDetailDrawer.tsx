import { TranscriptChat } from "../ui/TranscriptChat";
import { useState, useEffect } from "react";
import { createPortal } from "react-dom";
import { fetchApi } from "../../api-client";
import {
  LeadDetailResponse,
  LeadActionRequest
} from "../../types";
import {
  X,
  Sparkles,
  Phone,
  Building,
  CheckCircle2,
  HelpCircle,
  Shield,
  ArrowRight,
  Copy,
  Check,
  Save,
  Megaphone,
  History,
  MessageSquare,
  Search,
  ArrowLeft
} from "lucide-react";
import { Button } from "../ui/Button";
import { toast } from "sonner";

interface LeadDetailDrawerProps {
  prospectId: string | null;
  callId?: string | null;
  isOpen: boolean;
  onClose: () => void;
  onLeadUpdated?: () => void;
  onQuickCall?: (phoneNumber: string) => void;
}

export function LeadDetailDrawer({
  prospectId,
  callId,
  isOpen,
  onClose,
  onLeadUpdated,
  onQuickCall,
}: LeadDetailDrawerProps) {
  const [detail, setDetail] = useState<LeadDetailResponse | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [isSaving, setIsSaving] = useState<boolean>(false);
  const [copiedTranscript, setCopiedTranscript] = useState<boolean>(false);

  // Active sub-tab in drawer: "summary" | "transcript" | "history" | "actions"
  const [drawerTab, setDrawerTab] = useState<"summary" | "transcript" | "history" | "actions">("summary");
  const [historyPage, setHistoryPage] = useState<number>(1);
  const HISTORY_PAGE_SIZE = 20;

  // Follow-up Action Form State
  const [newStatus, setNewStatus] = useState<string>("");
  const [newNote, setNewNote] = useState<string>("");
  const [newCallbackDate, setNewCallbackDate] = useState<string>("");
  const [newTagInput, setNewTagInput] = useState<string>("");
  const [tagsList, setTagsList] = useState<string[]>([]);
  const [transcriptSearch, setTranscriptSearch] = useState<string>("");

  // Transcript chat panel: slides in from the right over the drawer and slides back out on close
  const [isChatOpen, setIsChatOpen] = useState<boolean>(false);
  const [isChatClosing, setIsChatClosing] = useState<boolean>(false);

  const openChat = () => {
    setIsChatClosing(false);
    setIsChatOpen(true);
  };
  const closeChat = () => {
    setIsChatClosing(true);
    setTimeout(() => {
      setIsChatOpen(false);
      setIsChatClosing(false);
      setTranscriptSearch("");
    }, 220);
  };

  useEffect(() => {
    setIsChatOpen(false);
    setIsChatClosing(false);
    if (isOpen && prospectId) {
      setHistoryPage(1);
      loadLeadDetail(prospectId, callId);
    } else {
      setDetail(null);
    }
  }, [isOpen, prospectId, callId]);

  // Score, summary and transcript belong to one call: pass its id so that exact call is shown
  const loadLeadDetail = async (id: string, forCallId?: string | null) => {
    setIsLoading(true);
    try {
      const query = forCallId ? `?call_id=${encodeURIComponent(forCallId)}` : "";
      const res = await fetchApi<LeadDetailResponse>(`/lead-intelligence/leads/${encodeURIComponent(id)}${query}`);
      if (res) {
        setDetail(res);
        setNewStatus(res.prospect?.status || "Interested");
        setTagsList(res.prospect?.tags || []);
        setNewCallbackDate(res.callback_datetime || "");
      }
    } catch (err) {
      toast.error("Failed to load lead intelligence details.");
    } finally {
      setIsLoading(false);
    }
  };

  const handleSaveActions = async () => {
    if (!prospectId) return;
    setIsSaving(true);
    try {
      const payload: LeadActionRequest = {
        status: newStatus,
        note: newNote.trim() || undefined,
        callback_datetime: newCallbackDate.trim() || undefined,
        tags: tagsList,
      };

      await fetchApi(`/lead-intelligence/leads/${prospectId}/action`, {
        method: "POST",
        body: JSON.stringify(payload),
      });

      toast.success("Lead follow-up action saved successfully!");
      setNewNote("");
      if (onLeadUpdated) onLeadUpdated();
      loadLeadDetail(prospectId, detail?.latest_call_id);
    } catch (err) {
      toast.error("Failed to update lead action.");
    } finally {
      setIsSaving(false);
    }
  };

  const handleCopyTranscript = () => {
    if (!detail?.transcript) return;
    const text = detail.transcript
      .map((t) => `${(t.role || "SPEAKER").toUpperCase()}: ${t.content || (t as any).text || ""}`)
      .join("\n\n");
    navigator.clipboard.writeText(text);
    setCopiedTranscript(true);
    toast.success("Full transcript copied to clipboard.");
    setTimeout(() => setCopiedTranscript(false), 2000);
  };

  const handleAddTag = () => {
    if (newTagInput.trim() && !tagsList.includes(newTagInput.trim())) {
      setTagsList([...tagsList, newTagInput.trim()]);
      setNewTagInput("");
    }
  };

  const handleRemoveTag = (tagToRemove: string) => {
    setTagsList(tagsList.filter((t) => t !== tagToRemove));
  };

  if (!isOpen) return null;

  const filteredTranscript = (detail?.transcript || []).filter((turn) => {
    if (!transcriptSearch.trim()) return true;
    const query = transcriptSearch.toLowerCase();
    const content = (turn.content || (turn as any).text || "").toLowerCase();
    return content.includes(query);
  });

  const drawerNode = (
    <div
      className="fixed inset-0 z-[100] flex justify-end bg-slate-900/50 backdrop-blur-xs animate-fade-in-soft cursor-pointer"
      onClick={onClose}
    >
      <div
        className="w-full max-w-2xl h-full bg-[var(--color-surface)] border-l border-t-0 border-[var(--color-border)] shadow-2xl flex flex-col justify-between overflow-hidden relative animate-slide-in-right text-left cursor-default"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Drawer Header Bar */}
        <div className="p-4 sm:p-5 border-t-0 border-b border-[var(--color-border)] bg-[var(--color-surface)] flex items-start justify-between gap-4 sticky top-0 z-10 shadow-none">
          <div className="space-y-1 min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <h2 className="text-base sm:text-lg font-bold text-[var(--color-heading)] truncate">
                {isLoading ? "Loading Lead..." : detail?.prospect?.full_name || "Lead Details"}
              </h2>
              {detail && (
                <span className="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20">
                  {detail.business_outcome}
                </span>
              )}
            </div>

            {detail && (
              <div className="flex items-center gap-3 text-xs text-[var(--color-muted)] flex-wrap">
                {detail.prospect?.company && (
                  <span className="flex items-center gap-1 font-medium text-[var(--color-text)]">
                    <Building className="w-3.5 h-3.5 text-[var(--color-muted)]" />
                    <span>{detail.prospect.company}</span>
                  </span>
                )}
                <span className="flex items-center gap-1 font-mono">
                  <Phone className="w-3.5 h-3.5 text-[var(--color-muted)]" />
                  <span>{detail.prospect?.phone_number}</span>
                </span>
                {detail.campaign_name && (
                  <span className="flex items-center gap-1 text-[var(--color-primary)] font-medium">
                    <Megaphone className="w-3.5 h-3.5" />
                    <span>{detail.campaign_name}</span>
                  </span>
                )}
              </div>
            )}

            {detail && (
              <div className="flex items-center gap-1.5 text-[11px] flex-wrap pt-1">
                {[
                  detail.call_source ? `Source: ${detail.call_source}` : null,
                  detail.agent_name ? `Agent: ${detail.agent_name}` : null,
                  detail.called_by_name ? `Called by: ${detail.called_by_name}` : null,
                  detail.latest_call_at ? new Date(detail.latest_call_at).toLocaleString() : null,
                  `Duration ${detail.call_duration ?? 0}s`,
                  detail.analytics_status === "pending" ? "Analysis in progress" : `Score ${detail.lead_score}/100`,
                  detail.meeting_at
                    ? `Meeting ${new Date(detail.meeting_at).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit", timeZone: detail.meeting_timezone || undefined, timeZoneName: "short" })}`
                    : null,
                ]
                  .filter(Boolean)
                  .map((chip) => (
                    <span key={chip as string} className="px-2 py-0.5 rounded-full border border-[var(--color-border)] bg-[var(--color-background)] text-[var(--color-text)]">
                      {chip}
                    </span>
                  ))}
              </div>
            )}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {detail?.prospect?.phone_number && onQuickCall && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => onQuickCall(detail.prospect.phone_number)}
                leftIcon={<Phone className="w-3.5 h-3.5 text-emerald-500" />}
                className="cursor-pointer"
              >
                Call
              </Button>
            )}
            <button
              onClick={onClose}
              className="p-1.5 rounded-[var(--radius-main,0.375rem)] text-[var(--color-muted)] hover:text-[var(--color-text)] hover:bg-[var(--color-border)]/40 transition-colors cursor-pointer"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Sub-Navigation Tabs */}
        <div className="flex border-b border-[var(--color-border)] px-4 sm:px-5 bg-[var(--color-background)]/50 text-xs font-medium gap-2 overflow-x-auto scrollbar-none">
          <button
            onClick={() => setDrawerTab("summary")}
            className={`py-2.5 px-3 border-b-2 font-semibold transition-colors cursor-pointer flex items-center gap-1.5 whitespace-nowrap ${
              drawerTab === "summary"
                ? "border-[var(--color-primary)] text-[var(--color-primary)]"
                : "border-transparent text-[var(--color-muted)] hover:text-[var(--color-text)]"
            }`}
          >
            <Sparkles className="w-3.5 h-3.5" />
            <span>AI Intelligence</span>
          </button>
          <button
            onClick={openChat}
            className={`py-2.5 px-3 border-b-2 font-semibold transition-colors cursor-pointer flex items-center gap-1.5 whitespace-nowrap ${
              isChatOpen
                ? "border-[var(--color-primary)] text-[var(--color-primary)]"
                : "border-transparent text-[var(--color-muted)] hover:text-[var(--color-text)]"
            }`}
          >
            <MessageSquare className="w-3.5 h-3.5" />
            <span>Full Transcript ({detail?.transcript?.length || 0})</span>
          </button>
          <button
            onClick={() => setDrawerTab("history")}
            className={`py-2.5 px-3 border-b-2 font-semibold transition-colors cursor-pointer flex items-center gap-1.5 whitespace-nowrap ${
              drawerTab === "history"
                ? "border-[var(--color-primary)] text-[var(--color-primary)]"
                : "border-transparent text-[var(--color-muted)] hover:text-[var(--color-text)]"
            }`}
          >
            <History className="w-3.5 h-3.5" />
            <span>Call History ({detail?.call_history?.length || 0})</span>
          </button>
          <button
            onClick={() => setDrawerTab("actions")}
            className={`py-2.5 px-3 border-b-2 font-semibold transition-colors cursor-pointer flex items-center gap-1.5 whitespace-nowrap ${
              drawerTab === "actions"
                ? "border-[var(--color-primary)] text-[var(--color-primary)]"
                : "border-transparent text-[var(--color-muted)] hover:text-[var(--color-text)]"
            }`}
          >
            <Save className="w-3.5 h-3.5" />
            <span>Follow-up Actions</span>
          </button>
        </div>

        {/* Drawer Scrollable Body */}
        <div className="flex-1 overflow-y-auto p-4 sm:p-6 space-y-6 scrollbar-thin">
          {isLoading ? (
            <div className="space-y-4 py-8">
              {[1, 2, 3, 4].map((i) => (
                <div key={i} className="h-20 bg-[var(--color-border)]/40 rounded animate-pulse" />
              ))}
            </div>
          ) : !detail ? (
            <div className="text-center py-12 text-xs text-[var(--color-muted)]">
              Lead information could not be retrieved.
            </div>
          ) : (
            <>
              {/* TAB 1: SUMMARY & AI INTELLIGENCE */}
              {drawerTab === "summary" && (
                <div className="space-y-5 text-xs">
                  {/* "Why is this lead highlighted" Section */}
                  {detail.highlight_reasons && detail.highlight_reasons.length > 0 && (
                    <div className="p-3.5 rounded-[var(--radius-main,0.5rem)] bg-[var(--color-primary)]/5 border border-[var(--color-primary)]/20 space-y-2">
                      <div className="flex items-center gap-1.5 font-bold text-xs text-[var(--color-heading)]">
                        <Sparkles className="w-4 h-4 text-[var(--color-primary)]" />
                        <span>Why this lead is highlighted</span>
                      </div>
                      <div className="space-y-1.5">
                        {detail.highlight_reasons.map((h, i) => (
                          <div key={i} className="flex items-start gap-2 text-xs text-[var(--color-text)]">
                            <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0 mt-0.5" />
                            <span>{h.text}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* AI Call Summary Card */}
                  <div className="p-4 rounded-[var(--radius-main,0.5rem)] border border-[var(--color-border)] bg-[var(--color-surface)] shadow-2xs space-y-3">
                    <div className="flex items-center justify-between pb-2 border-b border-[var(--color-border)]">
                      <span className="font-bold text-xs text-[var(--color-heading)]">
                        AI Call Analysis
                      </span>
                      <div className="flex items-center gap-2">
                        <span className="text-[11px] font-semibold text-[var(--color-muted)]">
                          Lead Viability Score:
                        </span>
                        <span className="font-mono font-bold text-xs px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
                          {detail.lead_score}/100{detail.tier_label ? ` · ${detail.tier_label}` : detail.score_label ? ` · ${detail.score_label}` : ""}
                        </span>
                      </div>
                    </div>

                    {detail.goal_status && (
                      <div className="flex items-start gap-2 text-[11px]">
                        <span
                          className={`shrink-0 px-2 py-0.5 rounded-full font-semibold border ${
                            detail.goal_status === "achieved"
                              ? "bg-emerald-500/10 text-emerald-600 border-emerald-500/20"
                              : detail.goal_status === "partial"
                                ? "bg-amber-500/10 text-amber-600 border-amber-500/20"
                                : "bg-slate-500/10 text-slate-600 border-slate-500/20"
                          }`}
                        >
                          {detail.goal_status === "achieved" ? "Goal reached" : detail.goal_status === "partial" ? "Goal partly reached" : "Goal not reached"}
                        </span>
                        {detail.goal_summary && <span className="text-[var(--color-muted)] leading-snug">{detail.goal_summary}</span>}
                      </div>
                    )}

                    <p className="text-xs text-[var(--color-text)] leading-relaxed italic bg-[var(--color-background)]/60 p-3 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)]/50">
                      "{detail.summary || "Conversation completed. Customer expressed interest in features and services."}"
                    </p>

                    <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5 pt-1 text-[11px]">
                      <div className="p-2 rounded bg-[var(--color-background)]/50 border border-[var(--color-border)]/40">
                        <div className="text-[10px] text-[var(--color-muted)]">Detected Intent</div>
                        <div className="font-semibold text-[var(--color-heading)] truncate mt-0.5">
                          {detail.intent || "Product Inquiry"}
                        </div>
                      </div>
                      <div className="p-2 rounded bg-[var(--color-background)]/50 border border-[var(--color-border)]/40">
                        <div className="text-[10px] text-[var(--color-muted)]">Customer Sentiment</div>
                        <div className="font-semibold text-emerald-600 dark:text-emerald-400 mt-0.5">
                          {detail.sentiment || "Positive"}
                        </div>
                      </div>
                      <div className="p-2 rounded bg-[var(--color-background)]/50 border border-[var(--color-border)]/40">
                        <div className="text-[10px] text-[var(--color-muted)]">AI Voice Agent</div>
                        <div className="font-semibold text-[var(--color-heading)] truncate mt-0.5">
                          {detail.agent_name || "AI Voice Assistant"}
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Details the agent captured on the call (e.g. date of birth and missing Grahas) */}
                  {detail.call_details && detail.call_details.length > 0 && (
                    <div className="p-4 rounded-[var(--radius-main,0.5rem)] border border-[var(--color-border)] bg-[var(--color-surface)] space-y-2">
                      <h4 className="font-bold text-xs text-[var(--color-heading)]">Details captured on the call</h4>
                      <dl className="space-y-2 text-xs">
                        {detail.call_details.map((item, i) => (
                          <div key={i} className="p-2 rounded bg-[var(--color-background)]/50 border border-[var(--color-border)]/40">
                            <dt className="text-[10px] text-[var(--color-muted)]">{item.label}</dt>
                            <dd className="font-semibold text-[var(--color-heading)] mt-0.5 break-words">{item.value}</dd>
                          </div>
                        ))}
                      </dl>
                    </div>
                  )}

                  {/* Key Requirements */}
                  {detail.key_requirements && detail.key_requirements.length > 0 && (
                    <div className="p-4 rounded-[var(--radius-main,0.5rem)] border border-[var(--color-border)] bg-[var(--color-surface)] space-y-2">
                      <h4 className="font-bold text-xs text-[var(--color-heading)] flex items-center gap-1.5">
                        <CheckCircle2 className="w-3.5 h-3.5 text-blue-500" />
                        <span>Key Requirements Identified</span>
                      </h4>
                      <ul className="list-disc list-inside space-y-1 text-xs text-[var(--color-text)] pl-1">
                        {detail.key_requirements.map((req, i) => (
                          <li key={i}>{req}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {/* Customer Questions */}
                  {detail.customer_questions && detail.customer_questions.length > 0 && (
                    <div className="p-4 rounded-[var(--radius-main,0.5rem)] border border-[var(--color-border)] bg-[var(--color-surface)] space-y-2">
                      <h4 className="font-bold text-xs text-[var(--color-heading)] flex items-center gap-1.5">
                        <HelpCircle className="w-3.5 h-3.5 text-purple-500" />
                        <span>Questions Asked by Customer</span>
                      </h4>
                      <ul className="list-disc list-inside space-y-1 text-xs text-[var(--color-text)] pl-1">
                        {detail.customer_questions.map((q, i) => (
                          <li key={i}>{q}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {/* Objections & Competitive Context */}
                  {detail.objections && detail.objections.length > 0 && (
                    <div className="p-4 rounded-[var(--radius-main,0.5rem)] border border-[var(--color-border)] bg-[var(--color-surface)] space-y-2">
                      <h4 className="font-bold text-xs text-[var(--color-heading)] flex items-center gap-1.5">
                        <Shield className="w-3.5 h-3.5 text-amber-500" />
                        <span>Objections / Competitive Discussion</span>
                      </h4>
                      <ul className="list-disc list-inside space-y-1 text-xs text-[var(--color-text)] pl-1">
                        {detail.objections.map((obj, i) => (
                          <li key={i}>{obj}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {/* Recommended Next Action Card */}
                  <div className="p-4 rounded-[var(--radius-main,0.5rem)] bg-gradient-to-br from-[var(--color-primary)]/10 to-[var(--color-primary)]/5 border border-[var(--color-primary)]/30 space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-xs text-[var(--color-heading)] flex items-center gap-1.5">
                        <ArrowRight className="w-4 h-4 text-[var(--color-primary)]" />
                        <span>Recommended Next Action</span>
                      </span>
                      {detail.callback_datetime && (
                        <span className="text-[11px] font-semibold text-purple-600 dark:text-purple-400 bg-purple-500/10 px-2 py-0.5 rounded-full border border-purple-500/20">
                          {detail.callback_datetime}
                        </span>
                      )}
                    </div>
                    <p className="text-xs font-semibold text-[var(--color-primary)]">
                      {detail.next_action || "Follow up with customer to confirm proposal."}
                    </p>
                  </div>
                </div>
              )}

              {/* TAB 3: CALL HISTORY */}
              {drawerTab === "history" && (
                <div className="space-y-3 text-xs">
                  <h4 className="font-bold text-xs text-[var(--color-heading)] pb-2 border-b border-[var(--color-border)]">
                    Past Interaction Timeline
                  </h4>

                  {detail.call_history.length === 0 ? (
                    <div className="text-center py-8 text-xs text-[var(--color-muted)]">
                      No historical calls recorded.
                    </div>
                  ) : (
                    <>
                      <div className="relative pl-6 space-y-4 before:absolute before:left-2 before:top-2 before:bottom-2 before:w-0.5 before:bg-[var(--color-border)]">
                        {detail.call_history
                          .slice((historyPage - 1) * HISTORY_PAGE_SIZE, historyPage * HISTORY_PAGE_SIZE)
                          .map((hist, idx) => (
                          <div
                            key={idx}
                            className={`relative space-y-1 rounded-md p-2 -m-2 cursor-pointer transition-colors ${
                              hist.call_id === detail.latest_call_id ? "bg-[var(--color-primary)]/5" : "hover:bg-[var(--color-background)]/60"
                            }`}
                            onClick={() => {
                              if (prospectId && hist.call_id !== detail.latest_call_id) {
                                loadLeadDetail(prospectId, hist.call_id);
                                setDrawerTab("summary");
                              }
                            }}
                          >
                            {/* Dot marker */}
                            <div className="absolute -left-6 top-1.5 w-3 h-3 rounded-full bg-[var(--color-primary)] ring-4 ring-[var(--color-surface)]" />

                            <div className="flex items-center justify-between text-xs">
                              <span className="font-bold text-[var(--color-heading)]">
                                {hist.outcome}
                              </span>
                              <span className="text-[11px] text-[var(--color-muted)] font-mono">
                                {new Date(hist.created_at).toLocaleString()}
                              </span>
                            </div>

                            <div className="text-[11px] text-[var(--color-muted)]">
                              {hist.source || "Call"}
                              {hist.campaign_name ? ` · ${hist.campaign_name}` : ""} &bull; Talking time: {hist.duration}s &bull; Handled by {hist.agent_name || "AI Agent"}{hist.called_by_name ? ` · Called by ${hist.called_by_name}` : ""}
                              {typeof hist.score === "number" ? ` • Score ${hist.score}/100` : hist.analytics_status === "pending" ? " • Analysis in progress" : ""}
                              {` • ${hist.turns ?? 0} messages`}
                              {hist.meeting_at
                                ? ` • Meeting ${new Date(hist.meeting_at).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit", timeZone: hist.meeting_timezone || undefined, timeZoneName: "short" })}`
                                : ""}
                            </div>

                            {hist.summary && (
                              <p className="text-xs text-[var(--color-text)] bg-[var(--color-background)]/60 p-2.5 rounded border border-[var(--color-border)]/50">
                                {hist.summary}
                              </p>
                            )}
                          </div>
                        ))}
                      </div>

                      {/* Pagination for History (Top 20 per page) */}
                      {detail.call_history.length > HISTORY_PAGE_SIZE && (
                        <div className="pt-3 border-t border-[var(--color-border)] flex items-center justify-between text-xs text-[var(--color-muted)]">
                          <span>
                            Showing {(historyPage - 1) * HISTORY_PAGE_SIZE + 1} to{" "}
                            {Math.min(historyPage * HISTORY_PAGE_SIZE, detail.call_history.length)} of {detail.call_history.length}
                          </span>
                          <div className="flex items-center gap-1">
                            <button
                              type="button"
                              onClick={() => setHistoryPage((p) => Math.max(1, p - 1))}
                              disabled={historyPage <= 1}
                              className="px-2 py-1 rounded border border-[var(--color-border)] disabled:opacity-40 disabled:cursor-not-allowed hover:bg-[var(--color-background)] cursor-pointer text-[11px]"
                            >
                              Previous
                            </button>
                            <span className="px-2 font-mono font-semibold text-[var(--color-heading)] text-[11px]">
                              {historyPage} / {Math.ceil(detail.call_history.length / HISTORY_PAGE_SIZE)}
                            </span>
                            <button
                              type="button"
                              onClick={() => setHistoryPage((p) => Math.min(Math.ceil(detail.call_history.length / HISTORY_PAGE_SIZE), p + 1))}
                              disabled={historyPage >= Math.ceil(detail.call_history.length / HISTORY_PAGE_SIZE)}
                              className="px-2 py-1 rounded border border-[var(--color-border)] disabled:opacity-40 disabled:cursor-not-allowed hover:bg-[var(--color-background)] cursor-pointer text-[11px]"
                            >
                              Next
                            </button>
                          </div>
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}

              {/* TAB 4: ACTIONS & CRM UPDATES */}
              {drawerTab === "actions" && (
                <div className="space-y-4 text-xs">
                  {/* Status update */}
                  <div>
                    <label className="block font-semibold text-[var(--color-heading)] mb-1">
                      Lead CRM Status
                    </label>
                    <select
                      value={newStatus}
                      onChange={(e) => setNewStatus(e.target.value)}
                      className="w-full px-3 py-2 text-xs bg-[var(--color-background)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-text)]"
                    >
                      <option value="New">New</option>
                      <option value="Contacted">Contacted</option>
                      <option value="Interested">Interested</option>
                      <option value="Callback Requested">Callback Requested</option>
                      <option value="Not Interested">Not Interested</option>
                      <option value="Do Not Contact">Do Not Call (DNC)</option>
                    </select>
                  </div>

                  {/* Callback date */}
                  <div>
                    <label className="block font-semibold text-[var(--color-heading)] mb-1">
                      Scheduled Follow-up / Callback
                    </label>
                    <input
                      type="text"
                      placeholder="e.g. Tomorrow at 11:00 AM or 2026-09-05"
                      value={newCallbackDate}
                      onChange={(e) => setNewCallbackDate(e.target.value)}
                      className="w-full px-3 py-2 text-xs bg-[var(--color-background)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-text)]"
                    />
                  </div>

                  {/* Notes update */}
                  <div>
                    <label className="block font-semibold text-[var(--color-heading)] mb-1">
                      Add Follow-up Note
                    </label>
                    <textarea
                      rows={3}
                      placeholder="Add follow-up notes, sales updates, or team instructions..."
                      value={newNote}
                      onChange={(e) => setNewNote(e.target.value)}
                      className="w-full px-3 py-2 text-xs bg-[var(--color-background)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-text)]"
                    />
                  </div>

                  {/* Tags */}
                  <div>
                    <label className="block font-semibold text-[var(--color-heading)] mb-1">
                      Tags
                    </label>
                    <div className="flex items-center gap-2 mb-2">
                      <input
                        type="text"
                        placeholder="Add tag..."
                        value={newTagInput}
                        onChange={(e) => setNewTagInput(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault();
                            handleAddTag();
                          }
                        }}
                        className="flex-1 px-3 py-1.5 text-xs bg-[var(--color-background)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-text)]"
                      />
                      <Button variant="outline" size="sm" onClick={handleAddTag} className="cursor-pointer">
                        Add
                      </Button>
                    </div>

                    <div className="flex flex-wrap gap-1.5">
                      {tagsList.map((t, idx) => (
                        <span
                          key={idx}
                          className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full bg-[var(--color-border)] text-[var(--color-text)] font-medium"
                        >
                          <span>{t}</span>
                          <button
                            type="button"
                            onClick={() => handleRemoveTag(t)}
                            className="hover:text-rose-500 cursor-pointer"
                          >
                            <X className="w-3 h-3" />
                          </button>
                        </span>
                      ))}
                    </div>
                  </div>

                  <div className="pt-3">
                    <Button
                      variant="primary"
                      size="sm"
                      onClick={handleSaveActions}
                      disabled={isSaving}
                      leftIcon={<Save className="w-4 h-4" />}
                      className="w-full font-bold cursor-pointer"
                    >
                      {isSaving ? "Saving..." : "Save CRM Changes"}
                    </Button>
                  </div>
                </div>
              )}
            </>
          )}
        </div>

        {/* Drawer Sticky Footer */}
        <div className="p-3.5 border-t border-[var(--color-border)] bg-[var(--color-surface)] flex items-center justify-between text-xs text-[var(--color-muted)]">
          <div>
            Lead ID: <span className="font-mono">{prospectId}</span>
          </div>
          <Button variant="ghost" size="sm" onClick={onClose} className="cursor-pointer">
            Close
          </Button>
        </div>

        {/* Transcript chat panel (slides in from the right over the drawer) */}
        {isChatOpen && detail && (
          <div
            className={`absolute inset-0 z-20 flex flex-col bg-[var(--color-surface)] ${
              isChatClosing ? "animate-slide-out-right" : "animate-slide-in-right"
            }`}
          >
            {/* Chat header */}
            <div className="px-4 py-3 border-b border-[var(--color-border)] flex items-center gap-3">
              <button
                onClick={closeChat}
                aria-label="Back to lead details"
                className="p-1.5 rounded-full text-[var(--color-muted)] hover:text-[var(--color-heading)] hover:bg-[var(--color-surface-muted)] transition-colors cursor-pointer"
              >
                <ArrowLeft className="w-4 h-4" />
              </button>
              <div className="w-9 h-9 rounded-full bg-[var(--color-primary)]/10 text-[var(--color-primary)] flex items-center justify-center text-sm font-bold shrink-0">
                {(detail.prospect?.full_name || "C").trim().charAt(0).toUpperCase()}
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-sm font-semibold text-[var(--color-heading)] truncate">
                  {detail.prospect?.full_name || "Customer"}
                </div>
                <div className="text-[11px] text-[var(--color-muted)] truncate">
                  {detail.prospect?.phone_number} · {detail.transcript?.length || 0} messages
                </div>
              </div>
              <Button
                variant="outline"
                size="sm"
                onClick={handleCopyTranscript}
                leftIcon={copiedTranscript ? <Check className="w-3.5 h-3.5 text-emerald-500" /> : <Copy className="w-3.5 h-3.5" />}
                className="cursor-pointer text-xs"
              >
                {copiedTranscript ? "Copied" : "Copy"}
              </Button>
              <button
                onClick={closeChat}
                aria-label="Close transcript"
                className="p-1.5 rounded text-[var(--color-muted)] hover:text-[var(--color-heading)] hover:bg-[var(--color-surface-muted)] transition-colors cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Search */}
            <div className="px-4 py-2 border-b border-[var(--color-border)]">
              <div className="relative">
                <Search className="w-3.5 h-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--color-muted)]" />
                <input
                  type="text"
                  placeholder="Search in conversation..."
                  value={transcriptSearch}
                  onChange={(e) => setTranscriptSearch(e.target.value)}
                  className="w-full pl-8 pr-2 py-1.5 text-xs bg-[var(--color-background)] border border-[var(--color-border)] rounded-full text-[var(--color-text)] focus:outline-none focus:border-[var(--color-primary)]"
                />
              </div>
            </div>

            {/* Conversation (fills the whole panel, no extra padding block above it) */}
            <div className="flex-1 overflow-y-auto bg-[var(--color-background)] px-4 py-4 scrollbar-thin">
              {filteredTranscript.length === 0 ? (
                <div className="text-center py-16 text-xs text-[var(--color-muted)]">
                  {(detail.transcript?.length || 0) === 0 ? "No conversation was recorded for this lead." : "No matching messages."}
                </div>
              ) : (
                <TranscriptChat
                  turns={filteredTranscript as any}
                  agentName={detail.agent_name || "AI Voice Agent"}
                  customerName={detail.prospect?.full_name || "Customer"}
                />
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );

  return typeof document !== "undefined"
    ? createPortal(drawerNode, document.body)
    : drawerNode;
}
