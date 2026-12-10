"""Streaming text-to-speech client (Cartesia TTS WebSocket, 8 kHz mu-law).

Vendor docs used (verified live):
  https://docs.cartesia.ai/api-reference/tts/websocket  (generation/cancel
  requests, chunk/done/error messages, X-API-Key header)
  https://docs.cartesia.ai/api-reference/tts/bytes      (one-shot fallback)
The docs call the version parameter `cartesia_version` (required) and show
a newer value than the repo constant; they do not say header vs query. We send
the `Cartesia-Version` header (as the repo's existing client does) and also the
query parameter. Adjust API_VERSION default if the vendor rejects it.

Vendor details stay in this module; log and error text is vendor-neutral.
"""
import asyncio
import base64
import json
import logging
from collections import deque
from typing import AsyncIterator, Deque, Dict, Optional, Set
from urllib.parse import urlencode

import httpx
import websockets

from app.providers.pipeline.log_safety import LogGuard, guard_connection_logs
from app.voice_stack.registry import CARTESIA_API_VERSION

logger = logging.getLogger(__name__)

WS_URL = "wss://api.cartesia.ai/tts/websocket"
BYTES_URL = "https://api.cartesia.ai/tts/bytes"
AUTH_HEADER = "X-API-Key"
VERSION_HEADER = "Cartesia-Version"
VERSION_QUERY = "cartesia_version"
OUTPUT_FORMAT = {"container": "raw", "encoding": "pcm_mulaw", "sample_rate": 8000}
KEY_MODEL = "model_id"
KEY_TRANSCRIPT = "transcript"
KEY_VOICE = "voice"
KEY_LANGUAGE = "language"
KEY_CONTEXT = "context_id"
KEY_OUTPUT = "output_format"
KEY_CONTINUE = "continue"
KEY_CANCEL = "cancel"
MSG_TYPE = "type"
MSG_CHUNK = "chunk"
MSG_DONE = "done"
MSG_ERROR = "error"
KEY_DATA = "data"

_BYTES_PER_MS = 8  # 8 kHz mu-law mono
FIRST_CHUNK_TIMEOUT_S = 5.0
IDLE_TIMEOUT_S = 10.0

_DONE = object()
_TOMBSTONES = 64


class TtsUnavailable(Exception):
    pass


class _Failed:
    pass


