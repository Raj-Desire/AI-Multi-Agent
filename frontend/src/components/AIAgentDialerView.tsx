import React, { useState, useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { fetchApi, LIVE, authenticateSocket } from "../api-client";
import { TelephonyNumberOption, PROVIDER_MARKET_LABEL, TwilioConfig, CallRecord, AvailableAgentsResponse, AgentConfig, VoiceTelemetryEvent, ConversationTurnMessage } from "../types";
import { useAuth } from "../context/AuthContext";
import {
  Flame,
  Bot,
  PhoneCall,
  PhoneOutgoing,
  PhoneOff,
  Mic,
  MicOff,
  Radio,
  Clock,
  Sparkles,
  Zap,
  Activity,
  Layers,
  RefreshCw,
  FileText,
  Delete,
  ArrowUpRight,
  MessageSquare,
  Shield,
  Volume2,
  Cpu,
  Copy,
  Users,
  Search,
  X
} from "lucide-react";
import { PageHeader } from "./ui/PageHeader";
import { Button } from "./ui/Button";
import { Badge } from "./ui/Badge";
import { VoiceEngineBadge } from "./ui/VoiceEngineBadge";
import { Alert } from "./ui/Alert";
import { StatusIndicator } from "./ui/StatusIndicator";
import { isDialableCustomAgent } from "../utils/agentFilters";
import { resolveVoiceDisplay, resolveGreetingPreview } from "../utils/agentDisplay";
import { DataTable, Column } from "./ui/DataTable";
import { Drawer } from "./ui/Drawer";
import { TranscriptChat } from "./ui/TranscriptChat";

function formatDuration(seconds: number) {
  if (!seconds || seconds <= 0) return "0s";
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  if (mins === 0) return `${secs}s`;
  return `${mins}m ${secs}s`;
}

interface AIAgentDialerViewProps {
  initialAgentId?: string | null;
  onNavigateSettings: () => void;
  onNavigateAgents: () => void;
}

export function AIAgentDialerView({
  initialAgentId,
  onNavigateSettings,
  onNavigateAgents,
}: AIAgentDialerViewProps) {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [config, setConfig] = useState<TwilioConfig | null>(null);
  const [availableAgents, setAvailableAgents] = useState<AvailableAgentsResponse>({
    my_agents: [],
    default_agents: [],
  });
  const [selectedAgentId, setSelectedAgentId] = useState<string>(initialAgentId || "");
  const [selectedFromNumber, setSelectedFromNumber] = useState("");
  // The page must not claim "no number" before the numbers list has answered
  const [numbersLoaded, setNumbersLoaded] = useState(false);
  const [numberOptions, setNumberOptions] = useState<TelephonyNumberOption[]>([]);
  const [toNumber, setToNumber] = useState("");
  const [contacts, setContacts] = useState<Array<{ id: string; first_name?: string; last_name?: string; full_name?: string; phone_number?: string; phone?: string; company?: string }>>([]);
  const [showContactPicker, setShowContactPicker] = useState(false);
  const [contactSearch, setContactSearch] = useState("");
  const [selectedContactName, setSelectedContactName] = useState<string | null>(null);
  const [customPrompt, setCustomPrompt] = useState("");
  const [showCustomPrompt, setShowCustomPrompt] = useState(false);
  const [calls, setCalls] = useState<CallRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState<{ text: string; type: "success" | "error" } | null>(null);

  // Live Call State
  const [calling, setCalling] = useState(false);
  const [callState, setCallState] = useState<"idle" | "dialing" | "ringing" | "connected">("idle");
  const [callDuration, setCallDuration] = useState(0);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [activeCallSid, setActiveCallSid] = useState<string | null>(null);
  const [remoteHost, setRemoteHost] = useState<string | null>(null);
  const [transcriptMessages, setTranscriptMessages] = useState<ConversationTurnMessage[]>([]);
  const [latestLatency, setLatestLatency] = useState({ stt: 0, llm: 0, tts: 0, turn: 0 });

  // Inspection Drawer
  const [selectedCall, setSelectedCall] = useState<CallRecord | null>(null);

  const [analyzingCall, setAnalyzingCall] = useState(false);
  const analyzedCallIdsRef = useRef<Set<string>>(new Set());

  const timerRef = useRef<any>(null);
  const telemetryWsRef = useRef<WebSocket | null>(null);
  const transcriptBoxRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    loadData();
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
      if (telemetryWsRef.current) telemetryWsRef.current.close();
    };
  }, []);

  useEffect(() => {
    if (initialAgentId) {
      setSelectedAgentId(initialAgentId);
    }
  }, [initialAgentId]);

  useEffect(() => {
    if (transcriptBoxRef.current) {
      transcriptBoxRef.current.scrollTop = transcriptBoxRef.current.scrollHeight;
    }
  }, [transcriptMessages]);

  // The call list only carries summary rows, so load the full record (transcript, analytics) when a call is opened
  useEffect(() => {
    const id = selectedCall?.id;
    if (!id) return;
    let cancelled = false;
    fetchApi<CallRecord>(`/calls/${id}`, LIVE)
      .then((full) => {
        if (!cancelled) setSelectedCall((prev) => (prev && prev.id === id ? { ...prev, ...full } : prev));
      })
      .catch(() => { });
    return () => {
      cancelled = true;
    };
  }, [selectedCall?.id]);

  // When a call is opened without a summary (e.g. analysis failed at hang-up), generate it from the transcript
  useEffect(() => {
    if (!selectedCall) return;
    const hasCustomerSpeech = (selectedCall.transcript || []).some(
      (t: any) => (t.role === "user" || t.role === "customer") && (t.content || "").trim()
    );
    if (selectedCall.summary || selectedCall.analytics_status === "pending" || !hasCustomerSpeech || analyzedCallIdsRef.current.has(selectedCall.id)) return;
    analyzedCallIdsRef.current.add(selectedCall.id);
    void handleGenerateSummary(selectedCall.id);
  }, [selectedCall?.id, selectedCall?.analytics_status, selectedCall?.transcript?.length]);

  async function handleGenerateSummary(callId: string) {
    try {
      setAnalyzingCall(true);
      const updated = await fetchApi<CallRecord>(`/calls/${callId}/analyze`, { method: "POST" });
      setSelectedCall((prev) => (prev && prev.id === callId ? { ...prev, ...updated } : prev));
      setCalls((prev) => prev.map((c) => (c.id === callId ? { ...c, ...updated } : c)));
    } catch (err: any) {
      console.warn("Call summary generation failed:", err);
    } finally {
      setAnalyzingCall(false);
    }
  }

  async function loadData() {
    try {
      setLoading(true);
      const [twCfg, agentsRes, callList, prospectsRes] = await Promise.all([
        fetchApi<TwilioConfig | null>("/twilio/configuration").catch(() => null),
        fetchApi<AvailableAgentsResponse>("/agents/available").catch(() => ({ my_agents: [], default_agents: [] })),
        fetchApi<CallRecord[]>("/calls?type=ai", LIVE).catch(() => []),
        fetchApi<{ items?: any[] }>("/prospects?limit=200").catch(() => ({ items: [] })),
      ]);

      const customAgents = (agentsRes.my_agents || []).filter(isDialableCustomAgent);
      setConfig(twCfg);
      setAvailableAgents({ my_agents: customAgents, default_agents: [] });
      setCalls(callList);
      setContacts((prospectsRes?.items || []).filter((c) => c.phone_number || c.phone));

      // Select default agent if none is currently selected
      if (!selectedAgentId) {
        if (twCfg?.default_agent_id && customAgents.some((a) => a.agent_id === twCfg.default_agent_id)) {
          setSelectedAgentId(twCfg.default_agent_id);
        } else if (customAgents.length > 0) {
          setSelectedAgentId(customAgents[0].agent_id);
        }
      }

    } catch (err: any) {
      console.error("AI Dialer data load error:", err);
    } finally {
      setLoading(false);
    }
  }

  const allAgentsList = [...availableAgents.my_agents, ...availableAgents.default_agents];
  const selectedAgent: AgentConfig | undefined = allAgentsList.find(
    (a) => a.agent_id === selectedAgentId
  );

  const legacyFromNumbers = (config?.phone_number || "")
    .split(",")
    .map((n) => n.trim())
    .filter(Boolean);
  // Numbers of every provider this organization may call from (a platform operator sees both providers' numbers)
  const availableFromNumbers = numberOptions.length > 0 ? numberOptions.map((n) => n.number) : legacyFromNumbers;
  // The number actually used: the one picked if it is still available, otherwise the first (domestic numbers are listed first)
  const effectiveFromNumber = availableFromNumbers.includes(selectedFromNumber) ? selectedFromNumber : (availableFromNumbers[0] || "");
  // Calling is possible when the organization has a number with ANY provider, not only a Twilio configuration
  const telephonyReady = !!config || numberOptions.length > 0;
  const mixedProviders = new Set(numberOptions.map((n) => n.provider)).size > 1;
  const numberLabel = (num: string) => {
    const opt = numberOptions.find((n) => n.number === num);
    return mixedProviders && opt ? `${num} — ${PROVIDER_MARKET_LABEL[opt.provider]}` : num;
  };

  useEffect(() => {
    fetchApi<TelephonyNumberOption[]>("/telephony/numbers")
      .then((list) => {
        if (Array.isArray(list) && list.length > 0) {
          setNumberOptions(list);
        }
      })
      .catch(() => { })
      .finally(() => setNumbersLoaded(true));
  }, []);

  function refreshCalls() {
    return fetchApi<CallRecord[]>("/calls?type=ai", LIVE)
      .then((list) => {
        setCalls(list);
        setSelectedCall((prev) => {
          if (!prev) return prev;
          const row = list.find((c) => c.id === prev.id);
          return row ? { ...prev, ...row } : prev;
        });
      })
      .catch(() => { });
  }

  function resetLiveCallUi() {
    setRemoteHost(null);
    setCallState("idle");
    setCalling(false);
    setActiveCallSid(null);
    setActiveSessionId(null);
    stopTimer();
  }

  function startTimer() {
    setCallDuration(0);
    if (timerRef.current) clearInterval(timerRef.current);
    timerRef.current = setInterval(() => {
      setCallDuration((prev) => prev + 1);
    }, 1000);
  }

  function stopTimer() {
    if (timerRef.current) clearInterval(timerRef.current);
    setCallDuration(0);
  }

  function connectTelemetryStream(sessionId: string) {
    if (telemetryWsRef.current) {
      telemetryWsRef.current.onmessage = null;
      telemetryWsRef.current.onclose = null;
      telemetryWsRef.current.close();
      telemetryWsRef.current = null;
    }
    const rawApiBase = import.meta.env.VITE_API_BASE_URL || `http://${window.location.hostname}:8000/api/v1`;
    const wsUrl = rawApiBase.replace(/^http/, "ws").replace(/\/api\/v1\/?$/, "") + `/api/v1/voice/telemetry/${sessionId}`;
    const ws = new WebSocket(wsUrl);
    authenticateSocket(ws);

    ws.onmessage = (e) => {
      try {
        const event: VoiceTelemetryEvent = JSON.parse(e.data);
        if (event.event_type === "UserTranscript" && event.payload?.content) {
          setTranscriptMessages((prev) => [
            ...prev,
            { role: "user", content: event.payload.content, stt_latency_ms: event.payload.stt_latency_ms },
          ]);
          if (event.payload.stt_latency_ms) {
            setLatestLatency((prev) => ({ ...prev, stt: event.payload.stt_latency_ms }));
          }
        } else if (event.event_type === "AgentTranscript" && event.payload?.content) {
          setTranscriptMessages((prev) => [
            ...prev,
            {
              role: "assistant",
              content: event.payload.content,
              llm_latency_ms: event.payload.llm_latency_ms,
              tts_latency_ms: event.payload.tts_latency_ms,
              turn_latency_ms: event.payload.turn_latency_ms,
            },
          ]);
          setLatestLatency({
            stt: event.payload.stt_latency_ms || 0,
            llm: event.payload.llm_latency_ms || 0,
            tts: event.payload.tts_latency_ms || 0,
            turn: event.payload.turn_latency_ms || 0,
          });
        } else if (event.event_type === "StreamConnected") {
          // Call answered: start the clock now so the timer matches the call duration measured by the backend
          setCallState("connected");
          startTimer();
        } else if (event.event_type === "CallStatus") {
          // Live carrier status from the provider webhook (ringing, answered, busy, no-answer, ...)
          const st = String(event.payload?.status || "").toLowerCase();
          if (st === "ringing") {
            setCallState((prev) => (prev === "connected" ? prev : "ringing"));
          }
        } else if (event.event_type === "CallEnded") {
          resetLiveCallUi();
          refreshCalls();
        } else if (event.event_type === "CallSaved" || event.event_type === "LeadIntelligenceUpdated") {
          // Call record saved / summary and lead score finished generating in the background after hang-up
          refreshCalls();
        }
      } catch (err) {
        console.error("Telemetry parse error:", err);
      }
    };

    telemetryWsRef.current = ws;
  }

  // Live state poll: the server's in-memory call state is the source of truth for status, duration,
  // transcript and latency, so the screen never depends on catching a one-off websocket event
  // (the media stream can start before the browser's telemetry socket is even open).
  useEffect(() => {
    if (!calling || !activeSessionId) return;
    let stopped = false;
    let busy = false;
    let seenLive = false;
    let connectedSeen = false;
    const startedAt = Date.now();

    const poll = async () => {
      if (busy || stopped) return;
      busy = true;
      try {
        const st = await fetchApi<{
          phase: "dialing" | "ringing" | "connected" | "ended" | "unknown";
          remote?: boolean;
          remote_host?: string;
          duration: number;
          messages: ConversationTurnMessage[];
          latency: { stt_latency_ms?: number; llm_latency_ms?: number; tts_latency_ms?: number; total_turn_latency_ms?: number };
        }>(`/voice/session/${activeSessionId}/live`, LIVE);
        if (stopped || !st) return;
        if (st.remote) setRemoteHost(st.remote_host || "another server");

        if (st.phase === "dialing" || st.phase === "ringing") {
          seenLive = true;
          setCallState((prev) => (prev === "connected" ? prev : st.phase === "ringing" ? "ringing" : "dialing"));
        } else if (st.phase === "connected") {
          seenLive = true;
          if (!connectedSeen) {
            connectedSeen = true;
            setCallState("connected");
            startTimer();
          }
          setCallDuration(st.duration || 0);
          if (Array.isArray(st.messages)) {
            setTranscriptMessages((prev) => (st.messages.length >= prev.length ? st.messages : prev));
          }
          if (st.latency) {
            setLatestLatency({
              stt: st.latency.stt_latency_ms || 0,
              llm: st.latency.llm_latency_ms || 0,
              tts: st.latency.tts_latency_ms || 0,
              turn: st.latency.total_turn_latency_ms || 0,
            });
          }
        } else if (st.phase === "ended" || (st.phase === "unknown" && (seenLive || Date.now() - startedAt > 15000))) {
          stopped = true;
          resetLiveCallUi();
          refreshCalls();
        }
      } catch {
        // transient network error: try again on the next tick
      } finally {
        busy = false;
      }
    };

    poll();
    const timer = setInterval(poll, 1000);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [calling, activeSessionId]);

  async function handleStartAICall() {
    if (!toNumber.trim()) {
      setMessage({ text: "Please enter a valid destination phone number.", type: "error" });
      return;
    }
    if (!selectedAgent) {
      setMessage({ text: "Please select an AI Voice Agent first.", type: "error" });
      return;
    }

    try {
      setMessage(null);

      // Pre-flight Credit Limit Check
      try {
        const cred = await fetchApi<{
          remaining_minutes: number;
          is_credit_enforced: boolean;
          credit_exhausted_action?: string;
          min_balance_to_call_minutes?: number;
        }>("/credits/my-org", LIVE);
        // Same rule as the server: in block mode no new call starts below the organization's minimum balance
        const minToCall = Math.max(1, cred?.min_balance_to_call_minutes || 1);
        if (cred && cred.is_credit_enforced && (cred.remaining_minutes <= 0 || (cred.credit_exhausted_action !== "warn_only" && cred.remaining_minutes < minToCall))) {
          window.dispatchEvent(
            new CustomEvent("credit-limit-exceeded", {
              detail: {
                message:
                  "You have reached your allocated organization calling limit. Please contact your workspace administrator to top up your account."
              }
            })
          );
          return;
        }
      } catch {
        // Continue to server-side enforcement
      }

      setCalling(true);
      setCallState("dialing");
      setTranscriptMessages([]);
      setLatestLatency({ stt: 0, llm: 0, tts: 0, turn: 0 });

      setRemoteHost(null);
      const res = await fetchApi<{ call_session_id: string; call_sid: string; routes_to_this_server?: boolean; routed_host?: string | null }>("/voice/test-call", {
        method: "POST",
        body: JSON.stringify({
          to_number: toNumber.trim(),
          from_number: effectiveFromNumber,
          agent_id: selectedAgent.agent_id,
          agent_config_override: customPrompt ? { ...selectedAgent, greeting: customPrompt } : selectedAgent,
        }),
      });

      setActiveSessionId(res.call_session_id);
      setActiveCallSid(res.call_sid);
      if (res.routes_to_this_server === false) setRemoteHost(res.routed_host || "another server");
      // Still ringing: the timer starts when the "StreamConnected" telemetry event arrives (on answer)
      setCallState("ringing");
      connectTelemetryStream(res.call_session_id);
      refreshCalls();
    } catch (err: any) {
      setCalling(false);
      setCallState("idle");
      stopTimer();
      setMessage({ text: `Failed to initiate AI call: ${err.message}`, type: "error" });
    }
  }

  async function handleEndAICall() {
    try {
      if (activeSessionId) {
        await fetchApi("/voice/hangup", {
          method: "POST",
          body: JSON.stringify({
            call_session_id: activeSessionId,
            call_sid: activeCallSid,
          }),
        });
      }
    } catch (err) {
      console.warn("Hangup warning:", err);
    } finally {
      setCalling(false);
      setCallState("idle");
      setActiveCallSid(null);
      setActiveSessionId(null);
      stopTimer();
      if (telemetryWsRef.current) {
        telemetryWsRef.current.onmessage = null;
        telemetryWsRef.current.onclose = null;
        telemetryWsRef.current.close();
        telemetryWsRef.current = null;
      }
      refreshCalls();
    }
  }

  function sanitizePhoneNumber(raw: string): string {
    const trimmed = raw.trim();
    if (!trimmed) return "";
    const hasLeadingPlus = trimmed.startsWith("+");
    const digitsOnly = trimmed.replace(/\D/g, "");
    return hasLeadingPlus ? `+${digitsOnly}` : digitsOnly;
  }

  function handleViewLeadScoring(c: CallRecord) {
    const orgId = user?.organization_id || "default";
    const params = new URLSearchParams();
    if (c.id) params.set("call_id", c.id);
    if (c.prospect_id) params.set("prospect_id", c.prospect_id);
    navigate(`/${orgId}/lead-intelligence?${params.toString()}`);
  }

  const columns: Column<CallRecord>[] = [
    {
      key: "status",
      header: "Status",
      sortable: true,
      render: (c) => (
        <StatusIndicator
          status={c.status}
          pulse={c.status === "in-progress" || c.status === "ringing"}
        />
      ),
    },
    {
      key: "agent_name",
      header: "AI Agent",
      sortable: true,
      render: (c) => (
        <div>
          <div className="font-semibold text-xs text-[var(--color-heading)] flex items-center gap-1">
            <span className="max-w-[180px] truncate" title={c.agent_name || "Receptionist"}>{c.agent_name || "Receptionist"}</span>
            <VoiceEngineBadge engine={c.voice_engine} />
          </div>
          <span className="text-[10px] text-[var(--color-muted)]">
            {c.agent_scope === "GLOBAL" ? "Platform" : "Organization"}
          </span>
        </div>
      ),
    },
    {
      key: "to_number",
      header: "Destination",
      sortable: true,
      render: (c) => (
        <span className="font-mono text-xs font-medium text-[var(--color-heading)] whitespace-nowrap">
          {c.to_number}
        </span>
      ),
    },
    {
      key: "from_number",
      header: "Caller ID",
      sortable: true,
      render: (c) => (
        <span className="font-mono text-xs text-[var(--color-muted)] whitespace-nowrap">
          {c.from_number || "—"}
        </span>
      ),
    },
    {
      key: "duration",
      header: "Duration",
      sortable: true,
      render: (c) => (
        <span className="font-mono text-xs text-[var(--color-text)]">
          {formatDuration(c.duration)}
        </span>
      ),
    },
    {
      key: "created_at",
      header: "Timestamp",
      sortable: true,
      render: (c) => (
        <span className="text-xs text-[var(--color-muted)]">
          {new Date(c.created_at).toLocaleString([], {
            month: "short",
            day: "numeric",
            hour: "2-digit",
            minute: "2-digit",
          })}
        </span>
      ),
    },
    {
      key: "actions",
      header: "Details",
      className: "text-right",
      render: (c) => (
        <div className="flex items-center justify-end gap-1.5">
          <Button
            variant="outline"
            size="sm"
            onClick={() => handleViewLeadScoring(c)}
            rightIcon={<ArrowUpRight className="w-3 h-3 opacity-60" />}
            className="h-7 px-2 text-xs font-medium"
          >
            Lead Score
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setSelectedCall(c)}
            leftIcon={<FileText className="w-3.5 h-3.5" />}
            className="h-7 px-2 text-xs"
          >
            Inspect
          </Button>
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      {/* Top Header */}
      <PageHeader
        title="AI Voice Agent Dialer"
        description="Select any AI Voice Agent, place conversational AI calls."
        badge={
          <Badge variant="primary" size="md">
            AI Agent Mode
          </Badge>
        }
        actions={
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={onNavigateAgents}
              leftIcon={<Bot className="w-3.5 h-3.5" />}
            >
              Manage Agents
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={loadData}
              leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
            >
              Sync
            </Button>
          </div>
        }
      />

      {/* Notice when the organization has no phone number with any provider */}
      {!loading && numbersLoaded && !telephonyReady && (
        <Alert type="warning">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <span className="font-semibold">No phone number is set up.</span> Add an active phone number in Phone & Voice to place calls.
            </div>
            <Button
              size="sm"
              variant="primary"
              onClick={onNavigateSettings}
              rightIcon={<ArrowUpRight className="w-3 h-3" />}
            >
              Set up phone number
            </Button>
          </div>
        </Alert>
      )}

      {message && (
        <Alert
          type={message.type === "success" ? "success" : "danger"}
          onDismiss={() => setMessage(null)}
        >
          {message.text}
        </Alert>
      )}

      {/* Main AI Call Dispatcher Card */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Left Column: Call Setup Form */}
        <div className="lg:col-span-6 space-y-4">
          <div className="p-5 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] shadow-xs space-y-4">
            <div className="flex items-center justify-between border-b border-[var(--color-border)] pb-3">
              <div className="flex items-center gap-2">
                <Bot className="w-4 h-4 text-[var(--color-primary)]" />
                <h3 className="text-sm font-semibold text-[var(--color-heading)]">AI Agent Call Setup</h3>
              </div>
              {selectedAgent && (
                <Badge variant={selectedAgent.scope === "GLOBAL" ? "neutral" : "primary"} size="sm">
                  {selectedAgent.scope === "GLOBAL" ? "Platform Agent" : `Org Agent (v${selectedAgent.version})`}
                </Badge>
              )}
            </div>

            {/* AI Voice Agent Selection Dropdown */}
            <div>
              <label className="block text-xs font-medium text-[var(--color-heading)] mb-1.5 flex items-center justify-between">
                <span>Select AI Voice Agent</span>
                <span className="text-[10px] text-[var(--color-muted)]">
                  {allAgentsList.length} agents available
                </span>
              </label>
              {allAgentsList.length === 0 ? (
                <div className="p-3 bg-[var(--color-surface-muted)] border border-dashed border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] flex items-center justify-between gap-3">
                  <span className="text-xs text-[var(--color-muted)]">
                    No active custom agents found.
                  </span>
                  <button
                    type="button"
                    onClick={onNavigateAgents}
                    className="px-3 py-1.5 text-xs font-semibold rounded-[var(--radius-main,0.375rem)] bg-[var(--color-primary)] text-white hover:opacity-90 transition-opacity shrink-0"
                  >
                    Create New Agent
                  </button>
                </div>
              ) : (
                <select
                  value={selectedAgentId}
                  onChange={(e) => setSelectedAgentId(e.target.value)}
                  disabled={calling}
                  className="w-full h-10 text-xs px-3 bg-[var(--color-surface)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-heading)] focus:outline-none focus:border-[var(--color-primary)] font-medium"
                >
                  {availableAgents.my_agents.map((a) => (
                    <option key={`my_agent_${a.agent_id}`} value={a.agent_id} title={a.name}>
                      {a.name.length > 48 ? `${a.name.slice(0, 45)}...` : a.name}
                    </option>
                  ))}
                </select>
              )}
            </div>

            {/* Selected Agent Preview Strip */}
            {selectedAgent && (
              <div className="p-3 bg-[var(--color-surface-muted)] rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] text-xs space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-[var(--color-heading)] truncate max-w-[220px]" title={selectedAgent.name}>{selectedAgent.name}</span>
                  <span className="text-[10px] text-[var(--color-muted)]">{selectedAgent.role}</span>
                </div>
                <div className="grid grid-cols-2 gap-2 text-[11px]">
                  <div className="flex items-center gap-1 text-[var(--color-muted)]">
                    <Volume2 className="w-3 h-3 text-[var(--color-primary)]" />
                    {(() => {
                      const v = resolveVoiceDisplay(selectedAgent.voice?.voice, selectedAgent.voice?.language);
                      return (
                        <span className="flex items-center gap-1.5">
                          Voice: <strong className="text-[var(--color-heading)]">{v.name}</strong>
                          {v.language && <Badge variant="neutral" size="sm">{v.language}</Badge>}
                        </span>
                      );
                    })()}
                  </div>
                  {/* <div className="flex items-center gap-1 text-[var(--color-muted)]">
                    <Cpu className="w-3 h-3 text-[var(--color-primary)]" />
                    <span>AI Model: <strong className="text-[var(--color-heading)] font-mono">{selectedAgent.llm?.model}</strong></span>
                  </div> */}
                </div>
                <p className="text-[11px] text-[var(--color-muted)] italic line-clamp-2">
                  "{resolveGreetingPreview(selectedAgent.greeting, {
                    company_name: (selectedAgent as any).company_name || user?.org_name,
                    agent_name: selectedAgent.name,
                    agent_role: selectedAgent.role,
                  })}"
                </p>
              </div>
            )}

            {/* Caller ID (From) */}
            <div>
              <label className="block text-xs font-medium text-[var(--color-heading)] mb-1.5">
                Caller ID (From Number)
              </label>
              {availableFromNumbers.length > 1 ? (
                <select
                  value={effectiveFromNumber}
                  onChange={(e) => setSelectedFromNumber(e.target.value)}
                  disabled={calling}
                  className="w-full h-9 text-xs font-mono px-3 bg-[var(--color-surface)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-heading)] focus:outline-none focus:border-[var(--color-primary)]"
                >
                  {availableFromNumbers.map((num) => (
                    <option key={num} value={num}>
                      {numberLabel(num)}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  type="text"
                  disabled
                  value={availableFromNumbers[0] || config?.phone_number || "No numbers configured"}
                  className="w-full h-9 text-xs font-mono px-3 bg-[var(--color-surface-muted)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-muted)] cursor-not-allowed"
                />
              )}
            </div>

            {/* Destination Phone Number */}
            <div className="relative">
              <div className="flex items-center justify-between mb-1.5">
                <label className="block text-xs font-medium text-[var(--color-heading)]">
                  Destination Phone Number (To)
                </label>
                <button
                  type="button"
                  disabled={calling}
                  onClick={() => setShowContactPicker((prev) => !prev)}
                  className="inline-flex items-center gap-1.5 text-[11px] font-medium text-[var(--color-primary)] hover:underline disabled:opacity-50 cursor-pointer"
                >
                  <Users className="w-3 h-3" />
                  <span>{showContactPicker ? "Hide Contacts" : `Select Contact (${contacts.length})`}</span>
                </button>
              </div>

              {selectedContactName && (
                <div className="mb-2 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[var(--color-primary)]/10 text-[var(--color-primary)] text-[11px] font-medium">
                  <Users className="w-3 h-3" />
                  <span>{selectedContactName}</span>
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedContactName(null);
                      setToNumber("");
                    }}
                    className="hover:text-[var(--color-danger)] cursor-pointer"
                    title="Clear selected contact"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </div>
              )}

              <div className="relative flex items-center">
                <input
                  type="tel"
                  value={toNumber}
                  onChange={(e) => {
                    setSelectedContactName(null);
                    setToNumber(sanitizePhoneNumber(e.target.value));
                  }}
                  onPaste={(e) => {
                    e.preventDefault();
                    setSelectedContactName(null);
                    const pasted = e.clipboardData.getData("text");
                    setToNumber(sanitizePhoneNumber(pasted));
                  }}
                  disabled={calling}
                  placeholder="+91 98765 43210 (include country code)"
                  className="w-full h-10 px-3 text-sm font-mono bg-[var(--color-surface)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-heading)] placeholder-[var(--color-muted)]/60 focus:outline-none focus:border-[var(--color-primary)]"
                />
                {toNumber.length > 0 && !calling && (
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedContactName(null);
                      setToNumber((prev) => prev.slice(0, -1));
                    }}
                    className="absolute right-2 p-1 text-[var(--color-muted)] hover:text-[var(--color-danger)] transition-colors cursor-pointer"
                    title="Backspace"
                  >
                    <Delete className="w-4 h-4" />
                  </button>
                )}
              </div>

              {!showContactPicker && !selectedContactName && !calling && toNumber.replace(/\D/g, "").length >= 3 && (() => {
                const typedDigits = toNumber.replace(/\D/g, "");
                const matches = contacts.filter((c) => {
                  const phoneDigits = (c.phone_number || c.phone || "").replace(/\D/g, "");
                  return phoneDigits.includes(typedDigits);
                }).slice(0, 6);
                if (matches.length === 0) return null;
                return (
                  <div className="mt-1.5 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] shadow-md divide-y divide-[var(--color-border)]/50 overflow-hidden">
                    {matches.map((c) => {
                      const displayName = (c.full_name || `${c.first_name || ""} ${c.last_name || ""}`).trim() || "Unnamed Contact";
                      const rawPhone = c.phone_number || c.phone || "";
                      return (
                        <button
                          key={c.id}
                          type="button"
                          onClick={() => {
                            setToNumber(sanitizePhoneNumber(rawPhone));
                            setSelectedContactName(c.company ? `${displayName} · ${c.company}` : displayName);
                          }}
                          className="w-full px-3 py-2 text-left hover:bg-[var(--color-surface-muted)]/60 transition-colors flex items-center justify-between gap-2 cursor-pointer"
                        >
                          <div className="min-w-0">
                            <div className="text-xs font-medium text-[var(--color-heading)] truncate">{displayName}</div>
                            {c.company && (
                              <div className="text-[11px] text-[var(--color-muted)] truncate">{c.company}</div>
                            )}
                          </div>
                          <span className="text-xs font-mono text-[var(--color-primary)] shrink-0">{rawPhone}</span>
                        </button>
                      );
                    })}
                  </div>
                );
              })()}

              {showContactPicker && !calling && (
                <div className="mt-2 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] shadow-md overflow-hidden">
                  <div className="p-2 border-b border-[var(--color-border)] flex items-center gap-2 bg-[var(--color-surface-muted)]/40">
                    <Search className="w-3.5 h-3.5 text-[var(--color-muted)] shrink-0" />
                    <input
                      type="text"
                      value={contactSearch}
                      onChange={(e) => setContactSearch(e.target.value)}
                      placeholder="Search contacts by name, phone, or company..."
                      className="w-full text-xs bg-transparent text-[var(--color-heading)] placeholder:text-[var(--color-muted)] focus:outline-none"
                      autoFocus
                    />
                    {contactSearch && (
                      <button
                        type="button"
                        onClick={() => setContactSearch("")}
                        className="text-[var(--color-muted)] hover:text-[var(--color-heading)] cursor-pointer"
                      >
                        <X className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                  <div className="max-h-52 overflow-y-auto divide-y divide-[var(--color-border)]/50">
                    {(() => {
                      const q = contactSearch.trim().toLowerCase();
                      const filtered = contacts.filter((c) => {
                        const name = (c.full_name || `${c.first_name || ""} ${c.last_name || ""}`).trim().toLowerCase();
                        const phone = (c.phone_number || c.phone || "").toLowerCase();
                        const company = (c.company || "").toLowerCase();
                        return !q || name.includes(q) || phone.includes(q) || company.includes(q);
                      });
                      if (filtered.length === 0) {
                        return (
                          <div className="px-3 py-4 text-center text-xs text-[var(--color-muted)]">
                            {contacts.length === 0 ? "No contacts with phone numbers found." : "No matching contacts."}
                          </div>
                        );
                      }
                      return filtered.slice(0, 50).map((c) => {
                        const displayName = (c.full_name || `${c.first_name || ""} ${c.last_name || ""}`).trim() || "Unnamed Contact";
                        const rawPhone = c.phone_number || c.phone || "";
                        return (
                          <button
                            key={c.id}
                            type="button"
                            onClick={() => {
                              setToNumber(sanitizePhoneNumber(rawPhone));
                              setSelectedContactName(c.company ? `${displayName} · ${c.company}` : displayName);
                              setShowContactPicker(false);
                              setContactSearch("");
                            }}
                            className="w-full px-3 py-2 text-left hover:bg-[var(--color-surface-muted)]/60 transition-colors flex items-center justify-between gap-2 cursor-pointer"
                          >
                            <div className="min-w-0">
                              <div className="text-xs font-medium text-[var(--color-heading)] truncate">{displayName}</div>
                              {c.company && (
                                <div className="text-[11px] text-[var(--color-muted)] truncate">{c.company}</div>
                              )}
                            </div>
                            <span className="text-xs font-mono text-[var(--color-muted)] shrink-0">{rawPhone}</span>
                          </button>
                        );
                      });
                    })()}
                  </div>
                </div>
              )}
            </div>

            {/* Custom Opening Greeting Override (Optional) */}
            <div>
              <button
                type="button"
                onClick={() => setShowCustomPrompt(!showCustomPrompt)}
                className="text-xs text-[var(--color-primary)] hover:underline flex items-center gap-1 cursor-pointer"
              >
                <span>{showCustomPrompt ? "Hide Custom Opening Greeting" : "+ Customize Opening Greeting for this Call"}</span>
              </button>
              {showCustomPrompt && (
                <textarea
                  rows={2}
                  value={customPrompt}
                  onChange={(e) => setCustomPrompt(e.target.value)}
                  disabled={calling}
                  placeholder="Override the agent's opening statement for this specific recipient..."
                  className="w-full mt-2 p-2.5 text-xs bg-[var(--color-surface-muted)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-heading)] focus:outline-none focus:border-[var(--color-primary)]"
                />
              )}
            </div>

            {/* Call Action Button */}
            <div className="pt-2">
              {!calling ? (
                <>
                <Button
                  variant="primary"
                  size="lg"
                  onClick={handleStartAICall}
                  disabled={!telephonyReady || !toNumber.trim() || !selectedAgent}
                  leftIcon={<PhoneOutgoing className="w-4 h-4" />}
                  className="w-full font-semibold"
                >
                  Start AI Call
                </Button>
                {(!toNumber.trim() || !selectedAgent || !telephonyReady) && (
                  <p className="mt-1.5 text-[11px] text-[var(--color-muted)] text-center">
                    {!telephonyReady ? "Add a phone number in Phone & Voice to place calls." : !selectedAgent ? "Select an AI voice agent to continue." : "Enter a destination number to start the call."}
                  </p>
                )}
                </>
              ) : (
                <Button
                  variant="danger"
                  size="lg"
                  onClick={handleEndAICall}
                  leftIcon={<PhoneOff className="w-4 h-4" />}
                  className="w-full font-semibold"
                >
                  End AI Call
                </Button>
              )}
            </div>
          </div>
        </div>

        {/* Right Column: Live Conversation & Telemetry */}
        <div className="lg:col-span-6 space-y-4">
          <div className="p-5 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] shadow-xs space-y-4 flex flex-col h-full min-h-[420px]">
            <div className="flex items-center justify-between border-b border-[var(--color-border)] pb-3">
              <div className="flex items-center gap-2">
                <Radio className={`w-4 h-4 ${calling ? "text-emerald-500 animate-pulse" : "text-[var(--color-muted)]"}`} />
                <h3 className="text-sm font-semibold text-[var(--color-heading)]">Live Telemetry & Spoken Turns</h3>
              </div>
              {calling && callState !== "connected" ? (
                <div className="flex items-center gap-2">
                  <span className="w-2 h-2 rounded-full bg-amber-500 animate-ping" />
                  <span className="text-xs font-semibold text-amber-600">Ringing...</span>
                </div>
              ) : calling ? (
                <div className="flex items-center gap-2">
                  <span className="w-2 h-2 rounded-full bg-emerald-500 animate-ping" />
                  <span className="font-mono text-xs font-semibold text-emerald-600">
                    {Math.floor(callDuration / 60).toString().padStart(2, "0")}:
                    {(callDuration % 60).toString().padStart(2, "0")}
                  </span>
                </div>
              ) : (
                <span className="text-xs text-[var(--color-muted)]">Awaiting Call</span>
              )}
            </div>

            {calling && remoteHost && (
              <div className="text-[11px] leading-snug p-2.5 rounded-[var(--radius-main,0.375rem)] border border-amber-300 bg-amber-50 text-amber-800">
                This call is being handled by <span className="font-semibold">{remoteHost}</span>, not this server, so only the live
                call status is shown here. To see the live transcript and latency, point the Public Base URL at this
                server (for example with a tunnel to port 8000).
              </div>
            )}

            {/* Live Spoken Transcript */}
            <div
              ref={transcriptBoxRef}
              className="flex-1 overflow-y-auto p-3 bg-[var(--color-surface-muted)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] space-y-2.5 min-h-[240px] max-h-[340px]"
            >
              {transcriptMessages.length === 0 ? (
                <div className="h-full flex flex-col items-center justify-center text-[var(--color-muted)] text-xs text-center p-6 space-y-2">
                  <Bot className="w-8 h-8 opacity-30" />
                  <p>When an AI call connects, spoken turns and live speech recognition will stream here in real time.</p>
                </div>
              ) : (
                transcriptMessages.map((msg, idx) => (
                  <div
                    key={idx}
                    className={`flex flex-col ${msg.role === "user" ? "items-end" : "items-start"}`}
                  >
                    <div className="text-[10px] text-[var(--color-muted)] mb-0.5 capitalize">
                      {msg.role === "user" ? "Customer" : selectedAgent?.name || "AI Agent"}
                    </div>
                    <div
                      className={`p-2.5 rounded-[var(--radius-main,0.375rem)] max-w-[85%] text-xs ${msg.role === "user"
                          ? "bg-[var(--color-primary)] text-white font-medium"
                          : "bg-[var(--color-surface)] border border-[var(--color-border)] text-[var(--color-heading)]"
                        }`}
                    >
                      {msg.content}
                    </div>
                  </div>
                ))
              )}
            </div>

          </div>
        </div>
      </div>

      {/* AI Agent Call History DataTable */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-[var(--color-heading)]">AI Agent Call Records & History</h2>
          <span className="text-xs text-[var(--color-muted)]">{calls.length} records</span>
        </div>

        <DataTable
          columns={columns}
          data={calls}
          isLoading={loading}
          loadingMessage="Loading AI agent call records..."
          searchKey={["to_number", "from_number", "agent_name"]}
          searchPlaceholder="Search calls by phone number or agent name..."
          emptyTitle="No call records yet"
          emptyDescription="Place an outbound AI call to generate automated conversation logs."
          pagination={true}
          pageSize={10}
        />
      </div>

      {/* Call Details Drawer */}
      <Drawer
        isOpen={!!selectedCall}
        onClose={() => setSelectedCall(null)}
        title="AI Call Session Details"
        description={selectedCall?.call_sid || "Call Record"}
        size="md"
      >
        {selectedCall && (
          <div className="space-y-5 text-left text-xs">
            {/* Status & Timing */}
            <div className="grid grid-cols-2 gap-3 p-3 bg-[var(--color-surface-muted)] rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)]">
              <div>
                <span className="text-[var(--color-muted)] block text-[11px]">Call Status</span>
                <div className="mt-1">
                  <StatusIndicator status={selectedCall.status} />
                </div>
              </div>
              <div>
                <span className="text-[var(--color-muted)] block text-[11px]">Duration</span>
                <span className="font-mono font-medium text-[var(--color-heading)] text-xs mt-1 block">
                  {formatDuration(selectedCall.duration)}
                </span>
              </div>
            </div>

            {/* Conversation Summary & Lead Intelligence */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <h4 className="text-xs font-semibold text-[var(--color-heading)] flex items-center gap-1.5">
                  <Sparkles className="w-3.5 h-3.5 text-[var(--color-primary)]" />
                  Conversation Summary
                </h4>
                {selectedCall.transcript && selectedCall.transcript.length > 0 && (
                  <button
                    type="button"
                    onClick={() => handleGenerateSummary(selectedCall.id)}
                    disabled={analyzingCall}
                    className="text-[11px] text-[var(--color-primary)] hover:underline disabled:opacity-50 flex items-center gap-1"
                  >
                    <RefreshCw className={`w-3 h-3 ${analyzingCall ? "animate-spin" : ""}`} />
                    {analyzingCall ? "Analyzing..." : "Regenerate"}
                  </button>
                )}
              </div>
              <div className="px-3 pt-4 pb-3 border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] space-y-3">
                {selectedCall.summary ? (
                  <p className="text-xs leading-relaxed text-[var(--color-heading)] pt-0.5">{selectedCall.summary}</p>
                ) : (
                  <p className="text-xs text-[var(--color-muted)]">
                    {analyzingCall
                      ? "Generating a summary of this conversation..."
                      : selectedCall.transcript && selectedCall.transcript.length > 0
                        ? "No summary yet. Use Regenerate to create one from the transcript."
                        : "No conversation was recorded for this call, so there is nothing to summarize."}
                  </p>
                )}

                {(selectedCall.business_outcome || selectedCall.outcome || selectedCall.interest_level || selectedCall.lead_score !== undefined) && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    {(selectedCall.business_outcome || selectedCall.outcome) && (
                      <Badge variant="primary" size="sm">{selectedCall.business_outcome || selectedCall.outcome}</Badge>
                    )}
                    {selectedCall.interest_level && (
                      <Badge variant="neutral" size="sm">{selectedCall.interest_level}</Badge>
                    )}
                    {selectedCall.lead_score !== undefined && selectedCall.lead_score !== null && (
                      <button
                        type="button"
                        onClick={() => handleViewLeadScoring(selectedCall)}
                        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[var(--radius-main,0.375rem)] text-xs font-medium bg-[var(--color-background)] border border-[var(--color-border)] text-[var(--color-heading)] hover:border-[var(--color-primary)] hover:text-[var(--color-primary)] transition-colors cursor-pointer"
                        title="Open in Lead Intelligence"
                      >
                        <span>Lead Score: {selectedCall.lead_score}/100</span>
                        <ArrowUpRight className="w-3 h-3 text-[var(--color-muted)]" />
                      </button>
                    )}
                    {selectedCall.sentiment && (
                      <Badge variant="neutral" size="sm">{selectedCall.sentiment}</Badge>
                    )}
                  </div>
                )}

                {selectedCall.next_action && (
                  <div>
                    <span className="text-[var(--color-muted)] block text-[11px]">Recommended next step</span>
                    <span className="text-xs text-[var(--color-heading)]">{selectedCall.next_action}</span>
                  </div>
                )}

                {selectedCall.key_insights && selectedCall.key_insights.length > 0 && (
                  <div>
                    <span className="text-[var(--color-muted)] block text-[11px] mb-1">Key points</span>
                    <ul className="list-disc pl-4 space-y-0.5 text-xs text-[var(--color-heading)]">
                      {selectedCall.key_insights.map((k, i) => (
                        <li key={i}>{k}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            </div>

            {/* Agent Snapshot Info */}
            <div className="space-y-2">
              <h4 className="text-xs font-semibold text-[var(--color-heading)]">AI Agent Profile (Snapshot)</h4>
              <div className="p-3 border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] space-y-2">
                <div className="flex justify-between">
                  <span className="text-[var(--color-muted)]">Agent Name:</span>
                  <span className="font-medium text-[var(--color-heading)]">
                    {selectedCall.agent_name || "AI Receptionist"}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--color-muted)]">Scope:</span>
                  <span className="text-[var(--color-muted)]">
                    {(selectedCall.agent_scope || "ORGANIZATION").toLowerCase().replace(/^./, (c: string) => c.toUpperCase())}
                  </span>
                </div>
              </div>
            </div>

            {/* Spoken Transcript */}
            {selectedCall.transcript && selectedCall.transcript.length > 0 && (
              <div className="space-y-1.5">
                <h4 className="text-xs font-semibold text-[var(--color-heading)]">Conversation Transcript</h4>
                <div className="p-3 bg-[var(--color-background)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] max-h-96 overflow-y-auto">
                  <TranscriptChat
                    turns={selectedCall.transcript as any}
                    agentName={selectedCall.agent_name || "AI Agent"}
                    customerName="Customer"
                  />
                </div>
              </div>
            )}

            {/* Routing Identifiers */}
            <div className="space-y-2">
              <h4 className="text-xs font-semibold text-[var(--color-heading)]">Routing & Identifiers</h4>
              <div className="p-3 border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] space-y-2">
                <div className="flex justify-between">
                  <span className="text-[var(--color-muted)]">Destination (To):</span>
                  <span className="font-mono font-medium text-[var(--color-heading)]">{selectedCall.to_number}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--color-muted)]">Caller ID (From):</span>
                  <span className="font-mono text-[var(--color-muted)]">{selectedCall.from_number || "—"}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--color-muted)]">Call SID:</span>
                  <span className="flex items-center gap-1.5 min-w-0">
                    <span className="font-mono text-[var(--color-muted)] truncate max-w-[180px]" title={selectedCall.call_sid || ""}>
                      {selectedCall.call_sid || "—"}
                    </span>
                    {selectedCall.call_sid && (
                      <button
                        type="button"
                        aria-label="Copy call ID"
                        title="Copy call ID"
                        onClick={() => navigator.clipboard?.writeText(selectedCall.call_sid || "")}
                        className="p-1 rounded text-[var(--color-muted)] hover:text-[var(--color-primary)] hover:bg-[var(--color-surface-muted)]"
                      >
                        <Copy className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--color-muted)]">Started At:</span>
                  <span className="text-[var(--color-text)]">{new Date(selectedCall.created_at).toLocaleString()}</span>
                </div>
              </div>
            </div>
          </div>
        )}
      </Drawer>
    </div>
  );
}
