"""Voice engine client backed by a Cartesia Managed Agent (speech recognition, model and speech all on Cartesia).

Used when an organization on the Economy plan has Cartesia voices and its speech credits are used up (or it is set to
"Voice Agent First"): Cartesia bills this from its separate agent balance, not from speech credits.

How a call runs:
  - the prompt, greeting, voice and speed of THIS call go in as session overrides (see agent_api.prepare_call);
  - the phone audio (8 kHz mu-law, as everywhere else in the gateway) is sent as `audio_input` and comes back as
    `audio_output`;
  - the agent's functions (date reading, the Graha reading, the meeting-time check, knowledge search) are Cartesia
    client tools: a `client_tool_call` is answered here by the same code the other engines use.

Not supported by Cartesia: injecting spoken lines from outside (silence prompts, a closing line), and changing the
prompt or voice mid-call. Those methods do nothing, and the call handler's own timeouts still end the call.
"""

import asyncio
import base64
import functools
import json
import logging
import uuid
from typing import Any, Callable, Coroutine, Dict, List, Optional
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

import websockets

from app.providers.cartesia import agent_api
from app.voice_stack.function_dispatch import answer_function_call, run_knowledge_search

logger = logging.getLogger(__name__)

Callback = Optional[Callable[..., Coroutine[Any, Any, None]]]
MAX_TOOL_RESULT_CHARS = 15000
MAX_GREETING_CHARS = 1000
MAX_HISTORY_TURNS = 24

# Spoken when this agent takes over mid-call and the caller's last words were never answered (Cartesia cannot be given
# the caller's words, so it speaks first and asks them to say it again).
RECOVERY_LINE = "માફ કરજો, લાઇનમાં થોડી તકલીફ હતી. શું તમે ફરીથી કહેશો?"

WAITING_LINE_INSTRUCTION = (
    "\n\nBEFORE you call calculate_graha_reading, always first say this one line out loud: '{line}' and then call it."
)


