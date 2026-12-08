"""Bridge tests: contract shape, authentication, streaming, and persistence."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from personal_agent.api.app import _friendly_title, create_app
from personal_agent.api.config import (
    TOKEN_ENV,
    ConfigurationError,
    get_bind_host,
    get_bind_port,
    token_matches,
)
from personal_agent.api.schemas import ChatRequest, ChatResponse
from personal_agent.api.streaming import _approval_reason, _wants_action, derive_plan
from personal_agent.providers.base import StreamChunk, ToolCall

TOKEN = "test-session-token"


def _auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def _seed_conversation(client: TestClient) -> str:
    response = client.post("/chat", headers=_auth(), json={"message": "seed"})
    return response.json()["conversationId"]


@pytest.fixture(autouse=True)
def session_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(TOKEN_ENV, TOKEN)
    # Tests exercise the contract with a deterministic provider; the real
    # gateway provider is covered in test_providers.py.
    monkeypatch.setenv("AGENT_PROVIDER", "mock")


@pytest.fixture(autouse=True)
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "agent.db"))
    monkeypatch.setenv("AGENT_MEMORY_DIR", str(tmp_path / "memory"))


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


def test_chat_echoes_with_camel_case_contract(client: TestClient) -> None:
    conversation_id = _seed_conversation(client)
    response = client.post(
        "/chat",
        headers=_auth(),
        json={"message": "hello", "conversationId": conversation_id},
    )

    assert response.status_code == 200
    body = response.json()
    assert ChatResponse.model_validate(body) == ChatResponse(
        reply="echo: hello", conversation_id=conversation_id
    )
    assert set(body) == {"reply", "conversationId"}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Use ui_automation with action click on button", "Automation task"),
        ("launch notepad", "Notepad"),
        ("Read C:\\Users\\Raven\\Downloads\\pa-demo.csv and tell me the rows", "Pa-demo.csv"),
        ("   ", "New conversation"),
        (
            "my project codename is velvet and we should keep it that way",
            "My project codename is velvet and we should…",
        ),
    ],
)
def test_friendly_conversation_title(raw: str, expected: str) -> None:
    assert _friendly_title(raw) == expected


def test_fast_mode_is_accepted(client: TestClient) -> None:
    response = client.post(
        "/chat", headers=_auth(), json={"message": "hello", "fast": True}
    )
    assert response.status_code == 200
    assert response.json()["reply"]


def test_companion_settings_endpoint(client: TestClient) -> None:
    current = client.get("/settings/companion", headers=_auth()).json()
    assert current["checkinsEnabled"] is False
    updated = client.put(
        "/settings/companion",
        headers=_auth(),
        json={**current, "checkinsEnabled": True, "checkinMinutes": 30},
    )
    assert updated.status_code == 200
    assert updated.json()["checkinsEnabled"] is True
    assert updated.json()["checkinMinutes"] == 30
    assert updated.json()["presenceEnabled"] is False
    assert updated.json()["sass"] == "playful"
    assert updated.json()["presencePreset"] == "blob"


def test_seamless_plan_and_approval_reason_are_readable() -> None:
    assert derive_plan("Check my calendar then draft a summary") == [
        "Check my calendar",
        "Draft a summary",
    ]
    reason = _approval_reason(
        "desktop_input", "execute", {"action": "type", "window": "Notepad"}, "sensitive"
    )
    assert "desktop input" in reason
    assert "Notepad" in reason
    assert "sensitive-risk" in reason


def test_chat_creates_a_conversation_when_none_is_given(client: TestClient) -> None:
    response = client.post("/chat", headers=_auth(), json={"message": "hi"})

    assert response.status_code == 200
    assert response.json()["conversationId"]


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
    health = client.get("/health").json()
    assert health["status"] == "ok"
    assert health["model"]
    assert health["provider"]


def test_available_models_keeps_free_models_in_the_picker(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Beam sits far down the gateway list; truncation must not hide it."""

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            models = [
                {
                    "id": f"paid/model-{index}",
                    "name": f"Paid {index}",
                    "pricing": {"prompt": "0.001", "completion": "0.002"},
                }
                for index in range(250)
            ]
            models.append(
                {
                    "id": "reflection/beam-free",
                    "name": "Reflection: Beam 1.0 (Free)",
                    "pricing": {"prompt": "0", "completion": "0"},
                }
            )
            return {"data": models}

    monkeypatch.setattr("personal_agent.api.app.get_kilo_key", lambda: "test-key")
    monkeypatch.setattr(
        "personal_agent.api.app.httpx.get", lambda *args, **kwargs: FakeResponse()
    )
    body = client.get("/settings/models/available", headers=_auth()).json()
    assert any(model["id"] == "reflection/beam-free" for model in body)
    assert len(body) == 200


