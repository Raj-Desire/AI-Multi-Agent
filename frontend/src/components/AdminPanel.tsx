import React, { useState, useEffect, useMemo } from "react";
import { UserSummary, OrganizationSummary } from "../types";
import { fetchApi } from "../api-client";
import { useAuth } from "../context/AuthContext";
import {
  UserPlus,
  Key,
  Trash2,
  RefreshCw,
  User,
  Mail,
  Lock,
  UserCheck,
  UserX,
  ShieldOff,
  Building2,
  ShieldCheck,
  Users,
  Search,
} from "lucide-react";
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
import { AdminPermissionModal } from "./AdminPermissionModal";
import { ChangePasswordModal } from "./ChangePasswordModal";

export const AdminPanel: React.FC = () => {
  const { user: currentUser, isSuperAdmin } = useAuth();
  const [users, setUsers] = useState<UserSummary[]>([]);
  const [organizations, setOrganizations] = useState<OrganizationSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // SuperAdmin card filters
  const [orgSearch, setOrgSearch] = useState("");
  const [roleFilter, setRoleFilter] = useState<"all" | "admin" | "user">("all");
  const [statusFilter, setStatusFilter] = useState<"all" | "active" | "inactive">("all");

  // Invite member modal state
  const [inviteModalOpen, setInviteModalOpen] = useState(false);
  const [inviteOrgId, setInviteOrgId] = useState<string>("");
  const [inviteOrgName, setInviteOrgName] = useState<string>("");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [inviteSpaceErrors, setInviteSpaceErrors] = useState<{
    username?: string;
    email?: string;
    password?: string;
  }>({});
  const [role, setRole] = useState<"user" | "admin">("user");
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Password reset modal states
  const [selectedUser, setSelectedUser] = useState<UserSummary | null>(null);
  const [permissionUser, setPermissionUser] = useState<UserSummary | null>(null);
  const [newPassword, setNewPassword] = useState("");
  const [confirmNewPassword, setConfirmNewPassword] = useState("");
  const [isResetting, setIsResetting] = useState(false);
  const [changePasswordOpen, setChangePasswordOpen] = useState(false);

  // Delete user confirmation modal state
  const [userToDelete, setUserToDelete] = useState<UserSummary | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  // Status toggle state
  const [userToToggle, setUserToToggle] = useState<UserSummary | null>(null);
  const [isTogglingStatus, setIsTogglingStatus] = useState(false);

  const handleToggleStatus = async () => {
    if (!userToToggle) return;
    setIsTogglingStatus(true);
    setError(null);
    setSuccessMsg(null);

    const targetStatus = !userToToggle.is_active;
    try {
      if (isSuperAdmin) {
        await fetchApi<UserSummary>(`/superadmin/users/${userToToggle.id}`, {
          method: "PUT",
          body: JSON.stringify({ is_active: targetStatus }),
        });
      } else {
        await fetchApi<UserSummary>(`/admin/users/${userToToggle.id}/status`, {
          method: "PATCH",
          body: JSON.stringify({ is_active: targetStatus }),
        });
      }

      setSuccessMsg(
        `User '${userToToggle.username}' has been ${targetStatus ? "activated" : "deactivated"}.`
      );
      setUserToToggle(null);
      await loadUsers();
    } catch (err: any) {
      setError(err.message || "Failed to update user status.");
    } finally {
      setIsTogglingStatus(false);
    }
  };

  const loadUsers = async () => {
    try {
      setLoading(true);
      if (isSuperAdmin) {
        const [usersData, orgsData] = await Promise.all([
          fetchApi<UserSummary[]>("/admin/users"),
          fetchApi<OrganizationSummary[]>("/superadmin/organizations").catch(() => []),
        ]);
        setUsers(usersData);
        setOrganizations(orgsData || []);
      } else {
        const data = await fetchApi<UserSummary[]>("/admin/users");
        setUsers(data);
      }
    } catch (err: any) {
      setError(err.message || "Failed to load team members");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadUsers();
  }, [isSuperAdmin]);

  const openInviteForOrg = (orgId?: string, orgName?: string) => {
    if (orgId) {
      setInviteOrgId(orgId);
      setInviteOrgName(orgName || orgId);
    } else if (isSuperAdmin && organizations.length > 0) {
      setInviteOrgId(organizations[0].organization_id);
      setInviteOrgName(organizations[0].org_name);
    } else {
      setInviteOrgId("");
      setInviteOrgName("");
    }
    setRole("user");
    setInviteSpaceErrors({});
    setInviteModalOpen(true);
  };

  const handleCreateUser = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSubmitting(true);
    setError(null);
    setSuccessMsg(null);

    const emailTaken = users.some((u) => (u.email || "").trim().toLowerCase() === email.trim().toLowerCase());
    if (emailTaken) {
      setError(`The email ${email.trim()} is already used by another account. Use a different email.`);
      setIsSubmitting(false);
      return;
    }
    const nameTaken = users.some((u) => (u.username || "").trim().toLowerCase() === username.trim().toLowerCase());
    if (nameTaken) {
      setError(`The username '${username.trim()}' is already taken. Choose a different username.`);
      setIsSubmitting(false);
      return;
    }

    try {
      if (isSuperAdmin && role === "admin") {
        if (!inviteOrgId) {
          setError("Please select an organization for the new Admin.");
          setIsSubmitting(false);
          return;
        }
        const selectedOrg = organizations.find((o) => o.organization_id === inviteOrgId);
        await fetchApi<UserSummary>("/superadmin/admins", {
          method: "POST",
          body: JSON.stringify({
            username,
            email,
            password,
            organization_id: inviteOrgId,
            org_name: selectedOrg?.org_name || inviteOrgName || "Organization",
          }),
        });
      } else {
        const selectedOrg = organizations.find((o) => o.organization_id === inviteOrgId);
        await fetchApi<UserSummary>("/admin/users", {
          method: "POST",
          body: JSON.stringify({
            username,
            email,
            password,
            role: "user",
            ...(isSuperAdmin && inviteOrgId
              ? {
                  organization_id: inviteOrgId,
                  org_name: selectedOrg?.org_name || inviteOrgName || "Organization",
                }
              : {}),
          }),
        });
      }

      setSuccessMsg(`User '${username}' (${role}) created successfully.`);
      setInviteModalOpen(false);
      setUsername("");
      setEmail("");
      setPassword("");
      setInviteSpaceErrors({});
      setRole("user");
      await loadUsers();
    } catch (err: any) {
      setError(err.message || "Failed to create user.");
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleNoSpaceKeyDown = (
    field: "username" | "email" | "password",
    e: React.KeyboardEvent<HTMLInputElement>
  ) => {
    if (e.key === " ") {
      e.preventDefault();
      setInviteSpaceErrors((prev) => ({ ...prev, [field]: "Spaces are not allowed." }));
    }
  };

  const handleNoSpaceChange = (
    field: "username" | "email" | "password",
    setter: React.Dispatch<React.SetStateAction<string>>,
    rawValue: string
  ) => {
    const hasSpace = /\s/.test(rawValue);
    const cleaned = rawValue.replace(/\s+/g, "");
    setter(cleaned);
    setInviteSpaceErrors((prev) => ({
      ...prev,
      [field]: hasSpace ? "Spaces are not allowed." : undefined,
    }));
  };

  const closeInviteModal = () => {
    setInviteModalOpen(false);
    setInviteSpaceErrors({});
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
    if (!selectedUser || newPassword !== confirmNewPassword) return;

    setIsResetting(true);
    setError(null);
    setSuccessMsg(null);

    try {
      await fetchApi(`/admin/users/${selectedUser.id}/password`, {
        method: "PUT",
        body: JSON.stringify({ new_password: newPassword }),
      });

      setSuccessMsg(`Password for '${selectedUser.username}' updated successfully.`);
      closeResetPasswordModal();
    } catch (err: any) {
      setError(err.message || "Failed to update password.");
    } finally {
      setIsResetting(false);
    }
  };

  const confirmDeleteUser = async () => {
    if (!userToDelete) return;

    if (!isSuperAdmin && (userToDelete.role === "admin" || userToDelete.role === "superadmin")) {
      setError("Admin accounts cannot be deleted directly.");
      setUserToDelete(null);
      return;
    }

    setIsDeleting(true);
    setError(null);
    setSuccessMsg(null);

    try {
      const endpoint = isSuperAdmin
        ? `/superadmin/users/${userToDelete.id}`
        : `/admin/users/${userToDelete.id}`;
      await fetchApi(endpoint, { method: "DELETE" });
      setSuccessMsg(`User ${userToDelete.email} removed from the workspace.`);
      setUserToDelete(null);
      await loadUsers();
    } catch (err: any) {
      setError(err.message || "Failed to delete user.");
    } finally {
      setIsDeleting(false);
    }
  };

  const columns: Column<UserSummary>[] = [
    {
      key: "username",
      header: "Member",
      sortable: true,
      render: (u) => (
        <div className="flex items-center gap-2.5">
          <div className="w-7 h-7 rounded bg-[var(--color-primary-light)] text-[var(--color-primary)] flex items-center justify-center text-xs font-semibold uppercase shrink-0">
            {u.username ? u.username.charAt(0) : "U"}
          </div>
          <div>
            <div className="font-medium text-xs text-[var(--color-heading)] leading-none">{u.username}</div>
            <div className="text-[11px] text-[var(--color-muted)] mt-0.5">{u.email}</div>
          </div>
        </div>
      ),
    },
    {
      key: "role",
      header: "Role",
      sortable: true,
      render: (u) => (
        <Badge
          variant={u.role === "admin" ? "primary" : "default"}
          size="sm"
        >
          {u.role}
        </Badge>
      ),
    },
    {
      key: "status",
      header: "Status",
      render: (u) => (
        u.is_active ? (
          <StatusIndicator status="active" label="Active" />
        ) : (
          <StatusIndicator status="inactive" label="Deactivated" />
        )
      ),
    },
    {
      key: "created_at",
      header: "Joined",
      sortable: true,
      render: (u) => (
        <span className="text-xs text-[var(--color-muted)]">
          {u.created_at ? new Date(u.created_at).toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" }) : "—"}
        </span>
      ),
    },
    {
      key: "actions",
      header: "Actions",
      className: "text-right",
      render: (u) => {
        const isSelf = currentUser?.id === u.id;
        const isProtectedAdmin = u.role === "admin" || u.role === "superadmin";

        return (
          <div className="flex items-center justify-end gap-1">
            {!isSelf && !isProtectedAdmin && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setPermissionUser(u)}
                className="h-7 px-2 text-xs text-indigo-600 dark:text-indigo-400 hover:bg-indigo-500/10"
                title="Manage Permissions"
              >
                <ShieldCheck className="w-3.5 h-3.5" />
              </Button>
            )}
            {!isSelf && isProtectedAdmin && !isSuperAdmin ? (
              <Button
                variant="ghost"
                size="sm"
                disabled
                className="h-7 px-2 text-xs opacity-40"
                title="Admin passwords cannot be reset here"
                aria-label="Reset password unavailable"
              >
                <Key className="w-3.5 h-3.5" />
              </Button>
            ) : (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => openPasswordModal(u)}
                className="h-7 px-2 text-xs"
                title={isSelf ? "Change Password" : "Reset Password"}
              >
                <Key className="w-3.5 h-3.5" />
              </Button>
            )}

            {!isSelf && !isProtectedAdmin && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setUserToToggle(u)}
                className={`h-7 px-2 text-xs transition-colors ${
                  u.is_active
                    ? "text-amber-600 dark:text-amber-400 hover:bg-amber-500/10"
                    : "text-emerald-600 dark:text-emerald-400 hover:bg-emerald-500/10"
                }`}
                title={u.is_active ? "Deactivate User (Disable Login)" : "Activate User"}
              >
                {u.is_active ? (
                  <UserX className="w-3.5 h-3.5" />
                ) : (
                  <UserCheck className="w-3.5 h-3.5" />
                )}
              </Button>
            )}

            {!isSelf && !isProtectedAdmin && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setUserToDelete(u)}
                className="h-7 px-2 text-xs text-[var(--color-danger)] hover:bg-[var(--color-danger)]/10"
                title="Remove Member"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </Button>
            )}

            {(isSelf || isProtectedAdmin) && (
              <>
                <Button variant="ghost" size="sm" disabled className="h-7 px-2 text-xs opacity-40" title={isSelf ? "You cannot deactivate your own account" : "Admin accounts cannot be deactivated here"} aria-label="Deactivate unavailable">
                  <UserX className="w-3.5 h-3.5" />
                </Button>
                <Button variant="ghost" size="sm" disabled className="h-7 px-2 text-xs opacity-40" title={isSelf ? "You cannot remove your own account" : "Admin accounts cannot be removed here"} aria-label="Remove unavailable">
                  <Trash2 className="w-3.5 h-3.5" />
                </Button>
              </>
            )}
          </div>
        );
      },
    },
  ];

  const adminCount = users.filter((u) => u.role === "admin" || u.role === "superadmin").length;
  const memberCount = users.length;

  const groupedOrganizations = useMemo(() => {
    if (!isSuperAdmin) return [];
    const orgMap = new Map<
      string,
      { id: string; name: string; isPlatform: boolean; admins: UserSummary[]; members: UserSummary[] }
    >();

    // Seed from organizations API so empty orgs also appear
    organizations.forEach((org) => {
      orgMap.set(org.organization_id, {
        id: org.organization_id,
        name: org.org_name || org.organization_id,
        isPlatform: false,
        admins: [],
        members: [],
      });
    });

    users.forEach((u) => {
      const isPlatformUser = u.role === "superadmin";
      const orgKey = isPlatformUser ? "__platform__" : u.organization_id || u.id || "__unassigned__";
      const orgTitle = isPlatformUser
        ? "Platform SuperAdmins"
        : orgMap.get(orgKey)?.name || u.org_name || u.organization_id || "Organization";

      if (!orgMap.has(orgKey)) {
        orgMap.set(orgKey, {
          id: orgKey,
          name: orgTitle,
          isPlatform: isPlatformUser,
          admins: [],
          members: [],
        });
      }
      const group = orgMap.get(orgKey)!;
      if (u.role === "admin" || u.role === "superadmin") {
        group.admins.push(u);
      } else {
        group.members.push(u);
      }
    });

    const query = orgSearch.trim().toLowerCase();
    const matchesMember = (u: UserSummary, orgName: string) => {
      if (roleFilter === "admin" && u.role !== "admin" && u.role !== "superadmin") return false;
      if (roleFilter === "user" && u.role !== "user") return false;
      if (statusFilter === "active" && !u.is_active) return false;
      if (statusFilter === "inactive" && u.is_active) return false;
      if (!query) return true;
      return (
        orgName.toLowerCase().includes(query) ||
        (u.username || "").toLowerCase().includes(query) ||
        (u.email || "").toLowerCase().includes(query)
      );
    };

    return Array.from(orgMap.values())
      .map((grp) => {
        const orgNameMatches = !query || grp.name.toLowerCase().includes(query) || grp.id.toLowerCase().includes(query);
        const filteredAdmins = grp.admins.filter((u) => matchesMember(u, grp.name));
        const filteredMembers = grp.members.filter((u) => matchesMember(u, grp.name));
        const hasAnyMatch =
          filteredAdmins.length > 0 ||
          filteredMembers.length > 0 ||
          (orgNameMatches && roleFilter === "all" && statusFilter === "all");

        return {
          ...grp,
          admins: filteredAdmins,
          members: filteredMembers,
          totalAdmins: grp.admins.length,
          totalUsers: grp.members.length,
          hasAnyMatch,
        };
      })
      .filter((g) => g.hasAnyMatch)
      .sort((a, b) => {
        if (a.isPlatform !== b.isPlatform) return a.isPlatform ? -1 : 1;
        return a.name.localeCompare(b.name);
      });
  }, [isSuperAdmin, organizations, users, orgSearch, roleFilter, statusFilter]);

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <PageHeader
        title="Team & Access Control"
        description={
          isSuperAdmin
            ? "Manage administrators and team users across every organization."
            : "Manage workspace team members, invite staff, and administer permissions."
        }
        actions={
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={loadUsers}
              isLoading={loading}
              leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
            >
              Sync
            </Button>
            <Button
              variant="primary"
              size="sm"
              onClick={() => openInviteForOrg()}
              leftIcon={<UserPlus className="w-3.5 h-3.5" />}
            >
              Invite Member
            </Button>
          </div>
        }
      />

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

      {/* Summary KPI Cards */}
      <div className={`grid grid-cols-1 ${isSuperAdmin ? "sm:grid-cols-3" : "sm:grid-cols-2"} gap-4`}>
        {isSuperAdmin && (
          <div className="p-4 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] shadow-xs space-y-1">
            <span className="text-xs text-[var(--color-muted)] font-medium">Total Organizations</span>
            <div className="text-2xl font-bold text-[var(--color-heading)]">{organizations.length}</div>
          </div>
        )}
        <div className="p-4 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] shadow-xs space-y-1">
          <span className="text-xs text-[var(--color-muted)] font-medium">Total Workspace Members</span>
          <div className="text-2xl font-bold text-[var(--color-heading)]">{memberCount}</div>
        </div>
        <div className="p-4 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] shadow-xs space-y-1">
          <span className="text-xs text-[var(--color-muted)] font-medium">Administrators</span>
          <div className="text-2xl font-bold text-[var(--color-heading)]">{adminCount}</div>
        </div>
      </div>

      {/* SuperAdmin Organization Card View vs Regular Org Admin Table */}
      {isSuperAdmin ? (
        <div className="space-y-4">
          {/* Search & Filter Bar */}
          <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
            <div className="relative flex-1 max-w-md">
              <Search className="w-4 h-4 text-[var(--color-muted)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={orgSearch}
                onChange={(e) => setOrgSearch(e.target.value)}
                placeholder="Search organization, admin, or user email..."
                className="w-full h-9 pl-9 pr-3 text-xs rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] text-[var(--color-heading)] placeholder-[var(--color-muted)] focus:outline-none focus:border-[var(--color-primary)]"
              />
            </div>
            <div className="flex items-center gap-2">
              <select
                value={roleFilter}
                onChange={(e) => setRoleFilter(e.target.value as "all" | "admin" | "user")}
                className="h-9 px-3 text-xs rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] text-[var(--color-heading)] focus:outline-none"
              >
                <option value="all">All Roles</option>
                <option value="admin">Admins Only</option>
                <option value="user">Users Only</option>
              </select>
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value as "all" | "active" | "inactive")}
                className="h-9 px-3 text-xs rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] text-[var(--color-heading)] focus:outline-none"
              >
                <option value="all">All Statuses</option>
                <option value="active">Active</option>
                <option value="inactive">Deactivated</option>
              </select>
            </div>
          </div>

          {loading ? (
            <div className="p-8 text-center text-xs text-[var(--color-muted)] border border-[var(--color-border)] rounded-[var(--radius-main,0.5rem)] bg-[var(--color-surface)]">
              Loading organizations and team members...
            </div>
          ) : groupedOrganizations.length === 0 ? (
            <div className="p-8 text-center text-xs text-[var(--color-muted)] border border-dashed border-[var(--color-border)] rounded-[var(--radius-main,0.5rem)] bg-[var(--color-surface)]">
              No organizations or members match your current filters.
            </div>
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              {groupedOrganizations.map((org) => {
                const renderMemberRow = (u: UserSummary) => {
                  const isSelf = currentUser?.id === u.id;
                  const isPlatformOwner = u.role === "superadmin";
                  return (
                    <div
                      key={u.id}
                      className="flex items-center justify-between gap-2 px-3 py-2 rounded-[var(--radius-main,0.375rem)] bg-[var(--color-surface-muted)]/60 border border-[var(--color-border)]/70"
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        <div className="w-7 h-7 rounded bg-[var(--color-primary-light)] text-[var(--color-primary)] flex items-center justify-center text-xs font-semibold uppercase shrink-0">
                          {u.username ? u.username.charAt(0) : "U"}
                        </div>
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5">
                            <span className="font-medium text-xs text-[var(--color-heading)] truncate">{u.username}</span>
                            <Badge variant={u.role === "admin" || u.role === "superadmin" ? "primary" : "default"} size="sm">
                              {u.role}
                            </Badge>
                          </div>
                          <div className="text-[11px] text-[var(--color-muted)] truncate">{u.email}</div>
                        </div>
                      </div>
                      <div className="flex items-center gap-1 shrink-0">
                        {u.is_active ? (
                          <StatusIndicator status="active" label="Active" />
                        ) : (
                          <StatusIndicator status="inactive" label="Off" />
                        )}
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => openPasswordModal(u)}
                          className="h-7 px-1.5 text-xs"
                          title={isSelf ? "Change Password" : "Reset Password"}
                        >
                          <Key className="w-3.5 h-3.5" />
                        </Button>
                        {!isSelf && !isPlatformOwner && (
                          <>
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => setUserToToggle(u)}
                              className={`h-7 px-1.5 text-xs ${
                                u.is_active
                                  ? "text-amber-600 dark:text-amber-400 hover:bg-amber-500/10"
                                  : "text-emerald-600 dark:text-emerald-400 hover:bg-emerald-500/10"
                              }`}
                              title={u.is_active ? "Deactivate Account" : "Activate Account"}
                            >
                              {u.is_active ? <UserX className="w-3.5 h-3.5" /> : <UserCheck className="w-3.5 h-3.5" />}
                            </Button>
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => setUserToDelete(u)}
                              className="h-7 px-1.5 text-xs text-[var(--color-danger)] hover:bg-[var(--color-danger)]/10"
                              title="Remove Member"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </Button>
                          </>
                        )}
                      </div>
                    </div>
                  );
                };

                return (
                  <div
                    key={org.id}
                    className="rounded-[var(--radius-main,0.5rem)] border border-[var(--color-border)] bg-[var(--color-surface)] shadow-xs overflow-hidden flex flex-col"
                  >
                    {/* Card Header */}
                    <div className="px-4 py-3 bg-[var(--color-surface-muted)]/70 border-b border-[var(--color-border)] flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2.5 min-w-0">
                        <div className="w-8 h-8 rounded-[var(--radius-main,0.375rem)] bg-[var(--color-primary)]/10 text-[var(--color-primary)] flex items-center justify-center shrink-0">
                          {org.isPlatform ? <ShieldCheck className="w-4 h-4" /> : <Building2 className="w-4 h-4" />}
                        </div>
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <h3 className="text-sm font-bold text-[var(--color-heading)] truncate">{org.name}</h3>
                            {!org.isPlatform && (
                              <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[var(--color-surface)] border border-[var(--color-border)] text-[var(--color-muted)]">
                                {org.id}
                              </span>
                            )}
                          </div>
                          <p className="text-[11px] text-[var(--color-muted)]">
                            {org.totalAdmins} {org.totalAdmins === 1 ? "Admin" : "Admins"} &bull; {org.totalUsers}{" "}
                            {org.totalUsers === 1 ? "User" : "Users"}
                          </p>
                        </div>
                      </div>
                      {!org.isPlatform && (
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => openInviteForOrg(org.id, org.name)}
                          leftIcon={<UserPlus className="w-3.5 h-3.5" />}
                          className="h-7 px-2.5 text-xs shrink-0"
                        >
                          Add Member
                        </Button>
                      )}
                    </div>

                    {/* Card Body: Admins & Users */}
                    <div className="p-4 space-y-3 flex-1">
                      <div className="space-y-1.5">
                        <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--color-muted)] flex items-center gap-1.5">
                          <ShieldCheck className="w-3.5 h-3.5 text-[var(--color-primary)]" />
                          <span>{org.isPlatform ? "SuperAdmins" : `Administrators (${org.admins.length})`}</span>
                        </div>
                        {org.admins.length === 0 ? (
                          <p className="text-[11px] text-[var(--color-muted)] italic pl-1">No administrators match.</p>
                        ) : (
                          <div className="space-y-1.5">{org.admins.map(renderMemberRow)}</div>
                        )}
                      </div>

                      {!org.isPlatform && (
                        <div className="space-y-1.5 pt-2 border-t border-[var(--color-border)]/60">
                          <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--color-muted)] flex items-center gap-1.5">
                            <Users className="w-3.5 h-3.5" />
                            <span>Team Users ({org.members.length})</span>
                          </div>
                          {org.members.length === 0 ? (
                            <p className="text-[11px] text-[var(--color-muted)] italic pl-1">No team users yet.</p>
                          ) : (
                            <div className="space-y-1.5">{org.members.map(renderMemberRow)}</div>
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      ) : (
        /* Regular Org Admin Table */
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-[var(--color-heading)]">Organization Members</h3>
            <span className="text-xs text-[var(--color-muted)]">{users.length} members total</span>
          </div>

          <DataTable
            columns={columns}
            data={users}
            isLoading={loading}
            loadingMessage="Loading team members..."
            searchKey={["username", "email"]}
            searchPlaceholder="Search members by username or email..."
            emptyTitle="No team members yet"
            emptyDescription="Click 'Invite Member' above to grant access to your workspace."
            pagination={true}
            pageSize={10}
          />
        </div>
      )}

      {/* Invite Member Modal */}
      <Modal
        isOpen={inviteModalOpen}
        onClose={closeInviteModal}
        title="Invite New Team Member"
        description="Create an account for a new colleague to join your organization."
      >
        <form onSubmit={handleCreateUser} className="space-y-4">
          <Input
            label="Username"
            required
            value={username}
            onKeyDown={(e) => handleNoSpaceKeyDown("username", e)}
            onChange={(e) => handleNoSpaceChange("username", setUsername, e.target.value)}
            error={inviteSpaceErrors.username}
            placeholder="e.g. janesmith"
            leftIcon={<User className="w-4 h-4" />}
          />
          <Input
            label="Email Address"
            type="email"
            required
            value={email}
            onKeyDown={(e) => handleNoSpaceKeyDown("email", e)}
            onChange={(e) => handleNoSpaceChange("email", setEmail, e.target.value)}
            error={inviteSpaceErrors.email}
            placeholder="jane@company.com"
            leftIcon={<Mail className="w-4 h-4" />}
          />
          <Input
            label="Initial Password"
            type="password"
            required
            value={password}
            onKeyDown={(e) => handleNoSpaceKeyDown("password", e)}
            onChange={(e) => handleNoSpaceChange("password", setPassword, e.target.value)}
            error={inviteSpaceErrors.password}
            placeholder="••••••••••••"
            leftIcon={<Lock className="w-4 h-4" />}
          />
          <PasswordRules password={password} />
          {isSuperAdmin && (
            <div>
              <label className="block text-xs font-medium text-[var(--color-heading)] mb-1.5">
                Organization
              </label>
              <select
                required
                value={inviteOrgId}
                onChange={(e) => {
                  const selected = organizations.find((o) => o.organization_id === e.target.value);
                  setInviteOrgId(e.target.value);
                  setInviteOrgName(selected?.org_name || "");
                }}
                className="w-full h-9 text-xs px-3 bg-[var(--color-surface)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-heading)] focus:outline-none"
              >
                <option value="">-- Select Organization --</option>
                {organizations.map((org) => (
                  <option key={org.organization_id} value={org.organization_id}>
                    {org.org_name} ({org.organization_id})
                  </option>
                ))}
              </select>
            </div>
          )}
          <div>
            <label className="block text-xs font-medium text-[var(--color-heading)] mb-1.5">
              Access Role
            </label>
            <select
              value={role}
              onChange={(e) => setRole(e.target.value as "user" | "admin")}
              className="w-full h-9 text-xs px-3 bg-[var(--color-surface)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] text-[var(--color-heading)] focus:outline-none"
            >
              <option value="user">User (Standard Calling &amp; Agent Access)</option>
              {isSuperAdmin && (
                <option value="admin">Admin (Organization Administrator)</option>
              )}
            </select>
          </div>
          <div className="pt-2 flex justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              size="md"
              onClick={closeInviteModal}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant="primary"
              size="md"
              isLoading={isSubmitting}
              disabled={!isPasswordValid(password)}
            >
              Create Account
            </Button>
          </div>
        </form>
      </Modal>

      {/* Password Reset Modal (for resetting another team member's password) */}
      <Modal
        isOpen={!!selectedUser}
        onClose={closeResetPasswordModal}
        title="Reset Password"
        description={`Set a new login password for ${selectedUser?.username || "member"}.`}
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

      {/* Deactivate / Activate User Modal */}
      <Modal
        isOpen={!!userToToggle}
        onClose={() => setUserToToggle(null)}
        title={userToToggle?.is_active ? "Deactivate User Account" : "Activate User Account"}
        description={
          userToToggle?.is_active
            ? "Disable login access for this user while preserving all their records and call data."
            : "Restore login access to the workspace for this user."
        }
        maxWidth="sm"
        footer={
          <>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setUserToToggle(null)}
              disabled={isTogglingStatus}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant={userToToggle?.is_active ? "primary" : "primary"}
              size="sm"
              isLoading={isTogglingStatus}
              leftIcon={userToToggle?.is_active ? <UserX className="w-3.5 h-3.5" /> : <UserCheck className="w-3.5 h-3.5" />}
              onClick={handleToggleStatus}
              className={userToToggle?.is_active ? "bg-amber-600 hover:bg-amber-700 text-white border-transparent" : "bg-emerald-600 hover:bg-emerald-700 text-white border-transparent"}
            >
              {userToToggle?.is_active ? "Deactivate Account" : "Activate Account"}
            </Button>
          </>
        }
      >
        <div className="space-y-3 text-xs">
          <div className="flex items-start gap-3 p-3 rounded-[var(--radius-main,0.375rem)] bg-[var(--color-surface-muted)] border border-[var(--color-border)]">
            <div className={`w-8 h-8 rounded-full flex items-center justify-center shrink-0 ${
              userToToggle?.is_active ? "bg-amber-500/10 text-amber-500" : "bg-emerald-500/10 text-emerald-500"
            }`}>
              {userToToggle?.is_active ? <ShieldOff className="w-4 h-4" /> : <UserCheck className="w-4 h-4" />}
            </div>
            <div className="min-w-0 flex-1">
              <p className="font-semibold text-[var(--color-heading)] truncate">
                {userToToggle?.username}
              </p>
              <p className="text-[11px] text-[var(--color-muted)] truncate">
                {userToToggle?.email} • <span className="capitalize">{userToToggle?.role}</span>
              </p>
            </div>
          </div>
          <p className="text-[var(--color-muted)] leading-relaxed">
            {userToToggle?.is_active
              ? <span>Deactivating will <strong>immediately prevent login access</strong> for <strong>{userToToggle?.email}</strong>. All associated call records, lead intelligence notes, and activity logs are <strong>fully preserved</strong>.</span>
              : <span>Activating will allow <strong>{userToToggle?.email}</strong> to sign in to this workspace and resume their normal workflow.</span>}
          </p>
        </div>
      </Modal>

      {/* Delete User Confirmation Modal */}
      <Modal
        isOpen={!!userToDelete}
        onClose={() => setUserToDelete(null)}
        title="Remove Team Member"
        description="Are you sure you want to remove this user from the workspace?"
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
              Remove Member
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
                {userToDelete?.email} • <span className="capitalize">{userToDelete?.role}</span>
              </p>
            </div>
          </div>
          <p className="text-[var(--color-muted)] leading-relaxed">
            This action will permanently revoke workspace access for <strong>{userToDelete?.email}</strong>.
          </p>
        </div>
      </Modal>
      {permissionUser && (
        <AdminPermissionModal
          user={permissionUser}
          onClose={() => setPermissionUser(null)}
          onSaved={(updated) => {
            setUsers((prev) => prev.map((u) => (u.id === updated.id ? updated : u)));
            setPermissionUser(null);
          }}
        />
      )}
    </div>
  );
};
