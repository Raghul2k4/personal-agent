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
RATE_LIMIT_RETRIES = 6


async def _rate_limit_sleep(attempt: int) -> None:
    """Exponential backoff between gateway 429 retries: 2s, 4s, 8s, 16s, 16s.

    The free router is shared and rate-limits in per-minute windows; the old
    0.5s/1s/2s waits exhausted retries long before a window reset, which the
    Golden Jobs run proved (two jobs died on 429s mid-flight).
    """
    await asyncio.sleep(min(2 ** (attempt + 1), 16))


def auth_headers(api_key: str) -> dict[str, str]:
    """Return the auth header the Kilo gateway accepts for this key shape.

    Kilo issues two credential types:

    * classic API keys (``sk-...``) authenticate with ``Authorization: Bearer``;
    * signed-in web/session JWTs (``eyJ...``) authenticate with ``x-api-key``.

    Sending a JWT as a Bearer token is rejected with ``401 INVALID_TOKEN`` even
    though the same token works as ``x-api-key``, so the header must match the
    key shape. Sending both headers also fails: the gateway prefers the Bearer
    value and rejects the request.
    """
    key = api_key.strip()
    if key.startswith("eyJ"):
        return {"x-api-key": key}
    return {"Authorization": f"Bearer {key}"}


class CompletionChunk(BaseModel):
    """Minimal validation of an untrusted upstream SSE payload."""

    choices: list[ChunkChoice] = Field(default_factory=list)


class ChunkChoice(BaseModel):
    delta: ChunkDelta = Field(default_factory=lambda: ChunkDelta())


class ToolCallFunction(BaseModel):
    """OpenAI nests tool-call details under ``function``."""

    name: str | None = None
    arguments: str | None = None


class ToolCallDelta(BaseModel):
    index: int = 0
    id: str | None = None
    type: str | None = None
    function: ToolCallFunction = Field(default_factory=ToolCallFunction)
    # Some compatible gateways emit flat name/arguments instead of `function`.
    name: str | None = None
    arguments: str | None = None

    @property
    def resolved_name(self) -> str | None:
        return self.function.name or self.name

    @property
    def resolved_arguments(self) -> str | None:
        return self.function.arguments or self.arguments


class ChunkDelta(BaseModel):
    content: str | None = None
    # OpenRouter-style gateways stream internal reasoning as `reasoning`;
    # several OpenAI-compatible servers call the same text `reasoning_content`.
    reasoning: str | None = None
    reasoning_content: str | None = None
    tool_calls: list[ToolCallDelta] = Field(default_factory=list)


CompletionChunk.model_rebuild()
ChunkChoice.model_rebuild()


class FreeModelGuard:
    """Caches gateway model metadata and rejects non-free models."""

    def __init__(
        self,
        base_url: str,
        client: httpx.AsyncClient,
        headers: dict[str, str] | None = None,
    ) -> None:
        self._base_url = base_url
        self._client = client
        self._headers = headers or {}
        self._models: dict[str, dict[str, object]] | None = None

    async def _load(self) -> dict[str, dict[str, object]]:
        if self._models is None:
            try:
                response = await self._client.get(
                    f"{self._base_url}/models", headers=self._headers
                )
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


def _serialize_message(message: Message) -> dict[str, object]:
    item: dict[str, object] = {"role": message.role, "content": message.content}
    if message.tool_call_id:
        item["tool_call_id"] = message.tool_call_id
    if message.name:
        item["name"] = message.name
    if message.tool_calls:
        item["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": call.arguments},
            }
            for call in message.tool_calls
        ]
    return item


