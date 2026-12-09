"""Cartesia Managed Agents REST helpers (agents, client tools, WebSocket sessions).

Docs: https://docs.cartesia.ai/api-reference/agents/ (Cartesia-Version 2026-08-14).

One generic agent per account holds the model, the language and the client tools. Everything that changes from call to
call (prompt, greeting, voice, speed) is sent as session overrides, so no agent is created per call. Both the agent and
the tools are looked up by name first, so a restart does not create duplicates. Keys are used only as request headers
and never logged.
"""

import asyncio
import hashlib
import json
import logging
import os
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

BASE_URL = "https://api.cartesia.ai"
API_VERSION = "2026-08-14"
DEFAULT_MODEL = "gpt-5.4-mini"
AGENT_NAME = "gateway-voice-agent"
TOOL_PREFIX = ""  # tools keep the function's own name, so the model sees exactly what the prompt names
TIMEOUT_S = 15.0
_ALLOWED_TYPES = {"string", "integer", "number", "boolean", "array"}
_PLACEHOLDER_INSTRUCTIONS = "You are a phone assistant. Follow the instructions given for this call."

# process-wide caches: (key digest, tool-set signature) -> agent id; (key digest, tool name, definition hash) -> tool id
_agent_ids: Dict[str, str] = {}
_tool_ids: Dict[str, str] = {}


class CartesiaAgentError(Exception):
    """Neutral failure; never carries the key or the response body."""


class SessionRefused(CartesiaAgentError):
    def __init__(self, status: int):
        super().__init__("Voice engine service unavailable")
        self.status = status


def _digest(api_key: str) -> str:
    return hashlib.sha256((api_key or "").strip().encode("utf-8")).hexdigest()[:16]


def _headers(api_key: str) -> Dict[str, str]:
    return {"X-API-Key": api_key.strip(), "Cartesia-Version": API_VERSION, "Content-Type": "application/json"}


def _why(resp: httpx.Response, api_key: str) -> str:
    """Cartesia's own error text (title, message, code) for the log; never the key, and cut short."""
    try:
        body = resp.json()
        parts = [str(body.get(k)) for k in ("error_code", "title", "message") if isinstance(body, dict) and body.get(k)]
    except ValueError:
        parts = [resp.text[:120]]
    text = " | ".join(parts)[:240]
    return text.replace(api_key.strip(), "***") if api_key.strip() else text


def _agent_list(resp: httpx.Response) -> List[Dict[str, Any]]:
    """The agents in a list response. Cartesia returns them under "data" (older docs said "summaries"); reading the wrong
    key made existing gateway agents invisible, so a new one was created at every restart until the account limit."""
    try:
        body = resp.json()
    except ValueError:
        return []
    if not isinstance(body, dict):
        return []
    items = body.get("data") if isinstance(body.get("data"), list) else body.get("summaries")
    return [a for a in (items or []) if isinstance(a, dict)]


def reset_caches() -> None:
    _agent_ids.clear()
    _tool_ids.clear()


def to_client_tool(function: Dict[str, Any]) -> Dict[str, Any]:
    """An OpenAI-style function definition as a Cartesia client tool body."""
    params = function.get("parameters") or {}
    properties: Dict[str, Any] = {}
    for name, spec in (params.get("properties") or {}).items():
        spec = spec if isinstance(spec, dict) else {}
        kind = spec.get("type") if spec.get("type") in _ALLOWED_TYPES else "string"
        prop: Dict[str, Any] = {"type": kind}
        if spec.get("description"):
            prop["description"] = str(spec["description"])[:1000]
        if kind == "string" and isinstance(spec.get("enum"), list) and 0 < len(spec["enum"]) <= 64:
            prop["enum"] = [str(x) for x in spec["enum"]]
        if kind == "array":
            item_kind = (spec.get("items") or {}).get("type")
            prop["items"] = {"type": item_kind if item_kind in _ALLOWED_TYPES - {"array"} else "string"}
        properties[str(name)] = prop
    required = [r for r in (params.get("required") or []) if r in properties][:64]
    return {
        "type": "client",
        "name": str(function["name"])[:64],
        "description": (str(function.get("description") or function["name"]))[:2000],
        "pre_tool_speech": "off",   # the prompt says exactly what to say around a tool call
        "execution_mode": "immediate",
        "expects_response": True,
        "response_timeout_secs": 20,
        "parameters": {"type": "object", "properties": properties, "required": required},
    }


