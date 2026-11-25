"""Slice 1 tests: contract shape, authentication, and loopback enforcement."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from personal_agent.api.app import create_app
from personal_agent.api.config import (
    TOKEN_ENV,
    ConfigurationError,
    get_bind_host,
    get_bind_port,
    token_matches,
)
from personal_agent.api.schemas import ChatRequest, ChatResponse

TOKEN = "test-session-token"


@pytest.fixture(autouse=True)
def session_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(TOKEN_ENV, TOKEN)
    # Tests exercise the contract with a deterministic provider; the real
    # gateway provider is covered in test_providers.py.
    monkeypatch.setenv("AGENT_PROVIDER", "mock")


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


def test_chat_echoes_with_camel_case_contract(client: TestClient) -> None:
    response = client.post(
        "/chat",
        headers={"Authorization": f"Bearer {TOKEN}"},
        json={"message": "hello", "conversationId": "conv-1"},
    )

    assert response.status_code == 200
    body = response.json()
    assert ChatResponse.model_validate(body) == ChatResponse(
        reply="echo: hello", conversation_id="conv-1"
    )
    assert set(body) == {"reply", "conversationId"}


def test_chat_uses_default_conversation(client: TestClient) -> None:
    response = client.post(
        "/chat",
        headers={"Authorization": f"Bearer {TOKEN}"},
        json={"message": "hi"},
    )

    assert response.status_code == 200
    assert response.json()["conversationId"] == "default"


def test_chat_rejects_missing_token(client: TestClient) -> None:
    response = client.post("/chat", json={"message": "hello"})

    assert response.status_code == 401


def test_chat_rejects_wrong_token(client: TestClient) -> None:
    response = client.post(
        "/chat",
        headers={"Authorization": "Bearer wrong-token"},
        json={"message": "hello"},
    )

    assert response.status_code == 401


def test_chat_rejects_empty_message(client: TestClient) -> None:
    response = client.post(
        "/chat",
        headers={"Authorization": f"Bearer {TOKEN}"},
        json={"message": ""},
    )

    assert response.status_code == 422


def test_health_is_public(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_stream_emits_typed_sse_frames(client: TestClient) -> None:
    with client.stream(
        "POST",
        "/chat/stream",
        headers={"Authorization": f"Bearer {TOKEN}"},
        json={"message": "hello", "conversationId": "conv-1"},
    ) as response:
        frames = [
            json.loads(line.removeprefix("data:"))
            for line in response.iter_lines()
            if line.startswith("data:")
        ]

    assert [frame["type"] for frame in frames] == ["start", "delta", "delta", "done"]
    assert frames[2]["text"] == "hello"
    assert frames[-1]["conversationId"] == "conv-1"


def test_request_model_mirrors_contract() -> None:
    request = ChatRequest(message="hello", conversation_id="conv-1")
    assert request.message == "hello"
    assert request.conversation_id == "conv-1"


def test_token_matches_uses_constant_time_comparison() -> None:
    assert token_matches(TOKEN) is True
    assert token_matches("wrong") is False
    assert token_matches(None) is False


def test_bind_host_is_loopback_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_HOST", "127.0.0.1")
    assert get_bind_host() == "127.0.0.1"

    monkeypatch.setenv("AGENT_HOST", "0.0.0.0")
    with pytest.raises(ConfigurationError):
        get_bind_host()


def test_bind_port_is_validated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_PORT", "8787")
    assert get_bind_port() == 8787

    monkeypatch.setenv("AGENT_PORT", "not-a-number")
    with pytest.raises(ConfigurationError):
        get_bind_port()
