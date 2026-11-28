"""Shared execution state for seamless, verified operator tasks.

Everything here is deliberately small and persisted in the existing SQLite
database. It is shared by the LangGraph orchestrator, the tool registry and the
automation engine so no component re-derives the world from chat history.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from personal_agent.storage.database import open_database
from personal_agent.storage.tasks import add_step, set_step_status


@dataclass
class ExecutionContext:
    task_id: str
    goal: str
    observations: list[str] = field(default_factory=list)
    expected_states: dict[str, str] = field(default_factory=dict)
    idempotency_keys: list[str] = field(default_factory=list)
    approval_grants: list[str] = field(default_factory=list)
    cancelled: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any] | None) -> ExecutionContext:
        if not value:
            raise ValueError("empty execution context")
        return cls(
            task_id=str(value.get("task_id", "")),
            goal=str(value.get("goal", "")),
            observations=list(value.get("observations", [])),
            expected_states=dict(value.get("expected_states", {})),
            idempotency_keys=list(value.get("idempotency_keys", [])),
            approval_grants=list(value.get("approval_grants", [])),
            cancelled=bool(value.get("cancelled", False)),
        )


class StepStore:
    """Persists graph-level steps with real database ids and emits events."""

    def __init__(self, sink: Any | None = None) -> None:
        self._sink = sink

    def emit(
        self,
        task_id: str,
        title: str,
        status: str,
        detail: str | None = None,
    ) -> int:
        with open_database() as connection:
            step = add_step(connection, task_id, title, status)
            if status != "pending":
                set_step_status(connection, step.id, status, detail)
        if self._sink is not None:
            self._sink(
                {
                    "type": "task-step",
                    "taskId": task_id,
                    "stepId": step.id,
                    "title": title,
                    "status": status,
                    "detail": detail,
                }
            )
        return step.id

    def update(
        self,
        task_id: str,
        step_id: int,
        title: str,
        status: str,
        detail: str | None = None,
    ) -> None:
        """Move an existing step to a new status without creating a duplicate row."""
        with open_database() as connection:
            set_step_status(connection, step_id, status, detail)
        if self._sink is not None:
            self._sink(
                {
                    "type": "task-step",
                    "taskId": task_id,
                    "stepId": step_id,
                    "title": title,
                    "status": status,
                    "detail": detail,
                }
            )


@dataclass(frozen=True)
class TaskGrant:
    tool: str
    action_class: str
    resource_pattern: str
    expires_at: float
    task_id: str

    def matches(self, tool: str, action_class: str, resource: str) -> bool:
        if self.expires_at < time.time() or self.tool != tool or self.action_class != action_class:
            return False
        if self.resource_pattern == "*":
            return True
        return self.resource_pattern.lower() in resource.lower()


class TaskGrantStore:
    """In-memory, revocable grants scoped to one task."""

    def __init__(self) -> None:
        self._grants: dict[str, list[TaskGrant]] = {}

    def grant(self, grant: TaskGrant) -> None:
        self.revoke(grant.task_id, grant.tool, grant.action_class)
        self._grants.setdefault(grant.task_id, []).append(grant)

    def has(
        self, task_id: str, tool: str, action_class: str, resource: str = ""
    ) -> bool:
        return any(
            item.matches(tool, action_class, resource)
            for item in self._grants.get(task_id, [])
        )

    def revoke(
        self, task_id: str, tool: str | None = None, action_class: str | None = None
    ) -> None:
        remaining: list[TaskGrant] = []
        for item in self._grants.get(task_id, []):
            if tool and item.tool != tool:
                remaining.append(item)
                continue
            if action_class and item.action_class != action_class:
                remaining.append(item)
        if remaining:
            self._grants[task_id] = remaining
        else:
            self._grants.pop(task_id, None)


class IdempotencyGuard:
    """Prevents the same successful side effect from running twice on retry.

    A failed call is released so it can be retried. A successful call is
    remembered and replayed on duplicates, which is what makes resume safe
    without turning an already-finished action into a new failure.
    """

    def __init__(self) -> None:
        self._results: dict[str, tuple[bool, str]] = {}

    def claim(self, key: str) -> bool:
        return key not in self._results

    def remember(self, key: str, ok: bool, message: str) -> None:
        self._results[key] = (ok, message)

    def result(self, key: str) -> tuple[bool, str] | None:
        return self._results.get(key)

    def release(self, key: str) -> None:
        self._results.pop(key, None)


class GraphCheckpoint:
    """SQLite-backed LangGraph state checkpoints keyed by task id."""

    def save(self, task_id: str, state: dict[str, Any]) -> None:
        serializable = {
            key: value
            for key, value in state.items()
            if isinstance(value, (str, int, float, bool, list, dict, type(None)))
        }
        with open_database() as connection:
            connection.execute(
                "INSERT INTO graph_checkpoints(task_id, state_json, updated_at) "
                "VALUES (?, ?, datetime('now')) "
                "ON CONFLICT(task_id) DO UPDATE SET state_json = excluded.state_json, "
                "updated_at = excluded.updated_at",
                (task_id, json.dumps(serializable, default=str)),
            )
            connection.commit()

    def load(self, task_id: str) -> dict[str, Any] | None:
        with open_database() as connection:
            row = connection.execute(
                "SELECT state_json FROM graph_checkpoints WHERE task_id = ?",
                (task_id,),
            ).fetchone()
        if row is None:
            return None
        try:
            value = json.loads(row[0])
        except (ValueError, TypeError):
            return None
        return value if isinstance(value, dict) else None


task_grants = TaskGrantStore()
idempotency = IdempotencyGuard()
checkpoints = GraphCheckpoint()


def idempotency_key(task_id: str, tool: str, args: dict[str, object]) -> str:
    payload = json.dumps(args, sort_keys=True, default=str)
    return f"{task_id}:{tool}:{payload}"[:500]


def new_grant(
    task_id: str,
    tool: str,
    action_class: str,
    resource: str = "*",
    ttl_seconds: float = 900,
) -> TaskGrant:
    return TaskGrant(
        tool=tool,
        action_class=action_class,
        resource_pattern=resource or "*",
        expires_at=time.time() + ttl_seconds,
        task_id=task_id,
    )
