"""Scoped filesystem operations beyond reading.

The agent could search and read files but had no way to create, rename, move or
delete one, so a request like "rename these files" ended with the model telling
the user to do it by hand. These tools close that gap inside the configured
allowed roots, and every mutation goes through the same approval policy as any
other write.

Read-only listing is a separate tool so it does not inherit the write approval
that every mutation needs.
"""

from __future__ import annotations

import shutil
import time
import zipfile
from pathlib import Path

from personal_agent.security.scopes import allowed_roots, is_allowed

from .base import Tool, ToolDefinition, ToolResult

MAX_WRITE_CHARS = 2_000_000
MAX_LIST_ENTRIES = 200

_ACTIONS = (
    "create_folder",
    "write",
    "append",
    "copy",
    "move",
    "rename",
    "delete",
    "compress",
    "extract",
)


def _resolve(raw: object) -> Path:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("path is required")
    return Path(raw).expanduser().resolve()


def _optional(raw: object) -> Path | None:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    return _resolve(raw)


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def _inside(path: Path, root: Path) -> bool:
    try:
        return path == root or root in path.parents
    except OSError:
        return False


class ListDirectoryTool(Tool):
    definition = ToolDefinition(
        name="list_directory",
        description=(
            "List the files and folders inside a directory in an allowed root, "
            "with kind, size and modified time. Read-only."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Directory to list. Defaults to the first allowed root.",
                }
            },
            "required": [],
            "additionalProperties": False,
        },
        action_class="read",
    )

    def scope_allowed(self, args: dict[str, object]) -> bool:
        raw = args.get("path")
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            roots = allowed_roots()
            return bool(roots)
        return isinstance(raw, str) and is_allowed(raw)

    def is_mutating(self, args: dict[str, object]) -> bool:
        return False

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        raw = args.get("path")
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            roots = allowed_roots()
            if not roots:
                return ToolResult(False, "no allowed roots are configured")
            path = roots[0]
        else:
            path = _resolve(raw)
        if not is_allowed(path):
            return ToolResult(False, "path is outside the allowed scope")
        if not path.is_dir():
            return ToolResult(False, f"{path} is not a directory")

        entries: list[str] = []
        try:
            children = sorted(
                path.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower())
            )
        except OSError as exc:
            return ToolResult(False, f"cannot list {path}: {exc}")

        for child in children:
            if len(entries) >= MAX_LIST_ENTRIES:
                entries.append(f"… more than {MAX_LIST_ENTRIES} entries, showing the first")
                break
            if not is_allowed(child):
                continue
            entry: dict[str, object] = {"path": str(child), "name": child.name}
            try:
                info = child.stat()
                entry["modified"] = time.strftime(
                    "%Y-%m-%d %H:%M", time.localtime(info.st_mtime)
                )
                if child.is_dir():
                    entries.append(f"dir  {child.name}/")
                else:
                    entries.append(f"file {child.name} ({_human_size(info.st_size)})")
            except OSError:
                entries.append(f"?    {child.name}")

        if not entries:
            return ToolResult(True, f"{path} is empty")
        return ToolResult(
            True, f"{len(entries)} entries in {path}:\n" + "\n".join(entries)
        )


