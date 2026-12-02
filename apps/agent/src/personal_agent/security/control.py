"""Global pause switch (kill switch) for every tool execution.

The flag is persisted in `agent_preferences` so it survives a restart: pausing is
a deliberate, sticky safety action, not a transient UI state. The registry reads
it on every `prepare`/`finish`, which is the single enforcement point shared by
chat turns, scheduled automations and mobile tasks. Chat itself keeps working, so
the companion can still explain what is happening while tools are frozen.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone

from personal_agent.storage.database import open_database

CONTROL_KEY = "agent.control"
PAUSED_MESSAGE = "The agent is paused. Resume it in the app before it can use tools."


@dataclass(frozen=True)
class AgentControl:
    paused: bool = False
    reason: str = ""
    updated_at: str = ""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_control() -> AgentControl:
    with open_database() as connection:
        row = connection.execute(
            "SELECT value FROM agent_preferences WHERE key = ?", (CONTROL_KEY,)
        ).fetchone()
    if row is None:
        return AgentControl()
    try:
        raw = json.loads(row[0])
    except (ValueError, TypeError):
        return AgentControl()
    if not isinstance(raw, dict):
        return AgentControl()
    return AgentControl(
        paused=bool(raw.get("paused", False)),
        reason=str(raw.get("reason", "")),
        updated_at=str(raw.get("updated_at", "")),
    )


def is_paused() -> bool:
    return get_control().paused


def set_control(paused: bool, reason: str = "") -> AgentControl:
    """Persist the switch. Returns the stored record."""
    record = AgentControl(paused=bool(paused), reason=reason.strip(), updated_at=_now())
    payload = json.dumps(
        {
            "paused": record.paused,
            "reason": record.reason,
            "updated_at": record.updated_at,
        }
    )
    with open_database() as connection:
        connection.execute(
            "INSERT INTO agent_preferences(key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
            "updated_at = excluded.updated_at",
            (CONTROL_KEY, payload, record.updated_at),
        )
        connection.commit()
    return record
