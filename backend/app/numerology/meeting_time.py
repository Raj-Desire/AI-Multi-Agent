"""Checks the day and time a caller wants for the specialist meeting, against the real clock and office hours.

The voice model used to judge this itself and got it wrong (it refused "today, 5 PM" at 10:40 in the morning, inside the
10 to 7 hours). The check is plain code: it reads the caller's own words, works out the real date and time in the
business timezone, compares them with the office hours, and returns the exact sentence to say.
"""

import re
from datetime import datetime, timedelta
from typing import Any, Dict, Optional, Tuple
from zoneinfo import ZoneInfo

MEETING_MINUTES = 30  # the last meeting must be able to start this long before closing

_GU_DIGITS = str.maketrans("૦૧૨૩૪૫૬૭૮૯", "0123456789")
_EDGE = " \t\r\n.,!?;:-–—…'\"“”‘’()।॥"

_NUMBERS = {
    "એક": 1, "બે": 2, "ત્રણ": 3, "ચાર": 4, "પાંચ": 5, "છ": 6, "સાત": 7, "આઠ": 8, "નવ": 9, "દસ": 10,
    "અગિયાર": 11, "બાર": 12,
}
_HOUR_WORDS = {v: k for k, v in _NUMBERS.items()}
_O_CLOCK = {"વાગ્યે", "વાગે", "વાગ્યા", "વાગી", "વાગ્યાથી", "વાગ્યેથી", "વાગતા", "oclock", "o'clock"}
_FRACTION = {"સાડા": 30, "સવા": 15, "પોણા": -15}
_SPECIAL = {"દોઢ": (1, 30), "અઢી": (2, 30)}

_MORNING = {"સવારે", "સવાર", "સવારના", "am", "a.m.", "morning"}
_NOON = {"બપોરે", "બપોર", "બપોરના", "afternoon"}
_EVENING = {"સાંજે", "સાંજ", "સાંજના", "evening"}
_NIGHT = {"રાત્રે", "રાતે", "રાત", "night"}
_PM = {"pm", "p.m."}
_PERIOD_WORDS = _MORNING | _NOON | _EVENING | _NIGHT | _PM

_WEEKDAYS = [("સોમ", "સોમવારે", "monday"), ("મંગળ", "મંગળવારે", "tuesday"), ("બુધ", "બુધવારે", "wednesday"),
             ("ગુરુ", "ગુરુવારે", "thursday"), ("શુક્ર", "શુક્રવારે", "friday"), ("શનિ", "શનિવારે", "saturday"),
             ("રવિ", "રવિવારે", "sunday")]
_DAY_NAMES_EN = [w[2] for w in _WEEKDAYS]
_TODAY = {"આજે", "આજ", "today", "todays"}
_TOMORROW = {"કાલે", "કાલ", "tomorrow"}
_DAY_AFTER = {"પરમ", "પરમદિવસે", "પરમદિવસ"}


def _words(text: str) -> list:
    text = (text or "").translate(_GU_DIGITS).lower()
    out = [w.strip(_EDGE) for w in text.split()]
    out = [w for w in out if w]
    fixed = []
    for w in out:
        fixed.append("today" if w in ("twoday", "to-day", "todai", "tuday", "toady") else w)
    return fixed


# ── office hours ───────────────────────────────────────────────────────────────────────────────────────────────────
_TIME_RANGE = re.compile(
    r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)\s*(?:-|–|to|till|until)\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)", re.IGNORECASE)


def _to_minutes(h: str, m: Optional[str], ap: str) -> int:
    hour = int(h) % 12 + (12 if ap.lower() == "pm" else 0)
    return hour * 60 + int(m or 0)


