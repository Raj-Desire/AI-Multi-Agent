"""Live call functions for the numerology agent. Every result is plain text the voice model reads from.

Error texts stay vendor-neutral because the model may repeat them to the caller.
"""

import json
import random
import re
import time
from typing import Any, Dict

from app.numerology import knowledge, spoken_date
from app.numerology.engine import calculate

AGENT_SCOPE = "numerology_consultation"
NAMED_READING_SCOPE = "numerology_named_reading"  # same call flow, but the reading names the weak Grahas
AGENT_SCOPES = frozenset({AGENT_SCOPE, NAMED_READING_SCOPE})

NUMEROLOGY_FUNCTIONS = [
    {
        "name": "parse_birth_date",
        "description": (
            "Understand the date of birth the caller says. Call it every time the caller says anything about their "
            "date of birth, even one part of it, with their exact words as heard. Say ONLY the text in the 'say' "
            "field of the result, word for word. Never work out a day, month or year yourself."
        ),
        "parameters": {
            "type": "object",
            "properties": {"spoken": {"type": "string", "description": "The caller's exact words about the date"}},
            "required": ["spoken"],
        },
    },
    {
        "name": "calculate_numerology",
        "description": (
            "Calculate the present and missing numbers. Call it ONLY after parse_birth_date returned status "
            "'confirm' and the caller said yes. It uses the confirmed date; never do this arithmetic yourself. "
            "The result has the ready first reading sentences in 'first_reading'."
        ),
        "parameters": {
            "type": "object",
            "properties": {"dob": {"type": "string", "description": "Optional. The confirmed date as DD/MM/YYYY"}},
        },
    },
    {
        "name": "get_graha_traits",
        "description": (
            "Get the approved traits of one weak Graha. Call it BEFORE saying anything about that Graha. "
            "Speak only the meaning of the traits it returns."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "graha": {"type": "string", "description": "Graha name, e.g. શનિ or Saturn"},
                "count": {"type": "integer", "description": "How many traits to get (1 or 2). Default 2."},
            },
            "required": ["graha"],
        },
    },
]

# Spoken by the call itself, from pre-rendered audio, the moment the caller confirms the date (see the gateway), so the
# caller hears it at once instead of after the model's thinking time. The agent never says it.
WAITING_LINE = "અમે Numerology અનુસાર તમારી Birthday ચેક કરી રહ્યા છીએ."

NAMED_READING_FUNCTION = {
    "name": "calculate_graha_reading",
    "description": (
        "Calculate the caller's weak Grahas. Call it ONLY after parse_birth_date returned status 'confirm' and the "
        "caller said yes. It uses the confirmed date; never do this arithmetic yourself. The result has the Grahas "
        "with one complete sentence each in 'graha_reading', and 'say_exactly', the text to speak word for word."
    ),
    "parameters": {
        "type": "object",
        "properties": {"dob": {"type": "string", "description": "Optional. The confirmed date as DD/MM/YYYY"}},
    },
}
MEETING_TIME_FUNCTION = {
    "name": "check_meeting_time",
    "description": (
        "Check the day and time the caller wants for the meeting against today's real date, the current time and the "
        "office hours. Call it every time the caller says anything about the day or time of the meeting, with their "
        "exact words. Never judge the date, the time or the office hours yourself."
    ),
    "parameters": {
        "type": "object",
        "properties": {"spoken": {"type": "string", "description": "The caller's exact words about the day and time"}},
        "required": ["spoken"],
    },
}
NAMED_READING_FUNCTIONS = [NUMEROLOGY_FUNCTIONS[0], NAMED_READING_FUNCTION, NUMEROLOGY_FUNCTIONS[2], MEETING_TIME_FUNCTION]


def seed_meeting_schedule(state: Dict[str, Any], agent_config: Any, business_profile: Any = None) -> None:
    """Gives the meeting-time check this agent's own timezone and office hours (the ones its prompt states)."""
    if not isinstance(state, dict) or getattr(agent_config, "agent_entity_scope", None) != NAMED_READING_SCOPE:
        return
    from app.agents.schedule import resolve_agent_schedule
    schedule = resolve_agent_schedule(agent_config, business_profile)
    state["schedule"] = {"iana": schedule.iana, "hours_text": schedule.hours_text}


