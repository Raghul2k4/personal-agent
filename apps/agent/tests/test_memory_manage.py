"""MEM-2: Manage settles weights and only proposes destructive changes."""

from __future__ import annotations

from pathlib import Path

import pytest

from personal_agent.memory import files_store, manage
from personal_agent.memory import index as memory_index
from personal_agent.memory.store import save_memory, search_memories
from personal_agent.storage.database import initialize, open_database


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "memory"
    database = tmp_path / "agent.db"
    monkeypatch.setenv("AGENT_MEMORY_DIR", str(directory))
    monkeypatch.setenv("AGENT_DB_PATH", str(database))
    monkeypatch.setenv("PERSONAL_AGENT_SESSION_TOKEN", "memory-token")
    initialize(database)
    return directory


def test_retrieval_logs_access(env: Path) -> None:
    saved = save_memory("identity", "My name is Raven")
    search_memories("Raven", limit=3)
    assert memory_index.access_counts().get(saved.id) == 1


def test_sleep_settles_weights_without_changing_content(env: Path) -> None:
    saved = save_memory("identity", "My name is Raven")
    for _ in range(3):
        search_memories("Raven", limit=3)

    report = manage.sleep()
    assert report.weights_settled == 1
    record = files_store.get(saved.id)
    assert record is not None
    assert record.weight > 1.0
    assert record.content == "My name is Raven"


def test_sleep_only_proposes_duplicate_consolidation(env: Path) -> None:
    first = save_memory("preference", "I prefer dark mode")
    second = save_memory("preference", "I prefer  dark mode")

    report = manage.sleep()
    assert report.consolidation_proposals == 1
    proposals = manage.list_proposals()
    assert len(proposals) == 1
    assert proposals[0].kind == "consolidate"
    assert proposals[0].keep_id == first.id
    assert proposals[0].duplicate_ids == (second.id,)
    # Unattended sleep never invalidates anything.
    assert files_store.get(first.id).active is True
    assert files_store.get(second.id).active is True
    assert not (env / "archive").exists()


def test_approval_applies_supersede_chain(env: Path) -> None:
    first = save_memory("preference", "I prefer dark mode")
    second = save_memory("preference", "I prefer  dark mode")
    manage.sleep()
    proposal = manage.list_proposals()[0]

    assert manage.approve_proposal(proposal.id) is True
    archived = files_store.get(second.id)
    assert archived is not None and archived.active is False
    assert archived.superseded_by == first.id
    assert manage.list_proposals() == []
    assert manage.approve_proposal(proposal.id) is False  # idempotent


def test_rejecting_a_proposal_leaves_truth_untouched(env: Path) -> None:
    first = save_memory("preference", "same text")
    save_memory("preference", "same text")
    manage.sleep()
    proposal = manage.list_proposals()[0]

    assert manage.reject_proposal(proposal.id) is True
    assert manage.list_proposals() == []
    assert files_store.get(first.id).active is True


def test_proposal_caps_are_enforced(env: Path) -> None:
    # Each distinct text forms one duplicate group; six groups exceed the cap.
    for group in range(6):
        text = f"distinct memory {group}"
        save_memory("preference", text)
        save_memory("preference", text)

    report = manage.sleep()
    assert report.consolidation_proposals == manage.MAX_CONSOLIDATIONS_PER_SLEEP


def test_expiry_proposals_wait_for_approval(env: Path) -> None:
    with open_database() as connection:
        connection.execute(
            "INSERT INTO memories(id, category, content, embedding, source, "
            "created_at, updated_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("expired-1", "identity", "old fact", "[]", "user",
             "2020-01-01T00:00:00+00:00", "2020-01-01T00:00:00+00:00",
             "2020-02-01T00:00:00+00:00"),
        )
        connection.commit()
    from personal_agent.memory.migrate import migrate_database_memories

    migrate_database_memories()
    report = manage.sleep()
    assert report.expiry_proposals == 1
    assert files_store.get("expired-1").active is True
