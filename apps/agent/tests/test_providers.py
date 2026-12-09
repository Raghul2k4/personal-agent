"""Provider contract tests: streaming, segmentation, and the free-only guard."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from personal_agent.providers.base import Message, ProviderError, StreamChunk
from personal_agent.providers.factory import FallbackProvider, get_provider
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


def test_hybrid_uses_runtime_per_workload(monkeypatch: pytest.MonkeyPatch) -> None:
    import personal_agent.providers.factory as factory
    from personal_agent.preferences import LocalModelSettings

    monkeypatch.delenv("AGENT_PROVIDER", raising=False)
    monkeypatch.setattr(
        "personal_agent.preferences.get_local_model",
        lambda: LocalModelSettings(
            enabled=True,
            mode="hybrid",
            workloads={
                "conversation": "local",
                "planning": "cloud",
                "coding": "local",
                "vision": "cloud",
            },
        ),
    )
    local, cloud = object(), object()
    monkeypatch.setattr(factory, "create_local_provider", lambda **kw: local)
    monkeypatch.setattr(factory, "create_provider", lambda **kw: cloud)
    assert get_provider(workload="coding") is local
    assert get_provider(workload="planning") is cloud
    assert factory.get_runtime("vision") == "cloud"


def test_fallback_provider_announces_the_switch() -> None:
    class Failing:
        async def stream(self, messages: object, tools: object = None) -> object:
            raise ProviderError("local unavailable")
            yield  # pragma: no cover - makes this an async generator

    class Working:
        async def stream(self, messages: object, tools: object = None) -> object:
            yield StreamChunk(text="ok")

    notices: list[tuple[str, str, str]] = []
    provider = FallbackProvider(
        Failing(), Working(), "local", "cloud", lambda a, b, r: notices.append((a, b, r))
    )

    async def run() -> list[str]:
        return [chunk.text async for chunk in provider.stream([])]  # type: ignore[arg-type]

    assert asyncio.run(run()) == ["ok"]
    assert notices and notices[0][:2] == ("local", "cloud")


def test_local_mode_never_sends_cloud_routing_id(monkeypatch: pytest.MonkeyPatch) -> None:
    from personal_agent.preferences import LocalModelSettings

    monkeypatch.delenv("AGENT_PROVIDER", raising=False)
    monkeypatch.setattr(
        "personal_agent.preferences.get_local_model",
        lambda: LocalModelSettings(
            enabled=True,
            mode="local",
            base_url="http://127.0.0.1:11434/v1",
            conversation="llama3.2",
        ),
    )
    monkeypatch.setattr(
        "personal_agent.local_models.installed_models",
        lambda: ["llama3.2:latest"],
    )
    provider = get_provider(model="reflection/beam-free", workload="conversation")
    assert provider._model == "llama3.2:latest"  # type: ignore[attr-defined]
    assert provider._base_url == "http://127.0.0.1:11434/v1"  # type: ignore[attr-defined]


def test_local_404_names_the_missing_local_model() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404, json={"error": {"message": "model 'gone:tag' not found"}}
        )

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(
                "http://127.0.0.1:11434/v1",
                "gone:tag",
                "local",
                client=client,
                allow_paid=True,
                local=True,
            )
            with pytest.raises(ProviderError, match="Local model.*Library"):
                [chunk async for chunk in provider.stream([Message("user", "hi")])]

    asyncio.run(run())


def test_local_unreachable_names_endpoint_and_cloud_escape() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(
                "http://127.0.0.1:8000/v1",
                "qwen2.5:1.5b",
                "local",
                client=client,
                allow_paid=True,
                local=True,
            )
            with pytest.raises(ProviderError) as caught:
                [chunk async for chunk in provider.stream([Message("user", "hi")])]
            message = str(caught.value)
            assert "127.0.0.1:8000" in message
            assert "Settings" in message
            assert "Cloud" in message

    asyncio.run(run())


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


def test_reasoning_deltas_are_parsed_and_hint_is_sent() -> None:
    payloads: list[dict[str, object]] = []
    chunks = [
        {"choices": [{"delta": {"reasoning": "Think "}}]},
        {"choices": [{"delta": {"reasoning_content": "hard."}}]},
        {"choices": [{"delta": {"content": "42"}}]},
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
        payloads.append(json.loads(request.content))
        return httpx.Response(
            200, text=body, headers={"content-type": "text/event-stream"}
        )

    async def run() -> list[tuple[str, str]]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(
                "https://example.test/v1",
                "kilo-auto/free",
                "test-key",
                client=client,
                reasoning_effort="medium",
            )
            return [
                (chunk.reasoning, chunk.text)
                async for chunk in provider.stream([Message("user", "hi")])
            ]

    assert asyncio.run(run()) == [("Think ", ""), ("hard.", ""), ("", "42")]
    assert payloads and payloads[0]["reasoning"] == {"effort": "medium"}


def test_local_requests_never_carry_the_reasoning_hint() -> None:
    payloads: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        return httpx.Response(
            200,
            text='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n',
            headers={"content-type": "text/event-stream"},
        )

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(
                "http://127.0.0.1:11434/v1",
                "qwen2.5:1.5b",
                "local",
                client=client,
                allow_paid=True,
                local=True,
                reasoning_effort="high",
            )
            [chunk async for chunk in provider.stream([Message("user", "hi")])]

    asyncio.run(run())
    assert payloads and "reasoning" not in payloads[0]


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


def test_persistent_rate_limit_exhausts_backoff_then_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[int] = []
    sleeps: list[int] = []

    async def instant_sleep(attempt: int) -> None:
        sleeps.append(attempt)

    monkeypatch.setattr(
        "personal_agent.providers.openai_compatible._rate_limit_sleep", instant_sleep
    )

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
        calls.append(1)
        return httpx.Response(429, json={"error": {"message": "rate limited"}})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(
                "https://example.test/v1", "kilo-auto/free", "test-key", client=client
            )
            with pytest.raises(ProviderError) as caught:
                [chunk async for chunk in provider.stream([Message("user", "hi")])]
            assert caught.value.status_code == 429
            assert "rate-limited" in str(caught.value)

    asyncio.run(run())
    from personal_agent.providers.openai_compatible import RATE_LIMIT_RETRIES

    assert len(calls) == RATE_LIMIT_RETRIES
    assert sleeps == list(range(RATE_LIMIT_RETRIES - 1))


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
