"""Economy voice engine client: speech-to-text -> language model -> voice, orchestrated here.

Built from three streaming pieces (Deepgram live listen, Azure OpenAI chat, Cartesia Sonic voice) and exposes the
same surface and callbacks as the Standard client (DeepgramVoiceAgentClient), so the call gateway treats both alike.
Log, error and callback text is vendor-neutral and never contains a key.

Callback order for one caller turn (mirrors the events the Standard engine sends):
  on_user_speaking() / UserStartedSpeaking  -> caller starts talking (deferred while the agent talks, until it is a
                                               real interruption, so a lone backchannel never flushes agent audio)
  on_transcript("user", text)               -> complete caller turn
  on_agent_thinking({})                     -> model request starts
  on_agent_speaking({})                     -> first audio of the reply
  on_transcript("assistant", sentence)      -> each sentence, as its audio starts
  on_audio(bytes) ...                       -> audio chunks (8 kHz mu-law)
  on_agent_audio_done()                     -> when the last chunk of the reply has finished playing

Audio is paced to real playback (8000 mu-law bytes per second): it never runs more than PLAYBACK_LEAD_S ahead.
"""
import asyncio
import contextlib
import contextvars
import functools
import json
import logging
import os
import time
import uuid
from collections import deque
from typing import Any, Awaitable, Callable, Deque, Dict, List, Optional, Set, Tuple

from app.providers.pipeline.llm import (
    AzureChatStream, Finished, LlmTimeout, LlmUnavailable, TextDelta, ToolCall, to_chat_tools,
)
from app.providers.pipeline.sentences import SentenceChunker
from app.providers.pipeline.tts import DeepgramStreamingTTS, StreamingTTS, TtsUnavailable
from app.providers.pipeline.tts_cache import wrap_with_line_cache
from app.providers.pipeline.turns import clean_transcript, is_backchannel, is_real_interruption, turn_is_complete
from app.voice_stack.function_dispatch import answer_function_call, run_knowledge_search
from app.models.voice_credentials import DEFAULT_LLM_API_VERSION
from app.providers.pipeline.log_safety import LogGuard, guard_connection_logs

logger = logging.getLogger(__name__)

APOLOGY_LINE = "માફ કરજો, થોડી વાર લાગે છે. ફરીથી કહેશો?"
TOOL_LIMIT_LINE = "માફ કરજો, હમણાં એ થઈ શકતું નથી. બીજું કંઈ મદદ કરું?"
MAX_TOOL_ROUNDS = 4
MAX_REPLY_TOKENS = 400
FILLER_LINE = ""  # no "one moment" line is ever spoken: the caller hears nothing until the real reply
LLM_FIRST_TOKEN_TIMEOUT_S = 4.0  # with the silence watchdog, keeps the worst-case silence under 6 s
UTTERANCE_END_SILENCE_MS = 1000
DATE_FUNCTION = "parse_birth_date"
FINAL_WITHOUT_END_S = 0.35  # a final caller result with no end-of-speech flag: wait this long, not the full 1 s UtteranceEnd silence
FIRST_CLAUSE_CHARS = 30      # the first piece of a reply may end at a comma once it is this long, so the voice starts sooner
VOICE_PREFETCH = 2           # sentences whose voice is made at once: the one playing and the next (the voice service limits concurrent requests)
_CLIP_END = object()
_CLIP_FAIL = object()
PLAYBACK_LEAD_S = 0.3       # how far audio may be handed out ahead of real playback
AUDIO_BYTES_PER_S = 8000     # 8 kHz mu-law, one byte per sample
SUPPORTED_VOICE_TYPES = ("cartesia", "deepgram", "indic")
_NOT_CONFIGURED = "Voice engine is not configured for this organization"

Callback = Optional[Callable[..., Awaitable[Any]]]


class _Speaker:
    """One speaking unit: the reply to one caller turn, or one injected message."""

    def __init__(self, protected: bool = False):
        self.protected = protected            # never cancelled by an interruption
        self.audio = False                    # some audio was handed out
        self.last_sentence_at: Optional[float] = None  # clock time the latest sentence began playing
        self.filler_speaking = False
        self.hold_task: Optional[asyncio.Task] = None  # the hold line spoken while a tool round runs


def _key_fingerprint(key: Optional[str]) -> str:
    """Tells voice accounts apart for the line cache without keeping or logging the key itself."""
    import hashlib
    return hashlib.sha256((key or "").strip().encode("utf-8")).hexdigest()[:16]


class _Clip:
    """One sentence on its way to the caller: its voice is made into `chunks` while earlier sentences still play."""

    def __init__(self, text: str, spoken: List[str]):
        self.text = text
        self.spoken = spoken                      # the round's list of fully played sentences
        self.ctx = uuid.uuid4().hex               # also the voice engine's context id
        self.chunks: asyncio.Queue = asyncio.Queue()
        self.task: Optional[asyncio.Task] = None  # making the voice


class _Lane:
    """The sentences of one reply, spoken in order. Reading the model's output never waits for playback."""

    def __init__(self) -> None:
        self.queue: asyncio.Queue = asyncio.Queue()   # clips in speaking order; None ends the lane
        self.unplayed: Deque[_Clip] = deque()
        self.task: Optional[asyncio.Task] = None      # the player
        self.error: Optional[BaseException] = None


