"""Cowork-lite Job Runner: durable plans, execution, pause/resume, hard floor."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from personal_agent import jobs
from personal_agent.api.app import create_app
from personal_agent.providers.base import Message, StreamChunk, ToolCall
from personal_agent.storage import database
from personal_agent.storage.jobs import create_job_record, get_job, update_job


class ScriptedProvider:
    """Planning call returns JSON; step calls replay scripted responses."""

    def __init__(
        self,
        plan: str = '["Write the note", "Confirm the note"]',
        steps: list[tuple[str, tuple[ToolCall, ...]]] | None = None,
        on_step=None,
    ) -> None:
        self.plan = plan
        self.steps = list(steps or [])
        self.on_step = on_step
        self.step_calls = 0

    async def stream(
        self, messages: list[Message], tools: object = None
    ) -> AsyncIterator[StreamChunk]:
        system = messages[0].content if messages else ""
        if "Respond with ONLY a JSON array" in system:
            yield StreamChunk(text=self.plan)
            return
        self.step_calls += 1
        if self.on_step is not None:
            self.on_step(self.step_calls)
        text, calls = self.steps.pop(0) if self.steps else ("done", ())
        if text:
            yield StreamChunk(text=text)
        if calls:
            yield StreamChunk(tool_calls=calls)


@pytest.fixture(autouse=True)
def fresh_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "agent.db"))
    monkeypatch.setenv("AGENT_ALLOWED_ROOTS", str(workspace))
    database.initialize()
    return workspace


def _install(monkeypatch: pytest.MonkeyPatch, provider: ScriptedProvider) -> None:
    monkeypatch.setattr(jobs, "get_provider", lambda workload=None, **kw: provider)


def _write_call(workspace: Path) -> ToolCall:
    args = {
        "action": "write",
        "path": str(workspace / "note.txt"),
        "content": "hello from job",
        "overwrite": True,
    }
    return ToolCall(id="call-1", name="file_operations", arguments=json.dumps(args))


def _read_call(path: Path) -> ToolCall:
    return ToolCall(
        id="call-read",
        name="read_file",
        arguments=json.dumps({"path": str(path)}),
    )


def test_create_job_rejects_workspace_outside_roots(tmp_path: Path) -> None:
    async def run() -> None:
        with pytest.raises(ValueError, match="outside the allowed roots"):
            await jobs.create_job("x", str(tmp_path / "elsewhere"))

    asyncio.run(run())


def test_plan_parsing_falls_back_and_truncates() -> None:
    assert jobs._parse_plan("not json", "goal", 5) == ["goal"]
    assert jobs._parse_plan('["a", "b", "c"]', "goal", 2) == ["a", "b"]
    assert jobs._parse_plan('steps: [{"title": "One"}]', "goal", 5) == ["One"]


def test_job_runs_to_completion_and_writes_report(
    fresh_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = ScriptedProvider(
        steps=[
            ("", (_write_call(fresh_db),)),
            ("Wrote it.", ()),
            ("", (_read_call(fresh_db / "note.txt"),)),
            ("Note written and verified.", ()),
        ]
    )
    _install(monkeypatch, provider)

    async def run() -> str:
        job = await jobs.create_job("Write a note file", str(fresh_db))
        assert [step.title for step in job.steps] == ["Write the note", "Confirm the note"]
        started = jobs.start_job(job.id)
        assert started.status == "running"
        await asyncio.gather(jobs._running[job.id])
        return job.id

    job_id = asyncio.run(run())
    done = get_job(job_id)
    assert done is not None
    assert done.status == "succeeded"
    assert all(step.status == "succeeded" for step in done.steps)
    assert (fresh_db / "note.txt").read_text(encoding="utf-8") == "hello from job"
    assert done.report_path and Path(done.report_path).is_file()
    assert "hello from job" not in (done.report_path or "")


def test_pause_then_resume_continues_at_next_step(
    fresh_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    holder: dict[str, str] = {}

    def pause_after_first(call_number: int) -> None:
        if call_number == 1:
            jobs.pause_job(holder["id"])

    provider = ScriptedProvider(
        steps=[
            ("", (_write_call(fresh_db),)),
            ("Wrote it.", ()),
            ("", (_read_call(fresh_db / "note.txt"),)),
            ("All done.", ()),
        ],
        on_step=pause_after_first,
    )
    _install(monkeypatch, provider)

    async def run() -> str:
        job = await jobs.create_job("Write a note file", str(fresh_db))
        holder["id"] = job.id
        jobs.start_job(job.id)
        await asyncio.gather(jobs._running[job.id])
        paused = get_job(job.id)
        assert paused is not None and paused.status == "paused"
        assert paused.steps[0].status == "succeeded"
        assert paused.steps[1].status == "pending"
        jobs.start_job(job.id)  # resume
        await asyncio.gather(jobs._running[job.id])
        return job.id

    job_id = asyncio.run(run())
    done = get_job(job_id)
    assert done is not None and done.status == "succeeded"


def test_hard_floor_tool_blocks_instead_of_running(
    fresh_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = {
        "title": "Probe event",
        "start_at": "2026-12-09T09:00:00",
        "end_at": "2026-12-09T10:00:00",
    }
    provider = ScriptedProvider(
        plan='["Create the calendar event"]',
        steps=[("", (ToolCall("c1", "calendar_create_event", json.dumps(args)),))],
    )
    _install(monkeypatch, provider)

    async def deny_immediately(prepared, job_id, timeout):
        return None

    monkeypatch.setattr(jobs, "_wait_approval", deny_immediately)

    async def run() -> str:
        job = await jobs.create_job("Book a meeting", str(fresh_db))
        jobs.start_job(job.id)
        await asyncio.gather(jobs._running[job.id])
        return job.id

    job_id = asyncio.run(run())
    blocked = get_job(job_id)
    assert blocked is not None
    assert blocked.status == "paused"
    assert blocked.steps[0].status == "blocked"
    assert "approval" in blocked.steps[0].detail


def test_step_loops_until_model_stops_calling_tools(
    fresh_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: a step is rounds, not one round.

    Live-proof bug: the model listed the folder in round 1 and the step was
    marked succeeded without ever writing the file.
    """
    list_call = ToolCall(
        id="c-list",
        name="list_directory",
        arguments=json.dumps({"path": str(fresh_db)}),
    )
    provider = ScriptedProvider(
        plan='["Write the note"]',
        steps=[
            ("Let me check the workspace first.", (list_call,)),
            ("", (_write_call(fresh_db),)),
            ("Written.", ()),
        ],
    )
    _install(monkeypatch, provider)

    async def run() -> str:
        job = await jobs.create_job("Write a note file", str(fresh_db))
        jobs.start_job(job.id)
        await asyncio.gather(jobs._running[job.id])
        return job.id

    job_id = asyncio.run(run())
    done = get_job(job_id)
    assert done is not None and done.status == "succeeded"
    assert (fresh_db / "note.txt").exists()
    assert "list_directory" in done.steps[0].detail
    assert "file_operations" in done.steps[0].detail