class OpenAICompatibleProvider:
    """Streams deltas from any OpenAI-compatible chat-completions endpoint."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str,
        client: httpx.AsyncClient | None = None,
        allow_paid: bool = False,
        local: bool = False,
        reasoning_effort: str = "",
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._api_key = api_key
        self._provided_client = client
        self._allow_paid = allow_paid
        self._local = local
        self._reasoning_effort = (
            reasoning_effort if reasoning_effort in {"low", "medium", "high"} else ""
        )

    @asynccontextmanager
    async def _client(self) -> AsyncIterator[httpx.AsyncClient]:
        if self._provided_client is not None:
            yield self._provided_client
            return
        # A cold local model can take tens of seconds to load into memory.
        timeout = (
            httpx.Timeout(600.0, read=600.0)
            if self._local
            else httpx.Timeout(60.0, read=60.0)
        )
        async with httpx.AsyncClient(timeout=timeout) as client:
            yield client

    async def stream(
        self,
        messages: list[Message],
        tools: list[dict[str, object]] | None = None,
    ) -> AsyncIterator[StreamChunk]:
        async with self._client() as client:
            if not self._allow_paid:
                await FreeModelGuard(
                    self._base_url, client, auth_headers(self._api_key)
                ).ensure_free(self._model)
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
                    await _rate_limit_sleep(attempt)

    async def _stream_single(
        self,
        client: httpx.AsyncClient,
        messages: list[Message],
        tools: list[dict[str, object]] | None,
        model: str,
    ) -> AsyncIterator[StreamChunk]:
        payload: dict[str, object] = {
            "model": model,
            "messages": [_serialize_message(m) for m in messages],
            "stream": True,
        }
        if tools:
            payload["tools"] = tools
        # Local OpenAI-compatible servers (Ollama/LM Studio) do not implement
        # the gateway's reasoning hint, so only cloud requests carry it.
        if self._reasoning_effort and not self._local:
            payload["reasoning"] = {"effort": self._reasoning_effort}
        try:
            async with client.stream(
                "POST",
                f"{self._base_url}/chat/completions",
                headers={
                    **auth_headers(self._api_key),
                    "Content-Type": "application/json",
                },
                json=payload,
            ) as response:
                if response.status_code == 429:
                    raise ProviderError("provider rate-limited", status_code=429)
                if response.status_code != 200:
                    body = await response.aread()
                    detail = body[:200].decode("utf-8", errors="replace")
                    if response.status_code == 404 and self._local:
                        raise ProviderError(
                            f"Local model {self._model!r} was not found at "
                            f"{self._base_url}. Open Settings → Local models → "
                            "Library to download it, or choose an installed model.",
                            status_code=404,
                        )
                    if response.status_code in {401, 403}:
                        raise ProviderError(
                            "The Kilo gateway rejected the stored credential "
                            f"({response.status_code}). Save a valid key with "
                            "scripts/set-kilo-key.ps1, then restart the agent. "
                            f"Gateway said: {detail}",
                            status_code=response.status_code,
                        )
                    raise ProviderError(
                        f"gateway returned {response.status_code}: {detail}",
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
                    reasoning = delta.reasoning or delta.reasoning_content
                    if reasoning:
                        yield StreamChunk(reasoning=reasoning)
                    if delta.content:
                        yield StreamChunk(text=delta.content)
                    for call in delta.tool_calls:
                        current = accumulated.setdefault(
                            call.index, {"id": "", "name": "", "arguments": ""}
                        )
                        if call.id:
                            current["id"] = call.id
                        name = call.resolved_name
                        if name:
                            current["name"] = name
                        arguments = call.resolved_arguments
                        if arguments:
                            current["arguments"] += arguments

                if accumulated:
                    yield StreamChunk(
                        tool_calls=tuple(
                            ToolCall(item["id"], item["name"], item["arguments"])
                            for item in accumulated.values()
                            if item["name"]
                        )
                    )
        except httpx.HTTPError as exc:
            if self._local:
                raise ProviderError(
                    f"Local model {self._model!r} did not answer at "
                    f"{self._base_url}: {exc}. Nothing is listening there or "
                    "the model is still loading — start the local server for "
                    "this endpoint (Settings → Local models), or switch "
                    "Access to Cloud/Hybrid there if you did not mean to use "
                    "a local model.",
                    status_code=503,
                ) from exc
            raise ProviderError(f"gateway request failed: {exc}") from exc


def create_provider(
    model: str | None = None,
    allow_paid: bool = False,
    reasoning_effort: str = "",
) -> OpenAICompatibleProvider:
    """Build the gateway provider from non-secret config and the OS credential store."""
    api_key = get_kilo_key()
    if not api_key:
        raise ProviderError(
            "Kilo API key not found. Add it in Settings in the desktop app, "
            "or run scripts/set-kilo-key.ps1."
        )
    return OpenAICompatibleProvider(
        base_url=os.environ.get(BASE_URL_ENV, DEFAULT_BASE_URL),
        model=model or os.environ.get(MODEL_ENV, DEFAULT_MODEL),
        api_key=api_key,
        allow_paid=allow_paid,
        reasoning_effort=reasoning_effort,
    )