def test_local_model_options_endpoint_lists_installed_tags(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "personal_agent.api.app.installed_models",
        lambda: ["llama3.2:latest", "moondream:1.8b"],
    )
    assert client.get("/settings/local-model/available", headers=_auth()).json() == [
        "llama3.2:latest",
        "moondream:1.8b",
    ]


def test_pull_job_endpoints(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "personal_agent.api.app.start_pull",
        lambda name, install_runtime=True: {"ok": True, "jobId": "abc123", "message": "started"},
    )
    monkeypatch.setattr(
        "personal_agent.api.app.pull_status",
        lambda job_id: {"ok": True, "state": "running", "percent": 42.5},
    )
    started = client.post(
        "/models/pull/start", headers=_auth(), json={"name": "moondream:1.8b"}
    ).json()
    assert started["jobId"] == "abc123"
    status = client.get("/models/pull/status/abc123", headers=_auth()).json()
    assert status["percent"] == 42.5


def test_autonomy_rules_roundtrip(client: TestClient) -> None:
    rules = [
        {
            "id": "r1",
            "tool": "terminal",
            "actionClass": "execute",
            "effect": "deny",
            "note": "no",
        }
    ]
    put = client.put("/settings/autonomy-rules", headers=_auth(), json={"rules": rules})
    assert put.status_code == 200
    assert put.json()[0]["effect"] == "deny"
    assert client.get("/settings/autonomy-rules", headers=_auth()).json()[0]["tool"] == "terminal"


def test_stream_emits_typed_sse_frames(client: TestClient) -> None:
    conversation_id = _seed_conversation(client)
    with client.stream(
        "POST",
        "/chat/stream",
        headers=_auth(),
        json={"message": "hello", "conversationId": conversation_id},
    ) as response:
        frames = [
            json.loads(line.removeprefix("data:"))
            for line in response.iter_lines()
            if line.startswith("data:")
        ]

    chat_frames = [
        frame for frame in frames if frame["type"] in {"start", "delta", "done"}
    ]
    assert [frame["type"] for frame in chat_frames] == ["start", "delta", "delta", "done"]
    assert chat_frames[2]["text"] == "hello"
    assert chat_frames[-1]["conversationId"] == conversation_id
    assert any(frame["type"] == "task-finished" for frame in frames)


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


def test_chat_persists_both_sides(client: TestClient) -> None:
    sent = client.post(
        "/chat", headers=_auth(), json={"message": "hello"}
    )
    assert sent.status_code == 200
    conversation_id = sent.json()["conversationId"]

    history = client.get(
        f"/conversations/{conversation_id}/messages", headers=_auth()
    ).json()

    assert [item["role"] for item in history] == ["user", "assistant"]
    assert [item["content"] for item in history] == ["hello", "echo: hello"]
    assert all("conversationId" in item for item in history)


def test_history_survives_a_new_app_instance(client: TestClient) -> None:
    first = client.post("/chat", headers=_auth(), json={"message": "remember me"})
    conversation_id = first.json()["conversationId"]

    restarted = TestClient(create_app())
    conversations = restarted.get("/conversations", headers=_auth()).json()
    messages = restarted.get(
        f"/conversations/{conversation_id}/messages", headers=_auth()
    ).json()

    assert [item["id"] for item in conversations] == [conversation_id]
    assert messages[0]["content"] == "remember me"