def test_recover_interrupted_pauses_running_jobs(fresh_db: Path) -> None:
    job = create_job_record("g", str(fresh_db), ["one"])
    update_job(job.id, status="running")
    assert jobs.recover_interrupted() == 1
    recovered = get_job(job.id)
    assert recovered is not None and recovered.status == "paused"
    assert "restart" in recovered.detail


def test_jobs_api_roundtrip(
    fresh_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = "test-token"
    monkeypatch.setenv("PERSONAL_AGENT_SESSION_TOKEN", token)
    provider = ScriptedProvider(
        steps=[
            ("", (_write_call(fresh_db),)),
            ("Wrote it.", ()),
            ("", (_read_call(fresh_db / "note.txt"),)),
            ("Confirmed.", ()),
        ]
    )
    _install(monkeypatch, provider)
    headers = {"Authorization": f"Bearer {token}"}
    client = TestClient(create_app())

    created = client.post(
        "/jobs",
        headers=headers,
        json={"goal": "Write a note file", "workspace": str(fresh_db)},
    )
    assert created.status_code == 200, created.text
    job = created.json()
    assert job["status"] == "planned"
    assert job["steps"][0]["title"] == "Write the note"

    approved = client.post(f"/jobs/{job['id']}/approve", headers=headers)
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "running"

    deadline = time.time() + 20
    status = "running"
    while time.time() < deadline:
        status = client.get(f"/jobs/{job['id']}", headers=headers).json()["status"]
        if status in {"succeeded", "paused", "failed", "cancelled"}:
            break
        time.sleep(0.2)
    assert status == "succeeded"
    assert (fresh_db / "note.txt").exists()

    templates = client.get("/jobs/templates", headers=headers)
    assert templates.status_code == 200
    assert {item["name"] for item in templates.json()} >= {"morning_briefing"}


def test_missing_tool_requirement_rules() -> None:
    assert jobs._missing_tool_requirement("Write the note", []) != ""
    assert (
        jobs._missing_tool_requirement("Write report.md", [("read_file", "read")])
        != ""
    )
    assert (
        jobs._missing_tool_requirement(
            "Write report.md", [("file_operations", "write")]
        )
        == ""
    )
    assert (
        jobs._missing_tool_requirement("Read the notes", [("read_file", "read")])
        == ""
    )
    guidance = jobs._attempt_guidance(
        "step ended without required tool use (no successful tool call)"
    )
    assert "MUST call a tool" in guidance
    assert "Previous attempt failed" in guidance
    assert jobs._attempt_guidance("") == ""


def test_text_only_step_fails_instead_of_claiming_success(
    fresh_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression (Golden Jobs local run): prose "done" is not done."""
    provider = ScriptedProvider(
        plan='["Write the note"]',
        steps=[
            ("I wrote the note in my head.", ()),
            ("Still only text.", ()),
        ],
    )
    _install(monkeypatch, provider)

    async def run() -> str:
        job = await jobs.create_job("Write a note file", str(fresh_db))
        jobs.start_job(job.id)
        await asyncio.gather(jobs._running[job.id])
        return job.id

    job_id = asyncio.run(run())
    done = get_job(job_id)
    assert done is not None
    assert done.status == "paused"
    assert done.steps[0].status == "failed"
    assert "no successful tool call" in done.steps[0].detail
    assert not (fresh_db / "note.txt").exists()


def test_read_then_talk_missing_the_write_fails(
    fresh_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read plus a confident answer is not the requested report file."""
    (fresh_db / "data.txt").write_text("1,2\n", encoding="utf-8")
    provider = ScriptedProvider(
        plan='["Read data.txt and write report.md"]',
        steps=[
            ("", (_read_call(fresh_db / "data.txt"),)),
            ("The total is 3.", ()),
            ("The total is definitely 3.", ()),
        ],
    )
    _install(monkeypatch, provider)

    async def run() -> str:
        job = await jobs.create_job("Read data and write a report", str(fresh_db))
        jobs.start_job(job.id)
        await asyncio.gather(jobs._running[job.id])
        return job.id

    job_id = asyncio.run(run())
    done = get_job(job_id)
    assert done is not None
    assert done.status == "paused"
    assert done.steps[0].status == "failed"
    assert "write/execute" in done.steps[0].detail
    assert not (fresh_db / "report.md").exists()
