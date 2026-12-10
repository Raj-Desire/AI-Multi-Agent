"""Authentication for live-event WebSockets (call telemetry, campaign streams).

Browsers cannot set headers on a WebSocket, so the client sends {"type": "auth", "token": "<access token>"} as its first
message. The token is verified exactly like a REST bearer token, and the caller must belong to the organization that owns
the stream.
"""
import asyncio
import json
import logging
from typing import Any, Awaitable, Callable, Dict, Optional

from fastapi import WebSocket

logger = logging.getLogger(__name__)

AUTH_TIMEOUT_SECONDS = 5.0
MAX_AUTH_MESSAGE_BYTES = 8192
MAX_STREAMS_PER_USER = 20
_open_streams: Dict[str, int] = {}


def _origin_allowed(websocket: WebSocket) -> bool:
    import os
    allowed = [o.strip().rstrip("/") for o in (os.getenv("ALLOWED_ORIGINS") or "").split(",") if o.strip()]
    origin = (websocket.headers.get("origin") or "").rstrip("/")
    return not allowed or not origin or origin in allowed


async def authenticate_socket(websocket: WebSocket) -> Optional[Dict[str, Any]]:
    """Accepts the socket, reads the auth message and returns the verified user, or closes the socket and returns None."""
    from app.core.dependencies import authenticate_token
    await websocket.accept()
    if not _origin_allowed(websocket):
        await websocket.close(code=1008)
        return None
    try:
        raw = await asyncio.wait_for(websocket.receive_text(), timeout=AUTH_TIMEOUT_SECONDS)
        if len(raw) > MAX_AUTH_MESSAGE_BYTES:
            raise ValueError("auth message too large")
        msg = json.loads(raw)
        if msg.get("type") != "auth":
            raise ValueError("first message must be auth")
        return await authenticate_token(msg.get("token"))
    except Exception:
        try:
            await websocket.send_json({"type": "error", "message": "Authentication required", "fatal": True})
            await websocket.close(code=1008)
        except Exception:
            pass
        return None


def stream_slot(user_id: str) -> bool:
    """Caps concurrent live streams per user. Pair every True with release_stream_slot."""
    if _open_streams.get(user_id, 0) >= MAX_STREAMS_PER_USER:
        return False
    _open_streams[user_id] = _open_streams.get(user_id, 0) + 1
    return True


def release_stream_slot(user_id: str) -> None:
    n = _open_streams.get(user_id, 0) - 1
    if n > 0:
        _open_streams[user_id] = n
    else:
        _open_streams.pop(user_id, None)


async def telemetry_topic_allowed(topic: str, user: Dict[str, Any]) -> bool:
    """`org_<id>` topics belong to that organization; any other topic is a call session id owned by one organization."""
    if user.get("role") == "superadmin":
        return True
    org_id = user.get("organization_id") or user.get("id")
    if topic.startswith("org_"):
        return topic == f"org_{org_id}"
    from app.voice.session import active_sessions
    session = active_sessions.get(topic)
    if session:
        return session.organization_id == org_id
    from app.repositories.call_repository import CallRepository
    call = await CallRepository().get_by_id(topic)
    return bool(call and call.organization_id == org_id)
