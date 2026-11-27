"""Read PDF, DOCX, XLSX, CSV and text files inside configured scopes."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from personal_agent.security.scopes import is_allowed

from .base import Tool, ToolDefinition, ToolResult

MAX_CHARS = 12_000


def extract_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return "\n\n".join(page.extract_text() or "" for page in reader.pages[:60])

    if suffix == ".docx":
        from docx import Document

        document = Document(str(path))
        parts = [p.text for p in document.paragraphs if p.text.strip()]
        for table in document.tables[:20]:
            for row in table.rows:
                parts.append(" | ".join(cell.text.strip() for cell in row.cells))
        return "\n".join(parts)

    if suffix == ".xlsx":
        from openpyxl import load_workbook

        book = load_workbook(str(path), read_only=True, data_only=True)
        lines: list[str] = []
        for sheet in book.worksheets[:10]:
            lines.append(f"# Sheet: {sheet.title}")
            for index, row in enumerate(sheet.iter_rows(values_only=True)):
                if index >= 200:
                    lines.append("... (rows truncated)")
                    break
                lines.append(" | ".join("" if value is None else str(value) for value in row))
        book.close()
        return "\n".join(lines)

    if suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
            reader = csv.reader(handle)
            return "\n".join(
                " | ".join(row) for index, row in enumerate(reader) if index < 500
            )

    if suffix in {".txt", ".md"}:
        return path.read_text(encoding="utf-8", errors="replace")

    if suffix == ".json":
        payload = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        return json.dumps(payload, indent=2, ensure_ascii=False)

    raise ValueError(f"unsupported document type: {suffix or '(none)'}")


class ReadDocumentTool(Tool):
    definition = ToolDefinition(
        name="read_document",
        description=(
            "Extract text from a PDF, Word (.docx), Excel (.xlsx), CSV, JSON or "
            "text file in an allowed root. Use it to summarise documents or "
            "find information inside them."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute path to a document."}
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        action_class="read",
    )

    def scope_allowed(self, args: dict[str, object]) -> bool:
        value = args.get("path")
        return isinstance(value, str) and is_allowed(value)

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        path = Path(str(args.get("path", ""))).resolve()
        if not is_allowed(path):
            return ToolResult(False, "path is outside the allowed scope")
        if not path.is_file():
            return ToolResult(False, "path is not a file")
        try:
            text = extract_text(path)
        except Exception as exc:
            return ToolResult(False, f"could not read document: {exc}")
        truncated = len(text) > MAX_CHARS
        preview = text[:MAX_CHARS]
        header = f"{path.name} ({path.suffix.lower() or 'file'})"
        if truncated:
            header += f" — truncated to {MAX_CHARS} characters"
        return ToolResult(True, f"{header}\n\n{preview}")
