"""Streaming text-to-speech over the chunked HTTP stream (8 kHz mu-law out, same interface as the other TTS clients).

One request per spoken sentence. Interrupting a sentence stops reading and drops the request; there is no server-side
cancel, and no connection to rebuild.
"""
import asyncio
import logging
from typing import AsyncIterator, Optional, Set

import httpx

from app.providers.pipeline.log_safety import LogGuard, guard_connection_logs
from app.providers.pipeline.tts import IDLE_TIMEOUT_S, TtsUnavailable

logger = logging.getLogger(__name__)

TTS_URL = "https://api.sarvam.ai/text-to-speech/stream"
_BYTES_PER_MS = 8  # 8 kHz mu-law mono
MAX_TEXT_CHARS = 3500


class SarvamStreamingTTS:
    def __init__(
        self,
        api_key: str,
        *,
        voice: str,
        language: str = "gu-IN",
        model: str = "bulbul:v4-flash",
        pace: float = 1.0,
        temperature: Optional[float] = None,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        chunk_ms: int = 40,
        timeout_s: float = IDLE_TIMEOUT_S,
        url: str = TTS_URL,
    ):
        self._api_key = api_key.strip()
        self._voice = voice
        self._language = language
        self._model = model
        self._pace = pace
        self._temperature = temperature  # expressiveness: higher = more varied tone; None keeps the service default
        self._transport = transport
        self._chunk_bytes = max(1, chunk_ms * _BYTES_PER_MS)
        self._timeout_s = timeout_s
        self._url = url
        self._cancelled: Set[str] = set()
        self._closing = False
        self._client: Optional[httpx.AsyncClient] = None
        self._log_guard: Optional[LogGuard] = None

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

    def _body(self, text: str) -> dict:
        body = {
            "text": text,
            "target_language_code": self._language,
            "speaker": self._voice,
            "model": self._model,
            "pace": self._pace,
            "speech_sample_rate": 8000,
            "output_audio_codec": "mulaw",
        }
        if self._temperature is not None:
            body["temperature"] = self._temperature
        return body

    async def cancel(self, context_id: str) -> None:
        self._cancelled.add(context_id)

    async def speak(self, text: str, *, context_id: str) -> AsyncIterator[bytes]:
        if self._closing or not self._api_key:
            raise TtsUnavailable("Voice engine service unavailable")
        text = (text or "").strip()
        if not text:
            return
        if len(text) > MAX_TEXT_CHARS:
            text = text[:MAX_TEXT_CHARS]
        self._cancelled.discard(context_id)
        client = self._get_client()
        buf = b""
        got_audio = False
        try:
            async with client.stream(
                "POST", self._url, json=self._body(text), headers={"api-subscription-key": self._api_key}
            ) as resp:
                if resp.status_code != 200:
                    logger.warning("[Speaking] voice request failed (status %s)", resp.status_code)
                    raise TtsUnavailable("Voice engine service unavailable")
                async for chunk in resp.aiter_bytes():
                    if context_id in self._cancelled or self._closing:
                        return
                    if not chunk:
                        continue
                    buf += chunk
                    while len(buf) >= self._chunk_bytes:
                        if context_id in self._cancelled or self._closing:
                            return
                        out, buf = buf[: self._chunk_bytes], buf[self._chunk_bytes :]
                        got_audio = True
                        yield out
            if buf and context_id not in self._cancelled and not self._closing:
                got_audio = True
                yield buf
            if not got_audio and context_id not in self._cancelled:
                raise TtsUnavailable("Voice engine service unavailable")
        except TtsUnavailable:
            raise
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("[Speaking] voice request error (%s)", type(exc).__name__)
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