class FileOperationsTool(Tool):
    definition = ToolDefinition(
        name="file_operations",
        description=(
            "Change files and folders inside allowed roots: create_folder, write, "
            "append, copy, move, rename, delete, compress (zip) or extract. Use this "
            "for any filesystem change instead of telling the user to do it."
        ),
        parameters={
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": list(_ACTIONS),
                    "description": "Operation to perform.",
                },
                "path": {
                    "type": "string",
                    "description": "Source file or folder, or the file to write.",
                },
                "destination": {
                    "type": "string",
                    "description": (
                        "Target for copy/move/rename, or the .zip / extract folder. "
                        "When it is an existing directory the source name is kept."
                    ),
                },
                "content": {
                    "type": "string",
                    "description": "Text to write or append (write/append only).",
                },
                "overwrite": {
                    "type": "boolean",
                    "description": "Replace an existing file on write. Default false.",
                },
                "recursive": {
                    "type": "boolean",
                    "description": "Delete a non-empty folder, or copy a whole tree.",
                },
            },
            "required": ["action", "path"],
            "additionalProperties": False,
        },
        action_class="write",
    )

    def scope_allowed(self, args: dict[str, object]) -> bool:
        try:
            path = _resolve(args.get("path"))
            destination = _optional(args.get("destination"))
        except (ValueError, OSError, RuntimeError):
            return False
        if not is_allowed(path):
            return False
        return destination is None or is_allowed(destination)

    def risk_for(self, args: dict[str, object]) -> str:
        action = str(args.get("action", "")).lower()
        if action == "delete":
            return "destructive"
        if action == "extract":
            return "sensitive"
        return "low"

    def resource_for(self, args: dict[str, object]) -> str:
        # Approve per folder, not per file, so "organise this folder" does not
        # prompt once for every item in it.
        try:
            path = _resolve(args.get("path"))
        except (ValueError, OSError, RuntimeError):
            return "files"
        return str(path.parent)

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        action = str(args.get("action", "")).lower()
        if action not in _ACTIONS:
            return ToolResult(False, f"unknown action: {action}")
        try:
            path = _resolve(args.get("path"))
            destination = _optional(args.get("destination"))
        except (ValueError, OSError, RuntimeError) as exc:
            return ToolResult(False, str(exc))
        # Re-check at execution time, not only at prepare time.
        if not is_allowed(path):
            return ToolResult(False, "path is outside the allowed scope")
        if destination is not None and not is_allowed(destination):
            return ToolResult(False, "destination is outside the allowed scope")

        try:
            if action == "create_folder":
                path.mkdir(parents=True, exist_ok=True)
                return ToolResult(True, f"Folder ready: {path}")

            if action == "write":
                return self._write(path, args.get("content"), bool(args.get("overwrite")))

            if action == "append":
                content = args.get("content")
                if not isinstance(content, str) or not content:
                    return ToolResult(False, "content is required for append")
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("a", encoding="utf-8") as handle:
                    handle.write(content)
                return ToolResult(
                    True, f"Appended {len(content)} characters to {path}."
                )

            if action in {"copy", "move", "rename"}:
                return self._transfer(action, path, destination, bool(args.get("recursive")))

            if action == "delete":
                return self._delete(path, bool(args.get("recursive")))

            if action == "compress":
                return self._compress(path, destination)

            return self._extract(path, destination)
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            return ToolResult(False, f"{action} failed: {exc}")

    def _write(self, path: Path, content: object, overwrite: bool) -> ToolResult:
        if not isinstance(content, str) or not content:
            return ToolResult(False, "content is required for write")
        if len(content) > MAX_WRITE_CHARS:
            return ToolResult(
                False, f"content exceeds the {MAX_WRITE_CHARS} character limit"
            )
        if path.exists() and not overwrite:
            return ToolResult(
                False, f"{path} already exists; pass overwrite=true to replace it"
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        size = path.stat().st_size
        return ToolResult(True, f"Wrote {len(content)} characters to {path} ({size} bytes).")

    def _transfer(
        self, action: str, path: Path, destination: Path | None, recursive: bool
    ) -> ToolResult:
        if destination is None:
            return ToolResult(False, f"destination is required for {action}")
        if not path.exists():
            return ToolResult(False, f"{path} does not exist")

        target = destination / path.name if destination.is_dir() else destination
        if target.exists() and not (action == "copy" and path.is_dir() and recursive):
            return ToolResult(False, f"{target} already exists; choose another name")
        target.parent.mkdir(parents=True, exist_ok=True)

        if path.is_dir():
            if action == "copy":
                shutil.copytree(path, target, dirs_exist_ok=recursive)
                return ToolResult(True, f"Copied folder {path} to {target}.")
            shutil.move(str(path), str(target))
            return ToolResult(True, f"Moved folder {path} to {target}.")

        if action == "copy":
            shutil.copy2(path, target)
            return ToolResult(True, f"Copied file {path} to {target}.")
        shutil.move(str(path), str(target))
        return ToolResult(True, f"Moved file {path} to {target}.")

    def _delete(self, path: Path, recursive: bool) -> ToolResult:
        if not path.exists():
            return ToolResult(False, f"{path} does not exist")
        for root in allowed_roots():
            if path == root:
                return ToolResult(False, "refusing to delete an allowed root")
        if path.is_dir():
            remaining = [child for child in path.iterdir() if is_allowed(child)]
            if remaining and not recursive:
                return ToolResult(
                    False,
                    f"{path} is not empty; pass recursive=true to delete it and "
                    f"{len(remaining)} item(s)",
                )
            shutil.rmtree(path)
            return ToolResult(True, f"Deleted folder {path}.")
        path.unlink()
        return ToolResult(True, f"Deleted file {path}.")

    def _compress(self, path: Path, destination: Path | None) -> ToolResult:
        if not path.exists():
            return ToolResult(False, f"{path} does not exist")
        archive = destination or path.with_suffix(path.suffix + ".zip")
        if archive.suffix.lower() != ".zip":
            archive = archive.with_suffix(".zip")
        archive.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
            if path.is_dir():
                for item in path.rglob("*"):
                    if item.is_file() and is_allowed(item):
                        bundle.write(item, item.relative_to(path.parent))
            else:
                bundle.write(path, path.name)
        return ToolResult(
            True, f"Compressed {path} into {archive} ({_human_size(archive.stat().st_size)})."
        )

    def _extract(self, path: Path, destination: Path | None) -> ToolResult:
        if not path.is_file():
            return ToolResult(False, f"{path} is not a file")
        target = destination or path.with_suffix("")
        target.mkdir(parents=True, exist_ok=True)
        root = target.resolve()
        extracted = 0
        with zipfile.ZipFile(path) as bundle:
            for member in bundle.infolist():
                resolved = (root / member.filename).resolve()
                # Zip-slip guard: a member must stay inside the target folder.
                if not _inside(resolved, root):
                    continue
                bundle.extract(member, root)
                extracted += 1
        return ToolResult(True, f"Extracted {extracted} entries from {path} into {target}.")
