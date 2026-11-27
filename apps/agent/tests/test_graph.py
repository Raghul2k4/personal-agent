"""Slice 11 tests: graph control flow, retries, and verification."""

from __future__ import annotations

import asyncio
from typing import Any

from personal_agent.agent.graph import run_graph


def _initial(task_id: str) -> dict[str, str]:
    return {"message": "hi", "conversation_id": "c", "task_id": task_id}


def test_verified_reply_finishes_without_retry() -> None:
    events: list[dict[str, object]] = []
    calls: list[int] = []

    async def runner(state: dict[str, object], emit: Any) -> dict[str, object]:
        calls.append(1)
        return {"reply": "hello", "error": None, "cancelled": False}

    result = asyncio.run(run_graph(events.append, runner, _initial("t")))

    assert len(calls) == 1
    assert result["verified"] is True
    assert result["reply"] == "hello"
    assert any(event.get("title") == "Verify result" for event in events)


def test_retry_runs_again_and_succeeds() -> None:
    calls: list[int] = []

    async def runner(state: dict[str, object], emit: Any) -> dict[str, object]:
        calls.append(1)
        reply = "" if len(calls) == 1 else "recovered"
        return {"reply": reply, "error": None, "cancelled": False}

    result = asyncio.run(
        run_graph(lambda _event: None, runner, _initial("t-retry"))
    )

    assert len(calls) == 2
    assert result["attempts"] == 1
    assert result["verified"] is True
    assert result["reply"] == "recovered"


def test_exhausted_retries_report_honest_failure() -> None:
    events: list[dict[str, object]] = []
    calls: list[int] = []

    async def runner(state: dict[str, object], emit: Any) -> dict[str, object]:
        calls.append(1)
        return {"reply": "", "error": None, "cancelled": False}

    result = asyncio.run(run_graph(events.append, runner, _initial("t-fail")))

    assert len(calls) == 2
    assert result["attempts"] == 2
    assert result["verified"] is False
    assert "could not verify" in result["final_reply"].lower()
    assert any(event.get("title") == "Report failure" for event in events)


def test_cancellation_short_circuits_verification() -> None:
    async def runner(state: dict[str, object], emit: Any) -> dict[str, object]:
        return {"reply": "partial", "error": None, "cancelled": True}

    result = asyncio.run(
        run_graph(lambda _event: None, runner, _initial("t-cancel"))
    )

    assert result["cancelled"] is True
    assert result["verified"] is False


def test_failed_tool_never_verifies_even_with_reply() -> None:
    """Slice 0: a failed tool cannot be turned into success by reply text."""

    async def runner(state: dict[str, object], emit: Any) -> dict[str, object]:
        return {
            "reply": "I could not find the element",
            "error": None,
            "cancelled": False,
            "tool_failed": True,
        }

    result = asyncio.run(run_graph(lambda _event: None, runner, _initial("t-toolfail")))
    assert result["verified"] is False
    assert "tool failed" in str(result.get("final_reply", "")).lower()


def test_seamless_persists_real_steps(tmp_path, monkeypatch) -> None:
    """Slice 2: two planned steps are persisted with real ids and statuses."""
    from personal_agent.seamless import StepStore
    from personal_agent.storage.database import open_database
    from personal_agent.storage.tasks import get_steps

    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "agent.db"))
    from personal_agent.storage import database

    database.initialize()
    with open_database() as connection:
        connection.execute(
            "INSERT INTO tasks(id, description, status, mode, created_at, updated_at) "
            "VALUES ('t-steps', 'seamless test', 'running', 'operator', "
            "datetime('now'), datetime('now'))"
        )
        connection.commit()
    events: list[dict[str, object]] = []
    store = StepStore(events.append)

    async def runner(state: dict[str, object], emit: Any) -> dict[str, object]:
        return {"reply": "done", "error": None, "cancelled": False}

    initial = dict(_initial("t-steps"))
    initial.update({"seamless": True, "plan_steps": ["Focus window", "Type message"]})
    result = asyncio.run(run_graph(events.append, runner, initial, step_store=store))
    assert result["verified"] is True
    with open_database() as connection:
        steps = get_steps(connection, "t-steps")
    assert len(steps) >= 4
    titles = [step.title for step in steps]
    assert "Focus window" in titles and "Type message" in titles
    assert all(step.id > 0 for step in steps)
    assert any(event.get("title") == "Focus window" for event in events)
