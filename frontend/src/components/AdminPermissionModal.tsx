import React, { useState } from "react";
import { Shield, X, Check, Loader2 } from "lucide-react";
import { UserSummary, UserPermissions, ViewScope } from "../types";
import { fetchApi } from "../api-client";
import { DEFAULT_USER_PERMISSIONS } from "../utils/permissions";

interface AdminPermissionModalProps {
  user: UserSummary;
  onClose: () => void;
  onSaved: (updated: UserSummary) => void;
}

const FULL_ACCESS: Required<UserPermissions> = {
  lead_intelligence: { view_scope: "all", export: true },
  agents: { view_scope: "all", create: true, update: true, delete: true },
  knowledge: { view: true, add: true, update: true, delete: true },
  contacts: { view_scope: "all", create: true, update: true, delete: true, import_export: true },
  campaigns: { view_scope: "all", create: true, update: true, delete: true },
  calls: { view_scope: "all", outbound: true },
  team: { view_users: true },
};

const RESTRICTED_OWN: Required<UserPermissions> = {
  lead_intelligence: { view_scope: "own", export: false },
  agents: { view_scope: "own", create: false, update: false, delete: false },
  knowledge: { view: true, add: false, update: false, delete: false },
  contacts: { view_scope: "own", create: true, update: false, delete: false, import_export: false },
  campaigns: { view_scope: "own", create: false, update: false, delete: false },
  calls: { view_scope: "own", outbound: true },
  team: { view_users: false },
};

function mergeWithDefaults(perms?: UserPermissions): Required<UserPermissions> {
  return {
    lead_intelligence: { ...DEFAULT_USER_PERMISSIONS.lead_intelligence, ...perms?.lead_intelligence },
    agents: { ...DEFAULT_USER_PERMISSIONS.agents, ...perms?.agents },
    knowledge: { ...DEFAULT_USER_PERMISSIONS.knowledge, ...perms?.knowledge },
    contacts: { ...DEFAULT_USER_PERMISSIONS.contacts, ...perms?.contacts },
    campaigns: { ...DEFAULT_USER_PERMISSIONS.campaigns, ...perms?.campaigns },
    calls: { ...DEFAULT_USER_PERMISSIONS.calls, ...perms?.calls },
    team: { ...DEFAULT_USER_PERMISSIONS.team, ...perms?.team },
  };
}

