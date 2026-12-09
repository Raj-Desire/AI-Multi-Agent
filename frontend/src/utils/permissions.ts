import { AuthUser, UserPermissions, ViewScope } from "../types";

export const DEFAULT_USER_PERMISSIONS: Required<UserPermissions> = {
  lead_intelligence: { view_scope: "own" },
  agents: { view: true, create: true, update: true, delete: false },
  campaigns: { view_scope: "own", create: true, update: true, delete: false },
};

export function hasPermission(
  user: AuthUser | null | undefined,
  module: keyof UserPermissions,
  action: string
): boolean {
  if (!user) return false;
  if (user.role === "admin" || user.role === "superadmin") return true;
  const mod = (user.permissions?.[module] as Record<string, unknown> | undefined) ??
    (DEFAULT_USER_PERMISSIONS[module] as Record<string, unknown>);
  if (mod && action in mod) return Boolean(mod[action]);
  const def = DEFAULT_USER_PERMISSIONS[module] as Record<string, unknown>;
  return Boolean(def?.[action]);
}

export function getScope(
  user: AuthUser | null | undefined,
  module: "lead_intelligence" | "campaigns"
): ViewScope {
  if (!user) return "none";
  if (user.role === "admin" || user.role === "superadmin") return "all";
  const scope = user.permissions?.[module]?.view_scope ?? DEFAULT_USER_PERMISSIONS[module]?.view_scope;
  return scope === "all" ? "all" : "own";
}