# The speaking unit of the running task; inherited by tasks it spawns (the silence watchdog).
_speaker: "contextvars.ContextVar[Optional[_Speaker]]" = contextvars.ContextVar("economy_speaker", default=None)


class PipelineVoiceClient:
    VOICE_ENGINE = "custom"  # marker read by engine_of() without importing this module

    def __init__(
        self,
        *,
        profile: Any,
        on_audio: Callback = None,
        on_event: Callback = None,
        on_transcript: Callback = None,
        on_user_speaking: Callback = None,
        on_agent_thinking: Callback = None,
        on_agent_speaking: Callback = None,
        on_agent_audio_done: Callback = None,
        on_error: Callback = None,
        stt: Any = None,
        llm: Any = None,
        tts: Any = None,
        silence_watchdog_s: float = 3.5,
        tool_hold_line: Optional[bool] = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        playback_sleep: Optional[Callable[[float], Awaitable[Any]]] = None,
    ):
        self._watchdog_s = silence_watchdog_s
        # a short line spoken while a tool round runs, so the call is not silent (PIPELINE_TOOL_HOLD_LINE=0 turns it off)
        self._tool_hold_line = (os.getenv("PIPELINE_TOOL_HOLD_LINE", "1") != "0") if tool_hold_line is None else tool_hold_line
        # the date of birth is read in code before the model request when the caller's words hold date pieces (PIPELINE_PRERUN_DATE=0 turns it off)
        self._prerun_date = os.getenv("PIPELINE_PRERUN_DATE", "1") != "0"
        self._prerun: Optional[Tuple[str, str]] = None  # (caller words, answer) of this turn's pre-run
        self._clock = clock
        self._sleep = sleep
        self._playback_sleep = playback_sleep or sleep
        self._play_until = 0.0  # clock time the line goes quiet (audio handed out so far has played)
        self._profile = profile
        self._llm_guard: Optional[LogGuard] = None
        self.on_audio = on_audio
        self.on_event = on_event
        self.on_transcript = on_transcript
        self.on_user_speaking = on_user_speaking
        self.on_agent_thinking = on_agent_thinking
        self.on_agent_speaking = on_agent_speaking
        self.on_agent_audio_done = on_agent_audio_done
        self.on_error = on_error
        self._stt = stt
        self._llm = llm
        self._tts = tts

        self._ready = False
        self._closed = False
        self._session_id: Optional[str] = None
        self._numerology_state: Dict[str, Any] = {}
        self.is_tool_running: bool = False
        self._knowledge_runner: Optional[Callable[[Any], Awaitable[str]]] = None

        self._system_prompt = ""
        self._tools: List[dict] = []
        self._temperature = 0.7
        self._history: List[dict] = []

        self._speak_lock = asyncio.Lock()
        self._turn_task: Optional[asyncio.Task] = None
        self._speech_tasks: Set[asyncio.Task] = set()  # turn + injected speech
        self._aux_tasks: Set[asyncio.Task] = set()     # voice cancels
        self._ctx: Optional[str] = None                # voice context currently allowed to play
        self._ctx_speaker: Optional[_Speaker] = None
        self._speakers: Set[_Speaker] = set()          # units with audio out; AgentAudioDone when it empties
        self._protected: Set[asyncio.Task] = set()     # injected messages an interruption never cancels
        self._inject_lock = asyncio.Lock()             # queued injections speak one at a time, in order
        self._deferred: List[str] = []                 # caller turns held while a protected message plays
        self._tts_failures = 0

        self._user_parts: List[str] = []   # final caller text of the turn being collected
        self._overlap: List[Tuple[str, float]] = []  # (caller text, clock time) heard while the agent talked
        self._speech_started_at: Optional[float] = None
        self._user_speaking_sent = False
        self._closed_by_interim = False    # this utterance already became a turn from its interim text
        self._last_interim = ""            # latest interim text of the utterance, used if no final ever comes
        self._turn_started_at: Optional[float] = None
        self._end_timer: Optional[asyncio.Task] = None  # finishes the turn shortly after a final result with no end flag

    # ---- protocol properties ----
    @property
    def is_agent_thinking(self) -> bool:
        """True from the moment the caller finishes until the whole reply has been spoken, so the call's silence
        monitor never counts the agent's own thinking time or the gap between two sentences as caller silence."""
        return not self._closed and self._agent_active()

    @property
    def is_ready(self) -> bool:
        return self._ready and not self._closed

    @property
    def session_id(self) -> Optional[str]:
        return self._session_id

    @property
    def numerology_state(self) -> Dict[str, Any]:
        return self._numerology_state

    # ---- callbacks ----
    async def _call(self, cb: Callback, *args: Any) -> None:
        if cb is None:
            return
        try:
            await cb(*args)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("[Economy] callback failed")

    async def _emit(self, event_type: str, data: Dict[str, Any]) -> None:
        await self._call(self.on_event, event_type, data)

    # ---- setup ----
    async def connect_and_configure(self, settings: Any, greeting: Optional[str] = None, timeout: float = 10.0) -> bool:
        agent = settings.agent
        speak = agent.speak.provider
        if getattr(speak, "type", None) not in SUPPORTED_VOICE_TYPES:
            raise ValueError("Voice not supported by this engine")
        if self._closed:
            raise ConnectionError("Voice engine client is closed")

        self._system_prompt = agent.think.prompt
        self._tools = to_chat_tools(list(agent.think.functions or []))
        self._temperature = float(agent.think.provider.temperature)
        scope = getattr(settings, "knowledge_scope", None)
        self._knowledge_runner = functools.partial(run_knowledge_search, scope) if scope else None
        context = getattr(agent, "context", None)
        for m in (getattr(context, "messages", None) or []):
            role, content = m.get("role"), m.get("content")
            if role in ("user", "assistant") and content:
                self._history.append({"role": role, "content": content})

        try:
            self._build_missing(settings)
            await asyncio.wait_for(self._stt.connect(), timeout)
        except Exception as e:
            logger.error("[Economy] could not start (%s)", type(e).__name__)
            await self._call(self.on_error, "Voice engine service unavailable")
            await self.close()
            if isinstance(e, ValueError):
                raise
            raise ConnectionError("Voice engine service unavailable") from None

        self._warm_llm()
        self._session_id = uuid.uuid4().hex
        self._ready = True
        logger.info("[Economy] voice engine ready")
        await self._emit("SettingsApplied", {})
        if greeting and greeting.strip():
            self._spawn_speech(self._speak_reply(greeting.strip()))
        return True

    def _warm_llm(self) -> None:
        """While the greeting plays: open the model connection and load the real prompt into its cache."""
        warm = getattr(self._llm, "warm", None)
        if warm is None:
            return
        messages = [{"role": "system", "content": self._system_prompt}, *self._history, {"role": "user", "content": "."}]
        task = asyncio.ensure_future(warm(messages, self._tools))
        self._aux_tasks.add(task)
        task.add_done_callback(self._aux_tasks.discard)

    def _build_missing(self, settings: Any) -> None:
        agent = settings.agent
        if getattr(self._profile, "indic_active", False):
            # Organizations whose stack uses the Indic provider build those parts here; every other part, and every
            # other organization, takes the code below unchanged.
            from app.voice_stack import stack_parts

            if self._stt is None:
                self._stt = stack_parts.build_stt(
                    self._profile, agent,
                    on_transcript=self._on_stt_transcript, on_speech_started=self._on_speech_started,
                    on_utterance_end=self._on_utterance_end, on_lost=self._on_stt_lost,
                )
            if self._tts is None:
                self._tts = stack_parts.build_tts(self._profile, agent, _key_fingerprint)
            if self._llm is None:
                self._llm = stack_parts.build_llm(self._profile)
                if self._llm is not None:
                    self._llm_guard = guard_connection_logs(self._profile.indic_key)
        if self._stt is None:
            from app.providers.pipeline.stt import StreamingSTT
            listen = agent.listen.provider
            model = listen.model or "nova-3"
            if model.startswith("flux"):
                model = "nova-3"  # end-of-turn models are not served by the streaming listen endpoint
            self._stt = StreamingSTT(
                self._profile.engine_key,
                language=listen.language or "gu",
                model=model,
                keyterms=getattr(listen, "keyterms", None),
                on_transcript=self._on_stt_transcript,
                on_speech_started=self._on_speech_started,
                on_utterance_end=self._on_utterance_end,
                on_lost=self._on_stt_lost,
            )
        if self._tts is None:
            speak = agent.speak.provider
            if getattr(speak, "type", None) == "deepgram":
                if not self._profile.engine_key or not getattr(speak, "model", None):
                    raise ValueError(_NOT_CONFIGURED)
                self._tts = wrap_with_line_cache(
                    DeepgramStreamingTTS(
                        self._profile.engine_key,
                        model=speak.model,
                        version=getattr(speak, "version", None),
                    ),
                    scope=_key_fingerprint(self._profile.engine_key), voice_id=speak.model,
                    model_id=str(getattr(speak, "version", None) or ""), language="",
                )
            else:
                voice = speak.voice if isinstance(speak.voice, dict) else {}
                if not self._profile.tts_key or not voice.get("id") or not speak.model_id:
                    raise ValueError(_NOT_CONFIGURED)
                self._tts = wrap_with_line_cache(
                    StreamingTTS(
                        self._profile.tts_key,
                        voice_id=voice["id"],
                        model_id=speak.model_id,
                        language=speak.language or "gu",
                    ),
                    scope=_key_fingerprint(self._profile.tts_key), voice_id=voice["id"],
                    model_id=speak.model_id, language=speak.language or "gu",
                )
        if self._llm is None:
            # The organization's own settings only: the platform environment is never a fallback.
            p = self._profile
            endpoint = getattr(p, "llm_endpoint", None)
            key = getattr(p, "llm_api_key", None)
            deployment = getattr(p, "llm_deployment", None)
            if not endpoint or not key or not deployment:
                raise ValueError(_NOT_CONFIGURED)
            logger.info("[Economy] language model deployment: %s", deployment)
            self._llm_guard = guard_connection_logs(key)
            self._llm = AzureChatStream(
                endpoint, key, deployment=deployment,
                api_version=getattr(p, "llm_api_version", None) or DEFAULT_LLM_API_VERSION,
                timeout_s=LLM_FIRST_TOKEN_TIMEOUT_S,
            )

    # ---- caller audio and speech-to-text events ----
    async def send_audio(self, raw_audio_bytes: bytes) -> None:
        if self.is_ready and self._stt is not None:
            await self._stt.send_audio(raw_audio_bytes)

    def _agent_active(self) -> bool:
        return any(not t.done() for t in self._speech_tasks)

    async def _on_speech_started(self) -> None:
        if self._closed:
            return
        # Voice activity alone (line noise, echo) is never announced: only recognised words are.
        self._cancel_end_timer()  # the caller is speaking again: the earlier final was not the end of the turn
        self._speech_started_at = self._clock()
        self._user_speaking_sent = False
        self._last_interim = ""
        self._closed_by_interim = False
        logger.info("[Economy] speech started (agent_active=%s)", self._agent_active())

    async def _announce_user_speaking(self) -> None:
        if self._user_speaking_sent:
            return
        self._user_speaking_sent = True
        await self._emit("UserStartedSpeaking", {})
        await self._call(self.on_user_speaking)

    async def _on_stt_transcript(self, text: str, is_final: bool, speech_final: bool) -> None:
        if self._closed or self._closed_by_interim:  # late results of an utterance already answered
            return
        words = len(clean_transcript(text or "").split())
        logger.info("[Economy] listening result final=%s speech_final=%s words=%d", is_final, speech_final, words)
        if self._agent_active():
            heard = " ".join([t for t, _ in self._overlap] + [text])
            started = self._speech_started_at
            speech_ms = int((self._clock() - started) * 1000) if started is not None else 0
            real = is_real_interruption(heard, speech_ms, True)
            if words:
                logger.info("[Economy] interruption decided real=%s words=%d speech_ms=%d", real, words, speech_ms)
            if not real:
                if is_final:
                    self._overlap.append((text, self._clock()))
                return
            earlier = [t for t, _ in self._overlap]
            self._interrupt()  # synchronous: local playback stops before anything is awaited
            self._user_parts = earlier
            await self._announce_user_speaking()
            if not is_final:
                self._last_interim = text
                return
        elif words:
            await self._announce_user_speaking()
        if not is_final:
            if words:
                self._cancel_end_timer()  # more words are still arriving
                self._last_interim = text
            return
        if words:
            self._last_interim = ""  # an empty final keeps it, so UtteranceEnd can still finish the turn from it
            self._user_parts.append(text)
        if self._user_parts:
            if turn_is_complete(" ".join(self._user_parts), speech_final, 0):
                self._finish_user_turn()
            elif words:
                self._arm_end_timer()  # no end flag yet: do not wait for the full UtteranceEnd silence

    def _arm_end_timer(self) -> None:
        self._cancel_end_timer()
        self._end_timer = asyncio.ensure_future(self._end_after_pause())

    def _cancel_end_timer(self) -> None:
        timer, self._end_timer = self._end_timer, None
        if timer is not None and timer is not asyncio.current_task() and not timer.done():
            timer.cancel()

    async def _end_after_pause(self) -> None:
        await self._sleep(FINAL_WITHOUT_END_S)
        self._end_timer = None
        if self._closed or self._agent_active() or not self._user_parts:
            return
        logger.info("[Economy] turn finished %.2fs after the final result (no end flag)", FINAL_WITHOUT_END_S)
        self._finish_user_turn()

    async def _on_utterance_end(self) -> None:
        if self._closed or self._agent_active():
            return
        if self._last_interim and self._user_speaking_sent:
            # announced, but no final result ever came: finish from the interim text so the caller's turn closes
            self._user_parts.append(self._last_interim)
            self._last_interim = ""
            self._closed_by_interim = True
            self._finish_user_turn()
            return
        if not self._user_parts:
            return
        if turn_is_complete(" ".join(self._user_parts), False, UTTERANCE_END_SILENCE_MS):
            self._finish_user_turn()

    async def _on_stt_lost(self, reason: str) -> None:
        logger.error("[Economy] listening connection lost")
        self._ready = False
        await self._call(self.on_error, "Speech recognition connection lost")

    def _finish_user_turn(self) -> None:
        self._cancel_end_timer()
        text = clean_transcript(" ".join(self._user_parts))
        self._user_parts = []
        if text:
            self._start_turn(text)

    # ---- turns ----
    def _start_turn(self, user_text: str) -> None:
        if self._protected_pending():
            self._deferred.append(user_text)  # answered once the protected message has played
            logger.info("[Economy] turn deferred behind a protected message words=%d", len(user_text.split()))
            return
        logger.info("[Economy] turn started words=%d", len(user_text.split()))
        self._turn_started_at = self._clock()
        self._interrupt()
        self._turn_task = self._spawn_speech(self._run_turn(user_text))

    def _spawn_speech(self, coro: Awaitable[Any], protected: bool = False) -> asyncio.Task:
        task = asyncio.ensure_future(coro)
        self._speech_tasks.add(task)
        task.add_done_callback(self._speech_tasks.discard)
        if protected:
            self._protected.add(task)
            task.add_done_callback(self._protected.discard)
        return task

    def _protected_pending(self) -> bool:
        me = asyncio.current_task()
        return any(t is not me and not t.done() for t in self._protected)

    def _interrupt(self) -> None:
        """Stops the reply now: no awaits, so no more audio is handed out once this returns.

        Protected injected messages (the goodbye) keep playing."""
        me = asyncio.current_task()
        for t in list(self._speech_tasks):
            if t is not me and not t.done() and t not in self._protected:
                t.cancel()
        self._speakers = {s for s in self._speakers if s.protected}
        self._overlap.clear()
        if self._ctx_speaker is not None and self._ctx_speaker.protected:
            return
        ctx, self._ctx = self._ctx, None
        self._ctx_speaker = None
        self._play_until = self._clock()  # the gateway flushes its queued audio on barge-in
        if ctx is not None and self._tts is not None:
            aux = asyncio.ensure_future(self._tts.cancel(ctx))
            self._aux_tasks.add(aux)
            aux.add_done_callback(self._aux_tasks.discard)

    async def _run_turn(self, user_text: str) -> None:
        turn = _Speaker()
        _speaker.set(turn)
        watchdog = self._spawn_speech(self._watchdog(turn, asyncio.current_task()))
        start = len(self._history)
        try:
            self._history.append({"role": "user", "content": user_text})
            if any(t.get("function", {}).get("name") == DATE_FUNCTION for t in self._tools):
                self._numerology_state["last_caller_text"] = user_text  # every turn, before the model can call a tool
            await self._prerun_birth_date(user_text)
            await self._emit("ConversationText", {"role": "user", "content": user_text})
            await self._call(self.on_transcript, "user", user_text)
            await self._emit("AgentThinking", {})
            await self._call(self.on_agent_thinking, {})
            await self._respond()
            await self._finish_hold(turn)
            await self._end_watchdog(turn, watchdog)
            await self._finish_speaking()
            carry = self._take_overlap(turn)
            if carry and not self._closed:
                self._start_turn(carry)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error("[Economy] turn failed (%s)", type(e).__name__)
            self._overlap.clear()
            await self._apologise_unless_replied(turn, watchdog, start)
            await self._finish_speaking()
        finally:
            if not watchdog.done():
                watchdog.cancel()

    async def _apologise_unless_replied(self, turn: _Speaker, watchdog: asyncio.Task, start: int) -> None:
        """After an unexpected failure: the apology, unless this turn already spoke part of its reply."""
        replied = any(m.get("role") == "assistant" and m.get("content") for m in self._history[start:])
        if replied or self._closed:
            return
        try:
            await self._end_watchdog(turn, watchdog)
            logger.info("[Economy] apology spoken (reason=unexpected error)")
            await self._speak_line(APOLOGY_LINE)
        except Exception as e:
            logger.error("[Economy] apology failed (%s)", type(e).__name__)

    async def _watchdog(self, turn: _Speaker, turn_task: Optional[asyncio.Task]) -> None:
        """Speaks one short filler line when the turn has produced no audio for a while."""
        if not FILLER_LINE:
            return
        await self._sleep(self._watchdog_s)

        def still_silent() -> bool:
            return not turn.audio and not self._closed and (turn_task is None or not turn_task.done())

        if not still_silent():
            return
        turn.filler_speaking = True
        logger.info("[Economy] watchdog filler spoken")
        try:
            await self._speak_sentence(FILLER_LINE, [], only_if=still_silent)  # not part of the model's history
        finally:
            turn.filler_speaking = False

    async def _end_watchdog(self, turn: _Speaker, watchdog: asyncio.Task) -> None:
        if watchdog.done():
            return
        if turn.filler_speaking:
            await asyncio.wait({watchdog})
        else:
            watchdog.cancel()

    def _take_overlap(self, turn: _Speaker) -> str:
        """Caller words heard during the reply that still need an answer.

        A lone backchannel counts only when it came while the final sentence was playing."""
        last = turn.last_sentence_at
        keep = [t for t, at in self._overlap if not is_backchannel(t) or (last is not None and at >= last)]
        self._overlap.clear()
        return clean_transcript(" ".join(keep))

    async def _respond(self) -> None:
        """One reply. The model's sentences flow into the speaking lane, so reading its output (tool calls included)
        never waits for audio playback, and the voice of the next sentence is made while the current one plays."""
        lane = self._new_lane()
        try:
            await self._respond_rounds(lane)
            await self._lane_finish(lane)
        finally:
            self._lane_cancel(lane)

    async def _respond_rounds(self, lane: _Lane) -> None:
        rounds = 0
        while not self._closed:
            spoken: List[str] = []      # sentences fully played: all the history may keep when a reply is cut off
            generated: List[str] = []   # sentences the model wrote this round
            calls: List[ToolCall] = []
            try:
                messages = [{"role": "system", "content": self._system_prompt}, *self._history]
                chunker = SentenceChunker(early_clause_chars=FIRST_CLAUSE_CHARS)
                stream = self._llm.stream(
                    messages, self._tools, temperature=self._temperature, max_tokens=MAX_REPLY_TOKENS
                )
                requested_at = self._clock()
                first_word = True
                async with contextlib.aclosing(stream) as events:
                    async for ev in events:
                        if isinstance(ev, TextDelta):
                            if first_word:
                                first_word = False
                                logger.info("[Economy] language model first word after %.2fs", self._clock() - requested_at)
                            for sentence in chunker.feed(ev.text):
                                self._lane_put(lane, sentence, spoken, generated)
                        elif isinstance(ev, ToolCall):
                            calls.append(ev)
                        elif isinstance(ev, Finished):
                            logger.info("[Economy] language model tokens in=%d out=%d cached=%d",
                                        ev.input_tokens, ev.output_tokens, ev.cached_tokens)
                rest = chunker.flush()
                if rest:
                    self._lane_put(lane, rest, spoken, generated)
            except (LlmTimeout, LlmUnavailable):
                logger.warning("[Economy] language model turn failed")
                logger.info("[Economy] apology spoken (reason=model unavailable)")
                try:
                    await self._lane_drain(lane)  # what was already written is spoken first
                finally:
                    self._record_assistant(spoken)  # pending tool calls are dropped
                await self._speak_line(APOLOGY_LINE)
                return
            except Exception:
                # the model failed part-way: what it had already written is still spoken, then the turn's own error
                # handling runs (no apology on top of a reply that was already given)
                try:
                    await self._lane_drain(lane)
                finally:
                    self._record_assistant(spoken)
                raise
            except BaseException:
                self._record_assistant(spoken)  # cut off: keep only what was fully spoken
                raise
            try:
                if not calls or rounds >= MAX_TOOL_ROUNDS:
                    await self._lane_drain(lane)
            except BaseException:
                self._record_assistant(spoken)
                raise
            if not calls or rounds >= MAX_TOOL_ROUNDS:
                self._record_assistant(spoken)
            if not calls:
                return
            if rounds >= MAX_TOOL_ROUNDS:
                logger.warning("[Economy] tool round limit reached")
                await self._speak_line(TOOL_LIMIT_LINE)
                return
            if rounds == 0 and not generated:
                self._start_hold_line(calls)
            rounds += 1
            answers: List[dict] = []
            self.is_tool_running = True
            try:
                for c in calls:
                    logger.info("[Economy] tool call %s", c.name)
                    answer = self._prerun_answer(c.name, c.arguments)
                    if answer is None:
                        answer = await answer_function_call(
                            c.name, c.arguments, state=self._numerology_state, knowledge_runner=self._knowledge_runner
                        )
                    answers.append({"role": "tool", "tool_call_id": c.id, "content": answer})
            except BaseException:
                self._record_assistant(spoken)  # unanswered calls are dropped, so the history stays valid
                raise
            finally:
                self.is_tool_running = False
            # the call and all of its answers enter the history together; the sentences written before the call
            # may still be playing, so the call carries what the model wrote
            self._history.append({
                "role": "assistant",
                "content": " ".join(generated) or None,
                "tool_calls": [
                    {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}}
                    for c in calls
                ],
            })
            self._history.extend(answers)

    # ---- the speaking lane ----
    def _new_lane(self) -> _Lane:
        lane = _Lane()
        lane.task = self._spawn_speech(self._lane_player(lane))
        return lane

    def _lane_put(self, lane: _Lane, sentence: str, spoken: List[str], generated: List[str]) -> None:
        clip = _Clip(sentence, spoken)
        generated.append(sentence)
        lane.unplayed.append(clip)
        lane.queue.put_nowait(clip)
        self._lane_prefetch(lane)

    def _lane_prefetch(self, lane: _Lane) -> None:
        """Starts making the voice of the sentence playing now and of the next one, so the next starts without a gap."""
        if self._tts is None or self._closed:
            return
        for clip in list(lane.unplayed)[:VOICE_PREFETCH]:
            if clip.task is None:
                clip.task = self._spawn_speech(self._fetch_clip(clip))

    async def _fetch_clip(self, clip: _Clip) -> None:
        try:
            async with contextlib.aclosing(self._tts.speak(clip.text, context_id=clip.ctx)) as audio:
                async for chunk in audio:
                    clip.chunks.put_nowait(chunk)
            clip.chunks.put_nowait(_CLIP_END)
        except asyncio.CancelledError:
            raise
        except TtsUnavailable:
            clip.chunks.put_nowait(_CLIP_FAIL)
        except Exception as e:
            logger.error("[Economy] making a sentence's voice failed (%s)", type(e).__name__)
            clip.chunks.put_nowait(_CLIP_FAIL)

    @staticmethod
    async def _clip_audio(clip: _Clip):
        while True:
            item = await clip.chunks.get()
            if item is _CLIP_END:
                return
            if item is _CLIP_FAIL:
                raise TtsUnavailable("Voice engine service unavailable")
            yield item

    async def _lane_player(self, lane: _Lane) -> None:
        try:
            while True:
                clip = await lane.queue.get()
                if clip is None:
                    lane.queue.task_done()
                    return
                try:
                    await self._speak_sentence(clip.text, clip.spoken, source=self._clip_audio(clip), ctx=clip.ctx)
                finally:
                    if lane.unplayed and lane.unplayed[0] is clip:
                        lane.unplayed.popleft()
                    self._lane_prefetch(lane)
                    lane.queue.task_done()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            lane.error = e
            logger.error("[Economy] speaking failed (%s)", type(e).__name__)

    async def _lane_drain(self, lane: _Lane) -> None:
        """Waits until every queued sentence has been spoken (or the player stopped)."""
        if lane.task is not None and not lane.task.done():
            joined = asyncio.ensure_future(lane.queue.join())
            try:
                await asyncio.wait({joined, lane.task}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                if not joined.done():
                    joined.cancel()
        if lane.error is not None:
            raise lane.error

    async def _lane_finish(self, lane: _Lane) -> None:
        await self._lane_drain(lane)
        lane.queue.put_nowait(None)
        if lane.task is not None and not lane.task.done():
            await asyncio.wait({lane.task})
        if lane.error is not None:
            raise lane.error

    @staticmethod
    def _lane_cancel(lane: _Lane) -> None:
        for clip in lane.unplayed:
            if clip.task is not None and not clip.task.done():
                clip.task.cancel()
        if lane.task is not None and not lane.task.done():
            lane.task.cancel()

    async def _prerun_birth_date(self, text: str) -> None:
        """The caller's words hold date pieces and the date is not done yet: read the date in code now and put the call
        with its answer in the history, so the model answers in ONE request instead of first asking for the tool (a
        whole extra model round, about a second). Only the cases the model would call the tool for anyway."""
        self._prerun = None
        if not self._prerun_date or not any(t.get("function", {}).get("name") == DATE_FUNCTION for t in self._tools):
            return
        if self._numerology_state.get("dob_status") == "done":
            return
        from app.numerology.spoken_date import has_date_data
        if not has_date_data(text):
            return
        arguments = json.dumps({"spoken": text}, ensure_ascii=False)
        answer = await answer_function_call(DATE_FUNCTION, arguments, state=self._numerology_state, knowledge_runner=None)
        call_id = "pre_" + uuid.uuid4().hex[:12]
        self._history.append({
            "role": "assistant", "content": None,
            "tool_calls": [{"id": call_id, "type": "function", "function": {"name": DATE_FUNCTION, "arguments": arguments}}],
        })
        self._history.append({"role": "tool", "tool_call_id": call_id, "content": answer})
        self._prerun = (text, answer)
        logger.info("[Economy] date read in code before the model request")

    def _prerun_answer(self, name: str, arguments: Any) -> Optional[str]:
        """The pre-run answer when the model calls the date reader again with the very same words (never read twice)."""
        if name != DATE_FUNCTION or self._prerun is None:
            return None
        try:
            spoken = json.loads(arguments).get("spoken") if isinstance(arguments, str) else (arguments or {}).get("spoken")
        except (ValueError, AttributeError):
            return None
        return self._prerun[1] if str(spoken or "").strip() == self._prerun[0].strip() else None

    def _start_hold_line(self, calls: List[ToolCall]) -> None:
        """First tool round with nothing said yet: speak one short line now, in parallel with the tool and the model's
        next request, instead of leaving the caller in silence for the extra model round."""
        turn = _speaker.get()
        if not FILLER_LINE or not self._tool_hold_line or turn is None or turn.audio or turn.hold_task is not None:
            return
        logger.info("[Economy] tool round started (%s): holding the line", ", ".join(c.name for c in calls))
        turn.hold_task = self._spawn_speech(
            self._speak_sentence(FILLER_LINE, [], only_if=lambda: not turn.audio and not self._closed)  # never kept in history
        )

    @staticmethod
    async def _finish_hold(turn: _Speaker) -> None:
        task = turn.hold_task
        if task is not None and not task.done():
            await asyncio.wait({task})

    def _record_assistant(self, spoken: List[str]) -> None:
        if spoken:
            self._history.append({"role": "assistant", "content": " ".join(spoken)})

    async def _speak_line(self, text: str) -> None:
        spoken: List[str] = []
        try:
            await self._speak_sentence(text, spoken)
        finally:
            self._record_assistant(spoken)

    async def _speak_reply(self, text: str, *, protected: bool = False, queued: bool = False) -> None:
        """A whole reply spoken outside a caller turn (greeting, injected message).

        A queued message waits until the active reply has fully finished, then speaks in arrival order."""
        _speaker.set(_Speaker(protected))
        if protected:
            logger.info("[Economy] protected message %s", "queued" if queued else "started")
        try:
            if queued:
                async with self._inject_lock:
                    while self._turn_task is not None and not self._turn_task.done():
                        await asyncio.wait({self._turn_task})
                    await self._speak_line(text)
            else:
                await self._speak_line(text)
            await self._finish_speaking()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("[Economy] speaking failed")
            await self._finish_speaking()
        finally:
            if protected:
                logger.info("[Economy] protected message finished")
            if protected and not self._closed:
                self._resume_deferred()

    def _resume_deferred(self) -> None:
        if self._deferred and not self._protected_pending():
            text = clean_transcript(" ".join(self._deferred))
            self._deferred.clear()
            if text:
                self._start_turn(text)

    async def _finish_speaking(self) -> None:
        """AgentAudioDone fires once, when the last speaking unit is done."""
        speaker = _speaker.get()
        if speaker is not None and speaker in self._speakers:
            await self._wait_played(0.0)
            if speaker not in self._speakers:
                return
            self._speakers.discard(speaker)
            if not self._speakers:
                logger.info("[Economy] audio done")
                await self._emit("AgentAudioDone", {})
                await self._call(self.on_agent_audio_done)

    async def _speak_sentence(
        self, text: str, spoken: List[str], only_if: Optional[Callable[[], bool]] = None,
        source: Any = None, ctx: Optional[str] = None,
    ) -> None:
        """Speaks one sentence; adds it to `spoken` only when all of its audio was handed out.

        `source` is audio already being made for it (the speaking lane's prefetch); without it the voice is requested here."""
        if self._closed or self._tts is None:
            return
        speaker = _speaker.get()
        if speaker is None:
            speaker = _Speaker()
            _speaker.set(speaker)
        async with self._speak_lock:
            if only_if is not None and not only_if():
                return
            ctx = ctx or uuid.uuid4().hex
            self._ctx = ctx
            self._ctx_speaker = speaker
            started = False
            try:
                stream = source if source is not None else self._tts.speak(text, context_id=ctx)
                async with contextlib.aclosing(stream) as audio:
                    async for chunk in audio:
                        if self._ctx != ctx or self._closed:
                            break
                        await self._wait_played(PLAYBACK_LEAD_S)
                        if self._ctx != ctx or self._closed:
                            break
                        if not started:
                            started = True
                            speaker.audio = True
                            speaker.last_sentence_at = self._clock()
                            if speaker not in self._speakers:
                                first = not self._speakers
                                self._speakers.add(speaker)
                                if first:
                                    if self._turn_started_at is not None:
                                        logger.info("[Economy] first audio %.2fs after turn start",
                                                    self._clock() - self._turn_started_at)
                                        self._turn_started_at = None
                                    await self._emit("AgentStartedSpeaking", {})
                                    await self._call(self.on_agent_speaking, {})
                            await self._emit("ConversationText", {"role": "assistant", "content": text})
                            await self._call(self.on_transcript, "assistant", text)
                        if self._ctx != ctx:
                            break
                        await self._call(self.on_audio, chunk)
                        self._play_until = max(self._play_until, self._clock()) + len(chunk) / AUDIO_BYTES_PER_S
            except TtsUnavailable:
                await self._voice_failed()
                return
            finally:
                if self._ctx == ctx:
                    self._ctx = None
                    self._ctx_speaker = None
                    completed = not self._closed
                else:
                    completed = False
            if completed:
                self._tts_failures = 0
                spoken.append(text)

    async def _wait_played(self, lead: float) -> None:
        """Waits until the audio handed out so far is within `lead` seconds of finishing playing."""
        while not self._closed:
            remaining = self._play_until - lead - self._clock()
            if remaining <= 0:
                return
            await self._playback_sleep(remaining)

    async def _voice_failed(self) -> None:
        self._tts_failures += 1
        logger.warning("[Economy] sentence could not be spoken (%d in a row)", self._tts_failures)
        if self._tts_failures >= 2 and self._ready:
            self._ready = False
            await self._call(self.on_error, "Voice engine unavailable")

    # ---- gateway controls ----
    async def inject_agent_message(self, message: str, behavior: str = "default") -> None:
        text = (message or "").strip()
        if not self.is_ready or not text:
            return
        if behavior == "interrupt":
            self._interrupt()
            self._spawn_speech(self._speak_reply(text, protected=True), protected=True)
        elif behavior == "queue":
            self._spawn_speech(self._speak_reply(text, protected=True, queued=True), protected=True)
        else:
            self._spawn_speech(self._speak_reply(text))

    async def inject_user_message(self, content: str) -> None:
        text = clean_transcript(content or "")
        if self.is_ready and text:
            self._start_turn(text)

    async def update_speak(self, provider: dict) -> bool:
        # Changing the voice mid-call is not supported by this engine yet; the gateway keeps the current voice.
        return False

    async def update_prompt(self, prompt: str) -> bool:
        if self._closed:
            return False
        self._system_prompt = prompt
        return True

    async def update_prompt_and_wait_ack(self, prompt: str, timeout: float = 1.0) -> bool:
        return await self.update_prompt(prompt)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._ready = False
        self._cancel_end_timer()
        me = asyncio.current_task()
        self._interrupt()
        tasks = [t for t in (*self._speech_tasks, *self._aux_tasks) if t is not me and not t.done()]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        for part in (self._stt, self._tts):
            if part is not None:
                try:
                    await part.close()
                except Exception:
                    logger.warning("[Economy] closing a connection failed")
        guard, self._llm_guard = self._llm_guard, None
        if guard is not None:
            guard.release()
        llm_close = getattr(self._llm, "aclose", None)
        if llm_close is not None:
            try:
                await llm_close()
            except Exception:
                logger.warning("[Economy] closing a connection failed")
        reused = getattr(self._tts, "hits", 0)
        if reused:
            logger.info("[Economy] repeated lines reused: %d (%d characters not sent to the voice service)",
                        reused, getattr(self._tts, "chars_saved", 0))
        logger.info("[Economy] client closed")
