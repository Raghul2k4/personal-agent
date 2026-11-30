"""Slice 8 tests: extraction, retrieval, editing, and history separation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from personal_agent.api.app import create_app
from personal_agent.memory.extract import extract_memories
from personal_agent.memory.store import (
    delete_memory,
    get_memory,
    list_memories,
    save_memory,
    search_memories,
    update_memory,
)
from personal_agent.storage.database import initialize, open_database


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "agent.db"
    monkeypatch.setenv("AGENT_DB_PATH", str(path))
    monkeypatch.setenv("AGENT_MEMORY_DIR", str(tmp_path / "memory"))
    monkeypatch.setenv("PERSONAL_AGENT_SESSION_TOKEN", "memory-token")
    monkeypatch.setenv("AGENT_PROVIDER", "mock")
    monkeypatch.delenv("AGENT_PERSONALITY", raising=False)
    initialize(path)
    return path


def _auth() -> dict[str, str]:
    return {"Authorization": "Bearer memory-token"}


def test_extraction_only_matches_explicit_signals() -> None:
    assert [(item.category, item.content) for item in extract_memories("I prefer dark mode")] == [
        ("preference", "dark mode")
    ]
    assert [item.content for item in extract_memories("My name is Raven")] == ["Raven"]
    assert [item.content for item in extract_memories("Remember that I use Linux")] == [
        "I use Linux"
    ]
    assert extract_memories("What is the weather?") == []
    assert extract_memories("Do you prefer tea?") == []


def test_store_round_trip_and_embedding_deletion(db: Path) -> None:
    memory = save_memory("preference", "dark mode")
    assert [item.id for item in list_memories()] == [memory.id]

    updated = update_memory(memory.id, content="light mode", category="style")
    assert updated is not None
    assert updated.content == "light mode"
    assert updated.category == "style"
    assert updated.embedding != memory.embedding

    assert delete_memory(memory.id)
    assert get_memory(memory.id) is None
    with open_database() as connection:
        rows = connection.execute("SELECT * FROM memories WHERE id = ?", (memory.id,)).fetchall()
    assert rows == []
    with open_database() as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert "messages" in tables and "memories" in tables  # separate stores


def test_retrieval_ranks_relevant_memory(db: Path) -> None:
    save_memory("identity", "My name is Raven")
    preferred = save_memory("preference", "I prefer dark mode and tea")
    ranked = search_memories("prefer dark mode", limit=2)
    assert ranked
    assert ranked[0][0].id == preferred.id


def test_stream_saves_memory_and_api_can_edit_and_delete(db: Path) -> None:
    client = TestClient(create_app())
    with client.stream(
        "POST",
        "/chat/stream",
        headers=_auth(),
        json={"message": "I prefer dark mode"},
    ) as response:
        events = [
            json.loads(line.removeprefix("data:"))
            for line in response.iter_lines()
            if line.startswith("data:")
        ]
    saved = [item for item in events if item["type"] == "memory-saved"]
    assert len(saved) == 1
    assert saved[0]["content"] == "dark mode"

    memories = client.get("/memories", headers=_auth()).json()
    assert len(memories) == 1
    memory_id = memories[0]["id"]

    edited = client.patch(
        f"/memories/{memory_id}", headers=_auth(), json={"content": "light mode"}
    )
    assert edited.status_code == 200
    assert edited.json()["content"] == "light mode"

    deleted = client.delete(f"/memories/{memory_id}", headers=_auth())
    assert deleted.status_code == 200
    assert client.get("/memories", headers=_auth()).json() == []


def test_irrelevant_chat_creates_no_memory(db: Path) -> None:
    client = TestClient(create_app())
    with client.stream(
        "POST",
        "/chat/stream",
        headers=_auth(),
        json={"message": "what time is it?"},
    ) as response:
        list(response.iter_lines())
    assert client.get("/memories", headers=_auth()).json() == []


def test_supersede_and_manage_endpoints(db: Path) -> None:
    client = TestClient(create_app())
    original = save_memory("preference", "I prefer dark mode")
    save_memory("preference", "I prefer  dark mode")
    save_memory("preference", "I prefer   dark mode")

    replaced = client.post(
        f"/memories/{original.id}/supersede",
        headers=_auth(),
        json={"content": "I prefer light mode"},
    )
    assert replaced.status_code == 200
    assert replaced.json()["content"] == "I prefer light mode"
    active_ids = [item["id"] for item in client.get("/memories", headers=_auth()).json()]
    assert original.id not in active_ids

    report = client.post("/memories/manage/sleep", headers=_auth()).json()
    assert report["consolidationProposals"] >= 1
    proposals = client.get("/memories/proposals", headers=_auth()).json()
    assert proposals and proposals[0]["kind"] == "consolidate"

    approved = client.post(
        f"/memories/proposals/{proposals[0]['id']}/approve", headers=_auth()
    )
    assert approved.status_code == 200
    active_ids = [item["id"] for item in client.get("/memories", headers=_auth()).json()]
    assert all(item not in active_ids for item in proposals[0]["duplicateIds"])
    assert proposals[0]["keepId"] in active_ids