def all_functions() -> List[Dict[str, Any]]:
    """Every function any platform agent can use. One agent holds them all; each call's prompt says which to use."""
    from app.agents.runtime import SEARCH_KNOWLEDGE_FUNCTION
    from app.numerology.tools import AGENT_SCOPES, functions_for_scope

    seen: Dict[str, Dict[str, Any]] = {SEARCH_KNOWLEDGE_FUNCTION["name"]: SEARCH_KNOWLEDGE_FUNCTION}
    for scope in AGENT_SCOPES:
        for f in functions_for_scope(scope):
            seen.setdefault(f["name"], f)
    return [seen[k] for k in sorted(seen)]


def _signature(tool_ids: List[str], model: str) -> str:
    return hashlib.sha256(json.dumps([sorted(tool_ids), model]).encode("utf-8")).hexdigest()[:10]


async def _request(client: httpx.AsyncClient, method: str, path: str, api_key: str, **kw: Any) -> httpx.Response:
    try:
        resp = await client.request(method, f"{BASE_URL}{path}", headers=_headers(api_key), **kw)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[CartesiaAgent] request failed (%s)", type(exc).__name__)
        raise CartesiaAgentError("Voice engine service unavailable") from None
    return resp


async def ensure_tool(client: httpx.AsyncClient, api_key: str, function: Dict[str, Any]) -> str:
    body = to_client_tool(function)
    cache_key = f"{_digest(api_key)}:{body['name']}:{hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:10]}"
    if cache_key in _tool_ids:
        return _tool_ids[cache_key]
    existing = None
    resp = await _request(client, "GET", "/v1/agents/tools", api_key, params={"type": "client", "limit": 100})
    if resp.status_code == 200:
        existing = next((t for t in (resp.json().get("data") or []) if t.get("name") == body["name"]), None)
    if existing and all(existing.get(k) == v for k, v in body.items()):
        tool_id = existing["id"]  # already exactly as wanted
    elif existing:
        patch = {k: v for k, v in body.items() if k != "type"}
        up = await _request(client, "PATCH", f"/v1/agents/tools/{existing['id']}", api_key, json=patch)
        if up.status_code not in (200, 204):
            logger.warning("[CartesiaAgent] tool update refused (status %s): %s", up.status_code, _why(up, api_key))
            raise CartesiaAgentError("Voice engine service unavailable")
        tool_id = existing["id"]
    else:
        created = await _request(client, "POST", "/v1/agents/tools", api_key, json=body)
        if created.status_code not in (200, 201):
            logger.warning("[CartesiaAgent] tool create refused (status %s): %s", created.status_code, _why(created, api_key))
            raise CartesiaAgentError("Voice engine service unavailable")
        tool_id = created.json()["id"]
    _tool_ids[cache_key] = tool_id
    return tool_id


async def _cheapest_model(client: httpx.AsyncClient, api_key: str) -> Optional[str]:
    resp = await _request(client, "GET", "/v1/agents/models", api_key, params={"limit": 100})
    if resp.status_code != 200:
        return None
    models = resp.json().get("data") or []

    def price(m: Dict[str, Any]) -> float:
        try:
            p = m.get("pricing") or {}
            return float(p.get("input_per_million_tokens", 1e9)) + float(p.get("output_per_million_tokens", 1e9))
        except (TypeError, ValueError):
            return 1e18

    models = [m for m in models if m.get("id")]
    return min(models, key=price)["id"] if models else None


