"""Decisions about an organization's per-part provider stack. Pure functions; no vendor code and no I/O.

Every function returns the legacy answer when the profile has no stack that uses the Indic provider."""
from typing import Optional

from app.models.voice_credentials import ResolvedVoiceProfile


def indic_active(profile: Optional[ResolvedVoiceProfile]) -> bool:
    return bool(profile is not None and getattr(profile, "indic_active", False))


def stack_ready(profile: ResolvedVoiceProfile) -> bool:
    """Every part of an Indic stack has what it needs to take a call."""
    if not indic_active(profile):
        return True
    st = profile.stack
    if not (profile.indic_key or "").strip():
        return False
    if profile.needs_default_engine_key and not profile.engine_key:
        return False
    if st.llm.provider == "azure" and not (profile.llm_endpoint and profile.llm_api_key and profile.llm_deployment):
        return False
    return True


_LANG_CODES = {"gu": "gu-IN", "hi": "hi-IN", "en": "en-IN", "mr": "mr-IN", "bn": "bn-IN", "ta": "ta-IN",
               "te": "te-IN", "kn": "kn-IN", "ml": "ml-IN", "pa": "pa-IN"}


def indic_language(code: Optional[str], fallback: str = "gu-IN") -> str:
    """Maps an agent language ("gu", "hi-IN", "en-US") to the provider's code ("gu-IN")."""
    code = (code or "").strip()
    if not code:
        return fallback
    base = code.split("-")[0].lower()
    if "-" in code and base in _LANG_CODES and code.split("-")[1].upper() == "IN":
        return f"{base}-IN"
    return _LANG_CODES.get(base, fallback)
