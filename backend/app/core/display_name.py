"""Turns a stored user identity (email or user id) into the short name shown in the portal.

A username such as "demo@gmail.com" is shown as "demo": everything after the "@" is ignored.
"""
from typing import Dict, Iterable, Optional

SYSTEM_NAME = "System"
UNKNOWN_NAME = "Unknown user"
_SYSTEM_IDS = {"system", "system_dialer", "dialer", "platform", "global"}
_SYSTEM_EMAIL_DOMAINS = ("@platform.internal",)


def display_name(value: Optional[str]) -> str:
    """Part of the email before the "@"; a bare username is returned as it is."""
    raw = (value or "").strip()
    if not raw:
        return UNKNOWN_NAME
    if raw.lower() in _SYSTEM_IDS or raw.lower().endswith(_SYSTEM_EMAIL_DOMAINS):
        return SYSTEM_NAME
    local = raw.split("@", 1)[0].strip()
    return local or UNKNOWN_NAME


def build_user_name_index(users: Iterable[Dict]) -> Dict[str, str]:
    """Maps both user ids and lower-cased emails of one organization's users to their display name."""
    index: Dict[str, str] = {}
    for u in users or []:
        email = (u.get("email") or "").strip()
        name = display_name(email or u.get("username") or u.get("name") or u.get("id"))
        if u.get("id"):
            index[str(u["id"])] = name
        if email:
            index[email.lower()] = name
    return index


def resolve_user_name(identity: Optional[str], index: Optional[Dict[str, str]] = None) -> str:
    """Name for a stored identity (user id or email), using the organization's user index when it knows the user."""
    raw = (identity or "").strip()
    if index and raw:
        hit = index.get(raw) or index.get(raw.lower())
        if hit:
            return hit
    return display_name(raw)
