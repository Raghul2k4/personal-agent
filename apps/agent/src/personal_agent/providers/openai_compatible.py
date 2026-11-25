"""OpenAI-compatible provider, configured for the Kilo AI Gateway.

The gateway exposes an OpenAI-compatible API at ``https://ai-gateway.kilo.ai/api/v1``.
This adapter streams chat-completion deltas and refuses any model whose gateway
metadata does not show zero prompt and completion pricing.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal, InvalidOperation

import httpx
from pydantic import BaseModel, Field

from personal_agent.credentials import get_kilo_key
from personal_agent.providers.base import Message, ProviderError, StreamChunk, ToolCall

BASE_URL_ENV = "OPENAI_BASE_URL"
MODEL_ENV = "AGENT_MODEL"
DEFAULT_BASE_URL = "https://ai-gateway.kilo.ai/api/v1"
DEFAULT_MODEL = "kilo-auto/free"
RATE_LIMIT_RETRIES = 4


class CompletionChunk(BaseModel):
    """Minimal validation of an untrusted upstream SSE payload."""

    choices: list[ChunkChoice] = Field(default_factory=list)


class ChunkChoice(BaseModel):
    delta: ChunkDelta = Field(default_factory=lambda: ChunkDelta())


class ToolCallDelta(BaseModel):
    index: int
    id: str | None = None
    name: str | None = None
    arguments: str | None = None


class ChunkDelta(BaseModel):
    content: str | None = None
    tool_calls: list[ToolCallDelta] = Field(default_factory=list)


CompletionChunk.model_rebuild()
ChunkChoice.model_rebuild()


class FreeModelGuard:
    """Caches gateway model metadata and rejects non-free models."""

    def __init__(self, base_url: str, client: httpx.AsyncClient) -> None:
        self._base_url = base_url
        self._client = client
        self._models: dict[str, dict[str, object]] | None = None

    async def _load(self) -> dict[str, dict[str, object]]:
        if self._models is None:
            try:
                response = await self._client.get(f"{self._base_url}/models")
                response.raise_for_status()
                payload = response.json()
            except (httpx.HTTPError, ValueError) as exc:
                raise ProviderError(f"could not load gateway models: {exc}") from exc
            self._models = {
                str(item["id"]): item for item in payload.get("data", []) if "id" in item
            }
        return self._models

    @staticmethod
    def _is_zero(value: object) -> bool:
        try:
            return Decimal(str(value)) == 0
        except (InvalidOperation, TypeError, ValueError):
            return False

    async def ensure_free(self, model: str) -> None:
        models = await self._load()
        item = models.get(model)
        if item is None:
            raise ProviderError(f"unknown model: {model}")
        pricing = item.get("pricing")
        if not isinstance(pricing, dict):
            raise ProviderError(f"model {model} has no pricing metadata; refusing it")
        if not (self._is_zero(pricing.get("prompt")) and self._is_zero(pricing.get("completion"))):
            raise ProviderError(f"model {model} is not free; refusing it")


class OpenAICompatibleProvider:
    """Streams deltas from any OpenAI-compatible chat-completions endpoint."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._api_key = api_key
        self._provided_client = client

    @asynccontextmanager
    async def _client(self) -> AsyncIterator[httpx.AsyncClient]:
        if self._provided_client is not None:
            yield self._provided_client
            return
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, read=60.0)) as client:
            yield client

    async def stream(
        self,
        messages: list[Message],
        tools: list[dict[str, object]] | None = None,
    ) -> AsyncIterator[StreamChunk]:
        async with self._client() as client:
            await FreeModelGuard(self._base_url, client).ensure_free(self._model)
            # `kilo-auto/free` is a router over whatever free models are currently
            # available. Individual model ids are temporary, so we always retry the
            # router itself rather than switching to a hardcoded model id.
            for attempt in range(RATE_LIMIT_RETRIES):
                try:
                    async for chunk in self._stream_single(
                        client, messages, tools, self._model
                    ):
                        yield chunk
                    return
                except ProviderError as exc:
                    if exc.status_code != 429 or attempt == RATE_LIMIT_RETRIES - 1:
                        if exc.status_code == 429:
                            raise ProviderError(
                                "Free models are temporarily rate-limited. "
                                "Try again shortly, or set AGENT_MODEL to a specific "
                                "free model ID if the router keeps failing.",
                                status_code=429,
                            ) from exc
                        raise
                    await asyncio.sleep(0.5 * (2**attempt))

    async def _stream_single(
        self,
        client: httpx.AsyncClient,
        messages: list[Message],
        tools: list[dict[str, object]] | None,
        model: str,
    ) -> AsyncIterator[StreamChunk]:
        payload: dict[str, object] = {
            "model": model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": True,
        }
        if tools:
            payload["tools"] = tools
        try:
            async with client.stream(
                "POST",
                f"{self._base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            ) as response:
                if response.status_code == 429:
                    raise ProviderError("provider rate-limited", status_code=429)
                if response.status_code != 200:
                    body = await response.aread()
                    raise ProviderError(
                        f"gateway returned {response.status_code}: "
                        f"{body[:200].decode('utf-8', errors='replace')}",
                        status_code=response.status_code,
                    )
                accumulated: dict[int, dict[str, str]] = {}
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line.removeprefix("data:").strip()
                    if not data or data == "[DONE]":
                        break
                    try:
                        chunk = CompletionChunk.model_validate(json.loads(data))
                    except (ValueError, TypeError) as exc:
                        raise ProviderError(f"invalid upstream chunk: {exc}") from exc
                    if not chunk.choices:
                        continue
                    delta = chunk.choices[0].delta
                    if delta.content:
                        yield StreamChunk(text=delta.content)
                    for call in delta.tool_calls:
                        current = accumulated.setdefault(
                            call.index, {"id": "", "name": "", "arguments": ""}
                        )
                        if call.id:
                            current["id"] = call.id
                        if call.name:
                            current["name"] = call.name
                        if call.arguments:
                            current["arguments"] += call.arguments

                if accumulated:
                    yield StreamChunk(
                        tool_calls=tuple(
                            ToolCall(item["id"], item["name"], item["arguments"])
                            for item in accumulated.values()
                            if item["name"]
                        )
                    )
        except httpx.HTTPError as exc:
            raise ProviderError(f"gateway request failed: {exc}") from exc


def create_provider() -> OpenAICompatibleProvider:
    """Build the gateway provider from non-secret config and the OS credential store."""
    api_key = get_kilo_key()
    if not api_key:
        raise ProviderError(
            "Kilo API key not found. Run scripts/set-kilo-key.ps1 to store it "
            "in Windows Credential Manager."
        )
    return OpenAICompatibleProvider(
        base_url=os.environ.get(BASE_URL_ENV, DEFAULT_BASE_URL),
        model=os.environ.get(MODEL_ENV, DEFAULT_MODEL),
        api_key=api_key,
    )
