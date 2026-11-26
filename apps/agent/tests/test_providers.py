"""Provider contract tests: streaming, segmentation, and the free-only guard."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from personal_agent.providers.base import Message, ProviderError
from personal_agent.providers.factory import get_provider
from personal_agent.providers.mock import MockProvider
from personal_agent.providers.openai_compatible import (
    CompletionChunk,
    FreeModelGuard,
    OpenAICompatibleProvider,
    auth_headers,
)


def test_mock_provider_streams_deterministic_parts() -> None:
    async def run() -> list[str]:
        provider = MockProvider()
        return [
            chunk.text
            async for chunk in provider.stream([Message("user", "hello")])
        ]

    assert asyncio.run(run()) == ["echo: ", "hello"]


def test_factory_selects_mock_and_rejects_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_PROVIDER", "mock")
    assert isinstance(get_provider(), MockProvider)

    monkeypatch.setenv("AGENT_PROVIDER", "mystery")
    with pytest.raises(ProviderError, match="unknown provider"):
        get_provider()


def _client(handler: httpx.MockTransport) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=handler)


def test_free_guard_accepts_free_and_rejects_paid() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).endswith("/models")
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "free/model", "pricing": {"prompt": "0", "completion": "0"}},
                    {"id": "paid/model", "pricing": {"prompt": "0.001", "completion": "0.002"}},
                ]
            },
        )

    async def run() -> None:
        async with _client(httpx.MockTransport(handler)) as client:
            guard = FreeModelGuard("https://example.test/v1", client)
            await guard.ensure_free("free/model")
            with pytest.raises(ProviderError, match="not free"):
                await guard.ensure_free("paid/model")
            with pytest.raises(ProviderError, match="unknown model"):
                await guard.ensure_free("missing/model")

    asyncio.run(run())


def test_openai_provider_parses_sse_deltas() -> None:
    chunks = [
        {"choices": [{"delta": {"content": "Hel"}}]},
        {"choices": [{"delta": {"content": "lo"}}]},
    ]
    body = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "kilo-auto/free",
                            "pricing": {"prompt": "0", "completion": "0"},
                        }
                    ]
                },
            )
        assert request.url.path.endswith("/chat/completions")
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    async def run() -> list[str]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(
                "https://example.test/v1", "kilo-auto/free", "test-key", client=client
            )
            return [
                chunk.text
                async for chunk in provider.stream([Message("user", "hi")])
            ]

    assert asyncio.run(run()) == ["Hel", "lo"]


def test_rate_limited_router_is_retried() -> None:
    attempts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "kilo-auto/free",
                            "pricing": {"prompt": "0", "completion": "0"},
                        }
                    ]
                },
            )
        used_model = json.loads(request.content)["model"]
        attempts.append(used_model)
        if len(attempts) == 1:
            return httpx.Response(429, json={"error": {"message": "rate limited"}})
        body = "data: {\"choices\":[{\"delta\":{\"content\":\"retry-ok\"}}]}\n\ndata: [DONE]\n\n"
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    async def run() -> list[str]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(
                "https://example.test/v1", "kilo-auto/free", "test-key", client=client
            )
            return [
                chunk.text
                async for chunk in provider.stream([Message("user", "hi")])
            ]

    assert asyncio.run(run()) == ["retry-ok"]
    assert attempts == ["kilo-auto/free", "kilo-auto/free"]


def test_chunk_validation_rejects_malformed_payload() -> None:
    with pytest.raises(ValueError):
        CompletionChunk.model_validate({"choices": [{"delta": {"content": 42}}]})


def test_auth_headers_match_key_shape() -> None:
    # Kilo's gateway rejects a JWT sent as a Bearer token, so the header must
    # follow the credential type.
    assert auth_headers("eyJhbGciOi.payload.sig") == {"x-api-key": "eyJhbGciOi.payload.sig"}
    assert auth_headers("sk-classic-key") == {"Authorization": "Bearer sk-classic-key"}
    assert auth_headers("  sk-padded  ") == {"Authorization": "Bearer sk-padded"}


def test_provider_parses_nested_tool_calls() -> None:
    """The gateway nests name/arguments under `function`; flat-only parsing
    silently dropped every tool call."""
    chunks = [
        {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call-1",
                                "type": "function",
                                "function": {"name": "launch_application", "arguments": ""},
                            }
                        ]
                    }
                }
            ]
        },
        {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {"index": 0, "function": {"arguments": "{\"app\":"}}
                        ]
                    }
                }
            ]
        },
        {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [{"index": 0, "function": {"arguments": "\"calc\"}"}}]
                    },
                    "finish_reason": "tool_calls",
                }
            ]
        },
    ]
    body = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "kilo-auto/free",
                            "pricing": {"prompt": "0", "completion": "0"},
                        }
                    ]
                },
            )
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    async def run() -> list[object]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(
                "https://example.test/v1", "kilo-auto/free", "test-key", client=client
            )
            return [chunk async for chunk in provider.stream([Message("user", "open calc")])]

    chunks_out = asyncio.run(run())
    calls = [call for chunk in chunks_out for call in chunk.tool_calls]
    assert len(calls) == 1
    assert calls[0].name == "launch_application"
    assert calls[0].arguments == '{"app":"calc"}'
