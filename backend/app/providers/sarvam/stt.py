"""Streaming speech-to-text over the realtime WebSocket (8 kHz mu-law in, same callbacks as StreamingSTT).

Reuses the reconnect / lost-connection handling of StreamingSTT and replaces only the wire details.

Callback mapping (verified against the live service, see docs/sarvam-phase0-findings.md):
  transcript.partial -> on_transcript(text, False, False)      (unstable: never act on it alone)
  transcript.final   -> on_transcript(text, True, True)        (end of the caller's turn)
  vad.speech_start   -> on_speech_started()
  vad.speech_end     -> not forwarded: the final result follows about 0.2 s later, and forwarding both would let the
                        pipeline close the turn from an unstable partial first. on_utterance_end is accepted for
                        interface compatibility and is never called.
"""
import asyncio
import base64
import json
import logging
import os
from typing import Awaitable, Callable, List, Optional
from urllib.parse import urlencode

import websockets

from app.providers.pipeline.log_safety import guard_connection_logs
from app.providers.pipeline.stt import StreamingSTT

logger = logging.getLogger(__name__)

STT_URL = "wss://api.sarvam.ai/speech-to-text-realtime/ws"
# 300 ms measured about 0.25 s faster than 500 ms with no split turns; 200 ms split a caller's mid-sentence pause.
DEFAULT_SILENCE_MS = 300
_MAX_FRAME_BYTES = 8000  # service cap is 500 ms (4000 bytes at 8 kHz mu-law is already 500 ms); stay well under 16 KB


def _mulaw_decode_table() -> List[int]:
    table = []
    for byte in range(256):
        u = ~byte & 0xFF
        sample = (((u & 0x0F) << 3) + 0x84) << ((u >> 4) & 0x07)
        sample -= 0x84
        table.append(-sample if u & 0x80 else sample)
    return table


_PCM = _mulaw_decode_table()
_SILENCE_BYTE = b"\xff"  # mu-law zero


class NoiseGate:
    """Replaces quiet phone-line audio with silence so line hiss and room noise are never heard as words.

    The recogniser sometimes turns steady low noise into short filler words ("અને", "હા"); with nothing but silence
    to listen to it stays quiet. Loud audio passes untouched and stays open for `hangover_ms` after the last loud frame,
    so the soft end of a word is not cut. A threshold of 0 turns the gate off."""

    def __init__(self, threshold: int, hangover_ms: int = 400):
        self._threshold = threshold
        self._hangover_ms = hangover_ms
        self._hang_ms = 0.0
        self.frames = 0
        self.silenced = 0

    def apply(self, chunk: bytes) -> bytes:
        if self._threshold <= 0 or not chunk:
            return chunk
        self.frames += 1
        level = sum(abs(_PCM[b]) for b in chunk) / len(chunk)
        ms = len(chunk) / 8.0  # 8 kHz, one byte per sample
        if level >= self._threshold:
            self._hang_ms = float(self._hangover_ms)
            return chunk
        if self._hang_ms > 0:
            self._hang_ms -= ms
            return chunk
        self.silenced += 1
        return _SILENCE_BYTE * len(chunk)


def _gate_threshold() -> int:
    try:
        return int(os.getenv("INDIC_STT_NOISE_GATE", "200"))
    except ValueError:
        return 200