def parse_hours(hours_text: Optional[str]) -> Optional[Dict[str, Any]]:
    """{"open": minutes, "close": minutes, "closed_days": {weekday numbers}} from text like
    "Monday - Saturday, 10:00 AM - 7:00 PM. Closed on Sunday.", or None when no hours can be read."""
    text = hours_text or ""
    m = _TIME_RANGE.search(text)
    if not m:
        return None
    opening, closing = _to_minutes(m.group(1), m.group(2), m.group(3)), _to_minutes(m.group(4), m.group(5), m.group(6))
    if closing <= opening:
        return None
    lowered = text.lower()
    closed: set = set()
    closed_part = re.search(r"closed(?:\s+on)?\s*:?\s*([a-z ,&/and]+)", lowered)
    if closed_part:
        for idx, name in enumerate(_DAY_NAMES_EN):
            if name in closed_part.group(1) or name[:3] in re.findall(r"[a-z]+", closed_part.group(1)):
                closed.add(idx)
    span = re.search(r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\s*(?:-|–|to)\s*"
                     r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday)", lowered)
    if span:
        start, end = _DAY_NAMES_EN.index(span.group(1)), _DAY_NAMES_EN.index(span.group(2))
        open_days = {(start + i) % 7 for i in range(((end - start) % 7) + 1)}
        closed |= set(range(7)) - open_days
    return {"open": opening, "close": closing, "closed_days": closed}


# ── reading what the caller said ───────────────────────────────────────────────────────────────────────────────────
def _find_day(words: list, now: datetime) -> Optional[Tuple[int, str]]:
    """(day offset from today, how to say it) or None. A weekday means its next occurrence (today counts)."""
    for i, w in enumerate(words):
        if w in _TODAY:
            return 0, "આજે"
        if w in _TOMORROW:
            return 1, "કાલે"
        if w in _DAY_AFTER:
            return 2, "પરમ દિવસે"
        for idx, (gu, spoken, en) in enumerate(_WEEKDAYS):
            if w == en or w == en[:3] or (w.startswith(gu) and w[len(gu):] in ("", "વાર", "વારે", "વારના")):
                return (idx - now.weekday()) % 7, spoken
    return None


def _find_time(words: list) -> Optional[Tuple[int, int, Optional[str]]]:
    """(hour as said 1-12 or 0-23, minutes, period) where period is 'am' / 'pm' / None when the caller did not say."""
    period: Optional[str] = None
    for w in words:
        if w in _MORNING:
            period = "am"
        elif w in _NOON or w in _EVENING or w in _NIGHT or w in _PM:
            period = "pm"
    hour: Optional[int] = None
    minute = 0
    for i, w in enumerate(words):
        glued = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?(am|pm)?", w)
        nxt = words[i + 1] if i + 1 < len(words) else ""
        prev = words[i - 1] if i > 0 else ""
        if glued:
            hour, minute = int(glued.group(1)), int(glued.group(2) or 0)
            if glued.group(3):
                period = glued.group(3)
            break
        if w in _SPECIAL:
            hour, minute = _SPECIAL[w]
            break
        if w in _NUMBERS:
            counted = nxt in _O_CLOCK or nxt in _PERIOD_WORDS or prev in _FRACTION or prev in _PERIOD_WORDS or prev in _O_CLOCK
            if not counted:
                continue
            hour = _NUMBERS[w]
            if prev in _FRACTION:
                delta = _FRACTION[prev]
                if delta < 0:
                    hour, minute = (hour - 1) or 12, 60 + delta
                else:
                    minute = delta
            break
    if hour is None or not (0 <= hour <= 23):
        return None
    return hour, minute, period


def _resolve_clock(hour: int, minute: int, period: Optional[str], hours: Optional[Dict[str, Any]]) -> int:
    """Minutes since midnight. Without am/pm, the reading that falls inside office hours wins (1 to 6 means afternoon)."""
    if hour >= 13:
        return hour * 60 + minute
    if period == "pm":
        return ((hour % 12) + 12) * 60 + minute
    if period == "am":
        return (hour % 12) * 60 + minute
    as_am, as_pm = (hour % 12) * 60 + minute, ((hour % 12) + 12) * 60 + minute
    if hours:
        am_ok = hours["open"] <= as_am <= hours["close"] - MEETING_MINUTES
        pm_ok = hours["open"] <= as_pm <= hours["close"] - MEETING_MINUTES
        if pm_ok and not am_ok:
            return as_pm
        if am_ok and not pm_ok:
            return as_am
    return as_pm if hour in (12, 1, 2, 3, 4, 5, 6, 7) else as_am


