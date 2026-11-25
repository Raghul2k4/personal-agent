"""Filename search confined to configured roots."""

from __future__ import annotations

import os
from pathlib import Path

from personal_agent.security.scopes import allowed_roots, is_allowed

from .base import Tool, ToolDefinition, ToolResult

DEFAULT_LIMIT = 50
MAX_LIMIT = 200


class SearchFilesTool(Tool):
    definition = ToolDefinition(
        name="search_files",
        description="Find files by name inside configured allowed roots.",
        parameters={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Case-insensitive substring of the filename.",
                },
                "path": {
                    "type": "string",
                    "description": "Optional subfolder inside an allowed root.",
                },
                "file_type": {
                    "type": "string",
                    "description": "Optional extension filter, e.g. .txt",
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": MAX_LIMIT},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        action_class="read",
    )

    def scope_allowed(self, args: dict[str, object]) -> bool:
        if not allowed_roots():
            return False
        candidate = args.get("path")
        if candidate is None:
            return True
        return isinstance(candidate, str) and is_allowed(candidate)

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        query = str(args["query"]).lower()
        file_type = str(args.get("file_type", "")).lower().lstrip(".")
        raw_limit = args.get("limit", DEFAULT_LIMIT)
        limit = min(int(raw_limit), MAX_LIMIT) if isinstance(raw_limit, int) else DEFAULT_LIMIT

        roots = allowed_roots()
        start_paths = [Path(str(args["path"])).resolve()] if args.get("path") else roots
        matches: list[str] = []
        for start in start_paths:
            if not is_allowed(start):
                continue
            for directory, folder_names, file_names in os.walk(start):
                folder_names[:] = [
                    name for name in folder_names if is_allowed(Path(directory) / name)
                ]
                for name in file_names:
                    candidate = Path(directory) / name
                    if not is_allowed(candidate):
                        continue
                    if query not in name.lower():
                        continue
                    if file_type and not name.lower().endswith(f".{file_type}"):
                        continue
                    matches.append(str(candidate.resolve()))
                    if len(matches) >= limit:
                        return ToolResult(
                            True,
                            f"found {len(matches)} files: " + ", ".join(matches),
                        )
        if not matches:
            return ToolResult(True, "no matching files in allowed roots")
        return ToolResult(True, f"found {len(matches)} files: " + ", ".join(matches))
