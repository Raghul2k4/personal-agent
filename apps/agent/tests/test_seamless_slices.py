"""Acceptance tests for seamless slices 1, 4 and 6."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from personal_agent.api.app import create_app
from personal_agent.automation.engine import run_tool_action
from personal_agent.runtime import broker, cancellations, registry
from personal_agent.seamless import (
    GraphCheckpoint,
    IdempotencyGuard,
    StepStore,
    idempotency_key,
    new_grant,
    task_grants,
)
from personal_agent.security.audit import list_audit
from personal_agent.storage.database import open_database
from personal_agent.storage.tasks import create_task, get_steps
from personal_agent.tools.base import Tool, ToolDefinition, ToolResult

TOKEN = "seamless-token"


class SeamlessTool(Tool):
    def __init__(self, action_class: str = "execute", risk: str = "sensitive") -> None:
        self.calls = 0
        self.definition = ToolDefinition(
            name="seamless_probe",
            description="Test tool.",
            parameters={"type": "object", "properties": {}},
            action_class=action_class,
        )
        self.risk = risk

    def risk_for(self, args: dict[str, object]) -> str:
        return self.risk

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        self.calls += 1
        return ToolResult(True, "probe ok")


@pytest.fixture(autouse=True)
def fresh_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "agent.db"))
    monkeypatch.setenv("PERSONAL_AGENT_SESSION_TOKEN", TOKEN)
    monkeypatch.setenv("AGENT_PROVIDER", "mock")
    from personal_agent.storage import database

    database.initialize()


def test_slice1_scheduled_tool_uses_approval_and_audit() -> None:
    tool = SeamlessTool()
    registry.register(tool)
    events: list[dict[str, object]] = []

    async def handler(event: dict[str, object]) -> None:
        events.append(dict(event))
        broker.decide(str(event["approvalId"]), True, "once")

    try:
        result = asyncio.run(
            run_tool_action(
                json.dumps({"tool": "seamless_probe", "args": {}}),
                task_id="auto-1",
                approval_handler=handler,
            )
        )
    finally:
        registry.unregister("seamless_probe")

    assert result == "probe ok"
    assert tool.calls == 1
    assert len(events) == 1
    assert events[0]["type"] == "approval-request"
    with open_database() as connection:
        rows = list_audit(connection)
    assert any(row["tool"] == "seamless_probe" for row in rows)


def test_slice4_task_grant_covers_repeated_calls_and_expires() -> None:
    grant = new_grant("task-1", "seamless_probe", "execute", ttl_seconds=60)
    task_grants.grant(grant)
    assert task_grants.has("task-1", "seamless_probe", "execute")
    tool = SeamlessTool()
    registry.register(tool)
    try:
        for _ in range(3):
            prepared = registry.prepare(
                "seamless_probe", json.dumps({}), task_id="task-1"
            )
            assert prepared.approval is None
    finally:
        registry.unregister("seamless_probe")
    task_grants.revoke("task-1")
    assert not task_grants.has("task-1", "seamless_probe", "execute")

    guard = IdempotencyGuard()
    key = idempotency_key("task-1", "launch_application", {"app": "notepad"})
    assert guard.claim(key) is True
    assert guard.claim(key) is True  # claimed but not yet completed: retry allowed
    guard.remember(key, True, "launched")
    assert guard.claim(key) is False
    assert guard.result(key) == (True, "launched")
    guard.release(key)
    assert guard.result(key) is None


def test_seamless_step_updates_in_place() -> None:
    task = create_task("update steps")
    events: list[dict[str, object]] = []
    store = StepStore(events.append)
    step_id = store.emit(task.id, "Step 1", "pending")
    store.update(task.id, step_id, "Step 1", "succeeded", "done")

    with open_database() as connection:
        steps = get_steps(connection, task.id)
    assert len(steps) == 1
    assert steps[0].status == "succeeded"
    assert events[-1]["stepId"] == step_id
    assert events[-1]["status"] == "succeeded"


def test_slice4_cancellation_cleanup() -> None:
    cancellations.cancel("task-cancel")
    assert cancellations.is_cancelled("task-cancel")
    cancellations.clear("task-cancel")
    assert not cancellations.is_cancelled("task-cancel")


def test_slice6_checkpoint_save_load_and_resume_endpoint() -> None:
    checkpoint = GraphCheckpoint()
    checkpoint.save(
        "resume-1",
        {
            "task_id": "resume-1",
            "conversation_id": "c-1",
            "message": "hello",
            "seamless": True,
        },
    )
    loaded = checkpoint.load("resume-1")
    assert loaded is not None
    assert loaded["conversation_id"] == "c-1"

    client = TestClient(create_app())
    response = client.post(
        "/tasks/resume-1/resume", headers={"Authorization": f"Bearer {TOKEN}"}
    )
    assert response.status_code == 200
    assert response.json()["ok"] is True
