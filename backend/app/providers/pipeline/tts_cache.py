"""Reuses the audio of lines the agent says again and again (an apology, "one moment", a closing, approved sentences).

Voice is paid for by the character. A sentence that was already spoken in full is kept in memory; the next time the same
words are needed with the same voice, the audio is replayed: no new voice request, no charge, and no wait for the first
sound. The wrapper sits around any voice client (anything with `speak`, `cancel` and `close`), so vendor code is untouched.

What is kept, and what is not:
  - Only sentences that played to the end. A reply the caller cut off, a failed request, a cancelled one, and audio far
    too short for its text are never stored.
  - Never a sentence with a digit in it (dates, phone numbers, amounts) or an address, and nothing very short or long.
  - Memory only: nothing is written to disk, it is capped in size, and every line expires after a few hours.
  - A line is shared only between clients with the same account (`scope`), voice, model and language.

Settings: TTS_LINE_CACHE=0 switches it off; TTS_LINE_CACHE_MB (default 64) is the size limit, 0 switches it off;
TTS_LINE_CACHE_HOURS (default 12) is how long a line is kept.
"""
import contextlib
import hashlib
import logging
import os
import re
import time
from collections import OrderedDict
from typing import AsyncIterator, Callable, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

MIN_CHARS = 8
MAX_CHARS = 400
MIN_BYTES_PER_CHAR = 240  # 8 kHz mu-law is 8,000 bytes a second: this floor is a voice speaking 33 characters a second
_DIGITS = re.compile("[0-9०-९૦-૯]")  # ASCII, Devanagari and Gujarati digits


def eligible(text: str) -> bool:
    """True for a line that may be kept: a sentence of normal length with no digits and no address."""
    t = (text or "").strip()
    return MIN_CHARS <= len(t) <= MAX_CHARS and not _DIGITS.search(t) and "@" not in t


class LineCache:
    """Audio of whole sentences: least recently used lines go first when the size limit is reached."""

    def __init__(self, max_bytes: int, ttl_s: float, clock: Callable[[], float] = time.monotonic):
        self._max = max_bytes
        self._ttl = ttl_s
        self._clock = clock
        self._items: "OrderedDict[str, Tuple[float, Tuple[bytes, ...], int]]" = OrderedDict()
        self._bytes = 0

    def __len__(self) -> int:
        return len(self._items)

    def get(self, key: str) -> Optional[Tuple[bytes, ...]]:
        item = self._items.get(key)
        if item is None:
            return None
        expires, chunks, size = item
        if self._clock() >= expires:
            del self._items[key]
            self._bytes -= size
            return None
        self._items.move_to_end(key)
        return chunks

    def put(self, key: str, chunks: List[bytes]) -> None:
        size = sum(len(c) for c in chunks)
        if size == 0 or size > self._max // 2:
            return  # one line may never take more than half of the cache
        old = self._items.pop(key, None)
        if old is not None:
            self._bytes -= old[2]
        self._items[key] = (self._clock() + self._ttl, tuple(chunks), size)
        self._bytes += size
        while self._bytes > self._max and self._items:
            _, (_, _, dropped) = self._items.popitem(last=False)
            self._bytes -= dropped


_shared: Optional[LineCache] = None


def _setting(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "").strip())
    except ValueError:
        return default


def shared_cache() -> LineCache:
    """The one cache all calls of this process share."""
    global _shared
    if _shared is None:
        _shared = LineCache(
            max_bytes=int(_setting("TTS_LINE_CACHE_MB", 64) * 1024 * 1024),
            ttl_s=_setting("TTS_LINE_CACHE_HOURS", 12) * 3600,
        )
    return _shared


def reset_shared_cache() -> None:
    global _shared
    _shared = None


class CachedTTS:
    def __init__(self, inner, *, scope: str, voice_id: str, model_id: str, language: str,
                 store: Optional[LineCache] = None):
        self._inner = inner
        self._store = store if store is not None else shared_cache()
        self._prefix = hashlib.sha256(f"{scope}|{voice_id}|{model_id}|{language}".encode("utf-8")).hexdigest()
        self._active: Set[str] = set()      # voice contexts being spoken right now
        self._cancelled: Set[str] = set()   # ... and the ones that were cancelled meanwhile
        self.hits = 0
        self.chars_saved = 0

    def _key(self, text: str) -> str:
        return hashlib.sha256(f"{self._prefix}|{text.strip()}".encode("utf-8")).hexdigest()

    async def speak(self, text: str, *, context_id: str) -> AsyncIterator[bytes]:
        key = self._key(text) if eligible(text) else None
        if key is not None:
            chunks = self._store.get(key)
            if chunks is not None:
                self.hits += 1
                self.chars_saved += len(text.strip())
                logger.info("[Speaking] repeated line reused (%d characters, no new voice request)", len(text.strip()))
                for chunk in chunks:
                    yield chunk
                return
        collected: Optional[List[bytes]] = [] if key is not None else None
        self._active.add(context_id)
        try:
            async with contextlib.aclosing(self._inner.speak(text, context_id=context_id)) as audio:
                async for chunk in audio:
                    if collected is not None:
                        collected.append(chunk)
                    yield chunk
            # reached only when the voice ended by itself and the consumer took every chunk
            if (collected is not None and context_id not in self._cancelled
                    and sum(len(c) for c in collected) >= MIN_BYTES_PER_CHAR * len(text.strip())):
                self._store.put(key, collected)
        finally:
            self._active.discard(context_id)
            self._cancelled.discard(context_id)

    async def cancel(self, context_id: str) -> None:
        if context_id in self._active:
            self._cancelled.add(context_id)
        await self._inner.cancel(context_id)

    async def close(self) -> None:
        await self._inner.close()  # the shared cache outlives any one call


def wrap_with_line_cache(inner, *, scope: str, voice_id: str, model_id: str, language: str):
    """The voice client wrapped with the line cache, or the client itself when the cache is switched off."""
    if os.getenv("TTS_LINE_CACHE", "1").strip() == "0" or _setting("TTS_LINE_CACHE_MB", 64) <= 0:
        return inner
    return CachedTTS(inner, scope=scope, voice_id=voice_id, model_id=model_id, language=language)
