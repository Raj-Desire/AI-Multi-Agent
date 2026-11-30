"""The contact's name in the agent's greeting.

An agent can be set to greet the person it calls by name ("Hi Raj, ..."). The name comes from the contact list, where it
is not always a person's name: an import stores the phone number, the company or "Unknown Contact" when a contact has no
name. Those must never be spoken, so a name is used only when it looks like a real person's name.
"""
import re
from typing import Any, Optional

NAME_TOKENS = ("{{caller_name}}", "{{prospect_name}}")

_NOT_NAMES = {
    "unknown", "unknown contact", "unknown caller", "unknown user", "n/a", "na", "none", "null", "nil", "-", "--",
    "customer", "contact", "prospect", "lead", "caller", "there", "sir", "madam", "mam", "test", "demo",
}
_TITLES = {"dr", "mr", "mrs", "ms", "miss", "prof", "shri", "smt", "sri", "mx"}
MAX_NAME_CHARS = 40

# An opening salutation, with an optional "there" ("Hi there!"), so the name can take its place.
_SALUTATION = re.compile(
    r"^(?P<sal>hi|hii+|hello|hey|namaste|namaskar|namaskaar|good\s+(?:morning|afternoon|evening)|नमस्ते|नमस्कार|हैलो|हेलो|નમસ્તે|નમસ્કાર|હેલો)"
    r"(?P<there>\s+there)?(?=[\s,!.।?]|$)",
    re.IGNORECASE,
)


def clean_contact_name(raw: Optional[str]) -> str:
    """The text as a speakable name, or "" when it is not a person's name (phone number, email, placeholder, ...)."""
    text = re.sub(r"[{}]", "", str(raw or ""))
    text = re.sub(r"\s+", " ", text).strip(" ,.;:-_")
    if not text or len(text) > MAX_NAME_CHARS:
        return ""
    if text.lower() in _NOT_NAMES or "@" in text:
        return ""
    digits = sum(ch.isdigit() for ch in text)
    if digits >= 3 or (digits and digits / len(text) > 0.3):
        return ""
    if not any(ch.isalpha() for ch in text):
        return ""
    return text


def _first_part(full: str) -> str:
    """"Raj Ponkiya" -> "Raj"; "Dr. Mehta" -> "Dr. Mehta" (a title is kept with the name that follows)."""
    parts = full.split()
    if len(parts) >= 2 and parts[0].lower().rstrip(".") in _TITLES:
        return f"{parts[0]} {parts[1]}"
    return parts[0] if parts else ""


def spoken_contact_name(
    first_name: Optional[str] = None,
    last_name: Optional[str] = None,
    full_name: Optional[str] = None,
    company: Optional[str] = None,
) -> str:
    """The name to say for a contact: the first name. "" when the contact has no real person's name."""
    first = clean_contact_name(first_name)
    if first:
        return _first_part(first)
    full = clean_contact_name(full_name)
    if not full:
        return ""
    if company and full.lower() == str(company).strip().lower():
        return ""  # an import stores the company as the name when a contact has none
    return _first_part(full)


def contact_name_for_call(speak_contact_name: Optional[bool], prospect: Any = None, member_name: str = "",
                          is_campaign: bool = False) -> str:
    """The name for this call's greeting.
    False: never. True: the contact's name, for any call that has a contact. None (agents saved before the setting
    existed): only on campaign calls, as before, but never a name that is not a person's."""
    if speak_contact_name is False:
        return ""
    if speak_contact_name is True:
        from_record = ""
        if prospect is not None:
            from_record = spoken_contact_name(
                getattr(prospect, "first_name", None), getattr(prospect, "last_name", None),
                getattr(prospect, "full_name", None), getattr(prospect, "company", None),
            )
        return from_record or spoken_contact_name(full_name=member_name)
    return clean_contact_name(member_name) if is_campaign else ""


def has_name_token(text: str) -> bool:
    return any(tok in (text or "") for tok in NAME_TOKENS)


def personalize_greeting(greeting: str, name: str) -> str:
    """Says the name in a greeting that has no name placeholder of its own.
    "Hi, thanks for calling."  -> "Hi Raj, thanks for calling."      "Hi there! Thanks" -> "Hi Raj! Thanks"
    A greeting that does not start with a salutation gets one in front: "Hello Raj. Warm greetings from ..."
    (a greeting in another script gets just "Raj, " so no English word is mixed into it)."""
    text = (greeting or "").strip()
    clean = clean_contact_name(name)
    if not text or not clean:
        return text
    if has_name_token(text):
        return text
    match = _SALUTATION.match(text)
    if match:
        return f"{match.group('sal')} {clean}{text[match.end():]}"
    first_letter = next((ch for ch in text if ch.isalpha()), "")
    if first_letter and ord(first_letter) > 0x24F:  # not Latin script
        return f"{clean}, {text}"
    return f"Hello {clean}. {text}"