async def ensure_agent(client: httpx.AsyncClient, api_key: str, tool_ids: List[str], language: str = "gu") -> str:
    """The ONE generic agent of this account. A Cartesia account may hold only a few agents (5 on the one we use), so it
    is never created per tool set: an existing gateway agent (even one left by an older version, under its old name) is
    reused and brought up to date instead, and a new one is made only when there is none."""
    model = (os.getenv("CARTESIA_AGENT_MODEL") or DEFAULT_MODEL).strip()
    wanted = sorted(tool_ids)
    cache_key = f"{_digest(api_key)}:{AGENT_NAME}:{_signature(tool_ids, '')}"
    if cache_key in _agent_ids:
        return _agent_ids[cache_key]
    listing = await _request(client, "GET", "/v1/agents", api_key)
    if listing.status_code == 200:
        ours = [a for a in _agent_list(listing)
                if str(a.get("name", "")).startswith(AGENT_NAME) and not a.get("deleted_at")]
        ours.sort(key=lambda a: a.get("name") != AGENT_NAME)  # the exactly named one first
        for found in ours:
            current = await _request(client, "GET", f"/v1/agents/{found['id']}", api_key)
            if current.status_code == 404:
                logger.warning("[CartesiaAgent] listed agent %s cannot be read; skipping it", found["id"])
                continue
            have = []
            if current.status_code == 200:
                have = sorted(t.get("id") for t in ((current.json().get("config") or {}).get("tools") or []) if isinstance(t, dict))
            if found.get("name") != AGENT_NAME or have != wanted:
                patch = {"name": AGENT_NAME, "config": {"tools": [{"id": t} for t in wanted]},
                         "version_description": "Gateway tools updated"}
                up = await _request(client, "PATCH", f"/v1/agents/{found['id']}", api_key, json=patch)
                if up.status_code not in (200, 204):
                    logger.warning("[CartesiaAgent] agent update refused (status %s): %s", up.status_code, _why(up, api_key))
                    continue
            _agent_ids[cache_key] = found["id"]
            return found["id"]

    def body(model_id: str) -> Dict[str, Any]:
        return {
            "name": AGENT_NAME,
            "description": "Gateway agent: prompt, greeting and voice are set per call.",
            "config": {
                "instructions": _PLACEHOLDER_INSTRUCTIONS,
                "initial_message": None,
                "model": {"id": model_id, "temperature": 0.4, "max_output_tokens": 1024},
                "language": {"primary": language},
                "tools": [{"id": t} for t in wanted],
            },
        }

    created = await _request(client, "POST", "/v1/agents", api_key, json=body(model))
    if created.status_code in (400, 404, 422):
        fallback = await _cheapest_model(client, api_key)  # the default model id may not exist on this account
        if fallback and fallback != model:
            created = await _request(client, "POST", "/v1/agents", api_key, json=body(fallback))
    if created.status_code not in (200, 201):
        logger.warning("[CartesiaAgent] agent create refused (status %s): %s", created.status_code, _why(created, api_key))
        if created.status_code == 402:
            logger.error("[CartesiaAgent] the account is at its agent limit and holds no gateway agent to reuse; delete one agent you no longer use in the Cartesia dashboard")
        raise CartesiaAgentError("Voice engine service unavailable")
    agent_id = created.json()["id"]
    await _wait_until_readable(client, api_key, agent_id)
    _agent_ids[cache_key] = agent_id
    return agent_id


# A new agent is not always usable the instant it exists (Cartesia answered "Agent not found" to a session request for an
# agent created a moment before), so it is read back first and the session request is retried for a few seconds.
READ_BACK_DELAYS_S = (0.3, 0.6, 1.0, 1.5)
SESSION_RETRY_DELAYS_S = (0.4, 0.8, 1.5, 2.5)


