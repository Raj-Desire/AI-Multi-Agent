
import React, { useState, useEffect } from "react";
import { UserSummary, OrganizationSummary, PlatformOverviewMetrics, PlatformCreditsResponse, VoiceProfile } from "../types";
import { fetchApi } from "../api-client";
import {
  Building2,
  Users,
  UserPlus,
  Key,
  Trash2,
  RefreshCw,
  PlusCircle,
  Mail,
  Lock,
  User,
  Shield,
  Layers,
  Sparkles,
  DollarSign,
  PhoneCall,
  Coins,
  ScrollText,
  Bot,
  Search,
  Wallet
} from "lucide-react";
import { SuperAdminAssignAgentTab } from "./SuperAdminAssignAgentTab";
import { Button } from "./ui/Button";
import { Input } from "./ui/Input";
import { Badge } from "./ui/Badge";
import { Modal } from "./ui/Modal";
import { Alert } from "./ui/Alert";
import { PasswordRules } from "./ui/PasswordRules";
import { isPasswordValid } from "../utils/password";
import { PageHeader } from "./ui/PageHeader";
import { StatusIndicator } from "./ui/StatusIndicator";
import { DataTable, Column } from "./ui/DataTable";
import { SuperAdminVoiceRulesTab } from "./SuperAdminVoiceRulesTab";
import { SuperAdminUsageCostTab } from "./SuperAdminUsageCostTab";
import { SuperAdminTwilioUsageTab } from "./SuperAdminTwilioUsageTab";
import { SuperAdminCreditsTab } from "./SuperAdminCreditsTab";
import { SuperAdminActivityLogTab } from "./SuperAdminActivityLogTab";
import { VoiceCredentialsTab } from "./VoiceCredentialsTab";
import { OrgVoiceEngineFields, OrgVoiceEngineValue, DEFAULT_ORG_VOICE } from "./OrgVoiceEngineFields";
import { indicApiFields } from "./IndicStackFields";
import { useAuth } from "../context/AuthContext";
import { ChangePasswordModal } from "./ChangePasswordModal";

