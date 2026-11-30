"""MEM-0: Markdown files are truth, SQLite index is a rebuildable cache."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from personal_agent.memory import files_store
from personal_agent.memory import index as memory_index
from personal_agent.memory.migrate import migrate_database_memories
from personal_agent.memory.store import (
    delete_memory,
    list_memories,
    rebuild_from_files,
    save_memory,
    search_memories,
    update_memory,
)
from personal_agent.storage.database import initialize, open_database


@pytest.fixture()
def memory_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "memory"
    monkeypatch.setenv("AGENT_MEMORY_DIR", str(path))
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "agent.db"))
    monkeypatch.setenv("PERSONAL_AGENT_SESSION_TOKEN", "memory-token")
    initialize(tmp_path / "agent.db")
    return path


def test_memory_is_a_readable_markdown_file(memory_dir: Path) -> None:
    memory = save_memory("preference", "I prefer dark mode")
    path = memory_dir / "preference" / f"{memory.id}.md"
    assert path.is_file()
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    assert "\nI prefer dark mode\n" in text
    meta = json.loads(text.split("---\n", 2)[1])
    assert meta["category"] == "preference"
    assert meta["source"] == "user"
    assert meta["invalid_at"] is None


def test_deleting_the_index_loses_no_knowledge(memory_dir: Path) -> None:
    saved = save_memory("identity", "My name is Raven")
    memory_index.drop()
    assert not memory_index.db_path().exists()

    assert rebuild_from_files() == 1
    assert [item.id for item in list_memories()] == [saved.id]
    ranked = search_memories("name Raven", limit=3)
    assert ranked and ranked[0][0].id == saved.id


def test_search_rebuilds_a_missing_index_once(memory_dir: Path) -> None:
    saved = save_memory("identity", "My name is Raven")
    memory_index.drop()
    assert not memory_index.db_path().exists()

    ranked = search_memories("Raven", limit=3)
    assert ranked and ranked[0][0].id == saved.id
    assert memory_index.db_path().exists()


def test_single_write_path_updates_file_and_index(memory_dir: Path) -> None:
    saved = save_memory("preference", "dark mode")
    changed = update_memory(saved.id, content="light mode", category="style")

    assert changed is not None
    old = memory_dir / "preference" / f"{saved.id}.md"
    new = memory_dir / "style" / f"{saved.id}.md"
    assert not old.exists()
    assert "light mode" in new.read_text(encoding="utf-8")
    assert search_memories("light mode", limit=3)[0][0].content == "light mode"


def test_delete_archives_instead_of_erasing(memory_dir: Path) -> None:
    saved = save_memory("identity", "My name is Raven")
    assert delete_memory(saved.id)

    archived = memory_dir / "archive" / f"{saved.id}.md"
    assert archived.is_file()
    assert files_store.get(saved.id) is not None
    assert files_store.get(saved.id).active is False
    assert all(item.id != saved.id for item in files_store.all_records())
    assert not search_memories("Raven", limit=3)

    # A history read still sees the superseded material.
    assert any(
        item.id == saved.id for item in files_store.all_records(include_invalid=True)
    )


def test_supersede_keeps_the_chain(memory_dir: Path) -> None:
    old = save_memory("preference", "old choice")
    new = save_memory("preference", "new choice")
    archived = files_store.invalidate(old.id, superseded_by=new.id)

    assert archived is not None
    assert archived.superseded_by == new.id
    assert archived.invalid_at is not None


def test_malformed_frontmatter_is_rejected(memory_dir: Path) -> None:
    bad = memory_dir / "preference" / "bad.md"
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_text("---\n{\"id\": \"../escape\"}\n---\nhello\n", encoding="utf-8")

    assert files_store._read_path(bad) is None
    with pytest.raises(files_store.MemoryFileError):
        files_store.parse(bad.read_text(encoding="utf-8"))


def test_legacy_database_rows_migrate_into_files(memory_dir: Path) -> None:
    with open_database() as connection:
        connection.execute(
            "INSERT INTO memories(id, category, content, embedding, source, "
            "created_at, updated_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
            ("legacy-id", "Old Category", "Raven uses Linux", "[]", "user",
             "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"),
        )
        connection.commit()

    assert migrate_database_memories() == 1
    record = files_store.get("legacy-id")
    assert record is not None
    assert record.category == "old-category"
    assert record.content == "Raven uses Linux"
    assert record.provenance == "migrated-from-database"
    assert migrate_database_memories() == 0  # idempotent

    memory_index.drop()
    assert search_memories("Linux", limit=3)[0][0].id == "legacy-id"


def test_ranking_survives_fts_failure(
    memory_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_memory("identity", "My name is Raven")
    preferred = save_memory("preference", "I prefer dark mode and tea")

    ranked = search_memories("prefer dark mode", limit=3)
    assert ranked[0][0].id == preferred.id
    assert all(ranked[i][1] >= ranked[i + 1][1] for i in range(len(ranked) - 1))

    def fake_session() -> object:
        class Cursor:
            def __init__(self, rows: object) -> None:
                self.rows = rows

            def fetchall(self) -> object:
                return self.rows

        class FakeConnection:
            def __enter__(self) -> FakeConnection:
                return self

            def __exit__(self, *args: object) -> bool:
                return False

            def execute(self, query: str, params: object = ()) -> object:
                if "MATCH" in query:
                    raise memory_index.sqlite3.OperationalError("fts disabled")
                real = memory_index.connect()
                try:
                    return Cursor(real.execute(query, params).fetchall())
                finally:
                    real.close()

            def executemany(self, query: str, rows: object) -> None:
                real = memory_index.connect()
                try:
                    real.executemany(query, rows)
                finally:
                    real.close()

        return FakeConnection()

    monkeypatch.setattr(memory_index, "session", fake_session)
    fallback = search_memories("prefer dark mode", limit=3)
    assert fallback and fallback[0][0].id == preferred.id
