import logging
import sys
from typing import Any, Optional

from app.models.voice_credentials import (
    CARTESIA_CREDIT_SWITCH_THRESHOLD,
    ResolvedVoiceProfile,
    VoiceCredentialsMissing,
)
from app.providers.deepgram.voice_agent import DeepgramVoiceAgentClient
from app.voice_stack.protocol import VoiceClientProtocol
from app.voice_stack.registry import is_cartesia_voice
from app.voice_stack.resolver import resolve_voice_profile

logger = logging.getLogger(__name__)

_NOT_CONFIGURED = "Voice engine is not configured for this organization"

MODEL_SETUP_INCOMPLETE = "model_setup_incomplete"
BLOCKED_MESSAGE = "Voice plan setup incomplete for this organization. Ask your administrator to finish the voice and model setup."
BLOCKED_OUTCOME = "BLOCKED_MODEL_SETUP"


def should_use_cartesia_voice_agent(profile: ResolvedVoiceProfile) -> bool:
    """True when the call should route to Cartesia's native Voice Agent (bypassing Azure LLM & Deepgram STT).

    Triggers when:
    - Cartesia key (tts_key) is available and Cartesia voices are enabled, AND
    - Either superadmin set credit_priority='voice_agent_first', OR
    - Remaining character/token credits have dropped below CARTESIA_CREDIT_SWITCH_THRESHOLD (500).
    """
    if getattr(profile, "voice_access", "both") not in ("cartesia", "both"):
        return False
    if not getattr(profile, "tts_key", None):
        return False
    if getattr(profile, "credit_priority", "credits_first") == "voice_agent_first":
        return True
    remaining = getattr(profile, "tts_credits_remaining", None)
    return remaining is not None and remaining < CARTESIA_CREDIT_SWITCH_THRESHOLD


def economy_blocked_reason(profile: ResolvedVoiceProfile) -> Optional[str]:
    """A neutral reason code when the organization is on the Economy plan but is missing required settings
    (its own language model settings, or a Cartesia key when Cartesia voices are enabled); None otherwise."""
    if getattr(profile, "voice_engine", "managed") != "custom":
        return None
    voice_access = getattr(profile, "voice_access", "both")
    if voice_access in ("cartesia", "both") and not getattr(profile, "tts_key", None):
        return MODEL_SETUP_INCOMPLETE
    if should_use_cartesia_voice_agent(profile):
        return None
    if profile.llm_endpoint and profile.llm_api_key and profile.llm_deployment:
        return None
    return MODEL_SETUP_INCOMPLETE


async def org_economy_blocked_reason(org_id: Optional[str]) -> Optional[str]:
    """economy_blocked_reason for an organization id. Missing voice keys are not this check's concern (other paths
    already refuse those), so they count as not blocked here."""
    try:
        profile = await resolve_voice_profile(org_id)
    except VoiceCredentialsMissing:
        return None
    return economy_blocked_reason(profile)


async def ensure_org_may_place_calls(org_id: Optional[str]) -> None:
    """Raises a neutral 409 before any call is placed or a campaign is started when the organization is blocked."""
    if await org_economy_blocked_reason(org_id):
        from fastapi import HTTPException

        raise HTTPException(status_code=409, detail=BLOCKED_MESSAGE)


def _python_supports_economy() -> bool:
    """The Economy engine needs Python 3.11 or newer; checked at call time."""
    return tuple(sys.version_info[:2]) >= (3, 11)


async def build_voice_client(
    org_id: Optional[str],
    *,
    profile: Optional[ResolvedVoiceProfile] = None,
    engine: str = "managed",
    **callbacks: Any,
) -> VoiceClientProtocol:
    """Builds a voice engine client with the organization's own resolved key.

    engine="custom" returns the Economy client only when the organization is allowed and the organization's own language model
    settings exist (never the platform environment); otherwise it falls back to the Standard client.
    Raises VoiceCredentialsMissing (neutral message) when no usable key exists, instead of connecting with an empty key.
    """
    profile = profile or await resolve_voice_profile(org_id)
    if engine == "custom" and should_use_cartesia_voice_agent(profile):
        from app.providers.cartesia.voice_agent import CartesiaVoiceAgentClient

        logger.info(
            "Routing org=%s to CartesiaVoiceAgentClient (priority=%s, remaining_credits=%s)",
            org_id,
            getattr(profile, "credit_priority", "credits_first"),
            getattr(profile, "tts_credits_remaining", None),
        )
        return CartesiaVoiceAgentClient(api_key=profile.tts_key, **callbacks)
    if not profile.engine_key:
        raise VoiceCredentialsMissing(_NOT_CONFIGURED)
    if engine == "custom":
        if not _python_supports_economy():
            logger.warning("Economy engine needs Python 3.11 or newer; using Standard engine")
        elif (
            profile.custom_pipeline_allowed
            and profile.llm_endpoint
            and profile.llm_api_key
            and profile.llm_deployment
        ):
            from app.providers.pipeline.client import PipelineVoiceClient

            return PipelineVoiceClient(profile=profile, **callbacks)
        else:
            logger.warning("Economy engine unavailable for this call; using Standard engine")
    return DeepgramVoiceAgentClient(api_key=profile.engine_key, **callbacks)


def select_voice_engine(profile: ResolvedVoiceProfile, agent_config: Any) -> str:
    """The organization's voice plan decides: "custom" (Economy) or "managed" (Standard).
    Both plans support Aura and Cartesia voices; the agent's own voice_engine field is not consulted."""
    return "custom" if getattr(profile, "voice_engine", "managed") == "custom" else "managed"


def engine_of(client: Any) -> str:
    """The engine that actually runs for this client ("custom" for Economy, else "managed").

    Reads the marker the Economy client sets, so Standard calls never import the Economy package."""
    return "custom" if getattr(client, "VOICE_ENGINE", "managed") == "custom" else "managed"


def filler_behavior(client: Any) -> str:
    """Thinking fillers must speak while the model thinks: Economy queues wait for the whole turn, so it uses "default"."""
    return "default" if engine_of(client) == "custom" else "queue"


def backchannel_allowed(client: Any) -> bool:
    """Listening cues while the caller talks: Standard only. On Economy a queued cue would talk over the caller."""
    return engine_of(client) != "custom"
