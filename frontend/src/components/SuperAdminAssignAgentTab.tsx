import React, { useEffect, useState, useRef } from "react";
import { Bot, Building2, ArrowRight, CheckCircle2, RefreshCw, ChevronDown, Search } from "lucide-react";
import { Button } from "./ui/Button";
import { Input } from "./ui/Input";
import { Alert } from "./ui/Alert";
import { fetchApi } from "../api-client";

interface OrganizationItem {
  organization_id: string;
  org_name: string;
  is_active: boolean;
}

interface CustomAgentItem {
  agent_id: string;
  organization_id: string;
  org_name: string;
  name: string;
  role: string;
  status: string;
  voice_engine: string;
  company_name?: string | null;
  description?: string | null;
}

interface SuperAdminAssignAgentTabProps {
  organizations: OrganizationItem[];
}

export const SuperAdminAssignAgentTab: React.FC<SuperAdminAssignAgentTabProps> = ({
  organizations,
}) => {
  const [agents, setAgents] = useState<CustomAgentItem[]>([]);
  const [loadingAgents, setLoadingAgents] = useState(false);
  const [selectedAgentKey, setSelectedAgentKey] = useState<string>("");
  const [targetOrgId, setTargetOrgId] = useState<string>("");
  const [customName, setCustomName] = useState<string>("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [agentMenuOpen, setAgentMenuOpen] = useState(false);
  const [orgMenuOpen, setOrgMenuOpen] = useState(false);
  const [agentSearch, setAgentSearch] = useState("");
  const [orgSearch, setOrgSearch] = useState("");
  const agentMenuRef = useRef<HTMLDivElement>(null);
  const orgMenuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (agentMenuRef.current && !agentMenuRef.current.contains(e.target as Node)) {
        setAgentMenuOpen(false);
      }
      if (orgMenuRef.current && !orgMenuRef.current.contains(e.target as Node)) {
        setOrgMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const fetchCustomAgents = async () => {
    setLoadingAgents(true);
    setError(null);
    try {
      const data = await fetchApi<CustomAgentItem[]>("/superadmin/custom-agents");
      setAgents(data);
    } catch (e: any) {
      setError(e.message || "Failed to load custom agents");
    } finally {
      setLoadingAgents(false);
    }
  };

  useEffect(() => {
    fetchCustomAgents();
  }, []);

  const selectedAgent = agents.find(
    (a) => `${a.organization_id}::${a.agent_id}` === selectedAgentKey
  );

  const handleAssign = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedAgent || !targetOrgId) return;

    setSubmitting(true);
    setError(null);
    setSuccessMsg(null);
    try {
      const data = await fetchApi<{
        success: boolean;
        agent_id: string;
        organization_id: string;
        name: string;
        message?: string;
      }>("/superadmin/agents/assign", {
        method: "POST",
        body: JSON.stringify({
          source_agent_id: selectedAgent.agent_id,
          source_organization_id: selectedAgent.organization_id,
          target_organization_id: targetOrgId,
          new_name: customName.trim() || undefined,
        }),
      });
      setSuccessMsg(
        data.message ||
          `Agent "${data.name}" assigned to organization "${data.organization_id}" without knowledge base.`
      );
      setCustomName("");
    } catch (e: any) {
      setError(e.message || "Failed to assign agent");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-4">
      {error && (
        <Alert type="danger" onDismiss={() => setError(null)}>
          {error}
        </Alert>
      )}
      {successMsg && (
        <Alert type="success" onDismiss={() => setSuccessMsg(null)}>
          {successMsg}
        </Alert>
      )}

      <div className="p-5 space-y-5 rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)]">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h3 className="text-sm font-semibold text-[var(--color-heading)] flex items-center gap-2">
              <Bot className="w-4 h-4 text-indigo-500" />
              Assign Custom-Built Agent to Organization
            </h3>
            <p className="text-xs text-[var(--color-muted)] mt-1">
              Clone a custom-built agent configuration (prompts, voice, LLM, guardrails, and workflow) into any organization. Knowledge base documents and custom knowledge are excluded.
            </p>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={fetchCustomAgents}
            disabled={loadingAgents}
          >
            <RefreshCw className={`w-3.5 h-3.5 mr-1.5 ${loadingAgents ? "animate-spin" : ""}`} />
            Refresh
          </Button>
        </div>

        <form onSubmit={handleAssign} className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="space-y-1.5 relative" ref={agentMenuRef}>
              <label className="block text-xs font-medium text-[var(--color-heading)]">
                1. Select Custom-Built Agent
              </label>
              <button
                type="button"
                onClick={() => {
                  setAgentMenuOpen((v) => !v);
                  setOrgMenuOpen(false);
                }}
                className="w-full h-9 px-3 text-xs bg-[var(--color-surface)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-heading)] flex items-center justify-between gap-2 hover:border-[var(--color-primary)] focus:outline-none focus:border-[var(--color-primary)]"
              >
                <span className="truncate text-left">
                  {selectedAgent
                    ? `${selectedAgent.name} (${selectedAgent.org_name} · ${selectedAgent.status})`
                    : loadingAgents
                    ? "Loading custom agents..."
                    : agents.length === 0
                    ? "No custom agents found"
                    : "Choose a custom agent..."}
                </span>
                <ChevronDown className="w-3.5 h-3.5 shrink-0 text-[var(--color-muted)]" />
              </button>

              {agentMenuOpen && (
                <div className="absolute z-30 left-0 right-0 mt-1 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] shadow-lg overflow-hidden">
                  <div className="p-2 border-b border-[var(--color-border)] flex items-center gap-2">
                    <Search className="w-3.5 h-3.5 text-[var(--color-muted)] shrink-0" />
                    <input
                      type="text"
                      value={agentSearch}
                      onChange={(e: React.ChangeEvent<HTMLInputElement>) => setAgentSearch(e.target.value)}
                      placeholder="Search agent or organization..."
                      className="w-full text-xs bg-transparent text-[var(--color-heading)] focus:outline-none"
                    />
                  </div>
                  <div className="max-h-60 overflow-y-auto divide-y divide-[var(--color-border)]/40">
                    {agents
                      .filter((ag) => {
                        const q = agentSearch.trim().toLowerCase();
                        if (!q) return true;
                        return (
                          ag.name.toLowerCase().includes(q) ||
                          ag.org_name.toLowerCase().includes(q) ||
                          ag.role.toLowerCase().includes(q)
                        );
                      })
                      .map((ag) => {
                        const key = `${ag.organization_id}::${ag.agent_id}`;
                        const isSelected = key === selectedAgentKey;
                        return (
                          <button
                            key={key}
                            type="button"
                            onClick={() => {
                              setSelectedAgentKey(key);
                              if (!customName) setCustomName(ag.name);
                              setAgentMenuOpen(false);
                            }}
                            className={`w-full px-3 py-2 text-left text-xs hover:bg-[var(--color-primary)]/10 transition-colors ${
                              isSelected ? "bg-[var(--color-primary)]/15 font-medium" : ""
                            }`}
                          >
                            <div className="text-[var(--color-heading)] truncate">{ag.name}</div>
                            <div className="text-[11px] text-[var(--color-muted)] truncate">
                              {ag.org_name} · {ag.status} · {ag.role}
                            </div>
                          </button>
                        );
                      })}
                    {agents.length === 0 && (
                      <div className="px-3 py-3 text-xs text-[var(--color-muted)] text-center">
                        No custom agents found
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>

            <div className="space-y-1.5 relative" ref={orgMenuRef}>
              <label className="block text-xs font-medium text-[var(--color-heading)]">
                2. Select Target Organization
              </label>
              <button
                type="button"
                onClick={() => {
                  setOrgMenuOpen((v) => !v);
                  setAgentMenuOpen(false);
                }}
                className="w-full h-9 px-3 text-xs bg-[var(--color-surface)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-heading)] flex items-center justify-between gap-2 hover:border-[var(--color-primary)] focus:outline-none focus:border-[var(--color-primary)]"
              >
                <span className="truncate text-left">
                  {targetOrgId
                    ? (() => {
                        const org = organizations.find((o) => o.organization_id === targetOrgId);
                        return org ? `${org.org_name} (${org.organization_id})` : targetOrgId;
                      })()
                    : "Choose target organization..."}
                </span>
                <ChevronDown className="w-3.5 h-3.5 shrink-0 text-[var(--color-muted)]" />
              </button>

              {orgMenuOpen && (
                <div className="absolute z-30 left-0 right-0 mt-1 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] shadow-lg overflow-hidden">
                  <div className="p-2 border-b border-[var(--color-border)] flex items-center gap-2">
                    <Search className="w-3.5 h-3.5 text-[var(--color-muted)] shrink-0" />
                    <input
                      type="text"
                      value={orgSearch}
                      onChange={(e: React.ChangeEvent<HTMLInputElement>) => setOrgSearch(e.target.value)}
                      placeholder="Search organization..."
                      className="w-full text-xs bg-transparent text-[var(--color-heading)] focus:outline-none"
                    />
                  </div>
                  <div className="max-h-60 overflow-y-auto divide-y divide-[var(--color-border)]/40">
                    {organizations
                      .filter((org) => {
                        const q = orgSearch.trim().toLowerCase();
                        if (!q) return true;
                        return (
                          org.org_name.toLowerCase().includes(q) ||
                          org.organization_id.toLowerCase().includes(q)
                        );
                      })
                      .map((org) => {
                        const isSelected = org.organization_id === targetOrgId;
                        return (
                          <button
                            key={org.organization_id}
                            type="button"
                            onClick={() => {
                              setTargetOrgId(org.organization_id);
                              setOrgMenuOpen(false);
                            }}
                            className={`w-full px-3 py-2 text-left text-xs hover:bg-[var(--color-primary)]/10 transition-colors ${
                              isSelected ? "bg-[var(--color-primary)]/15 font-medium" : ""
                            }`}
                          >
                            <div className="text-[var(--color-heading)] truncate">{org.org_name}</div>
                            <div className="text-[11px] text-[var(--color-muted)] truncate">
                              {org.organization_id}
                            </div>
                          </button>
                        );
                      })}
                  </div>
                </div>
              )}
            </div>
          </div>

          <Input
            label="Agent Name in Target Organization (Optional)"
            type="text"
            value={customName}
            onChange={(e: React.ChangeEvent<HTMLInputElement>) => setCustomName(e.target.value)}
            placeholder={selectedAgent ? selectedAgent.name : "Defaults to source agent name"}
            leftIcon={<Building2 className="w-4 h-4" />}
          />

          {selectedAgent && (
            <div className="p-3 rounded-lg bg-[var(--color-surface-elevated,rgba(0,0,0,0.03))] border border-[var(--color-border)] text-xs space-y-1">
              <div className="font-medium text-[var(--color-heading)] flex items-center gap-1.5">
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500" />
                Selected: {selectedAgent.name}
              </div>
              <div className="text-[var(--color-muted)]">
                Role: {selectedAgent.role} · Source Org: {selectedAgent.org_name} · Voice Engine:{" "}
                {selectedAgent.voice_engine}
              </div>
              <div className="text-[var(--color-muted)]">
                Knowledge Base: Excluded (target organization will start with no attached documents or custom knowledge).
              </div>
            </div>
          )}

          <div className="flex justify-end">
            <Button
              type="submit"
              disabled={submitting || !selectedAgentKey || !targetOrgId}
            >
              {submitting ? "Assigning..." : "Assign Agent to Organization"}
              <ArrowRight className="w-3.5 h-3.5 ml-1.5" />
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
};
