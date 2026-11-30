"""Turns a stored user identity (email or user id) into the short name shown in the portal.

A username such as "demo@gmail.com" is shown as "demo": everything after the "@" is ignored.
"""
from typing import Dict, Iterable, Optional, Tuple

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


def _email_domain(email: str) -> str:
    return email.split("@", 1)[1].strip() if "@" in email else ""


def build_user_directory(users: Iterable[Dict]) -> Tuple[Dict[str, str], Dict[str, str]]:
    """For ONE organization's users: (id_by_key, name_by_id).

    id_by_key maps a user id and the lower-cased email to the user id; name_by_id maps the user id to the name shown.
    Two users whose names are the same before the "@" (demo@a.com, demo@b.com) get their email domain added,
    "demo (a.com)" and "demo (b.com)", so they can never be mistaken for each other. A name that is unique stays plain.
    """
    rows = []
    for u in users or []:
        uid = str(u.get("id") or "")
        if not uid:
            continue
        email = (u.get("email") or "").strip()
        base = display_name(email or u.get("username") or u.get("name") or uid)
        rows.append((uid, email, base))

    taken: Dict[str, int] = {}
    for _, _, base in rows:
        taken[base.lower()] = taken.get(base.lower(), 0) + 1

    id_by_key: Dict[str, str] = {}
    name_by_id: Dict[str, str] = {}
    for uid, email, base in rows:
        domain = _email_domain(email)
        name_by_id[uid] = f"{base} ({domain})" if taken[base.lower()] > 1 and domain else base
        id_by_key[uid] = uid
        if email:
            id_by_key[email.lower()] = uid
    return id_by_key, name_by_id


def build_user_name_index(users: Iterable[Dict]) -> Dict[str, str]:
    """Maps both user ids and lower-cased emails of one organization's users to their display name."""
    id_by_key, name_by_id = build_user_directory(users)
    return {key: name_by_id[uid] for key, uid in id_by_key.items()}


SYSTEM_USER_ID = "system"


def canonical_user_id(identity: Optional[str], id_by_key: Optional[Dict[str, str]] = None) -> str:
    """The one id a call's stored user belongs to: a user id, an email an older call stored (both mapped to the user's
    id), or "system" for the auto-dialer / no user. The same id is used by the per-user cards and the "Called by" filter."""
    raw = (identity or "").strip()
    if raw and id_by_key:
        hit = id_by_key.get(raw) or id_by_key.get(raw.lower())
        if hit:
            return hit
    if not raw or display_name(raw) == SYSTEM_NAME:
        return SYSTEM_USER_ID
    return raw


def resolve_user_name(identity: Optional[str], index: Optional[Dict[str, str]] = None) -> str:
    """Name for a stored identity (user id or email), using the organization's user index when it knows the user."""
    raw = (identity or "").strip()
    if index and raw:
        hit = index.get(raw) or index.get(raw.lower())
        if hit:
            return hit
    return display_name(raw)
