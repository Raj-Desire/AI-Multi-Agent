import os
from typing import Optional, Tuple

from app.core.security import decrypt_token
from app.models.voice_credentials import (
    DEFAULT_LLM_API_VERSION,
    KeySlot,
    ResolvedVoiceProfile,
    VoiceCredentials,
    VoiceCredentialsMissing,
)
from app.repositories.voice_credentials_repository import VoiceCredentialsRepository

_NOT_CONFIGURED = "Voice engine is not configured for this organization"

# The platform (superadmin) organisation. Its stored settings are the source of the language model "Import from superadmin".
PLATFORM_ROOT_ORG_ID = "org_platform_root"


def _slot_key(slot: KeySlot) -> str:
    if slot.status != "valid" or not slot.encrypted_api_key:
        return ""
    return (decrypt_token(slot.encrypted_api_key) or "").strip()


def _llm_fields(creds: VoiceCredentials) -> dict:
    """The organization's own language model settings, or nothing unless all three required values are stored."""
    slot = creds.llm
    if not slot.configured:
        return {}
    try:
        key = (decrypt_token(slot.encrypted_api_key) or "").strip()
    except ValueError:
        return {}
    if not key:
        return {}
    return {
        "llm_endpoint": slot.endpoint,
        "llm_api_key": key,
        "llm_deployment": slot.deployment,
        "llm_api_version": slot.api_version or DEFAULT_LLM_API_VERSION,
    }


def platform_keys() -> Tuple[str, str]:
    """Platform-level (engine, tts) keys from the environment."""
    return (
        (os.getenv("DEEPGRAM_API_KEY") or "").strip(),
        (os.getenv("CARTESIA_API_KEY") or "").strip(),
    )


def _indic_fields(creds: VoiceCredentials) -> dict:
    """The organization's per-part provider choice and its decrypted key; nothing when no part uses the Indic provider."""
    if creds.stack is None or not creds.stack.uses_indic:
        return {}
    return {"stack": creds.stack, "indic_key": _slot_key(creds.indic) or None}


def custom_pipeline_default_enabled() -> bool:
    """Platform default for organizations without a credentials document, read at call time."""
    return (os.getenv("CUSTOM_PIPELINE_DEFAULT_ENABLED") or "").strip().lower() in ("1", "true", "yes", "on")


class VoiceCredentialResolver:
    def __init__(self, repository: Optional[VoiceCredentialsRepository] = None):
        self._repo = repository or VoiceCredentialsRepository()

    @staticmethod
    def _platform_profile(
        tts_engine: str = "aura",
        custom_allowed: Optional[bool] = None,
        llm: Optional[dict] = None,
        voice_access: str = "both",
        indic: Optional[dict] = None,
    ) -> ResolvedVoiceProfile:
        custom = custom_pipeline_default_enabled() if custom_allowed is None else custom_allowed
        from app.voice_stack import cartesia_credit_guard

        platform_tts_key = (os.getenv("CARTESIA_API_KEY") or "").strip() or None
        return ResolvedVoiceProfile(
            tts_engine=tts_engine,
            voice_access=voice_access,  # type: ignore[arg-type]
            engine_key=(os.getenv("DEEPGRAM_API_KEY") or "").strip(),
            tts_key=platform_tts_key,
            tts_credits_remaining=cartesia_credit_guard.speech_remaining_for(platform_tts_key),
            cartesia_agent_usable=cartesia_credit_guard.agent_usable_for(platform_tts_key),
            source="platform",
            billed_to="platform",
            custom_pipeline_allowed=custom,
            voice_engine="custom" if custom else "managed",
            **(llm or {}),
            **(indic or {}),
        )

    async def resolve(self, org_id: Optional[str], *, require_tts: bool = True) -> ResolvedVoiceProfile:
        if not org_id:
            return self._platform_profile()
        # Repository errors propagate; they must never degrade to the platform keys.
        creds: Optional[VoiceCredentials] = await self._repo.get_by_org(org_id)
        if creds is None:
            return self._platform_profile()
        if creds.credential_mode == "platform":
            return self._platform_profile(
                creds.tts_engine,
                creds.voice_engine == "custom",
                _llm_fields(creds),
                creds.voice_access,
                _indic_fields(creds),
            )

        engine_key = _slot_key(creds.engine)
        indic = _indic_fields(creds)
        # With speech and voice both on the Indic provider the platform engine key is not needed (and nor is a Cartesia key).
        indic_only = bool(indic) and creds.stack.stt.provider == "sarvam" and creds.stack.tts.provider == "sarvam"
        if not engine_key and not indic_only:
            raise VoiceCredentialsMissing(_NOT_CONFIGURED)
        tts_key = _slot_key(creds.tts) or None
        # Standard (managed) uses Deepgram's built-in Cartesia integration, so only Economy + Cartesia needs a Cartesia key.
        needs_tts_key = (
            creds.voice_engine == "custom" and creds.voice_access in ("cartesia", "both")
            and not (bool(indic) and creds.stack.tts.provider == "sarvam")
        )
        if needs_tts_key and require_tts and not tts_key:
            raise VoiceCredentialsMissing(_NOT_CONFIGURED)
        from app.voice_stack import cartesia_credit_guard

        return ResolvedVoiceProfile(
            tts_engine=creds.tts_engine,
            voice_access=creds.voice_access,
            engine_key=engine_key,
            tts_key=tts_key,
            # Cartesia's balance cannot be read with a voice key, so "0" means "this account just refused speech for
            # lack of credits" (see cartesia_credit_guard): the voice agent, billed from its own balance, takes over.
            tts_credits_remaining=cartesia_credit_guard.speech_remaining_for(tts_key),
            cartesia_agent_usable=cartesia_credit_guard.agent_usable_for(tts_key),
            source="own",
            billed_to="org_own_key",
            custom_pipeline_allowed=creds.voice_engine == "custom",
            voice_engine=creds.voice_engine,
            credit_priority=getattr(creds, "credit_priority", "credits_first"),
            **_llm_fields(creds),
            **indic,
        )


async def resolve_voice_profile(org_id: Optional[str], *, require_tts: bool = True) -> ResolvedVoiceProfile:
    return await VoiceCredentialResolver().resolve(org_id, require_tts=require_tts)