def test_stream_persists_user_turn(client: TestClient) -> None:
    with client.stream(
        "POST",
        "/chat/stream",
        headers=_auth(),
        json={"message": "streamed"},
    ) as response:
        lines = [line for line in response.iter_lines() if line.startswith("data:")]

    conversation_id = json.loads(lines[0].removeprefix("data:"))["conversationId"]
    history = client.get(
        f"/conversations/{conversation_id}/messages", headers=_auth()
    ).json()
    assert [item["role"] for item in history] == ["user", "assistant"]
    assert history[1]["content"] == "echo: streamed"


def test_stream_sends_previous_turns_to_the_model(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: list[object] = []

    class RecordingProvider:
        async def stream(self, messages: object, tools: object = None) -> object:
            captured.extend(list(messages))  # type: ignore[arg-type]
            yield StreamChunk(text="ok")

    monkeypatch.setattr(
        "personal_agent.api.streaming.get_provider", lambda **kw: RecordingProvider()
    )

    def turn(message: str, conversation_id: str | None = None) -> str:
        with client.stream(
            "POST",
            "/chat/stream",
            headers=_auth(),
            json={"message": message, "conversationId": conversation_id},
        ) as response:
            lines = [line for line in response.iter_lines() if line.startswith("data:")]
        return json.loads(lines[0].removeprefix("data:"))["conversationId"]

    conversation_id = turn("my name is Aria")
    captured.clear()
    turn("what is my name?", conversation_id)
    contents = [getattr(item, "content", "") for item in captured]
    assert any("my name is Aria" in content for content in contents)
    assert contents[-1] == "what is my name?"


def test_long_conversation_gets_a_rolling_summary(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FakeProvider:
        async def stream(self, messages: object, tools: object = None) -> object:
            yield StreamChunk(text="ok")

    monkeypatch.setattr(
        "personal_agent.api.streaming.get_provider", lambda **kw: FakeProvider()
    )

    conversation_id: str | None = None
    for index in range(18):
        with client.stream(
            "POST",
            "/chat/stream",
            headers=_auth(),
            json={"message": f"turn {index}", "conversationId": conversation_id},
        ) as response:
            lines = [line for line in response.iter_lines() if line.startswith("data:")]
        conversation_id = json.loads(lines[0].removeprefix("data:"))["conversationId"]

    context = client.get(
        f"/conversations/{conversation_id}/context", headers=_auth()
    ).json()
    assert context["hasSummary"] is True
    assert context["messageCount"] > 0
    assert context["approxTokens"] > 0


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("open notepad", True),
        ("please create a folder called demo", True),
        ("can you take a screenshot", True),
        ("i want you to close chrome", True),
        ("how do I open notepad", False),
        ("what can you do", False),
        ("show me how to zip a folder", False),
        ("hello there", False),
    ],
)
def test_action_intent_detection(message: str, expected: bool) -> None:
    assert _wants_action(message) is expected


