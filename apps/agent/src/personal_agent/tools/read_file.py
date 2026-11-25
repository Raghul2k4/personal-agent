"""Read text files inside configured roots only."""

from __future__ import annotations

from pathlib import Path

from personal_agent.security.scopes import is_allowed

from .base import Tool, ToolDefinition, ToolResult

MAX_BYTES = 100_000


class ReadFileTool(Tool):
    definition = ToolDefinition(
        name="read_file",
        description="Read a text file from an allowed root.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute path to a file."}
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        action_class="read",
    )

    def scope_allowed(self, args: dict[str, object]) -> bool:
        path = args.get("path")
        return isinstance(path, str) and is_allowed(path)

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        path = Path(str(args["path"])).resolve()
        # Defence in depth: re-check at execution time, not only at prepare time.
        if not is_allowed(path):
            return ToolResult(False, "path is outside the allowed scope")
        if not path.is_file():
            return ToolResult(False, "path is not a file")
        if path.stat().st_size > MAX_BYTES:
            return ToolResult(False, f"file exceeds the {MAX_BYTES} byte limit")

        content = path.read_text(encoding="utf-8", errors="replace")
        return ToolResult(True, content)