# ── saying it back in Gujarati ─────────────────────────────────────────────────────────────────────────────────────
def _clock_words(minutes: int) -> str:
    hour24, minute = divmod(minutes, 60)
    hour12 = hour24 % 12 or 12
    if hour24 < 12:
        period = "સવારે"
    elif hour24 < 15:
        period = "બપોરે"
    elif hour24 < 18:
        period = "બપોર પછી"
    else:
        period = "સાંજે"
    if minute == 0:
        said = f"{_HOUR_WORDS[hour12]} વાગ્યે"
    elif minute == 30:
        said = f"સાડા {_HOUR_WORDS[hour12]} વાગ્યે"
    elif minute == 15:
        said = f"સવા {_HOUR_WORDS[hour12]} વાગ્યે"
    elif minute == 45:
        said = f"પોણા {_HOUR_WORDS[hour12 % 12 + 1]} વાગ્યે"
    else:
        said = f"{_HOUR_WORDS[hour12]} વાગીને {minute} મિનિટે"
    return f"{period} {said}"


def _hours_words(hours: Dict[str, Any]) -> str:
    return (_clock_words(hours["open"]).replace("વાગ્યે", "વાગ્યાથી") + " "
            + _clock_words(hours["close"]).replace("વાગ્યે", "વાગ્યા સુધી"))


def _reply(state: Dict[str, Any], status: str, say: str, **extra: Any) -> Dict[str, Any]:
    state["meeting_status"] = status
    return {"status": status, "say": say, **extra}


def check(spoken: str, state: Dict[str, Any], now: Optional[datetime] = None) -> Dict[str, Any]:
    """Understand the day and time the caller said and validate them. Pieces said in separate turns are combined."""
    schedule = state.get("schedule") or {}
    zone = ZoneInfo(schedule.get("iana") or "Asia/Kolkata")
    now = now.astimezone(zone) if now else datetime.now(zone)
    hours = parse_hours(schedule.get("hours_text"))

    words = _words(spoken)
    day = _find_day(words, now)
    clock = _find_time(words)
    mem = state.setdefault("meeting", {})
    if day:
        mem["day"] = day
    if clock:
        mem["clock"] = _resolve_clock(clock[0], clock[1], clock[2], hours)

    if "day" not in mem and "clock" not in mem:
        return _reply(state, "need_day_and_time", "કયા દિવસે અને કેટલા વાગ્યે ફાવશે?")
    if "day" not in mem:
        return _reply(state, "need_day", "કયા દિવસે ફાવશે?")
    if "clock" not in mem:
        return _reply(state, "need_time", "કેટલા વાગ્યે ફાવશે?")

    offset, day_word = mem["day"]
    minutes = mem["clock"]
    when_day = (now + timedelta(days=offset)).replace(hour=0, minute=0, second=0, microsecond=0)
    if hours and when_day.weekday() in hours["closed_days"]:
        mem.pop("day")
        names = " ".join(_WEEKDAYS[when_day.weekday()][1:2])
        return _reply(state, "closed_day", f"{names} ઓફિસ બંધ હોય છે. બીજા કોઈ દિવસે ફાવશે?")
    if hours and not (hours["open"] <= minutes <= hours["close"] - MEETING_MINUTES):
        mem.pop("clock")
        return _reply(
            state, "outside_hours",
            f"માફ કરજો, ઓફિસનો સમય {_hours_words(hours)}નો છે. એ સમય દરમિયાન કયો સમય ફાવશે?",
        )
    slot = when_day + timedelta(minutes=minutes)
    if slot <= now:
        mem.pop("clock")
        return _reply(state, "past", "એ સમય તો નીકળી ગયો છે. બીજો કોઈ સમય કહેશો?")
    when = f"{day_word} {_clock_words(minutes)}"
    state["meeting_when"] = when
    return _reply(state, "ok", f"સમજાયું, {when}.", when=when)