def test_action_request_is_nudged_into_tool_use(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A text-only reply to an action request is replaced by a tool call."""

    class LazyProvider:
        def __init__(self) -> None:
            self.rounds = 0
            self.seen: list[object] = []

        async def stream(self, messages: object, tools: object = None) -> object:
            self.seen.extend(list(messages))  # type: ignore[arg-type]
            self.rounds += 1
            if self.rounds == 1:
                yield StreamChunk(text="You can open Notepad yourself from the Start menu.")
                return
            if self.rounds == 2:
                yield StreamChunk(
                    tool_calls=(
                        ToolCall(id="call-1", name="system_status", arguments="{}"),
                    )
                )
                return
            yield StreamChunk(text="Notepad is open.")

    provider = LazyProvider()
    monkeypatch.setattr(
        "personal_agent.api.streaming.get_provider", lambda **kw: provider
    )

    with client.stream(
        "POST",
        "/chat/stream",
        headers=_auth(),
        json={"message": "open notepad"},
    ) as response:
        events = [
            json.loads(line.removeprefix("data:"))
            for line in response.iter_lines()
            if line.startswith("data:")
        ]

    assert provider.rounds == 3
    deltas = [event["text"] for event in events if event["type"] == "delta"]
    assert not any("yourself" in text for text in deltas)
    assert any("Notepad is open." in text for text in deltas)
    assert any(
        event.get("type") == "tool-result" and event.get("tool") == "system_status"
        for event in events
    )
    seen_contents = [getattr(item, "content", "") for item in provider.seen]
    assert any("Do not describe steps" in content for content in seen_contents)
    assert any("ACTION REQUIRED" in content for content in seen_contents)


def test_how_to_question_is_not_nudged(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    class AnswerProvider:
        def __init__(self) -> None:
            self.rounds = 0

        async def stream(self, messages: object, tools: object = None) -> object:
            self.rounds += 1
            yield StreamChunk(text="Start menu, type Notepad, press Enter.")

    provider = AnswerProvider()
    monkeypatch.setattr(
        "personal_agent.api.streaming.get_provider", lambda **kw: provider
    )

    with client.stream(
        "POST",
        "/chat/stream",
        headers=_auth(),
        json={"message": "how do I open notepad"},
    ) as response:
        events = [
            json.loads(line.removeprefix("data:"))
            for line in response.iter_lines()
            if line.startswith("data:")
        ]

    assert provider.rounds == 1
    assert any(
        event["type"] == "delta" and "Start menu" in event["text"] for event in events
    )


def test_repeated_identical_call_is_skipped_and_turn_stops(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A looping model must not re-run a call that already succeeded."""

    class LoopingProvider:
        def __init__(self) -> None:
            self.rounds = 0

        async def stream(self, messages: object, tools: object = None) -> object:
            self.rounds += 1
            yield StreamChunk(
                tool_calls=(
                    ToolCall(id=f"call-{self.rounds}", name="system_status", arguments="{}"),
                )
            )

    provider = LoopingProvider()
    monkeypatch.setattr(
        "personal_agent.api.streaming.get_provider", lambda **kw: provider
    )

    with client.stream(
        "POST",
        "/chat/stream",
        headers=_auth(),
        json={"message": "hello there"},
    ) as response:
        events = [
            json.loads(line.removeprefix("data:"))
            for line in response.iter_lines()
            if line.startswith("data:")
        ]

    executed = [
        event
        for event in events
        if event["type"] == "tool-result" and event.get("tool") == "system_status"
    ]
    assert len(executed) == 1
    assert provider.rounds == 3
    assert any(
        event["type"] == "delta" and "repeating a step" in event["text"]
        for event in events
    )


def test_persona_toolset_filters_tools_offered_to_the_model(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A persona bundle's enabled_tools is a real allowlist, not a hint."""
    from personal_agent.preferences import PersonaBundle, save_personas, set_active_persona

    save_personas(
        [PersonaBundle(id="readonly", name="Read-only", enabled_tools=["system_status"])]
    )
    set_active_persona("readonly")
    captured_tools: list[object] = []

    class RecordingProvider:
        async def stream(self, messages: object, tools: object = None) -> object:
            captured_tools.append(tools)
            yield StreamChunk(text="ok")

    monkeypatch.setattr(
        "personal_agent.api.streaming.get_provider", lambda **kw: RecordingProvider()
    )
    try:
        with client.stream(
            "POST", "/chat/stream", headers=_auth(), json={"message": "hello"}
        ) as response:
            list(response.iter_lines())
    finally:
        set_active_persona(None)

    offered = captured_tools[-1]
    names = [item["function"]["name"] for item in offered]  # type: ignore[index,union-attr]
    assert names == ["system_status"]


def test_prompt_lists_allowed_file_roots(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The model must not invent a home folder like C:\\Users\\Companion."""
    root = tmp_path / "workspace"
    root.mkdir()
    monkeypatch.setenv("AGENT_ALLOWED_ROOTS", str(root))
    captured: list[object] = []

    class RecordingProvider:
        async def stream(self, messages: object, tools: object = None) -> object:
            captured.extend(list(messages))  # type: ignore[arg-type]
            yield StreamChunk(text="ok")

    monkeypatch.setattr(
        "personal_agent.api.streaming.get_provider", lambda **kw: RecordingProvider()
    )

    with client.stream(
        "POST",
        "/chat/stream",
        headers=_auth(),
        json={"message": f"create a file in {root}"},
    ) as response:
        list(response.iter_lines())

    contents = [getattr(item, "content", "") for item in captured]
    assert any("Allowed file roots" in content for content in contents)
    assert any(str(root) in content for content in contents)


def test_system_message_includes_generated_capability_manifest(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The model must be told the real tools and models, not a hardcoded list."""
    captured: list[object] = []

    class RecordingProvider:
        async def stream(self, messages: object, tools: object = None) -> object:
            captured.extend(list(messages))  # type: ignore[arg-type]
            yield StreamChunk(text="ok")

    monkeypatch.setattr(
        "personal_agent.api.streaming.get_provider", lambda **kw: RecordingProvider()
    )

    with client.stream(
        "POST", "/chat/stream", headers=_auth(), json={"message": "hello"}
    ) as response:
        list(response.iter_lines())

    system = next(
        content
        for content in (getattr(item, "content", "") for item in captured)
        if "## Tools enabled for you" in content
    )
    assert "`run_terminal` [execute]" in system
    assert "## Models and speech configured now" in system
    assert "speech output (TTS)" in system


def test_action_request_without_any_tool_fails_honestly(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    class ChattyProvider:
        async def stream(self, messages: object, tools: object = None) -> object:
            yield StreamChunk(text="You can delete that in File Explorer yourself.")

    monkeypatch.setattr(
        "personal_agent.api.streaming.get_provider", lambda **kw: ChattyProvider()
    )

    conversation_id = None
    events = []
    with client.stream(
        "POST",
        "/chat/stream",
        headers=_auth(),
        json={"message": "delete the file called nothing.txt in Downloads"},
    ) as response:
        for line in response.iter_lines():
            if line.startswith("data:"):
                event = json.loads(line.removeprefix("data:"))
                events.append(event)
                if event["type"] == "start":
                    conversation_id = event["conversationId"]

    finished = [event for event in events if event["type"] == "task-finished"]
    assert finished and finished[-1]["status"] == "failed"

    history = client.get(
        f"/conversations/{conversation_id}/messages", headers=_auth()
    ).json()
    assistant = [item for item in history if item["role"] == "assistant"]
    assert assistant and "did not run any tool" in assistant[-1]["content"]


def test_chat_turn_without_tools_still_succeeds(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    class AnswerProvider:
        async def stream(self, messages: object, tools: object = None) -> object:
            yield StreamChunk(text="Four.")

    monkeypatch.setattr(
        "personal_agent.api.streaming.get_provider", lambda **kw: AnswerProvider()
    )

    with client.stream(
        "POST",
        "/chat/stream",
        headers=_auth(),
        json={"message": "what is 2+2?"},
    ) as response:
        events = [
            json.loads(line.removeprefix("data:"))
            for line in response.iter_lines()
            if line.startswith("data:")
        ]

    finished = [event for event in events if event["type"] == "task-finished"]
    assert finished and finished[-1]["status"] == "succeeded"


def test_reasoning_is_streamed_live_but_not_saved(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    class ReasoningProvider:
        async def stream(self, messages: object, tools: object = None) -> object:
            yield StreamChunk(reasoning="Check the sum: 2 + 2 = 4.")
            yield StreamChunk(text="Four.")

    monkeypatch.setattr(
        "personal_agent.api.streaming.get_provider", lambda **kw: ReasoningProvider()
    )

    conversation_id = None
    events = []
    with client.stream(
        "POST",
        "/chat/stream",
        headers=_auth(),
        json={"message": "what is 2+2?"},
    ) as response:
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            event = json.loads(line.removeprefix("data:"))
            events.append(event)
            if event["type"] == "start":
                conversation_id = event["conversationId"]

    reasoning = [event for event in events if event["type"] == "reasoning"]
    assert reasoning and "2 + 2" in "".join(item["text"] for item in reasoning)
    deltas = [event for event in events if event["type"] == "delta"]
    assert "".join(item["text"] for item in deltas) == "Four."

    history = client.get(
        f"/conversations/{conversation_id}/messages", headers=_auth()
    ).json()
    assistant = [item for item in history if item["role"] == "assistant"]
    assert assistant and assistant[-1]["content"] == "Four."
    assert "Check the sum" not in assistant[-1]["content"]
