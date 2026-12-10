"""Keeps the platform's Cartesia voice agent ready, and switches every call over before the speech credits run out.

Every minute it:
  1. reads the platform key's balance (Cartesia /balance, using CARTESIA_ADMIN_KEY when set) and stores it in
     cartesia_credit_guard, so every organization that uses this key sees "credits left = N". Below the switch threshold
     (500) the existing rule in client_factory sends their calls to the voice agent from the first word;
  2. prepares ("pre-builds") the voice agent's tools and agent on Cartesia, so the switch needs no set-up during a call.

An organization with its own Cartesia key cannot be read this way (the balance needs that account's admin key), so it
relies on the refusal-based flag in the same guard.
"""

import asyncio
import logging
import os
from typing import Any, Dict, List, Optional

import httpx

from app.models.voice_credentials import CARTESIA_CREDIT_SWITCH_THRESHOLD
from app.providers.cartesia import agent_api
from app.voice_stack import cartesia_credit_guard as guard

logger = logging.getLogger(__name__)

BALANCE_URL = "https://api.cartesia.ai/balance"
BALANCE_VERSION = "2025-04-16"
INTERVAL_S = 60.0


async def fetch_balance(balance_key: str, transport: Optional[httpx.AsyncBaseTransport] = None) -> Optional[Dict[str, Any]]:
    """{"credits": int|None, "agent_cents": int|None} or None when it cannot be read."""
    if not balance_key:
        return None
    try:
        async with httpx.AsyncClient(timeout=5.0, transport=transport) as client:
            resp = await client.get(BALANCE_URL, headers={"Authorization": f"Bearer {balance_key}", "Cartesia-Version": BALANCE_VERSION})
    except Exception as exc:  # noqa: BLE001
        logger.warning("[CartesiaMonitor] balance check failed (%s)", type(exc).__name__)
        return None
    if resp.status_code != 200:
        logger.warning("[CartesiaMonitor] balance not readable (status %s); an admin key is needed", resp.status_code)
        return None
    data = resp.json()
    credits = data.get("remaining_credits")
    cents = data.get("remaining_agent_cents")
    return {"credits": int(credits) if credits is not None else None, "agent_cents": int(cents) if cents is not None else None}


async def run_once(
    platform_key: str, balance_key: str, transport: Optional[httpx.AsyncBaseTransport] = None, prebuild: bool = True,
    api_transport: Optional[httpx.AsyncBaseTransport] = None,
) -> Optional[int]:
    """One check. Returns the remaining speech credits it recorded (None when unknown)."""
    if not platform_key:
        return None
    balance = await fetch_balance(balance_key or platform_key, transport)
    remaining: Optional[int] = None
    if balance is not None and balance["credits"] is not None:
        remaining = balance["credits"]
        agent_usable = balance["agent_cents"] is None or balance["agent_cents"] > 0
        guard.set_balance(platform_key, remaining, agent_usable)
        if remaining < CARTESIA_CREDIT_SWITCH_THRESHOLD:
            if agent_usable:
                logger.warning("[CartesiaMonitor] speech credits low (%s): calls now use the voice agent", remaining)
            else:
                logger.error("[CartesiaMonitor] speech credits low (%s) and the voice agent balance is empty too", remaining)
    if prebuild:
        await agent_api.warm(platform_key, agent_api.all_functions(), "gu", transport=api_transport)
    return remaining


async def run_forever(interval_s: float = INTERVAL_S) -> None:
    from app.voice_stack.resolver import platform_keys  # the resolver is the only reader of the voice keys

    platform_key = platform_keys()[1]
    balance_key = (os.getenv("CARTESIA_ADMIN_KEY") or "").strip() or platform_key
    if os.getenv("PYTEST_CURRENT_TEST"):
        return  # tests never reach the real account
    if not platform_key:
        logger.info("[CartesiaMonitor] no platform Cartesia key; monitor not started")
        return
    logger.info("[CartesiaMonitor] started (every %.0fs)", interval_s)
    while True:
        try:
            await run_once(platform_key, balance_key)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("[CartesiaMonitor] check failed (%s)", type(exc).__name__)
        await asyncio.sleep(interval_s)
