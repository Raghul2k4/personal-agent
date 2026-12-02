"""Audit log, tamper-evident chain and approval-record persistence.

Every audit row carries a SHA-256 hash over its own fields plus the previous
row's hash, so editing, reordering or deleting a row in the middle breaks the
chain and `verify_chain` reports the first broken id. The chain is not a
cryptographic guarantee against an attacker with write access to the file, but it
makes silent tampering detectable, which is what an audit trail needs to be
useful.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from personal_agent.storage.database import open_database

AUDIT_FIELDS = ("tool", "action_class", "decision", "resource", "detail", "created_at")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _digest(prev_hash: str, row_id: int, values: tuple[object, ...]) -> str:
    payload = {"id": row_id, "prev": prev_hash}
    payload.update(dict(zip(AUDIT_FIELDS, values, strict=False)))
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ApprovalRecord:
    id: str
    tool: str
    action_class: str
    args: dict[str, object]
    status: str
    created_at: str
    resolved_at: str | None


@dataclass(frozen=True)
class AuditChainStatus:
    ok: bool
    checked: int
    broken_id: int | None
    legacy: int
    message: str


def record_decision(
    tool: str,
    action_class: str,
    decision: str,
    *,
    resource: str | None = None,
    detail: str | None = None,
) -> None:
    """Append one audit row. Decision is allow/deny/approve/cancel/error/paused."""
    values = (tool, action_class, decision, resource, detail, _now())
    with open_database() as connection:
        # Serialise writers so two turns cannot read the same predecessor and
        # fork the chain.
        connection.execute("BEGIN IMMEDIATE")
        cursor = connection.execute(
            "INSERT INTO audit_log(tool, action_class, decision, resource, detail, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?)",
            values,
        )
        row_id = int(cursor.lastrowid or 0)
        previous = connection.execute(
            "SELECT entry_hash FROM audit_log WHERE id < ? AND entry_hash != '' "
            "ORDER BY id DESC LIMIT 1",
            (row_id,),
        ).fetchone()
        prev_hash = str(previous[0]) if previous and previous[0] else ""
        connection.execute(
            "UPDATE audit_log SET prev_hash = ?, entry_hash = ? WHERE id = ?",
            (prev_hash, _digest(prev_hash, row_id, values), row_id),
        )
        connection.commit()


def backfill_chain(connection: sqlite3.Connection) -> int:
    """Recompute hashes for every row without one; returns rows updated."""
    rows = connection.execute(
        "SELECT id, tool, action_class, decision, resource, detail, created_at, "
        "prev_hash, entry_hash FROM audit_log ORDER BY id"
    ).fetchall()
    prev = ""
    updated = 0
    for row in rows:
        row_id = int(row["id"])
        values = tuple(row[name] for name in AUDIT_FIELDS)
        digest = _digest(prev, row_id, values)
        if str(row["prev_hash"] or "") != prev or str(row["entry_hash"] or "") != digest:
            connection.execute(
                "UPDATE audit_log SET prev_hash = ?, entry_hash = ? WHERE id = ?",
                (prev, digest, row_id),
            )
            updated += 1
        prev = digest
    return updated


def verify_chain(connection: sqlite3.Connection | None = None) -> AuditChainStatus:
    """Recompute the chain and report the first broken row, if any."""
    if connection is not None:
        return _verify(connection)
    with open_database() as handle:
        return _verify(handle)


def _verify(handle: sqlite3.Connection) -> AuditChainStatus:
    rows = handle.execute(
        "SELECT id, tool, action_class, decision, resource, detail, created_at, "
        "prev_hash, entry_hash FROM audit_log ORDER BY id"
    ).fetchall()

    expected_prev = ""
    checked = 0
    legacy = 0
    for row in rows:
        entry_hash = str(row["entry_hash"] or "")
        if not entry_hash:
            # Row written before the chain existed; it cannot be verified.
            legacy += 1
            continue
        if str(row["prev_hash"] or "") != expected_prev:
            return AuditChainStatus(
                False,
                checked,
                int(row["id"]),
                legacy,
                f"row {row['id']} does not link to the previous entry",
            )
        values = tuple(row[name] for name in AUDIT_FIELDS)
        if _digest(expected_prev, int(row["id"]), values) != entry_hash:
            return AuditChainStatus(
                False,
                checked,
                int(row["id"]),
                legacy,
                f"row {row['id']} was modified after it was written",
            )
        expected_prev = entry_hash
        checked += 1

    return AuditChainStatus(
        True,
        checked,
        None,
        legacy,
        f"{checked} entries verified"
        + (f"; {legacy} legacy rows predate the chain" if legacy else ""),
    )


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