export const SuperAdminPanel: React.FC = () => {
  const { user: currentUser } = useAuth();
  const [overview, setOverview] = useState<PlatformOverviewMetrics | null>(null);
  const [organizations, setOrganizations] = useState<OrganizationSummary[]>([]);
  const [users, setUsers] = useState<UserSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<string>("organizations");
  const [navSearch, setNavSearch] = useState("");

  // Filters
  const [selectedOrgFilter, setSelectedOrgFilter] = useState<string>("all");
  const [selectedRoleFilter, setSelectedRoleFilter] = useState<string>("all");

  // Create Organization modal
  const [showOrgModal, setShowOrgModal] = useState(false);
  const [orgName, setOrgName] = useState("");
  const [adminUsername, setAdminUsername] = useState("");
  const [adminEmail, setAdminEmail] = useState("");
  const [adminPassword, setAdminPassword] = useState("");
  const [orgMarket, setOrgMarket] = useState<"domestic" | "international">("international");
  const [isCreatingOrg, setIsCreatingOrg] = useState(false);
  const [orgVoice, setOrgVoice] = useState<OrgVoiceEngineValue>(DEFAULT_ORG_VOICE);
  // Voice credential health for every organization, from a single list request
  const [voiceProfiles, setVoiceProfiles] = useState<Record<string, VoiceProfile>>({});
  const [platformCredits, setPlatformCredits] = useState<PlatformCreditsResponse | null>(null);
  const [twilioBalance, setTwilioBalance] = useState<{ configured?: boolean; current_balance?: number | null; currency?: string } | null>(null);
  const [plivoBalance, setPlivoBalance] = useState<{ configured?: boolean; balance?: number | null; currency?: string; message?: string } | null>(null);
  const [voiceOrg, setVoiceOrg] = useState<{ id: string; name: string } | null>(null);

  // Create Admin modal
  const [showAdminModal, setShowAdminModal] = useState(false);
  const [targetOrgId, setTargetOrgId] = useState("");
  const [targetOrgName, setTargetOrgName] = useState("");
  const [extraAdminUser, setExtraAdminUser] = useState("");
  const [extraAdminEmail, setExtraAdminEmail] = useState("");
  const [extraAdminPass, setExtraAdminPass] = useState("");
  const [isCreatingAdmin, setIsCreatingAdmin] = useState(false);

  // Reset password modal
  const [selectedUser, setSelectedUser] = useState<UserSummary | null>(null);
  const [newPassword, setNewPassword] = useState("");
  const [confirmNewPassword, setConfirmNewPassword] = useState("");
  const [isResetting, setIsResetting] = useState(false);
  const [changePasswordOpen, setChangePasswordOpen] = useState(false);

  const loadData = async () => {
    try {
      setLoading(true);
      setError(null);
      const [overviewData, orgsData, usersData] = await Promise.all([
        fetchApi<PlatformOverviewMetrics>("/superadmin/overview"),
        fetchApi<OrganizationSummary[]>("/superadmin/organizations"),
        fetchApi<UserSummary[]>("/superadmin/users"),
      ]);
      setOverview(overviewData);
      setOrganizations(orgsData);
      setUsers(usersData);
      fetchApi<VoiceProfile[]>("/superadmin/voice-profiles")
        .then((list) => setVoiceProfiles(Object.fromEntries((list || []).map((p) => [p.organization_id as string, p]))))
        .catch(() => setVoiceProfiles({}));
      fetchApi<PlatformCreditsResponse>("/superadmin/platform-credits?days=30")
        .then((res) => setPlatformCredits(res))
        .catch(() => setPlatformCredits(null));
      fetchApi<{ configured?: boolean; balance?: { current_balance?: number | null; currency?: string }; current_balance?: number | null; currency?: string }>("/superadmin/twilio-account-usage")
        .then((res) => {
          setTwilioBalance({
            configured: res?.configured,
            current_balance: res?.balance?.current_balance ?? res?.current_balance ?? null,
            currency: res?.balance?.currency ?? res?.currency ?? "USD",
          });
        })
        .catch(() => setTwilioBalance(null));
      fetchApi<{ configured?: boolean; balance?: number | null; currency?: string; message?: string }>("/superadmin/plivo-account-balance")
        .then((res) => setPlivoBalance(res))
        .catch(() => setPlivoBalance(null));
    } catch (err: any) {
      setError(err.message || "Failed to load superadmin telemetry.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const handleCreateOrganization = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccessMsg(null);
    setIsCreatingOrg(true);

    try {
      const res = await fetchApi<UserSummary>("/superadmin/organizations", {
        method: "POST",
        body: JSON.stringify({
          org_name: orgName,
          admin_username: adminUsername,
          admin_email: adminEmail,
          admin_password: adminPassword,
          market: orgMarket,
          voice_engine: orgVoice.voiceEngine,
          voice_access: orgVoice.voiceAccess,
          credit_priority: orgVoice.creditPriority || "credits_first",
          import_platform_keys: orgVoice.importPlatform,
          ...(orgVoice.engineKey ? { engine_key: orgVoice.engineKey } : {}),
          ...(orgVoice.voiceEngine === "custom" &&
          (orgVoice.voiceAccess === "cartesia" || orgVoice.voiceAccess === "both") &&
          orgVoice.ttsKey
            ? { tts_key: orgVoice.ttsKey }
            : {}),
          ...(orgVoice.voiceEngine === "custom" ? indicApiFields(orgVoice.indic) : {}),
        }),
      });

      setSuccessMsg(`Organization '${orgName}' & Admin '${res.email}' provisioned successfully.`);
      setShowOrgModal(false);
      setOrgName("");
      setAdminUsername("");
      setAdminEmail("");
      setAdminPassword("");
      setOrgMarket("international");
      setOrgVoice(DEFAULT_ORG_VOICE);
      await loadData();
    } catch (err: any) {
      // Never leave typed keys behind after a failed attempt; keep the non-secret choices
      setOrgVoice((v) => ({ ...v, engineKey: "", ttsKey: "", indic: { ...v.indic, key: "" } }));
      setError(err.message || "Failed to provision organization.");
    } finally {
      setIsCreatingOrg(false);
    }
  };

  const handleCreateExtraAdmin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!targetOrgId) return;

    setError(null);
    setSuccessMsg(null);
    setIsCreatingAdmin(true);

    try {
      const res = await fetchApi<UserSummary>("/superadmin/admins", {
        method: "POST",
        body: JSON.stringify({
          username: extraAdminUser,
          email: extraAdminEmail,
          password: extraAdminPass,
          organization_id: targetOrgId,
          org_name: targetOrgName,
        }),
      });

      setSuccessMsg(`Admin '${res.username}' assigned to '${targetOrgName}'.`);
      setShowAdminModal(false);
      setExtraAdminUser("");
      setExtraAdminEmail("");
      setExtraAdminPass("");
      await loadData();
    } catch (err: any) {
      setError(err.message || "Failed to assign admin.");
    } finally {
      setIsCreatingAdmin(false);
    }
  };

  const openPasswordModal = (u: UserSummary) => {
    if (currentUser?.id === u.id) {
      setChangePasswordOpen(true);
      return;
    }
    setNewPassword("");
    setConfirmNewPassword("");
    setSelectedUser(u);
  };

  const closeResetPasswordModal = () => {
    setSelectedUser(null);
    setNewPassword("");
    setConfirmNewPassword("");
  };

  const handleResetPasswordSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedUser || !newPassword || newPassword !== confirmNewPassword) return;

    setError(null);
    setSuccessMsg(null);
    setIsResetting(true);

    try {
      await fetchApi<{ message: string }>(`/superadmin/users/${selectedUser.id}/password`, {
        method: "PUT",
        body: JSON.stringify({ new_password: newPassword }),
      });

      setSuccessMsg(`Password for '${selectedUser.email}' updated.`);
      closeResetPasswordModal();
    } catch (err: any) {
      setError(err.message || "Failed to update password.");
    } finally {
      setIsResetting(false);
    }
  };

  // SuperAdmin user deletion confirmation modal state
  const [userToDelete, setUserToDelete] = useState<UserSummary | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  const confirmDeleteUser = async () => {
    if (!userToDelete) return;

    setError(null);
    setSuccessMsg(null);
    setIsDeleting(true);

    try {
      await fetchApi(`/superadmin/users/${userToDelete.id}`, { method: "DELETE" });
      setSuccessMsg(`User account '${userToDelete.email}' permanently deleted.`);
      setUserToDelete(null);
      await loadData();
    } catch (err: any) {
      setError(err.message || "Failed to delete user.");
    } finally {
      setIsDeleting(false);
    }
  };

  const filteredUsers = users.filter((u) => {
    const matchOrg = selectedOrgFilter === "all" || u.organization_id === selectedOrgFilter;
    const matchRole = selectedRoleFilter === "all" || u.role === selectedRoleFilter;
    return matchOrg && matchRole;
  });

  const orgColumns: Column<OrganizationSummary>[] = [
    {
      key: "org_name",
      header: "Organization",
      sortable: true,
      render: (org) => (
        <div className="flex items-center gap-2.5">
          <div className="w-7 h-7 rounded bg-[var(--color-surface-muted)] text-[var(--color-heading)] flex items-center justify-center font-medium text-xs border border-[var(--color-border)]">
            <Building2 className="w-3.5 h-3.5" />
          </div>
          <div>
            <div className="font-medium text-xs text-[var(--color-heading)]">{org.org_name}</div>
            <div className="text-[10px] font-mono text-[var(--color-muted)]">{org.organization_id}</div>
          </div>
        </div>
      ),
    },
    {
      key: "admin_count",
      header: "Admins",
      sortable: true,
      render: (org) => (
        <span className="font-mono text-xs text-[var(--color-heading)]">{org.admin_count}</span>
      ),
    },
    {
      key: "user_count",
      header: "Total Members",
      sortable: true,
      render: (org) => (
        <span className="font-mono text-xs text-[var(--color-heading)]">{org.user_count}</span>
      ),
    },
    {
      key: "is_active",
      header: "Status",
      render: (org) => (
        <StatusIndicator
          status={org.is_active ? "active" : "idle"}
          label={org.is_active ? "Active" : "Suspended"}
        />
      ),
    },
    {
      key: "voice_health",
      header: "Voice",
      render: (org) => {
        const p = voiceProfiles[org.organization_id];
        if (!p) return <span className="text-[11px] text-[var(--color-muted)]">—</span>;
        const slots = [p.engine, ...(p.tts_engine === "cartesia" || p.tts?.configured ? [p.tts] : [])];
        const engineName = p.tts_engine === "cartesia" ? "Cartesia" : p.tts_engine === "aura" ? "Aura" : "Platform";
        const health =
          p.credential_mode !== "own" || !p.configured
            ? { label: "Platform-billed", variant: "neutral" as const }
            : slots.every((x) => x?.configured && x.status === "valid")
              ? { label: "Valid", variant: "success" as const }
              : { label: "Needs attention", variant: "warning" as const };
        return (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] text-[var(--color-heading)]">{engineName}</span>
            <Badge variant={health.variant}>{health.label}</Badge>
          </div>
        );
      },
    },
    {
      key: "actions",
      header: "Actions",
      className: "text-right",
      render: (org) => (
        <div className="flex flex-wrap justify-end gap-1.5">
          <Button
            variant="outline"
            size="sm"
            onClick={() => setVoiceOrg({ id: org.organization_id, name: org.org_name })}
            className="h-7 px-2 text-xs"
          >
            Voice &amp; Credentials
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              setTargetOrgId(org.organization_id);
              setTargetOrgName(org.org_name);
              setShowAdminModal(true);
            }}
            className="h-7 px-2 text-xs"
          >
            Add Admin
          </Button>
        </div>
      ),
    },
  ];

  const userColumns: Column<UserSummary>[] = [
    {
      key: "username",
      header: "User",
      sortable: true,
      render: (u) => (
        <div>
          <div className="font-medium text-xs text-[var(--color-heading)]">{u.username}</div>
          <div className="text-[11px] text-[var(--color-muted)]">{u.email}</div>
        </div>
      ),
    },
    {
      key: "org_name",
      header: "Tenant Organization",
      sortable: true,
      render: (u) => (
        <span className="text-xs text-[var(--color-heading)] font-medium">
          {u.org_name || u.organization_id}
        </span>
      ),
    },
    {
      key: "role",
      header: "Role",
      sortable: true,
      render: (u) => (
        <Badge
          variant={u.role === "superadmin" ? "warning" : u.role === "admin" ? "primary" : "default"}
          size="sm"
        >
          {u.role}
        </Badge>
      ),
    },
    {
      key: "created_at",
      header: "Created",
      sortable: true,
      render: (u) => (
        <span className="text-xs text-[var(--color-muted)]">
          {u.created_at ? new Date(u.created_at).toLocaleDateString() : "—"}
        </span>
      ),
    },
    {
      key: "actions",
      header: "Actions",
      className: "text-right",
      render: (u) => (
        <div className="flex items-center justify-end gap-1">
          <Button
            variant="ghost"
            size="sm"
            onClick={() => openPasswordModal(u)}
            className="h-7 px-2 text-xs"
            title={currentUser?.id === u.id ? "Change Password" : "Reset Password"}
          >
            <Key className="w-3.5 h-3.5" />
          </Button>
          {u.role !== "superadmin" && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setUserToDelete(u)}
              className="h-7 px-2 text-xs text-[var(--color-danger)] hover:bg-[var(--color-danger)]/10"
              title="Delete Account"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </Button>
          )}
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <PageHeader
        title="Admin Control"
        description="Multi-tenant tenant governance, root organization provisioning, and global accounts."
        badge={<Badge variant="warning" size="sm">SuperAdmin Root</Badge>}
        actions={
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={loadData}
              isLoading={loading}
              leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
            >
              Sync Telemetry
            </Button>
            <Button
              variant="primary"
              size="sm"
              onClick={() => setShowOrgModal(true)}
              leftIcon={<PlusCircle className="w-3.5 h-3.5" />}
            >
              Provision Org
            </Button>
          </div>
        }
      />

      {/* Compact Summary Strip */}
      <div className="rounded-[var(--radius-main,0.5rem)] border border-[var(--color-border)] bg-[var(--color-surface)] px-4 py-3">
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 divide-y sm:divide-y-0 sm:divide-x divide-[var(--color-border)]/60">
          <div className="sm:pr-4">
            <span className="text-[11px] uppercase tracking-wider text-[var(--color-muted)] font-medium">Organizations</span>
            <div className="text-lg font-semibold text-[var(--color-heading)] mt-0.5 font-mono">
              {overview?.total_organizations || organizations.length}
            </div>
          </div>
          <div className="sm:px-4 pt-2 sm:pt-0">
            <span className="text-[11px] uppercase tracking-wider text-[var(--color-muted)] font-medium">Total Accounts</span>
            <div className="text-lg font-semibold text-[var(--color-heading)] mt-0.5 font-mono">
              {overview?.total_accounts || overview?.total_users || users.length}
            </div>
          </div>
          <div className="sm:pl-4 pt-2 sm:pt-0">
            <span className="text-[11px] uppercase tracking-wider text-[var(--color-muted)] font-medium">Tenant Admins</span>
            <div className="text-lg font-semibold text-[var(--color-heading)] mt-0.5 font-mono">
              {overview?.total_admins || 0}
            </div>
          </div>
        </div>
      </div>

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

      {/* Sarvam-Style Sub-Sidebar + Content Layout */}
      <div className="flex flex-col lg:flex-row gap-6 items-start">
        <aside className="w-full lg:w-56 shrink-0 space-y-4">
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-[var(--color-muted)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="text"
              value={navSearch}
              onChange={(e) => setNavSearch(e.target.value)}
              placeholder="Search sections..."
              className="w-full pl-8 pr-3 py-1.5 text-xs rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] text-[var(--color-heading)] placeholder:text-[var(--color-muted)] focus:outline-none focus:ring-1 focus:ring-[var(--color-primary)]"
            />
          </div>

          {[
            {
              group: "Directory & Access",
              items: [
                { id: "organizations", label: "Organizations", icon: <Building2 className="w-3.5 h-3.5" /> },
                { id: "users", label: "Users", icon: <Users className="w-3.5 h-3.5" /> },
                { id: "assign_agent", label: "Assign Agent", icon: <Bot className="w-3.5 h-3.5" /> },
              ],
            },
            {
              group: "Billing & Telemetry",
              items: [
                { id: "balances", label: "Provider Balances", icon: <Wallet className="w-3.5 h-3.5" /> },
                { id: "credits", label: "Credits", icon: <Coins className="w-3.5 h-3.5" /> },
                { id: "cost_tracking", label: "Usage & Cost", icon: <DollarSign className="w-3.5 h-3.5" /> },
                { id: "twilio_usage", label: "Twilio", icon: <PhoneCall className="w-3.5 h-3.5" /> },
              ],
            },
            {
              group: "Governance",
              items: [
                { id: "voice_rules", label: "Voice Rules", icon: <Sparkles className="w-3.5 h-3.5" /> },
                { id: "activity_log", label: "Activity Log", icon: <ScrollText className="w-3.5 h-3.5" /> },
              ],
            },
          ].map((section) => {
            const filtered = section.items.filter((item) =>
              item.label.toLowerCase().includes(navSearch.trim().toLowerCase())
            );
            if (filtered.length === 0) return null;
            return (
              <div key={section.group} className="space-y-1">
                <div className="px-2.5 text-[11px] font-medium text-[var(--color-muted)]">
                  {section.group}
                </div>
                <nav className="space-y-0.5">
                  {filtered.map((item) => {
                    const isActive = activeTab === item.id;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => setActiveTab(item.id)}
                        className={`w-full flex items-center gap-2.5 px-2.5 py-1.5 text-xs rounded-[var(--radius-main,0.375rem)] transition-colors text-left ${
                          isActive
                            ? "bg-[var(--color-surface)] border border-[var(--color-border)] font-medium text-[var(--color-heading)] shadow-2xs"
                            : "text-[var(--color-muted)] hover:text-[var(--color-heading)] hover:bg-[var(--color-surface)]/60 border border-transparent"
                        }`}
                      >
                        {item.icon}
                        <span>{item.label}</span>
                      </button>
                    );
                  })}
                </nav>
              </div>
            );
          })}
        </aside>

        <div className="flex-1 min-w-0 w-full">

      {/* TAB 1: Organizations Directory */}
      {activeTab === "organizations" && (
        <div className="space-y-3">
          <DataTable
            columns={orgColumns}
            data={organizations}
            isLoading={loading}
            loadingMessage="Loading tenant organizations..."
            searchKey="org_name"
            searchPlaceholder="Search organizations by name or ID..."
            emptyTitle="No organizations provisioned"
            emptyDescription="Create a tenant organization to isolate data, voice settings, and members."
            pagination={true}
            pageSize={10}
          />
        </div>
      )}

      {/* TAB 2: Global User Accounts */}
      {activeTab === "users" && (
        <div className="space-y-3">
          {/* Org & Role Filter Bar */}
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex items-center gap-1.5 text-xs">
              <span className="text-[var(--color-muted)]">Organization:</span>
              <select
                value={selectedOrgFilter}
                onChange={(e) => setSelectedOrgFilter(e.target.value)}
                className="h-8 text-xs px-2 rounded bg-[var(--color-surface)] border border-[var(--color-border)] text-[var(--color-heading)] focus:outline-none"
              >
                <option value="all">All Organizations ({organizations.length})</option>
                {organizations.map((org) => (
                  <option key={org.organization_id} value={org.organization_id}>
                    {org.org_name}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex items-center gap-1.5 text-xs">
              <span className="text-[var(--color-muted)]">Role:</span>
              <select
                value={selectedRoleFilter}
                onChange={(e) => setSelectedRoleFilter(e.target.value)}
                className="h-8 text-xs px-2 rounded bg-[var(--color-surface)] border border-[var(--color-border)] text-[var(--color-heading)] focus:outline-none"
              >
                <option value="all">All Roles</option>
                <option value="superadmin">SuperAdmin</option>
                <option value="admin">Admin</option>
                <option value="user">User</option>
              </select>
            </div>
          </div>

          <DataTable
            columns={userColumns}
            data={filteredUsers}
            isLoading={loading}
            loadingMessage="Loading global accounts..."
            searchKey="username"
            searchPlaceholder="Search users across all tenants..."
            emptyTitle="No accounts match filter criteria"
            emptyDescription="Adjust your organization or role filters."
            pagination={true}
            pageSize={10}
          />
        </div>
      )}

      {/* TAB 3: Organization Credits & Subscriptions */}
      {activeTab === "credits" && (
        <SuperAdminCreditsTab />
      )}

      {/* TAB 4: Usage & Cost Tracking (SuperAdmin Only) */}
      {activeTab === "cost_tracking" && (
        <SuperAdminUsageCostTab />
      )}

      {/* TAB 4: Twilio Native Account Usage & Billing Telemetry */}
      {activeTab === "twilio_usage" && (
        <SuperAdminTwilioUsageTab />
      )}

      {/* TAB 5: AI Voice Rules & Intelligence */}
      {activeTab === "activity_log" && (
        <SuperAdminActivityLogTab />
      )}

      {activeTab === "voice_rules" && (
        <SuperAdminVoiceRulesTab />
      )}

      {activeTab === "assign_agent" && (
        <SuperAdminAssignAgentTab organizations={organizations} />
      )}

      {/* Provider Balances Sub-Page */}
      {activeTab === "balances" && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            <div className="p-4 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] shadow-xs">
              <span className="text-xs text-[var(--color-muted)] font-medium">Voice Engine Dollars Remaining</span>
              <div className="text-xl font-semibold text-amber-600 dark:text-amber-400 mt-1 font-mono">
                {platformCredits?.voice_engine?.balance !== null && platformCredits?.voice_engine?.balance !== undefined
                  ? `$${platformCredits.voice_engine.balance.toFixed(2)}`
                  : platformCredits?.voice_engine?.connected
                  ? "Active"
                  : "Not Configured"}
              </div>
              <div className="text-[11px] text-[var(--color-muted)] mt-0.5 truncate" title={platformCredits?.voice_engine?.message || platformCredits?.voice_engine?.project_name || ""}>
                {platformCredits?.voice_engine?.requires_billing_scope
                  ? "Needs 'billing:read' scope on key"
                  : platformCredits?.voice_engine?.project_name || "Real-Time Spoken AI"}
              </div>
            </div>

            <div className="p-4 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] shadow-xs">
              <span className="text-xs text-[var(--color-muted)] font-medium">Sonic Model Credits Remaining</span>
              <div className="text-xl font-semibold text-indigo-600 dark:text-indigo-400 mt-1 font-mono">
                {platformCredits?.sonic_credits?.remaining_credits !== null && platformCredits?.sonic_credits?.remaining_credits !== undefined
                  ? platformCredits.sonic_credits.remaining_credits.toLocaleString()
                  : platformCredits?.sonic_credits?.connected
                  ? "Active"
                  : "Not Configured"}
              </div>
              <div className="text-[11px] text-[var(--color-muted)] mt-0.5 truncate" title={platformCredits?.sonic_credits?.message || ""}>
                {platformCredits?.sonic_credits?.message || "Character / TTS credits"} · ~$0.075 / 1k chars
              </div>
            </div>

            <div className="p-4 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] shadow-xs">
              <span className="text-xs text-[var(--color-muted)] font-medium">Sonic Voice Agent Remaining</span>
              <div className="text-xl font-semibold text-emerald-600 dark:text-emerald-400 mt-1 font-mono">
                {platformCredits?.sonic_credits?.remaining_agent_dollars !== null && platformCredits?.sonic_credits?.remaining_agent_dollars !== undefined
                  ? `$${platformCredits.sonic_credits.remaining_agent_dollars.toFixed(2)}`
                  : platformCredits?.sonic_credits?.connected
                  ? "Active"
                  : "Not Configured"}
              </div>
              <div className="text-[11px] text-[var(--color-muted)] mt-0.5 truncate" title={platformCredits?.sonic_credits?.message || ""}>
                {platformCredits?.sonic_credits?.message || "Voice agent dollar balance"} · ~$0.03/min
              </div>
            </div>

            <div className="p-4 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] shadow-xs">
              <span className="text-xs text-[var(--color-muted)] font-medium">Today&apos;s Platform Expense</span>
              {(() => {
                const todayIso = new Date().toISOString().slice(0, 10);
                const todayRow = (platformCredits?.daily_expenses || []).find((d) => d.date === todayIso);
                return (
                  <>
                    <div className="text-xl font-semibold text-rose-600 dark:text-rose-400 mt-1 font-mono">
                      ${(todayRow?.total_cost ?? 0).toFixed(3)}
                    </div>
                    <div className="text-[11px] text-[var(--color-muted)] mt-0.5">
                      {todayRow ? `${todayRow.total_calls} calls · ${todayRow.billed_minutes} mins` : "No calls today"}
                    </div>
                  </>
                );
              })()}
            </div>

            <div className="p-4 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] shadow-xs">
              <span className="text-xs text-[var(--color-muted)] font-medium">Twilio Available Balance</span>
              <div className="text-xl font-semibold text-emerald-600 dark:text-emerald-400 mt-1 font-mono">
                {twilioBalance?.current_balance !== null && twilioBalance?.current_balance !== undefined
                  ? `$${twilioBalance.current_balance.toFixed(2)}`
                  : twilioBalance?.configured
                  ? "Active"
                  : "--"}
              </div>
              <div className="text-[11px] text-[var(--color-muted)] mt-0.5 truncate">
                {twilioBalance?.currency || "USD"} · ~$0.014/min (US outbound)
              </div>
            </div>

            <div className="p-4 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] shadow-xs">
              <span className="text-xs text-[var(--color-muted)] font-medium">Plivo Available Balance</span>
              <div className="text-xl font-semibold text-emerald-600 dark:text-emerald-400 mt-1 font-mono">
                {plivoBalance?.balance !== null && plivoBalance?.balance !== undefined
                  ? `$${plivoBalance.balance.toFixed(2)}`
                  : plivoBalance?.configured
                  ? "Active"
                  : "--"}
              </div>
              <div className="text-[11px] text-[var(--color-muted)] mt-0.5 truncate" title={plivoBalance?.message || ""}>
                {plivoBalance?.configured ? `${plivoBalance?.currency || "USD"} · ~$0.0085/min (domestic)` : (plivoBalance?.message || "Not configured")}
              </div>
            </div>
          </div>
        </div>
      )}
        </div>
      </div>

      {/* Provision Organization Modal */}
      <Modal
        isOpen={showOrgModal}
        onClose={() => { setShowOrgModal(false); setOrgVoice(DEFAULT_ORG_VOICE); }}
        title="Provision Tenant Organization"
        description="Creates an isolated tenant organization and primary administrator account."
      >
        <form onSubmit={handleCreateOrganization} className="space-y-4">
          <Input
            label="Organization Brand Name"
            type="text"
            required
            value={orgName}
            onChange={(e) => setOrgName(e.target.value)}
            placeholder="e.g. Acme Telecom AI"
            leftIcon={<Building2 className="w-4 h-4" />}
          />
          <div className="space-y-1.5">
            <label htmlFor="org-market" className="block text-xs font-medium text-[var(--color-heading)]">
              Market
            </label>
            <select
              id="org-market"
              value={orgMarket}
              onChange={(e) => setOrgMarket(e.target.value as "domestic" | "international")}
              className="w-full h-9 px-3 text-xs bg-[var(--color-surface)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-heading)] focus:outline-none focus:border-[var(--color-primary)]"
            >
              <option value="domestic">Domestic (customers in India)</option>
              <option value="international">International</option>
            </select>
            <p className="text-[11px] text-[var(--color-muted)]">Decides which telephony network carries this organization's calls.</p>
          </div>
          <Input
            label="Admin Full Name"
            type="text"
            required
            value={adminUsername}
            onChange={(e) => setAdminUsername(e.target.value)}
            placeholder="e.g. Sarah Jenkins"
            leftIcon={<User className="w-4 h-4" />}
          />
          <Input
            label="Admin Email Address"
            type="email"
            required
            value={adminEmail}
            onChange={(e) => setAdminEmail(e.target.value)}
            placeholder="admin@acmetelecom.com"
            leftIcon={<Mail className="w-4 h-4" />}
          />
          <Input
            label="Admin Password"
            type="password"
            required
            value={adminPassword}
            onChange={(e) => setAdminPassword(e.target.value)}
            placeholder="••••••••••••"
            leftIcon={<Lock className="w-4 h-4" />}
          />
          <PasswordRules password={adminPassword} />
          <OrgVoiceEngineFields value={orgVoice} onChange={setOrgVoice} />
          <div className="pt-2 flex justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              size="md"
              onClick={() => { setShowOrgModal(false); setOrgVoice(DEFAULT_ORG_VOICE); }}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant="primary"
              size="md"
              isLoading={isCreatingOrg}
              disabled={!isPasswordValid(adminPassword)}
            >
              Provision Organization
            </Button>
          </div>
        </form>
      </Modal>

      <Modal
        isOpen={!!voiceOrg}
        onClose={() => { setVoiceOrg(null); loadData(); }}
        title="Voice & Credentials"
        description={voiceOrg ? `Voice engine and keys for '${voiceOrg.name}'.` : undefined}
        maxWidth="lg"
      >
        {voiceOrg && <VoiceCredentialsTab organizationId={voiceOrg.id} canManage />}
      </Modal>

      {/* Assign Extra Admin Modal */}
      <Modal
        isOpen={showAdminModal}
        onClose={() => setShowAdminModal(false)}
        title="Assign Organization Admin"
        description={`Add an administrator account to '${targetOrgName}'.`}
      >
        <form onSubmit={handleCreateExtraAdmin} className="space-y-4">
          <Input
            label="Admin Name"
            type="text"
            required
            value={extraAdminUser}
            onChange={(e) => setExtraAdminUser(e.target.value)}
            placeholder="e.g. John Doe"
            leftIcon={<User className="w-4 h-4" />}
          />
          <Input
            label="Work Email"
            type="email"
            required
            value={extraAdminEmail}
            onChange={(e) => setExtraAdminEmail(e.target.value)}
            placeholder="john@organization.com"
            leftIcon={<Mail className="w-4 h-4" />}
          />
          <Input
            label="Password"
            type="password"
            required
            value={extraAdminPass}
            onChange={(e) => setExtraAdminPass(e.target.value)}
            placeholder="••••••••••••"
            leftIcon={<Lock className="w-4 h-4" />}
          />
          <PasswordRules password={extraAdminPass} />
          <div className="pt-2 flex justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              size="md"
              onClick={() => setShowAdminModal(false)}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant="primary"
              size="md"
              isLoading={isCreatingAdmin}
              disabled={!isPasswordValid(extraAdminPass)}
            >
              Assign Administrator
            </Button>
          </div>
        </form>
      </Modal>

      {/* SuperAdmin Password Reset Modal */}
      <Modal
        isOpen={!!selectedUser}
        onClose={closeResetPasswordModal}
        title="Reset Password"
        description={`Set a new login password for ${selectedUser?.email || "account"}.`}
        maxWidth="sm"
        footer={
          <>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={closeResetPasswordModal}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant="primary"
              size="sm"
              isLoading={isResetting}
              onClick={handleResetPasswordSubmit as any}
              disabled={!isPasswordValid(newPassword) || newPassword !== confirmNewPassword}
            >
              Update password
            </Button>
          </>
        }
      >
        <form onSubmit={handleResetPasswordSubmit} className="space-y-4">
          <Input
            label="New password"
            type="password"
            required
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            autoComplete="new-password"
          />
          <PasswordRules password={newPassword} />
          <Input
            label="Confirm new password"
            type="password"
            required
            value={confirmNewPassword}
            onChange={(e) => setConfirmNewPassword(e.target.value)}
            autoComplete="new-password"
            error={confirmNewPassword && confirmNewPassword !== newPassword ? "Passwords do not match." : null}
          />
        </form>
      </Modal>

      <ChangePasswordModal
        isOpen={changePasswordOpen}
        onClose={() => setChangePasswordOpen(false)}
      />

      {/* Delete User Account Confirmation Modal */}
      <Modal
        isOpen={!!userToDelete}
        onClose={() => setUserToDelete(null)}
        title="Delete User Account"
        description="Are you sure you want to permanently delete this user account across the platform?"
        maxWidth="sm"
        footer={
          <>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setUserToDelete(null)}
              disabled={isDeleting}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant="danger"
              size="sm"
              isLoading={isDeleting}
              leftIcon={<Trash2 className="w-3.5 h-3.5" />}
              onClick={confirmDeleteUser}
            >
              Delete Account
            </Button>
          </>
        }
      >
        <div className="space-y-3 text-xs">
          <div className="flex items-start gap-3 p-3 rounded-[var(--radius-main,0.375rem)] bg-[var(--color-surface-muted)] border border-[var(--color-border)]">
            <div className="w-8 h-8 rounded-full bg-rose-500/10 text-rose-500 flex items-center justify-center shrink-0">
              <Trash2 className="w-4 h-4" />
            </div>
            <div className="min-w-0 flex-1">
              <p className="font-semibold text-[var(--color-heading)] truncate">
                {userToDelete?.username}
              </p>
              <p className="text-[11px] text-[var(--color-muted)] truncate">
                {userToDelete?.email}
              </p>
              <div className="flex items-center gap-1.5 mt-1.5">
                <span className="px-1.5 py-0.5 rounded text-[10px] font-mono bg-[var(--color-surface)] border border-[var(--color-border)] text-[var(--color-heading)]">
                  {userToDelete?.org_name || userToDelete?.organization_id}
                </span>
                <span className="capitalize text-[10px] text-[var(--color-muted)] font-medium">
                  {userToDelete?.role}
                </span>
              </div>
            </div>
          </div>
          <p className="text-[var(--color-muted)] leading-relaxed">
            This operation will permanently purge the account credentials and all access tokens for this user.
          </p>
        </div>
      </Modal>
    </div>
  );
};
