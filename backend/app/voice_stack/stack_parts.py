"""Builds the pipeline parts (speech-to-text, voice, language model) for an organization whose stack uses the Indic
provider. Each builder returns None when that part is on its default, so the caller keeps its existing code path."""
import os
from typing import Any, Awaitable, Callable, Optional

from app.providers.pipeline.tts_cache import wrap_with_line_cache
from app.voice_stack.stack import indic_active, indic_language  # noqa: F401 (re-exported)

_NOT_CONFIGURED = "Voice engine is not configured for this organization"
LLM_FIRST_TOKEN_TIMEOUT_S = 8.0

def _key(profile: Any) -> str:
    key = (getattr(profile, "indic_key", None) or "").strip()
    if not key:
        raise ValueError(_NOT_CONFIGURED)
    return key


def build_stt(profile: Any, agent: Any, *, on_transcript, on_speech_started, on_utterance_end, on_lost) -> Optional[Any]:
    if not indic_active(profile) or profile.stack.stt.provider != "sarvam":
        return None
    from app.providers.sarvam.stt import SarvamStreamingSTT

    part = profile.stack.stt
    listen = agent.listen.provider
    return SarvamStreamingSTT(
        _key(profile),
        language=part.language or indic_language(getattr(listen, "language", None)),
        model=part.model or "saaras:v4",
        **({"endpointing_ms": part.silence_ms} if part.silence_ms else {}),
        on_transcript=on_transcript, on_speech_started=on_speech_started,
        on_utterance_end=on_utterance_end, on_lost=on_lost,
    )


def _tts_temperature() -> Optional[float]:
    """Voice expressiveness from INDIC_TTS_TEMPERATURE (0.01 to 2.0); unset keeps the service default."""
    try:
        value = float(os.getenv("INDIC_TTS_TEMPERATURE", ""))
    except ValueError:
        return None
    return value if 0.01 <= value <= 2.0 else None


def build_tts(profile: Any, agent: Any, key_fingerprint: Callable[[Optional[str]], str]) -> Optional[Any]:
    if not indic_active(profile) or profile.stack.tts.provider != "sarvam":
        return None
    from app.providers.sarvam.tts import SarvamStreamingTTS

    part = profile.stack.tts
    key = _key(profile)
    # The voice the agent was set up with (and the greeting already used); the organization's voice is only the fallback.
    speak = agent.speak.provider
    voice_id = (getattr(speak, "voice", None) or {}).get("id") if getattr(speak, "type", None) == "indic" else None
    voice_id = voice_id or part.voice
    language = part.language or indic_language(getattr(agent.speak.provider, "language", None))
    model = part.model or "bulbul:v4-flash"
    speed = getattr(agent.speak.provider, "speed", None)
    pace = float(speed) if isinstance(speed, (int, float)) and 0.5 <= float(speed) <= 2.0 else 1.0
    return wrap_with_line_cache(
        SarvamStreamingTTS(key, voice=voice_id, language=language, model=model, pace=pace, temperature=_tts_temperature()),
        scope=key_fingerprint(key), voice_id=voice_id, model_id=model, language=language,
    )


def build_llm(profile: Any) -> Optional[Any]:
    if not indic_active(profile) or profile.stack.llm.provider != "sarvam":
        return None
    from app.providers.sarvam.llm import DEFAULT_MODEL, SarvamChatStream

    return SarvamChatStream(
        _key(profile), model=profile.stack.llm.model or DEFAULT_MODEL, timeout_s=LLM_FIRST_TOKEN_TIMEOUT_S
    )
