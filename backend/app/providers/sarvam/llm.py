"""Streaming chat completions with function calling (same events as AzureChatStream: TextDelta, ToolCall, Finished)."""
import asyncio
import json
import logging
from typing import AsyncIterator, Dict, List, Optional, Union

import httpx

from app.providers.pipeline.llm import (
    Finished,
    LlmTimeout,
    LlmUnavailable,
    TextDelta,
    ToolCall,
    _READ_TIMEOUT_S,
)

logger = logging.getLogger(__name__)

CHAT_URL = "https://api.sarvam.ai/v2/chat/completions"
DEFAULT_MODEL = "sarvam-105b-conversations"


class SarvamChatStream:
    def __init__(
        self,
        api_key: str,
        *,
        model: str = DEFAULT_MODEL,
        url: str = CHAT_URL,
        timeout_s: float = 8.0,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ):
        self._api_key = api_key.strip()
        self._model = model
        self._url = url
        self._timeout_s = timeout_s
        self._transport = transport
        self._client: Optional[httpx.AsyncClient] = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(
                    connect=self._timeout_s, read=_READ_TIMEOUT_S, write=self._timeout_s, pool=self._timeout_s
                ),
                transport=self._transport,
                limits=httpx.Limits(max_keepalive_connections=2, keepalive_expiry=60.0),
            )
        return self._client

    async def warm(self, messages: Optional[List[dict]] = None, tools: Optional[List[dict]] = None) -> None:
        """Opens the connection (and primes the prompt cache when a prompt is given). Never raises."""
        try:
            if messages:
                async for _ in self.stream(messages, tools or [], temperature=0.0, max_tokens=1):
                    pass
        except Exception:  # noqa: BLE001
            pass

    async def aclose(self) -> None:
        client, self._client = self._client, None
        if client is not None and not client.is_closed:
            try:
                await client.aclose()
            except Exception:  # noqa: BLE001
                pass

    async def stream(
        self,
        messages: List[dict],
        tools: List[dict],
        *,
        temperature: float,
        max_tokens: int,
    ) -> AsyncIterator[Union[TextDelta, ToolCall, Finished]]:
        body: dict = {
            "model": self._model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        if self._model == "sarvam-105b":
            body["reasoning_effort"] = None  # reasoning off: a voice turn cannot wait for it
        if tools:
            body["tools"] = tools

        client = self._get_client()
        calls: Dict[int, dict] = {}
        usage: dict = {}
        got_token = False

        deadline = asyncio.timeout(self._timeout_s)  # request start -> first token
        try:
            async with deadline:
                async with client.stream(
                    "POST", self._url, headers={"api-subscription-key": self._api_key}, json=body
                ) as resp:
                    if resp.status_code >= 400:
                        logger.warning("Language model request failed: status %s", resp.status_code)
                        raise LlmUnavailable(f"Language model unavailable (status {resp.status_code})", resp.status_code)
                    async for line in resp.aiter_lines():
                        line = line.strip()
                        if not line.startswith("data:"):
                            continue
                        payload = line[5:].strip()
                        if payload == "[DONE]":
                            break
                        try:
                            data = json.loads(payload)
                        except ValueError:
                            continue
                        if not isinstance(data, dict):
                            continue
                        if data.get("usage"):
                            usage = data["usage"]
                        for choice in data.get("choices") or []:
                            delta = choice.get("delta") or {}
                            text = delta.get("content")  # reasoning_content is never spoken
                            if text:
                                if not got_token:
                                    got_token = True
                                    deadline.reschedule(None)
                                yield TextDelta(text)
                            for tc in delta.get("tool_calls") or []:
                                if not got_token:
                                    got_token = True
                                    deadline.reschedule(None)
                                slot = calls.setdefault(tc.get("index", 0), {"id": "", "name": "", "args": ""})
                                if tc.get("id"):
                                    slot["id"] = tc["id"]
                                fn = tc.get("function") or {}
                                if fn.get("name"):
                                    slot["name"] = fn["name"]
                                if fn.get("arguments"):
                                    slot["args"] += fn["arguments"]
        except TimeoutError:
            raise LlmTimeout("Language model gave no response in time")
        except httpx.TimeoutException:
            raise LlmTimeout("Language model gave no response in time")
        except httpx.HTTPError:
            logger.warning("Language model connection error")
            raise LlmUnavailable("Language model unavailable")

        if not got_token and not calls and not usage:
            logger.warning("Language model returned an empty response")
            raise LlmUnavailable("Language model unavailable")
        for idx in sorted(calls):
            c = calls[idx]
            yield ToolCall(c["id"], c["name"], c["args"])
        details = usage.get("prompt_tokens_details") or {}
        yield Finished(
            int(usage.get("prompt_tokens") or 0),
            int(usage.get("completion_tokens") or 0),
            int(details.get("cached_tokens") or 0),
        )
