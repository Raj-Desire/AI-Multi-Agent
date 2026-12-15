"""Cheap key check: one 1-token chat request (no audio, lowest cost). Returns a neutral status, never the key."""
from typing import Literal

import httpx

from app.providers.sarvam.llm import CHAT_URL, DEFAULT_MODEL

KeyStatus = Literal["valid", "invalid", "no_credits", "unreachable"]


async def check_key(api_key: str, *, transport: httpx.AsyncBaseTransport = None, url: str = CHAT_URL) -> KeyStatus:
    key = (api_key or "").strip()
    if not key:
        return "invalid"
    body = {"model": DEFAULT_MODEL, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 1}
    try:
        async with httpx.AsyncClient(timeout=8.0, transport=transport) as client:
            resp = await client.post(url, headers={"api-subscription-key": key}, json=body)
    except httpx.HTTPError:
        return "unreachable"
    if resp.status_code == 200:
        return "valid"
    if resp.status_code in (401, 403):
        return "invalid"
    if resp.status_code == 402:
        return "no_credits"  # the key works, the account has no balance
    if resp.status_code == 429:
        return "valid"  # rate limited, but the key was accepted
    return "unreachable"
