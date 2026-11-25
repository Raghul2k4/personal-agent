"""Slice 5 tests: configurable roots, exclusions, search, and scoped reads."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from personal_agent.security.audit import list_audit
from personal_agent.security.scopes import is_allowed
from personal_agent.storage.database import initialize, open_database
from personal_agent.tools.read_file import ReadFileTool
from personal_agent.tools.registry import ToolRegistry
from personal_agent.tools.search_files import SearchFilesTool


@pytest.fixture()
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "allowed"
    excluded = root / "private"
    root.mkdir()
    excluded.mkdir()
    (root / "notes.txt").write_text("hello notes", encoding="utf-8")
    (root / "data.csv").write_text("a,b\n1,2", encoding="utf-8")
    (excluded / "secret.txt").write_text("hidden", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")

    monkeypatch.setenv("AGENT_ALLOWED_ROOTS", str(root))
    monkeypatch.setenv("AGENT_EXCLUDED_PATHS", str(excluded))
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "agent.db"))
    initialize(Path(tmp_path / "agent.db"))
    return root


def test_scope_resolves_paths_and_honours_exclusions(workspace: Path) -> None:
    assert is_allowed(workspace / "notes.txt")
    assert not is_allowed(workspace / "private" / "secret.txt")
    assert not is_allowed(workspace.parent / "outside.txt")
    assert not is_allowed(workspace / ".." / "outside.txt")


def test_no_roots_means_no_access(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AGENT_ALLOWED_ROOTS", raising=False)
    assert not is_allowed("C:\\Windows\\System32")


def test_search_respects_query_type_exclusion_and_limit(workspace: Path) -> None:
    tool = SearchFilesTool()
    results = asyncio.run(tool.execute({"query": "txt"}))
    assert "notes.txt" in results.message
    assert "secret.txt" not in results.message

    filtered = asyncio.run(tool.execute({"query": "a", "file_type": ".csv"}))
    assert "data.csv" in filtered.message
    assert "notes.txt" not in filtered.message

    limited = asyncio.run(tool.execute({"query": "", "limit": 1}))
    assert limited.message.startswith("found 1 files:")


def test_read_file_returns_content_and_rejects_outside_paths(
    workspace: Path,
) -> None:
    tool = ReadFileTool()
    good = asyncio.run(tool.execute({"path": str(workspace / "notes.txt")}))
    assert good.ok and good.message == "hello notes"

    bad = asyncio.run(tool.execute({"path": str(workspace.parent / "outside.txt")}))
    assert not bad.ok

    registry = ToolRegistry()
    registry.register(tool)
    prepared = registry.prepare(
        "read_file", json.dumps({"path": str(workspace.parent / "outside.txt")})
    )
    assert not prepared.decision.allowed
    assert asyncio.run(registry.finish(prepared, None)).ok is False

    with open_database() as connection:
        decisions = [row["decision"] for row in list_audit(connection)]
    assert "deny" in decisions


def test_registry_advertises_file_tools() -> None:
    registry = ToolRegistry()
    registry.register(SearchFilesTool())
    registry.register(ReadFileTool())
    names = {item["function"]["name"] for item in registry.definitions()}
    assert names == {"search_files", "read_file"}