def functions_for_scope(scope: Any) -> list:
    """The live call functions an agent of this scope gets ([] for any other agent)."""
    if scope == NAMED_READING_SCOPE:
        return NAMED_READING_FUNCTIONS
    return NUMEROLOGY_FUNCTIONS if scope == AGENT_SCOPE else []


FUNCTION_NAMES = frozenset(f["name"] for f in NUMEROLOGY_FUNCTIONS) | {NAMED_READING_FUNCTION["name"], MEETING_TIME_FUNCTION["name"]}


def _args(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return raw if isinstance(raw, dict) else {}


def run_parse_date(raw_args: Any, state: Dict[str, Any]) -> str:
    return json.dumps(spoken_date.understand(str(_args(raw_args).get("spoken", "")), state), ensure_ascii=False)


def run_calculate(raw_args: Any, state: Dict[str, Any], named: bool = False) -> str:
    status = state.get("dob_status")
    if status not in (None, "confirm", "done"):
        return "The date of birth is not confirmed yet. Use parse_birth_date and read its 'say' text to the caller first."
    # The date the code understood and read back wins over anything the model typed in.
    dob = state.get("confirmed_dob") or str(_args(raw_args).get("dob", ""))
    try:
        result = calculate(dob)
    except ValueError as exc:
        return f"The date could not be used: {exc}. Ask the caller to say it again."
    state["result"] = result
    state["dob_status"] = "done"
    state["reading_started_at"] = time.monotonic()
    state.setdefault("used", set())
    # Only Graha names go to the model: no numbers and no themes, so it can speak only approved traits.
    out: Dict[str, Any] = {"dob": result.dob, "weak_grahas": [knowledge.graha_name(n) for n in result.missing]}
    if named:
        out.update(_named_reading(result, state))
        # What the agent speaks, word for word. The waiting line is part of it unless the call already played it.
        lead = "" if state.get("waiting_line_played") else WAITING_LINE + " "
        out["say_exactly"] = lead + " ".join([out["intro"]] * bool(out.get("intro")) + [r["point"] for r in out["graha_reading"]])
    else:
        out["first_reading"] = _first_reading(result, state)
    return json.dumps(out, ensure_ascii=False)


MAX_NAMED_GRAHAS = 9  # every missing Graha is told to the caller: never skip one


_LEAD = re.compile(r"^તમારી જન્મતારીખમાં\s+(\S+)\s+ગ્રહનું સંતુલન નબળું હોવાથી\s+")


def _short_point(graha: str, sentence: str) -> str:
    """'તમારી જન્મતારીખમાં સૂર્ય ગ્રહનું સંતુલન નબળું હોવાથી X' -> 'સૂર્ય ગ્રહ નબળો હોવાથી X' (the opening is said once for all)."""
    m = _LEAD.match(sentence)
    return f"{graha} ગ્રહ નબળો હોવાથી {sentence[m.end():]}" if m else sentence


def _intro(names: list) -> str:
    joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " અને " + names[-1]
    return f"તમારી જન્મતારીખ મુજબ {joined} ગ્રહનું સ્થાન નબળું છે."


def _named_reading(result: Any, state: Dict[str, Any]) -> Dict[str, Any]:
    """Every weak Graha (never skipped), each as ONE complete sentence of the client's own text (the sentence that names the Graha
    and what it weakens). The rest of that Graha's text is kept for when the caller asks about it (run_get_traits).

    Only these sentences are handed over (no loose one-line notes), so the model has nothing else to speak from.
    """
    cached = state.get("named_reading")
    if cached and cached[0] == result.dob:
        return cached[1]
    used = state.setdefault("used", set())
    used_texts = state.setdefault("used_texts", set())
    spoken = state.setdefault("spoken_sentences", {})
    reading = []
    for n in result.missing[:MAX_NAMED_GRAHAS]:
        sentences = knowledge.client_sentences(n)
        if sentences:
            spoken[n] = {sentences[0]}
            reading.append({"graha": knowledge.graha_name(n), "point": _short_point(knowledge.graha_name(n), sentences[0])})
            continue
        picked = knowledge.pick_traits(n, used, count=1, exclude_texts=used_texts)  # no client text for this Graha
        if picked:
            used.add(picked[0].id)
            used_texts.add(picked[0].text_gu)
            reading.append({"graha": knowledge.graha_name(n), "point": picked[0].text_gu})
    out = {"graha_reading": reading}
    if reading:
        out["intro"] = _intro([r["graha"] for r in reading])
    state["named_reading"] = (result.dob, out)
    return out


READING_QUIET_SECONDS = 25.0


def reading_in_progress(state: Dict[str, Any], now: float) -> bool:
    """True while the caller is hearing the reading: the silence timer must not cut in on it (or on the wait before)."""
    started = state.get("reading_started_at")
    return started is not None and now - started < READING_QUIET_SECONDS


def _first_reading(result: Any, state: Dict[str, Any]) -> list:
    """The first 2 or 3 approved sentences, chosen in the same call as the calculation.

    Handing them over now saves the model two or three extra lookups (each a full round trip through the language
    model) and the caller hears the reading sooner. The Graha names are left out: the reading is only the sentences.
    """
    cached = state.get("first_reading")
    if cached and cached[0] == result.dob:
        return cached[1]  # asked twice for the same date: never spend a second set of sentences
    used = state.setdefault("used", set())
    used_texts = state.setdefault("used_texts", set())
    sentences: list = []
    for position, number in enumerate(result.missing[:2]):
        for trait in knowledge.pick_traits(number, used, count=2 if position == 0 else 1, exclude_texts=used_texts):
            used.add(trait.id)
            used_texts.add(trait.text_gu)
            sentences.append(trait.text_gu)
    state["first_reading"] = (result.dob, sentences)
    return sentences


def _count(raw_args: Any) -> int:
    try:
        return max(1, min(2, int(_args(raw_args).get("count", 2))))
    except (TypeError, ValueError):
        return 2


def run_get_traits(raw_args: Any, state: Dict[str, Any]) -> str:
    result = state.get("result")
    if result is None:
        return "No calculation has been done yet. Confirm the date of birth and calculate first."
    number = knowledge.number_for_graha(str(_args(raw_args).get("graha", "")))
    if number is None:
        return "That is not one of the nine Grahas. Ask the caller which Graha they mean."
    if number not in result.missing:
        return "That number is present in the chart, and there is no approved note for it. Offer the specialist."
    if state.get("named_reading") and knowledge.client_sentences(number):
        done = state.setdefault("spoken_sentences", {}).setdefault(number, set())
        rest = [x for x in knowledge.client_sentences(number) if x not in done]
        if not rest:
            return "You have already told the caller everything about this Graha. Offer the meeting with the specialist."
        done.update(rest)
        return json.dumps({"graha": knowledge.graha_name(number), "remaining_description": rest}, ensure_ascii=False)
    used = state.setdefault("used", set())
    used_texts = state.setdefault("used_texts", set())
    traits = knowledge.pick_traits(number, used, count=_count(raw_args), exclude_texts=used_texts)
    if not traits:
        return "There are no more approved traits for this Graha. Offer the specialist for a detailed reading."
    used.update(t.id for t in traits)
    used_texts.update(t.text_gu for t in traits)
    return json.dumps(
        {"graha": knowledge.graha_name(number), "traits": [t.text_gu for t in traits]},
        ensure_ascii=False,
    )


def run_function(name: str, raw_args: Any, state: Dict[str, Any]) -> str:
    if name == "parse_birth_date":
        return run_parse_date(raw_args, state)
    if name == "calculate_numerology":
        return run_calculate(raw_args, state)
    if name == MEETING_TIME_FUNCTION["name"]:
        from app.numerology import meeting_time
        return json.dumps(meeting_time.check(str(_args(raw_args).get("spoken", "")), state), ensure_ascii=False)
    if name == NAMED_READING_FUNCTION["name"]:
        return run_calculate(raw_args, state, named=True)
    if name == "get_graha_traits":
        return run_get_traits(raw_args, state)
    return "Unknown function."
