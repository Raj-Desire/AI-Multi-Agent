from typing import Any, Dict, Optional

from app.models.voice_credentials import ResolvedVoiceProfile
from app.providers.deepgram.configuration import (
    DeepgramSpeakConfig,
    DeepgramSpeakEndpoint,
    DeepgramSpeakProvider,
)

DEFAULT_AURA_VOICE = "flux-hannah-en"
DEFAULT_CARTESIA_VOICE = "db6b0ed5-d5d3-463d-ae85-518a07d3c2b4"
CARTESIA_TTS_URL = "https://api.cartesia.ai/tts/bytes"
CARTESIA_API_VERSION = "2024-06-10"


def sonic_speed_preset(speed: float):
    """The managed Sonic voice ignores a plain number (1.0 and 1.5 sound identical); it takes a preset word."""
    if speed >= 1.3:
        return "fastest"
    if speed >= 1.08:
        return "fast"
    if speed <= 0.7:
        return "slowest"
    if speed <= 0.92:
        return "slow"
    return speed  # normal speed: unchanged (the plain number), so every other agent is exactly as before


def is_cartesia_voice(provider: Optional[str], voice_id: Optional[str]) -> bool:
    """True for an explicit cartesia/sonic provider or a UUID-looking voice id that is not an Aura/Flux id."""
    voice_id = voice_id or ""
    return (provider or "").lower() in ["cartesia", "sonic"] or (
        "-" in voice_id
        and len(voice_id) == 36
        and not voice_id.startswith("flux-")
        and not voice_id.startswith("aura-")
    )


def redact_settings_for_log(payload: Dict[str, Any]) -> Dict[str, Any]:
    """A copy of a settings payload that is safe to log: endpoint header values are masked."""
    import copy

    safe = copy.deepcopy(payload)

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            headers = node.get("headers")
            if isinstance(headers, dict):
                node["headers"] = {k: "***" for k in headers}
            for v in node.values():
                _walk(v)
        elif isinstance(node, list):
            for v in node:
                _walk(v)

    _walk(safe)
    return safe


def own_cartesia_endpoint(tts_key: str) -> DeepgramSpeakEndpoint:
    return DeepgramSpeakEndpoint(
        url=CARTESIA_TTS_URL,
        headers={"x-api-key": tts_key, "Cartesia-Version": CARTESIA_API_VERSION},
    )


def build_speak_provider(
    profile: Optional[ResolvedVoiceProfile],
    voice: Any,
    *,
    language: Optional[str],
) -> DeepgramSpeakConfig:
    """Speak config for the agent's voice.

    Standard (managed) uses Deepgram's built-in Aura and Cartesia integrations with no BYO Cartesia endpoint.
    Orgs restricted by voice_access ("aura" or "cartesia") are held to their allowed engine.
    """
    if profile is not None and getattr(profile, "indic_active", False) and profile.stack.tts.provider == "sarvam":
        from app.voice_stack.stack import indic_language

        part = profile.stack.tts
        agent_speed = getattr(voice, "speed", 1.0) if voice is not None else 1.0
        # An agent that picked an Indic voice uses it; otherwise the organization's default Indic voice applies.
        from app.providers.sarvam.voices import is_known_voice
        agent_voice = getattr(voice, "voice", None) if voice is not None else None
        chosen = agent_voice if (getattr(voice, "provider", "") == "indic" and agent_voice and is_known_voice(agent_voice)) else part.voice
        return DeepgramSpeakConfig(
            provider=DeepgramSpeakProvider(
                type="indic",  # the organization's stack runs voice on the Indic provider; never a platform voice
                version=None,
                model=part.model or "bulbul:v4-flash",
                voice={"id": chosen},
                language=part.language or indic_language(language),
                speed=agent_speed if isinstance(agent_speed, (int, float)) else 1.0,
            )
        )
    voice_model = voice.voice or DEFAULT_AURA_VOICE
    raw_provider = getattr(voice, "provider", "deepgram") or "deepgram"
    is_cartesia = is_cartesia_voice(raw_provider, voice_model)
    own = profile is not None and profile.source == "own"
    voice_access = getattr(profile, "voice_access", "both") if profile is not None else "both"

    if voice_access == "cartesia" and not is_cartesia:
        voice_model = DEFAULT_CARTESIA_VOICE
        is_cartesia = True
        voice = None  # saved model/version/speed belong to the other engine
    elif voice_access == "aura" and is_cartesia:
        voice_model = DEFAULT_AURA_VOICE
        is_cartesia = False
        voice = None

    def _attr(name: str, default: Any = None) -> Any:
        return getattr(voice, name, default) if voice is not None else default

    if is_cartesia:
        sonic_model_id = _attr("model", None)
        if not sonic_model_id or sonic_model_id in ["flux", "aura", "deepgram", "v1", "v2"] or sonic_model_id.startswith("sonic-3.5"):
            # Agents saved with the older Sonic 3.5 model move to 3.6 without needing a re-save.
            sonic_model_id = "sonic-3.6"
        is_custom_engine = profile is not None and getattr(profile, "voice_engine", "managed") == "custom"
        byo = own and is_custom_engine and bool(profile.tts_key)
        speak_provider = DeepgramSpeakProvider(
            type="cartesia",
            model=None,
            version=None,
            model_id=sonic_model_id,
            voice={"mode": "id", "id": voice_model},
            language=language,
            # Speed is documented for the managed variant only.
            speed=None if byo else sonic_speed_preset(float(_attr("speed", 1.0) or 1.0)),
        )
        endpoint = own_cartesia_endpoint(profile.tts_key) if byo else None
        return DeepgramSpeakConfig(provider=speak_provider, endpoint=endpoint)

    # Only Flux voices take a version. A saved "v2" (the config default) sent with an Aura voice is refused by the
    # voice service ("not a Flux model, but Flux was selected"), so Aura voices send no version at all.
    is_flux = voice_model.startswith("flux")
    saved_version = _attr("version", "v2") or ("v2" if is_flux else "v1")
    voice_version = saved_version if is_flux or saved_version != "v2" else None
    # Aura models do NOT support the 'speed' parameter and return HTTP 400 'Requested model does not support the speed parameter'
    supports_speed = is_flux
    configured_speed = float(_attr("speed", 1.0) or 1.0)
    return DeepgramSpeakConfig(
        provider=DeepgramSpeakProvider(
            type="deepgram",
            version=voice_version,
            model=voice_model,
            speed=configured_speed if supports_speed else None,
        )
    )
