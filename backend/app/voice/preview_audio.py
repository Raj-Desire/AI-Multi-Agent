"""Audio adapter for the in-browser preview of pipeline (Economy / Indic) engines.

The browser speaks 16-bit PCM at 24 kHz; the pipeline engines take and give 8 kHz mu-law (phone audio).
Only used for organizations on the Indic stack, so the standard preview path is untouched.
"""
from __future__ import annotations

import array
from typing import Any, Awaitable, Callable

from app.voice.preview_synth import _MULAW


def _encode_sample(s: int) -> int:
    sign = 0x80 if s < 0 else 0
    s = min(32635, abs(s)) + 0x84
    exp = 7
    mask = 0x4000
    while exp > 0 and not (s & mask):
        exp -= 1
        mask >>= 1
    mant = (s >> (exp + 3)) & 0x0F
    return ~(sign | (exp << 4) | mant) & 0xFF


class PreviewAudioAdapter:
    """Wraps a pipeline voice client; converts browser audio in and agent audio out. Everything else is delegated."""

    def __init__(self, client: Any) -> None:
        object.__setattr__(self, "_client", client)
        object.__setattr__(self, "_pending", array.array("h"))
        object.__setattr__(self, "_prev", 0)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self._client, name, value)

    async def send_audio(self, pcm24k: bytes) -> None:
        pend = self._pending
        pend.frombytes(pcm24k[: len(pcm24k) - (len(pcm24k) % 2)])
        n = len(pend) - (len(pend) % 3)
        if n <= 0:
            return
        out = bytes(_encode_sample((pend[i] + pend[i + 1] + pend[i + 2]) // 3) for i in range(0, n, 3))
        del pend[:n]
        await self._client.send_audio(out)


def wrap_on_audio(on_audio: Callable[[bytes], Awaitable[None]]) -> Callable[[bytes], Awaitable[None]]:
    """Agent mu-law 8 kHz -> PCM16 24 kHz (linear interpolation) for the browser."""
    state = {"prev": 0}

    async def _convert(mulaw: bytes) -> None:
        prev = state["prev"]
        out = array.array("h")
        for b in mulaw:
            cur = _MULAW[b]
            out.append(prev + (cur - prev) // 3)
            out.append(prev + 2 * (cur - prev) // 3)
            out.append(cur)
            prev = cur
        state["prev"] = prev
        await on_audio(out.tobytes())

    return _convert
