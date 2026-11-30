"""MEM-0: Markdown files are truth, SQLite index is a rebuildable cache."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from personal_agent.memory import files_store
from personal_agent.memory import index as memory_index
from personal_agent.memory.store import (
    delete_memory,
    list_memories,
    rebuild_from_files,
    save_memory,
    search_memories,
    update_memory,
)


@pytest.fixture()
def memory_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "memory"
    monkeypatch.setenv("AGENT_MEMORY_DIR", str(path))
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
