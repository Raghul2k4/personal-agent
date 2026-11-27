"""Create text, Markdown, CSV and XLSX reports inside configured roots."""

from __future__ import annotations

import csv
from pathlib import Path

from personal_agent.security.scopes import is_allowed

from .base import Tool, ToolDefinition, ToolResult

FORMATS = ("txt", "md", "csv", "xlsx")


def _rows(args: dict[str, object]) -> list[list[str]]:
    raw = args.get("rows", [])
    if not isinstance(raw, list):
        return []
    result: list[list[str]] = []
    for item in raw:
        if isinstance(item, list):
            result.append([str(value) for value in item])
        elif isinstance(item, dict):
            result.append([str(value) for value in item.values()])
    return result


class CreateReportTool(Tool):
    definition = ToolDefinition(
        name="create_report",
        description=(
            "Write a report file (txt, md, csv or xlsx) inside an allowed root. "
            "Use 'content' for text/markdown and 'rows' with optional 'headers' "
            "for csv/xlsx. Requires approval."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute output path."},
                "format": {"type": "string", "enum": list(FORMATS)},
                "content": {"type": "string"},
                "headers": {"type": "array", "items": {"type": "string"}},
                "rows": {"type": "array"},
                "title": {"type": "string"},
                "overwrite": {"type": "boolean"},
            },
            "required": ["path", "format"],
            "additionalProperties": False,
        },
        action_class="write",
    )

    def scope_allowed(self, args: dict[str, object]) -> bool:
        value = args.get("path")
        return isinstance(value, str) and is_allowed(value)

    def risk_for(self, args: dict[str, object]) -> str:
        return "sensitive"

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        raw_path = str(args.get("path", "")).strip()
        if not raw_path:
            return ToolResult(False, "An output path is required")
        path = Path(raw_path).resolve()
        if not is_allowed(path):
            return ToolResult(False, "path is outside the allowed scope")
        fmt = str(args.get("format", "txt")).strip().lower()
        if fmt not in FORMATS:
            return ToolResult(False, f"Unsupported format: {fmt}")
        if path.exists() and not bool(args.get("overwrite", False)):
            return ToolResult(False, "file already exists; set overwrite=true to replace it")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if fmt in {"txt", "md"}:
                path.write_text(str(args.get("content", "")), encoding="utf-8")
            elif fmt == "csv":
                with path.open("w", encoding="utf-8", newline="") as handle:
                    writer = csv.writer(handle)
                    headers = args.get("headers")
                    if isinstance(headers, list) and headers:
                        writer.writerow([str(value) for value in headers])
                    for row in _rows(args):
                        writer.writerow(row)
            else:
                from openpyxl import Workbook

                book = Workbook()
                sheet = book.active
                sheet.title = str(args.get("title", "Report"))[:31] or "Report"
                headers = args.get("headers")
                if isinstance(headers, list) and headers:
                    sheet.append([str(value) for value in headers])
                for row in _rows(args):
                    sheet.append(row)
                book.save(path)
        except Exception as exc:
            return ToolResult(False, f"Could not write report: {exc}")
        return ToolResult(True, f"Created {fmt.upper()} report at {path}")
