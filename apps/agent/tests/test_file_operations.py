"""Scoped filesystem mutations: create, write, move, copy, delete, archive."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from personal_agent.storage.database import initialize
from personal_agent.tools.file_operations import FileOperationsTool, ListDirectoryTool
from personal_agent.tools.registry import ToolRegistry


@pytest.fixture()
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "allowed"
    excluded = root / "private"
    root.mkdir()
    excluded.mkdir()
    (root / "notes.txt").write_text("hello notes", encoding="utf-8")
    (root / "data.csv").write_text("a,b\n1,2", encoding="utf-8")
    (excluded / "secret.txt").write_text("hidden", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("outside", encoding="utf-8")

    monkeypatch.setenv("AGENT_ALLOWED_ROOTS", str(root))
    monkeypatch.setenv("AGENT_EXCLUDED_PATHS", str(excluded))
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "agent.db"))
    initialize(Path(tmp_path / "agent.db"))
    return root


def _run(tool: FileOperationsTool | ListDirectoryTool, **args: object) -> object:
    return asyncio.run(tool.execute(args))


def test_list_directory_shows_entries_and_hides_excluded(workspace: Path) -> None:
    result = _run(ListDirectoryTool(), path=str(workspace))
    assert result.ok
    assert "notes.txt" in result.message
    assert "data.csv" in result.message
    assert "secret.txt" not in result.message


def test_list_directory_defaults_to_first_allowed_root(workspace: Path) -> None:
    result = _run(ListDirectoryTool())
    assert result.ok
    assert "notes.txt" in result.message


def test_create_folder_and_write_file(workspace: Path) -> None:
    folder = workspace / "reports"
    made = _run(FileOperationsTool(), action="create_folder", path=str(folder))
    assert made.ok and folder.is_dir()

    target = folder / "summary.txt"
    written = _run(
        FileOperationsTool(),
        action="write",
        path=str(target),
        content="quarterly summary",
    )
    assert written.ok
    assert target.read_text(encoding="utf-8") == "quarterly summary"

    # Writing again without overwrite must not clobber the file.
    blocked = _run(FileOperationsTool(), action="write", path=str(target), content="x")
    assert not blocked.ok and "overwrite" in blocked.message
    assert target.read_text(encoding="utf-8") == "quarterly summary"

    replaced = _run(
        FileOperationsTool(),
        action="write",
        path=str(target),
        content="replaced",
        overwrite=True,
    )
    assert replaced.ok
    assert target.read_text(encoding="utf-8") == "replaced"


def test_append_keeps_existing_content(workspace: Path) -> None:
    target = workspace / "notes.txt"
    result = _run(FileOperationsTool(), action="append", path=str(target), content="!")
    assert result.ok
    assert target.read_text(encoding="utf-8") == "hello notes!"


def test_copy_move_and_rename(workspace: Path) -> None:
    source = workspace / "notes.txt"

    copied = _run(
        FileOperationsTool(),
        action="copy",
        path=str(source),
        destination=str(workspace / "notes-copy.txt"),
    )
    assert copied.ok and (workspace / "notes-copy.txt").is_file()
    assert source.is_file()

    moved = _run(
        FileOperationsTool(),
        action="move",
        path=str(workspace / "notes-copy.txt"),
        destination=str(workspace / "moved.txt"),
    )
    assert moved.ok and (workspace / "moved.txt").is_file()
    assert not (workspace / "notes-copy.txt").exists()

    renamed = _run(
        FileOperationsTool(),
        action="rename",
        path=str(workspace / "moved.txt"),
        destination=str(workspace / "renamed.txt"),
    )
    assert renamed.ok and (workspace / "renamed.txt").is_file()
    assert not (workspace / "moved.txt").exists()


def test_copy_into_existing_directory_keeps_name(workspace: Path) -> None:
    target_dir = workspace / "archive"
    target_dir.mkdir()
    result = _run(
        FileOperationsTool(),
        action="copy",
        path=str(workspace / "notes.txt"),
        destination=str(target_dir),
    )
    assert result.ok
    assert (target_dir / "notes.txt").is_file()


def test_delete_file_and_guards(workspace: Path) -> None:
    doomed = workspace / "doomed.txt"
    doomed.write_text("bye", encoding="utf-8")
    deleted = _run(FileOperationsTool(), action="delete", path=str(doomed))
    assert deleted.ok and not doomed.exists()

    folder = workspace / "full"
    folder.mkdir()
    (folder / "child.txt").write_text("x", encoding="utf-8")
    refused = _run(FileOperationsTool(), action="delete", path=str(folder))
    assert not refused.ok and "recursive" in refused.message
    assert folder.exists()

    forced = _run(
        FileOperationsTool(), action="delete", path=str(folder), recursive=True
    )
    assert forced.ok and not folder.exists()

    # Never delete the allowed root itself, even with recursive=true.
    root_guard = _run(
        FileOperationsTool(), action="delete", path=str(workspace), recursive=True
    )
    assert not root_guard.ok
    assert workspace.exists()


def test_compress_and_extract_round_trip(workspace: Path) -> None:
    folder = workspace / "bundle"
    folder.mkdir()
    (folder / "one.txt").write_text("one", encoding="utf-8")
    (folder / "two.txt").write_text("two", encoding="utf-8")

    archive = workspace / "bundle.zip"
    packed = _run(
        FileOperationsTool(),
        action="compress",
        path=str(folder),
        destination=str(archive),
    )
    assert packed.ok and archive.is_file()

    out = workspace / "unpacked"
    unpacked = _run(
        FileOperationsTool(),
        action="extract",
        path=str(archive),
        destination=str(out),
    )
    assert unpacked.ok
    extracted = {item.name for item in out.rglob("*.txt")}
    assert extracted == {"one.txt", "two.txt"}


def test_outside_paths_are_rejected(workspace: Path) -> None:
    outside = workspace.parent / "outside.txt"
    copied = _run(
        FileOperationsTool(),
        action="copy",
        path=str(workspace / "notes.txt"),
        destination=str(outside.parent / "copy.txt"),
    )
    assert not copied.ok

    deleted = _run(FileOperationsTool(), action="delete", path=str(outside))
    assert not deleted.ok
    assert outside.exists()


def test_excluded_path_cannot_be_written(workspace: Path) -> None:
    result = _run(
        FileOperationsTool(),
        action="write",
        path=str(workspace / "private" / "secret.txt"),
        content="leak",
        overwrite=True,
    )
    assert not result.ok
    assert (workspace / "private" / "secret.txt").read_text(encoding="utf-8") == "hidden"


def test_registry_requires_approval_for_writes_and_deletes(workspace: Path) -> None:
    registry = ToolRegistry()
    registry.register(FileOperationsTool())

    write = registry.prepare(
        "file_operations",
        json.dumps(
            {
                "action": "write",
                "path": str(workspace / "new.txt"),
                "content": "hi",
            }
        ),
    )
    assert write.decision.allowed and write.decision.requires_approval
    assert write.approval is not None
    # Approvals are scoped per folder, not per file.
    assert write.tool.resource_for(write.args) == str(workspace)

    delete = registry.prepare(
        "file_operations",
        json.dumps({"action": "delete", "path": str(workspace / "notes.txt")}),
    )
    assert delete.decision.requires_approval
    assert delete.risk == "destructive"

    outside = registry.prepare(
        "file_operations",
        json.dumps(
            {
                "action": "delete",
                "path": str(workspace.parent / "outside.txt"),
            }
        ),
    )
    assert not outside.decision.allowed
