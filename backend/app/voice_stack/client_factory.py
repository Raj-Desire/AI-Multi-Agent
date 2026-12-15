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
from app.voice_stack.stack import indic_active, stack_ready

logger = logging.getLogger(__name__)

_NOT_CONFIGURED = "Voice engine is not configured for this organization"

MODEL_SETUP_INCOMPLETE = "model_setup_incomplete"
BLOCKED_MESSAGE = "Voice plan setup incomplete for this organization. Ask your administrator to finish the voice and model setup."
BLOCKED_OUTCOME = "BLOCKED_MODEL_SETUP"


def _pipeline_ready(profile: ResolvedVoiceProfile) -> bool:
    """The custom pipeline needs a language model: the organization's own settings, or the Indic key when that part
    runs on the Indic provider."""
    if indic_active(profile) and profile.stack.llm.provider == "sarvam":
        return bool((profile.indic_key or "").strip())
    return bool(profile.llm_endpoint and profile.llm_api_key and profile.llm_deployment)


def _speech_low(profile: ResolvedVoiceProfile) -> bool:
    remaining = getattr(profile, "tts_credits_remaining", None)
    return remaining is not None and remaining < CARTESIA_CREDIT_SWITCH_THRESHOLD


def _agent_possible(profile: ResolvedVoiceProfile) -> bool:
    """The Cartesia voice agent can take calls: Cartesia voices allowed, a key, and its own balance not empty."""
    return (
        getattr(profile, "voice_access", "both") in ("cartesia", "both")
        and bool(getattr(profile, "tts_key", None))
        and getattr(profile, "cartesia_agent_usable", True)
    )


def _pipeline_possible(profile: ResolvedVoiceProfile) -> bool:
    """The custom pipeline can take calls: its model settings exist and, for Cartesia-only voices, speech credits remain."""
    if not _pipeline_ready(profile):
        return False
    return not (getattr(profile, "voice_access", "both") == "cartesia" and _speech_low(profile))


def should_use_cartesia_voice_agent(profile: ResolvedVoiceProfile) -> bool:
    """True when this call should run on Cartesia's native voice agent (instead of the custom pipeline).

    The two engines back each other up, each billed from its own balance:
    - voice_agent_first: the agent, until its own balance is empty; then the custom pipeline.
    - credits_first: the custom pipeline, until its speech credits run low; then the agent.
    An engine that cannot take calls is never chosen, so there is no ping-pong and no call goes to an empty balance.
    """
    if indic_active(profile):
        return False  # an Indic stack always runs on the custom pipeline
    if not _agent_possible(profile):
        return False
    if getattr(profile, "credit_priority", "credits_first") == "voice_agent_first":
        return True
    return _speech_low(profile)


BALANCE_EXHAUSTED = "voice_balance_exhausted"
BALANCE_BLOCKED_MESSAGE = "Voice service balance is used up for this organization. Ask your administrator to add balance."


def economy_blocked_reason(profile: ResolvedVoiceProfile) -> Optional[str]:
    """A neutral reason code when the Economy organization has no engine left that can take a call: missing settings
    (MODEL_SETUP_INCOMPLETE) or both balances empty (BALANCE_EXHAUSTED); None when at least one engine can run."""
    if getattr(profile, "voice_engine", "managed") != "custom":
        return None
    if indic_active(profile):
        return None if (stack_ready(profile) and _pipeline_ready(profile)) else MODEL_SETUP_INCOMPLETE
    voice_access = getattr(profile, "voice_access", "both")
    has_tts_key = bool(getattr(profile, "tts_key", None))
    if voice_access in ("cartesia", "both") and not has_tts_key:
        return MODEL_SETUP_INCOMPLETE
    if should_use_cartesia_voice_agent(profile) or _pipeline_possible(profile):
        return None  # the engine this call will use can run
    if voice_access in ("cartesia", "both") and not getattr(profile, "cartesia_agent_usable", True):
        return BALANCE_EXHAUSTED  # the balances are what ran out, not the settings
    return MODEL_SETUP_INCOMPLETE


def blocked_message(reason: Optional[str]) -> str:
    return BALANCE_BLOCKED_MESSAGE if reason == BALANCE_EXHAUSTED else BLOCKED_MESSAGE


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
    reason = await org_economy_blocked_reason(org_id)
    if reason:
        from fastapi import HTTPException

        raise HTTPException(status_code=409, detail=blocked_message(reason))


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
    if not profile.has_voice_engine:
        raise VoiceCredentialsMissing(_NOT_CONFIGURED)
    if engine == "custom":
        if not _python_supports_economy():
            logger.warning("Economy engine needs Python 3.11 or newer; using Standard engine")
        elif profile.custom_pipeline_allowed and _pipeline_ready(profile):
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
    marker = getattr(client, "VOICE_ENGINE", "managed")
    if marker == "cartesia_agent":
        return "cartesia_voice_agent"  # costed from the voice agent's own per-minute rate
    return "custom" if marker == "custom" else "managed"


def filler_behavior(client: Any) -> str:
    """Thinking fillers must speak while the model thinks: Economy queues wait for the whole turn, so it uses "default"."""
    return "default" if engine_of(client) == "custom" else "queue"


def backchannel_allowed(client: Any) -> bool:
    """Listening cues while the caller talks: Standard only. On Economy a queued cue would talk over the caller."""
    return engine_of(client) != "custom"