class StreamingTTS:
    def __init__(
        self,
        api_key: str,
        *,
        voice_id: str,
        model_id: str,
        language: str,
        ws_url: str = WS_URL,
        bytes_url: str = BYTES_URL,
        api_version: str = CARTESIA_API_VERSION,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        chunk_ms: int = 40,
        first_chunk_timeout_s: float = FIRST_CHUNK_TIMEOUT_S,
        idle_timeout_s: float = IDLE_TIMEOUT_S,
    ):
        self._api_key = api_key
        self._voice_id = voice_id
        self._model_id = model_id
        self._language = language
        self._ws_url = ws_url
        self._bytes_url = bytes_url
        self._api_version = api_version
        self._transport = transport
        self._chunk_bytes = max(1, chunk_ms * _BYTES_PER_MS)
        self._first_timeout = first_chunk_timeout_s
        self._idle_timeout = idle_timeout_s

        self._ws = None
        self._recv_task: Optional[asyncio.Task] = None
        self._queues: Dict[str, asyncio.Queue] = {}
        self._cancelled: Set[str] = set()
        self._wire: Dict[str, str] = {}  # caller context id -> wire context id
        self._tombstones: Deque[str] = deque(maxlen=_TOMBSTONES)
        self._reuse = 0
        self._closing = False
        self._connect_lock = asyncio.Lock()
        self._log_guard: Optional[LogGuard] = None  # keeps the key out of connection logs while open

    # ---- connection ----
    def _note_refusal(self, status_code: Optional[int], body: str) -> None:
        """An account with no credits is remembered, so the next calls use the voice agent instead."""
        from app.voice_stack import cartesia_credit_guard as guard

        if guard.looks_like_no_credits(status_code, body):
            guard.mark_exhausted(self._api_key)
            logger.warning("[Speaking] the voice account has no credits left; the next calls will use the voice agent")

    def _headers(self) -> dict:
        return {AUTH_HEADER: self._api_key.strip(), VERSION_HEADER: self._api_version}

    def _full_ws_url(self) -> str:
        sep = "&" if "?" in self._ws_url else "?"
        return f"{self._ws_url}{sep}{urlencode({VERSION_QUERY: self._api_version})}"

    async def _ensure_ws(self):
        async with self._connect_lock:
            if self._closing:
                raise TtsUnavailable("Voice engine service unavailable")
            if self._ws is not None:
                return self._ws
            if self._log_guard is None:
                self._log_guard = guard_connection_logs(self._api_key)
            last: Optional[Exception] = None
            for _ in range(2):  # first attempt plus one reconnect
                try:
                    ws = await asyncio.wait_for(
                        websockets.connect(
                            self._full_ws_url(),
                            additional_headers=self._headers(),
                            ping_interval=None,
                            close_timeout=2,
                        ),
                        self._first_timeout,
                    )
                    self._ws = ws
                    self._recv_task = asyncio.create_task(self._recv_loop(ws))
                    return ws
                except Exception as exc:  # noqa: BLE001
                    last = exc
                    self._note_refusal(getattr(getattr(exc, "response", None), "status_code", None), "")
            logger.warning("[Speaking] connection failed (%s)", type(last).__name__)
            raise TtsUnavailable("Voice engine service unavailable")

    async def _recv_loop(self, ws) -> None:
        try:
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except Exception:  # noqa: BLE001
                    continue
                if not isinstance(msg, dict):
                    continue
                q = self._queues.get(msg.get(KEY_CONTEXT))
                if q is None:
                    continue
                mtype = msg.get(MSG_TYPE)
                if mtype == MSG_CHUNK:
                    data = msg.get(KEY_DATA)
                    if isinstance(data, str) and data:
                        try:
                            q.put_nowait(base64.b64decode(data))
                        except Exception:  # noqa: BLE001
                            pass
                elif mtype == MSG_DONE:
                    q.put_nowait(_DONE)
                elif mtype == MSG_ERROR:
                    q.put_nowait(_Failed())
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            pass
        finally:
            if self._ws is ws:
                self._ws = None
            for q in list(self._queues.values()):
                q.put_nowait(_Failed())

    # ---- public API ----
    def _request(self, text: str, context_id: str) -> dict:
        return {
            KEY_MODEL: self._model_id,
            KEY_TRANSCRIPT: text,
            KEY_VOICE: {"mode": "id", "id": self._voice_id},
            KEY_LANGUAGE: self._language,
            KEY_CONTEXT: context_id,
            KEY_OUTPUT: dict(OUTPUT_FORMAT),
            KEY_CONTINUE: False,
        }

    async def _send_cancel(self, context_id: str) -> None:
        ws = self._ws
        if ws is None:
            return
        try:
            await asyncio.wait_for(
                ws.send(json.dumps({KEY_CONTEXT: context_id, KEY_CANCEL: True})), 1.0
            )
        except Exception:  # noqa: BLE001
            pass

    async def cancel(self, context_id: str) -> None:
        wire = self._wire.get(context_id)
        q = self._queues.get(wire) if wire else None
        if q is None or wire in self._cancelled:
            return
        self._cancelled.add(wire)
        while not q.empty():  # drop audio already queued
            q.get_nowait()
        q.put_nowait(_DONE)
        await self._send_cancel(wire)

    def _pick_wire(self, context_id: str) -> str:
        """Reused ids of cancelled contexts get a fresh wire id so the old
        context's late chunks (still tagged with the old id) are never routed
        to the new call."""
        wire = context_id
        while wire in self._tombstones or wire in self._queues:
            self._reuse += 1
            wire = f"{context_id}~{self._reuse}"
        return wire

    async def speak(self, text: str, *, context_id: str) -> AsyncIterator[bytes]:
        got_audio = False
        finished = False
        q: asyncio.Queue = asyncio.Queue()
        wire = self._pick_wire(context_id)
        self._wire[context_id] = wire
        self._queues[wire] = q
        buf = b""
        try:
            try:
                ws = await self._ensure_ws()
                await ws.send(json.dumps(self._request(text, wire)))
                streaming = True
            except Exception:  # noqa: BLE001
                streaming = False
            while streaming:
                timeout = self._idle_timeout if got_audio else self._first_timeout
                try:
                    item = await asyncio.wait_for(q.get(), timeout)
                except asyncio.TimeoutError:
                    item = _Failed()
                if wire in self._cancelled:
                    finished = True
                    break
                if item is _DONE:
                    finished = True
                    break
                if isinstance(item, _Failed):
                    break
                buf += item
                while len(buf) >= self._chunk_bytes:
                    out, buf = buf[: self._chunk_bytes], buf[self._chunk_bytes:]
                    got_audio = True
                    if wire in self._cancelled:
                        return
                    yield out
            if streaming and finished:
                if buf and wire not in self._cancelled:
                    yield buf
                return
            if got_audio:
                raise TtsUnavailable("Voice engine service unavailable")
            # nothing played: one-shot fallback for this sentence
            if streaming:
                await self._send_cancel(wire)
            finished = True
            audio = await self._fallback(text)
            for i in range(0, len(audio), self._chunk_bytes):
                if wire in self._cancelled:
                    return
                yield audio[i: i + self._chunk_bytes]
        finally:
            self._queues.pop(wire, None)
            if self._wire.get(context_id) == wire:
                self._wire.pop(context_id, None)
            was_cancelled = wire in self._cancelled
            self._cancelled.discard(wire)
            if was_cancelled or not finished:
                self._tombstones.append(wire)
            if not finished and not was_cancelled:
                await self._send_cancel(wire)

    async def _fallback(self, text: str) -> bytes:
        body = self._request(text, "")
        body.pop(KEY_CONTEXT)
        body.pop(KEY_CONTINUE)
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=self._idle_timeout
            ) as client:
                resp = await client.post(self._bytes_url, json=body, headers=self._headers())
            if resp.status_code != 200 or not resp.content:
                self._note_refusal(resp.status_code, resp.text if resp.status_code != 200 else "")
                raise TtsUnavailable("Voice engine service unavailable")
            return resp.content
        except TtsUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("[Speaking] fallback failed (%s)", type(exc).__name__)
            raise TtsUnavailable("Voice engine service unavailable") from None

    async def close(self) -> None:
        self._closing = True
        self._tombstones.clear()
        ws, self._ws = self._ws, None
        task, self._recv_task = self._recv_task, None
        guard, self._log_guard = self._log_guard, None
        if guard is not None:
            guard.release()
        if ws is not None:
            try:
                await ws.close()
            except Exception:  # noqa: BLE001
                pass
        if task is not None and task is not asyncio.current_task() and not task.done():
            task.cancel()
            try:
                await task
            except BaseException:  # noqa: BLE001
                pass
        for q in list(self._queues.values()):
            q.put_nowait(_Failed())


