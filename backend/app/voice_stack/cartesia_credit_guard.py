"""Remembers that a Cartesia account has run out of credits, so the next calls switch to the voice agent.

The Cartesia balance cannot be read with a normal voice key, so the signal is the failure itself: when Cartesia refuses
speech because the account is out of credits (HTTP 402, or a message about credits/quota), the key is flagged for a
while. The resolver then reports no credits left for that key and the existing switch (see
client_factory.should_use_cartesia_voice_agent) sends calls to the voice agent. The flag expires, so a topped-up
account goes back to the normal route by itself. Keys are only ever held as a hash.
"""

import hashlib
import time
from typing import Dict, Optional

EXHAUSTED_FOR_SECONDS = 600.0
_CREDIT_WORDS = ("credit", "quota", "insufficient", "balance", "payment required", "out of")

_flagged: Dict[str, float] = {}

# The voice agent is billed from its own balance. A refused agent session (no balance) flags the key for a while, so the
# next calls use the other engine at once instead of retrying the agent every time.
AGENT_EXHAUSTED_FOR_SECONDS = 300.0
_agent_flagged: Dict[str, float] = {}

# Balance read by the platform monitor (key digest -> (remaining speech credits, agent balance usable, valid until)).
BALANCE_VALID_FOR_SECONDS = 180.0
_balances: Dict[str, tuple] = {}


def set_balance(api_key: str, remaining_credits: Optional[int], agent_usable: bool = True, now: Optional[float] = None) -> None:
    """Records the latest speech-credit balance of an account. `agent_usable` is False when the voice agent's own
    balance is empty too, in which case switching to it would not help."""
    if not api_key:
        return
    if remaining_credits is None:
        _balances.pop(_digest(api_key), None)
        return
    if agent_usable:
        _agent_flagged.pop(_digest(api_key), None)  # a balance read is more recent than an old refusal
    _balances[_digest(api_key)] = (int(remaining_credits), bool(agent_usable), (time.monotonic() if now is None else now) + BALANCE_VALID_FOR_SECONDS)


def remaining_for(api_key: Optional[str], now: Optional[float] = None) -> Optional[int]:
    """What the profile should report as speech credits left: 0 after a refusal for lack of credits, else the last read
    balance, else None (unknown). Nothing is reported when the voice agent could not take over anyway."""
    if not api_key:
        return None
    moment = time.monotonic() if now is None else now
    known = _balances.get(_digest(api_key))
    if known and moment >= known[2]:
        _balances.pop(_digest(api_key), None)
        known = None
    if known and not known[1]:
        return None
    if is_exhausted(api_key, moment):
        return 0
    return known[0] if known else None


def speech_remaining_for(api_key: Optional[str], now: Optional[float] = None) -> Optional[int]:
    """Speech credits left, whether or not the voice agent could take over (0 after a refusal for lack of credits)."""
    if not api_key:
        return None
    moment = time.monotonic() if now is None else now
    known = _balances.get(_digest(api_key))
    if known and moment >= known[2]:
        _balances.pop(_digest(api_key), None)
        known = None
    if is_exhausted(api_key, moment):
        return 0
    return known[0] if known else None


def mark_agent_exhausted(api_key: str, now: Optional[float] = None) -> None:
    if api_key:
        _agent_flagged[_digest(api_key)] = (time.monotonic() if now is None else now) + AGENT_EXHAUSTED_FOR_SECONDS


def agent_usable_for(api_key: Optional[str], now: Optional[float] = None) -> bool:
    """False while the voice agent's own balance is known to be empty (read by the monitor, or refused a session)."""
    if not api_key:
        return True
    moment = time.monotonic() if now is None else now
    key = _digest(api_key)
    until = _agent_flagged.get(key)
    if until is not None:
        if moment < until:
            return False
        _agent_flagged.pop(key, None)
    known = _balances.get(key)
    if known and moment < known[2]:
        return bool(known[1])
    return True


def _digest(api_key: str) -> str:
    return hashlib.sha256((api_key or "").strip().encode("utf-8")).hexdigest()


def looks_like_no_credits(status_code: Optional[int], body: str = "") -> bool:
    """True for a refusal that means the account has no credits (not for rate limits or a bad key)."""
    if status_code == 402:
        return True
    if status_code in (403, 429):
        text = (body or "").lower()
        return any(word in text for word in _CREDIT_WORDS)
    return False


def mark_exhausted(api_key: str, now: Optional[float] = None) -> None:
    if api_key:
        _flagged[_digest(api_key)] = (time.monotonic() if now is None else now) + EXHAUSTED_FOR_SECONDS


def is_exhausted(api_key: Optional[str], now: Optional[float] = None) -> bool:
    if not api_key:
        return False
    key = _digest(api_key)
    until = _flagged.get(key)
    if until is None:
        return False
    if (time.monotonic() if now is None else now) >= until:
        _flagged.pop(key, None)
        return False
    return True


def clear(api_key: Optional[str] = None) -> None:
    if api_key:
        _flagged.pop(_digest(api_key), None)
        _agent_flagged.pop(_digest(api_key), None)
        _balances.pop(_digest(api_key), None)
    else:
        _flagged.clear()
        _agent_flagged.clear()
        _balances.clear()