export const AdminPermissionModal: React.FC<AdminPermissionModalProps> = ({
  user,
  onClose,
  onSaved,
}) => {
  const [perms, setPerms] = useState<Required<UserPermissions>>(() => mergeWithDefaults(user.permissions));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const setScope = (
    mod: "lead_intelligence" | "agents" | "contacts" | "campaigns" | "calls",
    scope: ViewScope
  ) => {
    setPerms((prev) => ({
      ...prev,
      [mod]: { ...prev[mod], view_scope: scope },
    }));
  };

  const toggleBool = (mod: keyof UserPermissions, key: string) => {
    setPerms((prev) => {
      const current = prev[mod] as Record<string, unknown>;
      return {
        ...prev,
        [mod]: { ...current, [key]: !Boolean(current[key]) },
      };
    });
  };

  const handleSave = async () => {
    try {
      setSaving(true);
      setError(null);
      const updated = await fetchApi<UserSummary>(`/admin/users/${user.id}/permissions`, {
        method: "PUT",
        body: JSON.stringify({ permissions: perms }),
      });
      onSaved(updated);
    } catch (err: any) {
      setError(err?.message || "Failed to save permissions.");
    } finally {
      setSaving(false);
    }
  };

  const ScopeSelect: React.FC<{
    value: ViewScope;
    onChange: (v: ViewScope) => void;
    labels?: { none: string; own: string; all: string };
  }> = ({ value, onChange, labels }) => (
    <select
      value={value}
      onChange={(e) => onChange(e.target.value as ViewScope)}
      className="px-2.5 py-1.5 text-xs font-medium rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200"
    >
      <option value="none">{labels?.none ?? "None (Hidden)"}</option>
      <option value="own">{labels?.own ?? "Own Only"}</option>
      <option value="all">{labels?.all ?? "All Organization"}</option>
    </select>
  );

  const Toggle: React.FC<{ label: string; checked: boolean; onChange: () => void }> = ({
    label,
    checked,
    onChange,
  }) => (
    <label className="flex items-center justify-between gap-3 py-1 cursor-pointer select-none">
      <span className="text-xs text-slate-600 dark:text-slate-300">{label}</span>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        onClick={onChange}
        className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border-0 p-0.5 outline-none transition-colors duration-200 ease-in-out focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 ${
          checked ? "bg-indigo-600" : "bg-slate-300 dark:bg-slate-700"
        }`}
      >
        <span
          className={`pointer-events-none inline-block h-4 w-4 rounded-full bg-white shadow-sm transition-transform duration-200 ease-in-out ${
            checked ? "translate-x-4" : "translate-x-0"
          }`}
        />
      </button>
    </label>
  );

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-xs p-4">
      <div className="w-full max-w-2xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-700/80 shadow-2xl">
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200 dark:border-slate-800">
          <div className="flex items-center gap-3">
            <div className="p-2 rounded-xl bg-indigo-50 dark:bg-indigo-950/50 text-indigo-600 dark:text-indigo-400">
              <Shield className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-base font-semibold text-slate-900 dark:text-white">
                User Permissions — {user.username}
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400">{user.email}</p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="px-6 py-3 bg-slate-50 dark:bg-slate-800/40 border-b border-slate-200 dark:border-slate-800 flex flex-wrap items-center gap-2">
          <span className="text-xs font-medium text-slate-500 dark:text-slate-400 mr-1">Presets:</span>
          <button
            type="button"
            onClick={() => setPerms(FULL_ACCESS)}
            className="px-2.5 py-1 text-xs font-medium rounded-md bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800 hover:opacity-90"
          >
            Full Access
          </button>
          <button
            type="button"
            onClick={() => setPerms(mergeWithDefaults(DEFAULT_USER_PERMISSIONS))}
            className="px-2.5 py-1 text-xs font-medium rounded-md bg-indigo-50 text-indigo-700 dark:bg-indigo-950/50 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800 hover:opacity-90"
          >
            Standard User
          </button>
          <button
            type="button"
            onClick={() => setPerms(RESTRICTED_OWN)}
            className="px-2.5 py-1 text-xs font-medium rounded-md bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300 border border-amber-200 dark:border-amber-800 hover:opacity-90"
          >
            Restricted (Own Only)
          </button>
        </div>

        <div className="p-6 overflow-y-auto grid grid-cols-1 md:grid-cols-2 gap-4">
          {error && (
            <div className="md:col-span-2 p-3 rounded-lg bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-800 text-xs text-red-700 dark:text-red-300">
              {error}
            </div>
          )}

          {/* Lead Intelligence */}
          <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 space-y-2.5">
            <div className="flex items-center justify-between">
              <h4 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Lead Intelligence</h4>
              <ScopeSelect
                value={perms.lead_intelligence.view_scope || "own"}
                onChange={(v) => setScope("lead_intelligence", v)}
              />
            </div>
            <Toggle
              label="Export / Download Reports"
              checked={Boolean(perms.lead_intelligence.export)}
              onChange={() => toggleBool("lead_intelligence", "export")}
            />
          </div>

          {/* AI Agents */}
          <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 space-y-2">
            <div className="flex items-center justify-between">
              <h4 className="text-sm font-semibold text-slate-800 dark:text-slate-100">AI Agents</h4>
              <ScopeSelect
                value={perms.agents.view_scope || "all"}
                onChange={(v) => setScope("agents", v)}
              />
            </div>
            <Toggle label="Create Agent" checked={Boolean(perms.agents.create)} onChange={() => toggleBool("agents", "create")} />
            <Toggle label="Update / Edit Agent" checked={Boolean(perms.agents.update)} onChange={() => toggleBool("agents", "update")} />
            <Toggle label="Delete Agent" checked={Boolean(perms.agents.delete)} onChange={() => toggleBool("agents", "delete")} />
          </div>

          {/* Knowledge Base */}
          <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 space-y-2">
            <h4 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Knowledge Base</h4>
            <Toggle label="View Knowledge" checked={Boolean(perms.knowledge.view)} onChange={() => toggleBool("knowledge", "view")} />
            <Toggle label="Add / Upload Documents" checked={Boolean(perms.knowledge.add)} onChange={() => toggleBool("knowledge", "add")} />
            <Toggle label="Update / Reindex" checked={Boolean(perms.knowledge.update)} onChange={() => toggleBool("knowledge", "update")} />
            <Toggle label="Delete Documents" checked={Boolean(perms.knowledge.delete)} onChange={() => toggleBool("knowledge", "delete")} />
          </div>

          {/* Contacts */}
          <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 space-y-2">
            <div className="flex items-center justify-between">
              <h4 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Contacts</h4>
              <ScopeSelect
                value={perms.contacts.view_scope || "all"}
                onChange={(v) => setScope("contacts", v)}
              />
            </div>
            <Toggle label="Create Contact" checked={Boolean(perms.contacts.create)} onChange={() => toggleBool("contacts", "create")} />
            <Toggle label="Update Contact" checked={Boolean(perms.contacts.update)} onChange={() => toggleBool("contacts", "update")} />
            <Toggle label="Delete Contact" checked={Boolean(perms.contacts.delete)} onChange={() => toggleBool("contacts", "delete")} />
            <Toggle label="Import / Export CSV" checked={Boolean(perms.contacts.import_export)} onChange={() => toggleBool("contacts", "import_export")} />
          </div>

          {/* Campaigns */}
          <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 space-y-2">
            <div className="flex items-center justify-between">
              <h4 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Campaigns</h4>
              <ScopeSelect
                value={perms.campaigns.view_scope || "own"}
                onChange={(v) => setScope("campaigns", v)}
              />
            </div>
            <Toggle label="Create Campaign" checked={Boolean(perms.campaigns.create)} onChange={() => toggleBool("campaigns", "create")} />
            <Toggle label="Update / Pause Campaign" checked={Boolean(perms.campaigns.update)} onChange={() => toggleBool("campaigns", "update")} />
            <Toggle label="Delete Campaign" checked={Boolean(perms.campaigns.delete)} onChange={() => toggleBool("campaigns", "delete")} />
          </div>

          {/* Calls & Team */}
          <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 space-y-2">
            <div className="flex items-center justify-between">
              <h4 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Calls & Team</h4>
              <ScopeSelect
                value={perms.calls.view_scope || "own"}
                onChange={(v) => setScope("calls", v)}
              />
            </div>
            <Toggle label="Make Outbound Calls" checked={Boolean(perms.calls.outbound)} onChange={() => toggleBool("calls", "outbound")} />
            <Toggle label="Show Team Users" checked={Boolean(perms.team.view_users)} onChange={() => toggleBool("team", "view_users")} />
          </div>
        </div>

        <div className="flex items-center justify-end gap-3 px-6 py-4 border-t border-slate-200 dark:border-slate-800">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 text-xs font-medium rounded-lg border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={handleSave}
            disabled={saving}
            className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium rounded-lg bg-indigo-600 text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
            Save Permissions
          </button>
        </div>
      </div>
    </div>
  );
};
