"""Durable job records: long-running goals with persisted steps.

A job is not a chat task row reused with extra meanings. It has its own
lifecycle (planned -> running -> paused/needs_approval -> succeeded) and its
steps live in one JSON column so a step transition is a single atomic update —
exactly what crash-safe resume needs.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .database import open_database

JOB_STATUSES = frozenset(
    {"planned", "running", "paused", "needs_approval", "succeeded", "failed", "cancelled"}
)
STEP_STATUSES = frozenset({"pending", "running", "succeeded", "failed", "blocked"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class JobStep:
    title: str
    status: str = "pending"
    detail: str = ""

    def to_dict(self) -> dict[str, str]:
        return {"title": self.title, "status": self.status, "detail": self.detail}

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> JobStep:
        status = str(value.get("status", "pending"))
        return cls(
            title=str(value.get("title", "")),
            status=status if status in STEP_STATUSES else "pending",
            detail=str(value.get("detail", ""))[:2000],
        )


@dataclass
class Job:
    id: str
    goal: str
    workspace: str
    status: str
    template: str
    steps: list[JobStep] = field(default_factory=list)
    max_steps: int = 12
    deadline_minutes: int = 60
    detail: str = ""
    report_path: str | None = None
    created_at: str = ""
    updated_at: str = ""
    started_at: str | None = None
    finished_at: str | None = None


_COLUMNS = (
    "id, goal, workspace, status, template, steps_json, max_steps, "
    "deadline_minutes, detail, report_path, created_at, updated_at, "
    "started_at, finished_at"
)


def _row_to_job(row: tuple[Any, ...]) -> Job:
    raw_steps = json.loads(row[5] or "[]")
    steps = [
        JobStep.from_dict(item) for item in raw_steps if isinstance(item, dict)
    ] if isinstance(raw_steps, list) else []
    return Job(
        id=str(row[0]),
        goal=str(row[1]),
        workspace=str(row[2]),
        status=str(row[3]),
        template=str(row[4]),
        steps=steps,
        max_steps=int(row[6]),
        deadline_minutes=int(row[7]),
        detail=str(row[8]),
        report_path=row[9],
        created_at=str(row[10]),
        updated_at=str(row[11]),
        started_at=row[12],
        finished_at=row[13],
    )


def create_job_record(
    goal: str,
    workspace: str,
    steps: list[str],
    *,
    template: str = "",
    max_steps: int = 12,
    deadline_minutes: int = 60,
) -> Job:
    identifier = uuid.uuid4().hex[:16]
    now = _now()
    job_steps = [JobStep(title=title) for title in steps]
    with open_database() as connection:
        connection.execute(
            f"INSERT INTO jobs ({_COLUMNS}) "
            "VALUES (?, ?, ?, 'planned', ?, ?, ?, ?, '', NULL, ?, ?, NULL, NULL)",
            (
                identifier,
                goal,
                workspace,
                template,
                json.dumps([step.to_dict() for step in job_steps]),
                max_steps,
                deadline_minutes,
                now,
                now,
            ),
        )
        connection.commit()
    return Job(
        id=identifier,
        goal=goal,
        workspace=workspace,
        status="planned",
        template=template,
        steps=job_steps,
        max_steps=max_steps,
        deadline_minutes=deadline_minutes,
        created_at=now,
        updated_at=now,
    )


def get_job(job_id: str) -> Job | None:
    with open_database() as connection:
        row = connection.execute(
            f"SELECT {_COLUMNS} FROM jobs WHERE id = ?", (job_id,)
        ).fetchone()
    return _row_to_job(row) if row else None


def list_jobs(limit: int = 50) -> list[Job]:
    with open_database() as connection:
        rows = connection.execute(
            f"SELECT {_COLUMNS} FROM jobs ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [_row_to_job(row) for row in rows]


def update_job(
    job_id: str,
    *,
    status: str | None = None,
    steps: list[JobStep] | None = None,
    detail: str | None = None,
    report_path: str | None = None,
    started_at: str | None = None,
    finished_at: str | None = None,
) -> None:
    """Patch only the fields given; status transitions stay with the caller."""
    sets: list[str] = []
    values: list[Any] = []
    if status is not None:
        if status not in JOB_STATUSES:
            raise ValueError(f"unknown job status: {status}")
        sets.append("status = ?")
        values.append(status)
    if steps is not None:
        sets.append("steps_json = ?")
        values.append(json.dumps([step.to_dict() for step in steps]))
    if detail is not None:
        sets.append("detail = ?")
        values.append(detail[:2000])
    if report_path is not None:
        sets.append("report_path = ?")
        values.append(report_path)
    if started_at is not None:
        sets.append("started_at = ?")
        values.append(started_at)
    if finished_at is not None:
        sets.append("finished_at = ?")
        values.append(finished_at)
    sets.append("updated_at = ?")
    values.append(_now())
    values.append(job_id)
    with open_database() as connection:
        connection.execute(
            f"UPDATE jobs SET {', '.join(sets)} WHERE id = ?", values
        )
        connection.commit()


def jobs_with_status(status: str) -> list[Job]:
    with open_database() as connection:
        rows = connection.execute(
            f"SELECT {_COLUMNS} FROM jobs WHERE status = ? ORDER BY created_at",
            (status,),
        ).fetchall()
    return [_row_to_job(row) for row in rows]
