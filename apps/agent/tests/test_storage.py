"""Slice 3 tests: migrations, repository behaviour, and history/memory separation."""

from __future__ import annotations

from pathlib import Path

import pytest

from personal_agent.storage.conversations import (
    append_message,
    create_conversation,
    get_messages,
    list_conversations,
)
from personal_agent.storage.database import initialize, open_database, rollback_last


@pytest.fixture()
def db(tmp_path: Path) -> Path:
    path = tmp_path / "agent.db"
    initialize(path)
    return path


def test_initial_migration_creates_history_tables(db: Path) -> None:
    with open_database(db) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert {"conversations", "messages", "memories", "schema_migrations"} <= tables
    # Memory is a separate table: raw history is never written into it.
    with open_database(db) as connection:
        assert connection.execute("SELECT count(*) FROM memories").fetchone()[0] == 0


def test_conversation_round_trip(db: Path) -> None:
    with open_database(db) as connection:
        conversation = create_conversation(connection, title="First chat")
        append_message(connection, conversation.id, "user", "hello")
        append_message(connection, conversation.id, "assistant", "echo: hello")

        assert [message.content for message in get_messages(connection, conversation.id)] == [
            "hello",
            "echo: hello",
        ]
        assert [item.id for item in list_conversations(connection)] == [conversation.id]


def test_messages_are_cascaded_on_conversation_delete(db: Path) -> None:
    with open_database(db) as connection:
        conversation = create_conversation(connection)
        append_message(connection, conversation.id, "user", "hello")
        connection.execute("DELETE FROM conversations WHERE id = ?", (conversation.id,))
        connection.commit()
        assert get_messages(connection, conversation.id) == []


def test_rollback_is_reversible(db: Path) -> None:
    with open_database(db) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert {"audit_log", "approvals"} <= tables

    assert rollback_last(db) == "017_jobs"
    assert rollback_last(db) == "016_audit_chain"
    assert rollback_last(db) == "015_mcp_auth_mode"
    assert rollback_last(db) == "014_mcp_tool_permission"
    assert rollback_last(db) == "013_mcp_transport"
    assert rollback_last(db) == "012_checkpoints"
    with open_database(db) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert "graph_checkpoints" not in tables

    assert rollback_last(db) == "011_preferences"
    with open_database(db) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert "agent_preferences" not in tables

    assert rollback_last(db) == "010_summaries"
    with open_database(db) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert "conversation_summaries" not in tables

    assert rollback_last(db) == "009_connectors"
    with open_database(db) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert "connector_settings" not in tables

    assert rollback_last(db) == "008_mobile"
    with open_database(db) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert "mobile_devices" not in tables
    assert "mobile_tasks" not in tables

    assert rollback_last(db) == "007_automations"
    with open_database(db) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert "automations" not in tables
    assert "notifications" not in tables

    assert rollback_last(db) == "006_calendar"
    with open_database(db) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert "calendar_events" not in tables

    assert rollback_last(db) == "005_mcp"
    with open_database(db) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert "mcp_servers" not in tables
    assert "mcp_tools" not in tables

    assert rollback_last(db) == "004_memories"
    with open_database(db) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert "memories" not in tables

    assert rollback_last(db) == "003_tasks"
    with open_database(db) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert "tasks" not in tables
    assert "task_steps" not in tables

    assert rollback_last(db) == "002_tools"
    with open_database(db) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert "audit_log" not in tables
    assert "approvals" not in tables

    assert rollback_last(db) == "001_initial"
    with open_database(db) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert "conversations" not in tables
    assert "messages" not in tables

    initialize(db)
    with open_database(db) as connection:
        assert create_conversation(connection).id
