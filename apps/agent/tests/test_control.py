"""Global pause / kill switch."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from personal_agent.api.app import create_app
from personal_agent.api.config import TOKEN_ENV
from personal_agent.runtime import ApprovalBroker, CancellationRegistry, registry
from personal_agent.security.control import (
    PAUSED_MESSAGE,
    get_control,
    is_paused,
    set_control,
)
from personal_agent.storage.database import initialize, open_database
from personal_agent.tools.base import Tool, ToolDefinition, ToolResult

TOKEN = "test-session-token"


def _auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


class FakeTool(Tool):
    definition = ToolDefinition(
        name="fake",
        description="A harmless test tool.",
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
        action_class="write",
    )

    def __init__(self) -> None:
        self.calls = 0

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        self.calls += 1
        return ToolResult(True, "done")


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "agent.db"
    monkeypatch.setenv("AGENT_DB_PATH", str(path))
    initialize(path)
    return path


def test_control_persists_and_defaults_to_running(db: Path) -> None:
    assert is_paused() is False
    set_control(True, "emergency stop")
    control = get_control()
    assert control.paused is True
    assert control.reason == "emergency stop"
    assert control.updated_at
    set_control(False)
    assert is_paused() is False


def test_paused_registry_blocks_prepare(db: Path) -> None:
    tool = FakeTool()
    registry.register(tool)
    try:
        set_control(True, "test")
        prepared = registry.prepare("fake", "{}")
        assert prepared.decision.allowed is False
        assert prepared.decision.reason == PAUSED_MESSAGE
        assert prepared.approval is None
        result = asyncio.run(registry.finish(prepared, None))
        assert result.ok is False
        assert result.message == PAUSED_MESSAGE
        assert tool.calls == 0
    finally:
        set_control(False)
        registry.unregister("fake")


def test_pause_between_approval_and_execution_blocks_the_tool(db: Path) -> None:
    tool = FakeTool()
    registry.register(tool)
    try:
        prepared = registry.prepare("fake", "{}")
        assert prepared.decision.allowed is True
        set_control(True, "flipped while approving")
        result = asyncio.run(registry.finish(prepared, (True, "once")))
        assert result.ok is False
        assert result.message == PAUSED_MESSAGE
        assert tool.calls == 0
        with open_database(db) as connection:
            paused_rows = connection.execute(
                "SELECT COUNT(*) FROM audit_log WHERE decision = 'paused'"
            ).fetchone()[0]
        assert paused_rows >= 1
    finally:
        set_control(False)
        registry.unregister("fake")


def test_cancellation_registry_cancel_all() -> None:
    cancellations = CancellationRegistry()
    cancellations.start("task-1")
    cancellations.start("task-2")
    cancelled = cancellations.cancel_all()
    assert cancelled == ["task-1", "task-2"]
    assert cancellations.is_cancelled("task-1")
    assert cancellations.is_cancelled("task-2")
    cancellations.clear("task-1")
    assert not cancellations.is_cancelled("task-1")


def test_broker_deny_all() -> None:
    async def run() -> None:
        broker = ApprovalBroker()
        broker.register("a")
        broker.register("b")
        denied = broker.deny_all()
        assert denied == 2
        result_a = await broker.wait("a")
        result_b = await broker.wait("b")
        assert result_a[0] is False
        assert result_b[0] is False

    asyncio.run(run())


def test_agent_control_endpoints_and_audit_verify(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(TOKEN_ENV, TOKEN)
    monkeypatch.setenv("AGENT_PROVIDER", "mock")
    client = TestClient(create_app())

    assert client.get("/agent/control", headers=_auth()).json()["paused"] is False

    response = client.post(
        "/agent/control", headers=_auth(), json={"paused": True, "reason": "stop"}
    )
    assert response.status_code == 200
    assert response.json()["paused"] is True
    assert response.json()["reason"] == "stop"
    assert client.get("/agent/control", headers=_auth()).json()["paused"] is True

    response = client.post("/agent/control", headers=_auth(), json={"paused": False})
    assert response.json()["paused"] is False

    verify = client.get("/audit/verify", headers=_auth()).json()
    assert verify["ok"] is True
    assert verify["checked"] >= 1  # the pause/resume events are recorded

    with open_database(db) as connection:
        connection.execute("UPDATE audit_log SET detail = 'forged' WHERE id = 1")
        connection.commit()
    verify = client.get("/audit/verify", headers=_auth()).json()
    assert verify["ok"] is False
    assert verify["brokenId"] == 1
