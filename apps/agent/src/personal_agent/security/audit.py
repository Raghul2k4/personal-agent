"""Audit log and approval-record persistence."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from personal_agent.storage.database import open_database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class ApprovalRecord:
    id: str
    tool: str
    action_class: str
    args: dict[str, object]
    status: str
    created_at: str
    resolved_at: str | None


def record_decision(
    tool: str,
    action_class: str,
    decision: str,
    *,
    resource: str | None = None,
    detail: str | None = None,
) -> None:
    """Append one audit row. Decision is allow/deny/approve/cancel/error."""
    with open_database() as connection:
        connection.execute(
            "INSERT INTO audit_log(tool, action_class, decision, resource, detail, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (tool, action_class, decision, resource, detail, _now()),
        )
        connection.commit()


def list_audit(connection: sqlite3.Connection, limit: int = 100) -> list[dict[str, object]]:
    rows = connection.execute(
        "SELECT tool, action_class, decision, resource, detail, created_at "
        "FROM audit_log ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]


def create_approval(
    tool: str, action_class: str, args: dict[str, object]
) -> ApprovalRecord:
    """Create a pending approval request."""
    record = ApprovalRecord(
        uuid.uuid4().hex, tool, action_class, args, "pending", _now(), None
    )
    with open_database() as connection:
        connection.execute(
            "INSERT INTO approvals(id, tool, action_class, args_json, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                record.id,
                tool,
                action_class,
                json.dumps(args),
                "pending",
                record.created_at,
            ),
        )
        connection.commit()
    return record


def get_approval(approval_id: str) -> ApprovalRecord | None:
    with open_database() as connection:
        row = connection.execute(
            "SELECT id, tool, action_class, args_json, status, created_at, resolved_at "
            "FROM approvals WHERE id = ?",
            (approval_id,),
        ).fetchone()
    if row is None:
        return None
    return ApprovalRecord(
        row["id"],
        row["tool"],
        row["action_class"],
        json.loads(row["args_json"]),
        row["status"],
        row["created_at"],
        row["resolved_at"],
    )


def resolve_approval(approval_id: str, decision: str) -> ApprovalRecord | None:
    """Mark an approval approved or denied."""
    with open_database() as connection:
        connection.execute(
            "UPDATE approvals SET status = ?, resolved_at = ? "
            "WHERE id = ? AND status = 'pending'",
            (decision, _now(), approval_id),
        )
        connection.commit()
    return get_approval(approval_id)
