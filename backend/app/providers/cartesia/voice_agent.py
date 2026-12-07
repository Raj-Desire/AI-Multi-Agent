import asyncio
import json
import logging
import uuid
from typing import Any, Callable, Coroutine, Dict, Optional

import websockets

logger = logging.getLogger(__name__)

CARTESIA_VOICE_AGENT_WS_URL = "wss://api.cartesia.ai/agents/stream"
CARTESIA_VERSION = "2025-04-16"


class CartesiaVoiceAgentClient:
    """VoiceClientProtocol implementation backed by Cartesia's native Voice Agent.

    Handles STT, LLM, and TTS natively over a single Cartesia WebSocket using only
    the Cartesia API key—no Azure OpenAI or Deepgram connections are opened.
    """

    engine_mode: str = "cartesia_voice_agent"

    def __init__(
        self,
        *,
        api_key: str,
        on_audio: Optional[Callable[[bytes], Coroutine[Any, Any, None]]] = None,
        on_transcript: Optional[Callable[[str, str], Coroutine[Any, Any, None]]] = None,
        on_user_started_speaking: Optional[Callable[[], Coroutine[Any, Any, None]]] = None,
        on_agent_started_speaking: Optional[Callable[[], Coroutine[Any, Any, None]]] = None,
        on_agent_audio_done: Optional[Callable[[], Coroutine[Any, Any, None]]] = None,
        on_function_call: Optional[Callable[[Dict[str, Any]], Coroutine[Any, Any, Any]]] = None,
        on_error: Optional[Callable[[str], Coroutine[Any, Any, None]]] = None,
        on_close: Optional[Callable[[], Coroutine[Any, Any, None]]] = None,
    ) -> None:
        self.api_key = api_key
        self.on_audio = on_audio
        self.on_transcript = on_transcript
        self.on_user_started_speaking = on_user_started_speaking
        self.on_agent_started_speaking = on_agent_started_speaking
        self.on_agent_audio_done = on_agent_audio_done
        self.on_function_call = on_function_call
        self.on_error = on_error
        self.on_close = on_close

        self.is_ready: bool = False
        self.session_id: Optional[str] = None
        self.numerology_state: Dict[str, Any] = {}
        self._numerology_state = self.numerology_state
        self.is_tool_running: bool = False
        self.is_agent_thinking: bool = False
        self._ws: Any = None
        self._recv_task: Optional[asyncio.Task] = None
        self._closed: bool = False

    async def connect_and_configure(
        self,
        settings: Any,
        greeting: Optional[str] = None,
        timeout: float = 10.0,
    ) -> bool:
        """Connect to Cartesia Voice Agent WebSocket and send initial session config."""
        if not self.api_key:
            logger.error("CartesiaVoiceAgentClient: missing Cartesia API key")
            return False

        self.session_id = f"cartesia-va-{uuid.uuid4().hex[:12]}"
        headers = {
            "X-API-Key": self.api_key,
            "Cartesia-Version": CARTESIA_VERSION,
        }
        try:
            self._ws = await asyncio.wait_for(
                websockets.connect(CARTESIA_VOICE_AGENT_WS_URL, additional_headers=headers),
                timeout=timeout,
            )
            config_payload = {
                "type": "session.configure",
                "session_id": self.session_id,
                "settings": settings if isinstance(settings, dict) else getattr(settings, "model_dump", lambda: {})(),
            }
            if greeting:
                config_payload["greeting"] = greeting
            await self._ws.send(json.dumps(config_payload))
            self.is_ready = True
            self._recv_task = asyncio.create_task(self._receive_loop())
            return True
        except Exception as exc:
            logger.error("CartesiaVoiceAgentClient connect failed: %s", exc)
            self.is_ready = False
            if self.on_error:
                await self.on_error("Voice engine service unavailable")
            return False

    async def _receive_loop(self) -> None:
        try:
            async for message in self._ws:
                if isinstance(message, bytes):
                    if self.on_audio:
                        await self.on_audio(message)
                    continue
                try:
                    data = json.loads(message)
                except Exception:
                    continue
                event_type = data.get("type", "")
                if event_type == "transcript" and self.on_transcript:
                    await self.on_transcript(data.get("role", "assistant"), data.get("text", ""))
                elif event_type == "user_started_speaking" and self.on_user_started_speaking:
                    await self.on_user_started_speaking()
                elif event_type == "agent_started_speaking" and self.on_agent_started_speaking:
                    await self.on_agent_started_speaking()
                elif event_type == "agent_audio_done" and self.on_agent_audio_done:
                    await self.on_agent_audio_done()
                elif event_type == "function_call" and self.on_function_call:
                    await self.on_function_call(data)
                elif event_type == "error" and self.on_error:
                    await self.on_error("Voice engine service error")
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.debug("CartesiaVoiceAgentClient receive loop ended: %s", exc)
        finally:
            self.is_ready = False
            if self.on_close and not self._closed:
                await self.on_close()

    async def send_audio(self, raw_audio_bytes: bytes) -> None:
        if self._ws and self.is_ready and raw_audio_bytes:
            await self._ws.send(raw_audio_bytes)

    async def inject_agent_message(self, message: str, behavior: str = "default") -> None:
        if self._ws and self.is_ready:
            await self._ws.send(
                json.dumps({"type": "agent.inject", "text": message, "behavior": behavior})
            )

    async def inject_user_message(self, content: str) -> None:
        if self._ws and self.is_ready:
            await self._ws.send(json.dumps({"type": "user.inject", "text": content}))

    async def update_speak(self, provider: dict) -> bool:
        if not (self._ws and self.is_ready):
            return False
        await self._ws.send(json.dumps({"type": "session.update_speak", "provider": provider}))
        return True

    async def update_prompt(self, prompt: str) -> bool:
        if not (self._ws and self.is_ready):
            return False
        await self._ws.send(json.dumps({"type": "session.update_prompt", "prompt": prompt}))
        return True

    async def update_prompt_and_wait_ack(self, prompt: str, timeout: float = 1.0) -> bool:
        return await self.update_prompt(prompt)

    async def close(self) -> None:
        self._closed = True
        self.is_ready = False
        if self._recv_task and not self._recv_task.done():
            self._recv_task.cancel()
        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
