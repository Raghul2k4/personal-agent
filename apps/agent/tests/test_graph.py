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