async def _wait_until_readable(client: httpx.AsyncClient, api_key: str, agent_id: str) -> None:
    for delay in (0.0, *READ_BACK_DELAYS_S):
        if delay:
            await asyncio.sleep(delay)
        resp = await _request(client, "GET", f"/v1/agents/{agent_id}", api_key)
        if resp.status_code == 200:
            return
    logger.warning("[CartesiaAgent] new agent %s is not readable yet; continuing", agent_id)


async def create_session(
    client: httpx.AsyncClient, api_key: str, agent_id: str, overrides: Dict[str, Any]
) -> Dict[str, str]:
    """Returns {"url", "token"} for one call. The token is single use and never logged."""
    resp = None
    for delay in (0.0, *SESSION_RETRY_DELAYS_S):
        if delay:
            await asyncio.sleep(delay)
        resp = await _request(client, "POST", f"/v1/agents/websocket/{agent_id}/sessions", api_key, json={"config_overrides": overrides})
        if resp.status_code != 404:  # 404 right after creating the agent is a delay, not a verdict
            break
    if resp.status_code not in (200, 201):
        logger.warning("[CartesiaAgent] session refused for agent %s (status %s): %s", agent_id, resp.status_code, _why(resp, api_key))
        from app.voice_stack import cartesia_credit_guard as guard

        if guard.looks_like_no_credits(resp.status_code, resp.text):
            guard.mark_agent_exhausted(api_key)  # the next calls use the other engine at once
        await _log_agent_state(client, api_key, agent_id)
        raise SessionRefused(resp.status_code)
    data = resp.json()
    if not data.get("url") or not data.get("token"):
        raise CartesiaAgentError("Voice engine service unavailable")
    return {"url": data["url"], "token": data["token"]}


async def _log_agent_state(client: httpx.AsyncClient, api_key: str, agent_id: str) -> None:
    """What Cartesia says about this agent right now, for the log (ids, names and counts only)."""
    got = await _request(client, "GET", f"/v1/agents/{agent_id}", api_key)
    listing = await _request(client, "GET", "/v1/agents", api_key)
    names = []
    if listing.status_code == 200:
        names = [f"{a.get('id')}:{a.get('name')}{'(deleted)' if a.get('deleted_at') else ''}" for a in _agent_list(listing)][:10]
    logger.warning("[CartesiaAgent] state: get agent=%s; agents on the account: %s", got.status_code, names)


async def warm(api_key: str, functions: List[Dict[str, Any]], language: str = "gu",
               transport: Optional[httpx.AsyncBaseTransport] = None) -> bool:
    """Sets the tools and the generic agent up ahead of time (at the start of a call), so a later switch to the voice
    agent finds them ready and starts at once. Never raises."""
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S, transport=transport) as client:
            tool_ids = [await ensure_tool(client, api_key, f) for f in functions]
            await ensure_agent(client, api_key, tool_ids, language)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("[CartesiaAgent] warm-up failed (%s)", type(exc).__name__)
        return False


async def prepare_call(
    api_key: str, functions: List[Dict[str, Any]], overrides: Dict[str, Any], language: str = "gu",
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> Dict[str, str]:
    """Tools, the generic agent, and a session for this call; returns the WebSocket url and token."""
    async with httpx.AsyncClient(timeout=TIMEOUT_S, transport=transport) as client:
        for attempt in (1, 2):
            tool_ids = [await ensure_tool(client, api_key, f) for f in functions]
            agent_id = await ensure_agent(client, api_key, tool_ids, language)
            try:
                return await create_session(client, api_key, agent_id, overrides)
            except SessionRefused as refused:
                if attempt == 2 or refused.status != 404:
                    raise
                # A remembered agent or tool may have been deleted on Cartesia's side: forget them and start over once.
                logger.warning("[CartesiaAgent] agent %s not found; setting it up again", agent_id)
                reset_caches()
        raise CartesiaAgentError("Voice engine service unavailable")