class SarvamStreamingSTT(StreamingSTT):
    def __init__(
        self,
        api_key: str,
        *,
        language: str = "gu-IN",
        model: str = "saaras:v4",
        endpointing_ms: int = DEFAULT_SILENCE_MS,
        on_transcript: Callable[[str, bool, bool], Awaitable[None]],
        on_speech_started: Callable[[], Awaitable[None]],
        on_utterance_end: Callable[[], Awaitable[None]],
        on_lost: Callable[[str], Awaitable[None]],
        url: str = STT_URL,
        stream_type: str = "fast",
        reconnect_delay_s: float = 0.2,
        lost_window_s: float = 10.0,
        keepalive_s: float = 10.0,
        keyterms: Optional[List[str]] = None,
        **_unused,
    ):
        super().__init__(
            api_key,
            language=language,
            model=model,
            endpointing_ms=endpointing_ms,
            on_transcript=on_transcript,
            on_speech_started=on_speech_started,
            on_utterance_end=on_utterance_end,
            on_lost=on_lost,
            url=url,
            reconnect_delay_s=reconnect_delay_s,
            lost_window_s=lost_window_s,
            keepalive_s=keepalive_s,
            keyterms=None,  # keyterm biasing is not wired yet
        )
        self._stream_type = stream_type
        self._gate = NoiseGate(_gate_threshold())

    def _full_url(self) -> str:
        params = [
            ("language_code", self._language),
            ("model", self._model),
            ("encoding", "mulaw"),
            ("sample_rate", 8000),
            ("stream_type", self._stream_type),
            ("endpointing", "vad"),
            ("silence_duration_ms", self._endpointing_ms),
        ]
        return f"{self._url}?{urlencode(params)}"

    async def _open(self) -> None:
        self._ws = await websockets.connect(
            self._full_url(),
            additional_headers={"api-subscription-key": self._api_key.strip()},
            ping_interval=None,
            close_timeout=2,
        )
        self._recv_task = asyncio.create_task(self._recv_loop(self._ws))

    @staticmethod
    def _audio_message(chunk: bytes) -> str:
        return json.dumps({"event": "audio_input", "audio": base64.b64encode(chunk).decode("ascii")})

    async def send_audio(self, chunk: bytes) -> None:
        if self._closing or self._lost:
            return
        chunk = self._gate.apply(chunk)
        if self._reconnecting or self._ws is None:
            self._pending.append(chunk)
            self._pending_bytes += len(chunk)
            from app.providers.pipeline.stt import _MAX_PENDING_BYTES

            while self._pending_bytes > _MAX_PENDING_BYTES and self._pending:
                self._pending_bytes -= len(self._pending.pop(0))
            return
        try:
            for i in range(0, len(chunk), _MAX_FRAME_BYTES):
                await self._ws.send(self._audio_message(chunk[i : i + _MAX_FRAME_BYTES]))
        except Exception:
            pass  # the receive loop notices the closed connection and recovers

    async def _keepalive_loop(self) -> None:
        try:
            while not self._closing:
                await asyncio.sleep(self._keepalive_s)
                ws = self._ws
                if ws is None or self._reconnecting:
                    continue
                try:
                    await ws.send(json.dumps({"event": "ping"}))
                except Exception:
                    pass
        except asyncio.CancelledError:
            pass

    async def _dispatch(self, msg: dict) -> None:
        kind = msg.get("event") or msg.get("type")
        try:
            if kind == "transcript.partial":
                text = (msg.get("text") or "").strip()
                if text:
                    await self._on_transcript(text, False, False)
            elif kind == "transcript.final":
                text = (msg.get("text") or "").strip()
                if text:
                    await self._on_transcript(text, True, True)
            elif kind == "vad.speech_start":
                await self._on_speech_started()
            elif kind == "error":
                # code and fatality only: the message text may name the vendor
                logger.warning("[Listening] service error code=%s fatal=%s", msg.get("code"), msg.get("is_fatal"))
        except Exception:
            logger.exception("[Listening] callback failed")

    async def close(self) -> None:
        self._closing = True
        if self._gate.frames:
            logger.info("[Listening] quiet audio replaced with silence: %d of %d frames", self._gate.silenced, self._gate.frames)
        me = asyncio.current_task()
        ws, self._ws = self._ws, None
        tasks = [t for t in (self._keepalive_task, self._reconnect_task, self._recv_task) if t and t is not me]
        for t in tasks:
            t.cancel()
        if ws is not None:
            try:
                await ws.send(json.dumps({"event": "end"}))
            except Exception:
                pass
            try:
                await ws.close()
            except Exception:
                pass
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._release_log_guard()