class CartesiaVoiceAgentClient:
    engine_mode: str = "cartesia_voice_agent"
    VOICE_ENGINE = "cartesia_agent"  # marker read by engine_of(); not the Economy plan's "custom"

    def __init__(
        self,
        *,
        api_key: str,
        on_audio: Callback = None,
        on_event: Callback = None,
        on_transcript: Callback = None,
        on_user_speaking: Callback = None,
        on_agent_thinking: Callback = None,
        on_agent_speaking: Callback = None,
        on_agent_audio_done: Callback = None,
        on_error: Callback = None,
        transport: Any = None,
    ) -> None:
        self.api_key = api_key
        self.on_audio = on_audio
        self.on_event = on_event
        self.on_transcript = on_transcript
        self.on_user_speaking = on_user_speaking
        self.on_agent_thinking = on_agent_thinking
        self.on_agent_speaking = on_agent_speaking
        self.on_agent_audio_done = on_agent_audio_done
        self.on_error = on_error
        self._transport = transport

        self._ready = False
        self._closed = False
        self._session_id: Optional[str] = None
        self._numerology_state: Dict[str, Any] = {}
        self.is_tool_running = False
        self.is_agent_thinking = False
        self._knowledge_runner: Optional[Callable[[Any], Any]] = None
        self._ws: Any = None
        self._recv_task: Optional[asyncio.Task] = None
        self._tool_tasks: set = set()
        self._agent_speaking = False

    # ---- protocol properties ----
    @property
    def is_ready(self) -> bool:
        return self._ready and not self._closed

    @property
    def session_id(self) -> Optional[str]:
        return self._session_id

    @property
    def numerology_state(self) -> Dict[str, Any]:
        return self._numerology_state

    async def _call(self, cb: Callback, *args: Any) -> None:
        if cb is None:
            return
        try:
            await cb(*args)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception("[CartesiaAgent] callback failed")

    # ---- setup ----
    @staticmethod
    def _instructions(settings: Any) -> str:
        agent = settings.agent
        text = agent.think.prompt
        if any(f.get("name") == "calculate_graha_reading" for f in (agent.think.functions or [])):
            from app.numerology.tools import WAITING_LINE
            text += WAITING_LINE_INSTRUCTION.format(line=WAITING_LINE)
        names = sorted(f.get("name") for f in (agent.think.functions or []) if f.get("name"))
        if names:
            text += "\n\nFUNCTIONS: you may use ONLY these functions: " + ", ".join(names) + ". Never call any other function."
        else:
            text += "\n\nFUNCTIONS: you have none; never call a function."
        context = getattr(agent, "context", None)
        turns = [m for m in (getattr(context, "messages", None) or []) if m.get("role") in ("user", "assistant") and m.get("content")]
        if turns:
            lines = [f"{'Caller' if m['role'] == 'user' else 'You'}: {m['content']}" for m in turns[-MAX_HISTORY_TURNS:]]
            text += "\n\nWHAT HAS ALREADY BEEN SAID IN THIS CALL (go on from here; never repeat the greeting):\n" + "\n".join(lines)
        return text

    def _overrides(self, settings: Any, greeting: Optional[str]) -> Dict[str, Any]:
        speak = settings.agent.speak.provider
        voice = speak.voice if isinstance(speak.voice, dict) else {}
        overrides: Dict[str, Any] = {"instructions": self._instructions(settings)}
        text = (greeting or "").strip()
        overrides["initial_message"] = text if text and len(text) <= MAX_GREETING_CHARS else None
        turns = [m for m in (getattr(getattr(settings.agent, "context", None), "messages", None) or []) if m.get("content")]
        if not text and turns and turns[-1].get("role") == "user":
            overrides["initial_message"] = RECOVERY_LINE  # taken over mid-call: the caller is waiting for an answer
        language = getattr(speak, "language", None) or getattr(settings.agent.listen.provider, "language", None) or "gu"
        overrides["language"] = {"primary": language}
        audio_out: Dict[str, Any] = {}
        if voice.get("id"):
            audio_out["voice_id"] = voice["id"]
        speed = getattr(speak, "speed", None)
        if speed:
            audio_out["speed"] = max(0.6, min(1.5, float(speed)))
        if audio_out:
            overrides["audio"] = {"output": audio_out}
        return overrides

    @staticmethod
    def _socket_url(url: str, token: str) -> str:
        parts = urlsplit(url)
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        query.setdefault("cartesia_version", agent_api.API_VERSION)
        query.setdefault("access_token", token)
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))

    async def connect_and_configure(self, settings: Any, greeting: Optional[str] = None, timeout: float = 10.0) -> bool:
        if self._closed:
            raise ConnectionError("Voice engine client is closed")
        if not self.api_key:
            await self._call(self.on_error, "Voice engine service unavailable")
            return False
        scope = getattr(settings, "knowledge_scope", None)
        self._knowledge_runner = functools.partial(run_knowledge_search, scope) if scope else None
        speak = settings.agent.speak.provider
        language = getattr(speak, "language", None) or "gu"
        try:
            session = await agent_api.prepare_call(
                self.api_key, agent_api.all_functions(), self._overrides(settings, greeting), language,
                transport=self._transport,
            )
            self._ws = await asyncio.wait_for(websockets.connect(self._socket_url(session["url"], session["token"])), timeout)
            await self._ws.send(json.dumps({
                "type": "session_create",
                "audio": {"input_format": "mulaw_8000", "continuous_input": True},
            }))
            ready = await asyncio.wait_for(self._wait_for_ready(), timeout)
        except Exception as exc:  # noqa: BLE001
            logger.error("[CartesiaAgent] could not start (%s)", type(exc).__name__)
            await self._call(self.on_error, "Voice engine service unavailable")
            await self.close()
            return False
        self._session_id = ready.get("call_id") or f"cartesia-{uuid.uuid4().hex[:12]}"
        self._ready = True
        self._recv_task = asyncio.create_task(self._receive_loop())
        logger.info("[CartesiaAgent] voice agent ready")
        await self._call(self.on_event, "SettingsApplied", {})
        return True

    async def _wait_for_ready(self) -> Dict[str, Any]:
        async for message in self._ws:
            if isinstance(message, bytes):
                continue
            try:
                data = json.loads(message)
            except ValueError:
                continue
            if data.get("type") == "session_ready":
                return data
            if data.get("type") == "error":
                raise ConnectionError("session refused")
        raise ConnectionError("closed before ready")

    # ---- receiving ----
    async def _receive_loop(self) -> None:
        try:
            async for message in self._ws:
                if isinstance(message, bytes):
                    continue
                try:
                    data = json.loads(message)
                except ValueError:
                    continue
                await self._handle(data)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("[CartesiaAgent] connection ended (%s)", type(exc).__name__)
        finally:
            self._ready = False

    async def _handle(self, data: Dict[str, Any]) -> None:
        kind = data.get("type")
        if kind == "audio_output":
            try:
                audio = base64.b64decode(data.get("audio") or "")
            except Exception:  # noqa: BLE001
                return
            if audio:
                if not self._agent_speaking:
                    self._agent_speaking = True
                    self.is_agent_thinking = False
                    await self._emit("AgentStartedSpeaking", {})
                    await self._call(self.on_agent_speaking, {})
                await self._call(self.on_audio, audio)
        elif kind == "audio_output_clear":  # the caller started talking over the agent
            self._agent_speaking = False
            await self._emit("UserStartedSpeaking", {})
            await self._call(self.on_user_speaking)
        elif kind == "turn_started":
            if data.get("role") == "assistant":
                self._agent_speaking = False
                self.is_agent_thinking = True
                await self._emit("AgentThinking", {})
                await self._call(self.on_agent_thinking, {})
        elif kind == "turn_ended":
            text = (data.get("text") or "").strip()
            role = data.get("role")
            if role == "user" and text and not data.get("ignored"):
                await self._emit("ConversationText", {"role": "user", "content": text})
                await self._call(self.on_transcript, "user", text)
            elif role == "assistant":
                self.is_agent_thinking = False
                if text:
                    await self._emit("ConversationText", {"role": "assistant", "content": text})
                    await self._call(self.on_transcript, "assistant", text)
                self._agent_speaking = False
                await self._emit("AgentAudioDone", {})
                await self._call(self.on_agent_audio_done)
        elif kind == "client_tool_call":
            task = asyncio.create_task(self._run_tool(data))
            self._tool_tasks.add(task)
            task.add_done_callback(self._tool_tasks.discard)
        elif kind == "error":
            logger.error("[CartesiaAgent] agent error (code=%s, fatal=%s)", data.get("code"), data.get("fatal"))
            await self._call(self.on_error, "Voice engine service error")

    async def _emit(self, event_type: str, payload: Dict[str, Any]) -> None:
        await self._call(self.on_event, event_type, payload)

    async def _run_tool(self, data: Dict[str, Any]) -> None:
        call_id = data.get("tool_call_id")
        name = str(data.get("tool_name") or "")
        self.is_tool_running = True
        try:
            result = await answer_function_call(
                name, data.get("parameters") or {}, state=self._numerology_state, knowledge_runner=self._knowledge_runner
            )
            payload = {"type": "client_tool_result", "tool_call_id": call_id, "result": str(result)[:MAX_TOOL_RESULT_CHARS], "is_error": False}
        except Exception:  # noqa: BLE001
            logger.exception("[CartesiaAgent] tool '%s' failed", name)
            payload = {"type": "client_tool_result", "tool_call_id": call_id, "result": "That could not be done just now.", "is_error": True}
        finally:
            self.is_tool_running = False
        if data.get("expects_response", True) and self._ws is not None and self.is_ready:
            try:
                await self._ws.send(json.dumps(payload))
            except Exception:  # noqa: BLE001
                logger.warning("[CartesiaAgent] could not return the result of '%s'", name)

    # ---- sending ----
    async def send_audio(self, raw_audio_bytes: bytes) -> None:
        if self._ws is not None and self.is_ready and raw_audio_bytes:
            try:
                await self._ws.send(json.dumps({"type": "audio_input", "audio": base64.b64encode(raw_audio_bytes).decode("ascii")}))
            except Exception:  # noqa: BLE001
                self._ready = False

    # Cartesia has no way to inject a spoken line or change the prompt or voice mid-call.
    async def inject_agent_message(self, message: str, behavior: str = "default") -> None:
        logger.debug("[CartesiaAgent] a spoken line cannot be injected on this engine")
        await self._emit("InjectionRefused", {})

    async def inject_user_message(self, content: str) -> None:
        return None

    async def update_speak(self, provider: dict) -> bool:
        return False

    async def update_prompt(self, prompt: str) -> bool:
        return False

    async def update_prompt_and_wait_ack(self, prompt: str, timeout: float = 1.0) -> bool:
        return False

    async def close(self) -> None:
        self._closed = True
        self._ready = False
        for task in list(self._tool_tasks):
            task.cancel()
        if self._recv_task and not self._recv_task.done():
            self._recv_task.cancel()
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:  # noqa: BLE001
                pass
            self._ws = None
