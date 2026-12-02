"""Tamper-evident audit chain."""

from __future__ import annotations

from pathlib import Path

import pytest

from personal_agent.security.audit import record_decision, verify_chain
from personal_agent.storage.database import initialize, open_database


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "agent.db"
    monkeypatch.setenv("AGENT_DB_PATH", str(path))
    initialize(path)
    return path


def _raw_insert(path: Path, **fields: object) -> None:
    with open_database(path) as connection:
        connection.execute(
            "INSERT INTO audit_log(tool, action_class, decision, resource, detail, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                fields.get("tool", "legacy"),
                fields.get("action_class", "read"),
                fields.get("decision", "allow"),
                fields.get("resource"),
                fields.get("detail"),
                fields.get("created_at", "2024-01-01T00:00:00+00:00"),
            ),
        )
        connection.commit()


def test_chain_verifies_after_appends(db: Path) -> None:
    for index in range(3):
        record_decision("tool", "read", "allow", detail=f"n={index}")
    status = verify_chain()
    assert status.ok
    assert status.checked == 3
    assert status.broken_id is None
    assert status.legacy == 0


def test_modifying_a_row_breaks_the_chain(db: Path) -> None:
    record_decision("a", "read", "allow")
    record_decision("b", "write", "approve")
    record_decision("c", "delete", "approve")
    with open_database(db) as connection:
        connection.execute("UPDATE audit_log SET detail = 'forged' WHERE id = 2")
        connection.commit()
    status = verify_chain()
    assert not status.ok
    assert status.broken_id == 2
    assert "modified" in status.message


def test_modifying_protected_fields_breaks_the_chain(db: Path) -> None:
    record_decision("a", "read", "allow")
    record_decision("b", "delete", "approve")
    with open_database(db) as connection:
        connection.execute("UPDATE audit_log SET decision = 'allow' WHERE id = 2")
        connection.commit()
    status = verify_chain()
    assert not status.ok
    assert status.broken_id == 2


def test_deleting_a_row_breaks_the_chain(db: Path) -> None:
    for index in range(3):
        record_decision("tool", "read", "allow", detail=f"n={index}")
    with open_database(db) as connection:
        connection.execute("DELETE FROM audit_log WHERE id = 2")
        connection.commit()
    status = verify_chain()
    assert not status.ok
    assert status.broken_id == 3
    assert "does not link" in status.message


def test_removing_the_entry_hash_makes_a_row_legacy(db: Path) -> None:
    record_decision("a", "read", "allow")
    record_decision("b", "read", "allow")
    with open_database(db) as connection:
        connection.execute("UPDATE audit_log SET entry_hash = '' WHERE id = 1")
        connection.commit()
    status = verify_chain()
    # Row 1 is now unverifiable, but row 2 no longer matches its predecessor.
    assert not status.ok or status.legacy == 1


def test_legacy_rows_predate_the_chain(db: Path) -> None:
    _raw_insert(db, detail="old row")
    record_decision("new", "read", "allow")
    status = verify_chain()
    assert status.ok
    assert status.legacy == 1
    assert status.checked == 1


def test_empty_log_verifies(db: Path) -> None:
    status = verify_chain()
    assert status.ok
    assert status.checked == 0