class DeepgramStreamingTTS:
    """Streaming Aura / Flux text-to-speech client (Deepgram /v1/speak or /v2/speak, 8 kHz mu-law)."""

    def __init__(
        self,
        api_key: str,
        *,
        model: str,
        version: Optional[str] = None,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        chunk_ms: int = 40,
        timeout_s: float = IDLE_TIMEOUT_S,
    ):
        self._api_key = api_key.strip()
        self._model = model
        self._version = version
        self._transport = transport
        self._chunk_bytes = max(1, chunk_ms * _BYTES_PER_MS)
        self._timeout_s = timeout_s
        self._cancelled: Set[str] = set()
        self._closing = False
        self._client: Optional[httpx.AsyncClient] = None
        self._log_guard: Optional[LogGuard] = None

    def _speak_url(self) -> str:
        is_flux = self._version == "v2" or "flux" in self._model.lower()
        path = "v2/speak" if is_flux else "v1/speak"
        return f"https://api.deepgram.com/{path}?model={self._model}&encoding=mulaw&sample_rate=8000&container=none"

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            if self._log_guard is None:
                self._log_guard = guard_connection_logs(self._api_key)
            self._client = httpx.AsyncClient(
                transport=self._transport,
                timeout=httpx.Timeout(connect=5.0, read=self._timeout_s, write=5.0, pool=5.0),
                limits=httpx.Limits(max_keepalive_connections=2, keepalive_expiry=60.0),
            )
        return self._client

    async def cancel(self, context_id: str) -> None:
        self._cancelled.add(context_id)

    async def speak(self, text: str, *, context_id: str) -> AsyncIterator[bytes]:
        if self._closing or not self._api_key:
            raise TtsUnavailable("Voice engine service unavailable")
        self._cancelled.discard(context_id)
        client = self._get_client()
        buf = b""
        got_audio = False
        try:
            async with client.stream(
                "POST",
                self._speak_url(),
                json={"text": text},
                headers={"Authorization": f"Token {self._api_key}"},
            ) as resp:
                if resp.status_code != 200:
                    logger.warning("[Speaking] Deepgram TTS failed (status %s)", resp.status_code)
                    raise TtsUnavailable("Voice engine service unavailable")
                async for chunk in resp.aiter_bytes():
                    if context_id in self._cancelled or self._closing:
                        return
                    if not chunk:
                        continue
                    buf += chunk
                    while len(buf) >= self._chunk_bytes:
                        out, buf = buf[: self._chunk_bytes], buf[self._chunk_bytes :]
                        got_audio = True
                        yield out
            if buf and context_id not in self._cancelled and not self._closing:
                got_audio = True
                yield buf
            if not got_audio:
                raise TtsUnavailable("Voice engine service unavailable")
        except TtsUnavailable:
            raise
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("[Speaking] Deepgram TTS error (%s)", type(exc).__name__)
            raise TtsUnavailable("Voice engine service unavailable") from None
        finally:
            self._cancelled.discard(context_id)

    async def close(self) -> None:
        self._closing = True
        client, self._client = self._client, None
        guard, self._log_guard = self._log_guard, None
        if guard is not None:
            guard.release()
        if client is not None and not client.is_closed:
            try:
                await client.aclose()
            except Exception:  # noqa: BLE001
                pass
