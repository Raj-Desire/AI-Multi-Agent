"""Organization-scoped Role-Based Access Control (RBAC) & per-user permissions."""
from copy import deepcopy
from typing import Any, Callable, Dict
from fastapi import Depends, HTTPException, status

from app.core.dependencies import get_current_user

FULL_PERMISSIONS: Dict[str, Dict[str, Any]] = {
    "lead_intelligence": {
        "view_scope": "all",   # "none" | "own" | "all"
        "export": True,
    },
    "agents": {
        "view_scope": "all",   # "none" | "own" | "all"
        "create": True,
        "update": True,
        "delete": True,
    },
    "knowledge": {
        "view": True,
        "add": True,
        "update": True,
        "delete": True,
    },
    "contacts": {
        "view_scope": "all",   # "none" | "own" | "all"
        "create": True,
        "update": True,
        "delete": True,
        "import_export": True,
    },
    "campaigns": {
        "view_scope": "all",   # "none" | "own" | "all"
        "create": True,
        "update": True,
        "delete": True,
    },
    "calls": {
        "view_scope": "all",   # "none" | "own" | "all"
        "outbound": True,
    },
    "team": {
        "view_users": True,
    },
}

DEFAULT_USER_PERMISSIONS: Dict[str, Dict[str, Any]] = {
    "lead_intelligence": {
        "view_scope": "own",
        "export": False,
    },
    "agents": {
        "view_scope": "all",
        "create": True,
        "update": True,
        "delete": False,
    },
    "knowledge": {
        "view": True,
        "add": True,
        "update": True,
        "delete": False,
    },
    "contacts": {
        "view_scope": "all",
        "create": True,
        "update": True,
        "delete": False,
        "import_export": False,
    },
    "campaigns": {
        "view_scope": "own",
        "create": True,
        "update": True,
        "delete": False,
    },
    "calls": {
        "view_scope": "own",
        "outbound": True,
    },
    "team": {
        "view_users": False,
    },
}


def resolve_user_permissions(user: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Return the effective permission dictionary for a user."""
    if user.get("role") in ("admin", "superadmin"):
        return deepcopy(FULL_PERMISSIONS)

    resolved = deepcopy(DEFAULT_USER_PERMISSIONS)
    custom = user.get("permissions")
    if isinstance(custom, dict):
        for module, actions in custom.items():
            if module in resolved and isinstance(actions, dict):
                for action, val in actions.items():
                    if action in resolved[module]:
                        resolved[module][action] = val
    return resolved


def has_permission(user: Dict[str, Any], module: str, action: str) -> bool:
    """Check whether a user has a boolean permission."""
    perms = resolve_user_permissions(user)
    return bool(perms.get(module, {}).get(action, False))


def get_scope(user: Dict[str, Any], module: str) -> str:
    """Return the view_scope ('none' | 'own' | 'all') for a module."""
    perms = resolve_user_permissions(user)
    scope = perms.get(module, {}).get("view_scope", "none")
    return scope if scope in ("none", "own", "all") else "none"


def require_permission(module: str, action: str) -> Callable:
    """FastAPI dependency that enforces a boolean permission."""
    async def _checker(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        if not has_permission(current_user, module, action):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission denied: {module}.{action} is not enabled for your account.",
            )
        return current_user
    return _checker


def require_scope(module: str) -> Callable:
    """FastAPI dependency that returns the user's view_scope or raises 403 if 'none'."""
    async def _checker(current_user: Dict[str, Any] = Depends(get_current_user)) -> str:
        scope = get_scope(current_user, module)
        if scope == "none":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission denied: access to {module} is disabled for your account.",
            )
        return scope
    return _checker
