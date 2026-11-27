"""P2 document readers and browser automation tests."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from personal_agent.tools import browser as browser_tool
from personal_agent.tools.documents import ReadDocumentTool, extract_text


def test_document_reader_respects_scope(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("personal_agent.tools.documents.is_allowed", lambda p: False)
    tool = ReadDocumentTool()
    assert tool.scope_allowed({"path": str(tmp_path / "a.pdf")}) is False
    result = asyncio.run(tool.execute({"path": str(tmp_path / "a.pdf")}))
    assert result.ok is False
    assert "outside" in result.message


def test_csv_and_text_extraction(tmp_path: Path) -> None:
    csv_file = tmp_path / "rows.csv"
    csv_file.write_text("name,age\nAria,31\nBob,28\n", encoding="utf-8")
    assert "Aria | 31" in extract_text(csv_file)

    text_file = tmp_path / "notes.md"
    text_file.write_text("# Hello\nworld", encoding="utf-8")
    assert extract_text(text_file) == "# Hello\nworld"


def test_xlsx_extraction(tmp_path: Path) -> None:
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.append(["item", "qty"])
    sheet.append(["pen", 4])
    path = tmp_path / "stock.xlsx"
    book.save(path)
    text = extract_text(path)
    assert "Sheet" in text
    assert "pen | 4" in text


def test_unsupported_document_type(tmp_path: Path) -> None:
    path = tmp_path / "thing.bin"
    path.write_bytes(b"x")
    with pytest.raises(ValueError, match="unsupported"):
        extract_text(path)


def test_browser_risk_and_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    tool = browser_tool.BrowserTool()
    assert tool.risk_for({"action": "read", "url": "https://example.com"}) == "low"
    assert tool.risk_for({"action": "fill", "url": "https://example.com"}) == "sensitive"
    with pytest.raises(ValueError, match="http"):
        browser_tool._validate_url("file:///C:/secret.txt")


def test_browser_execute_uses_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        browser_tool, "_run", lambda action, args: f"Title: Demo\n{args['url']}"
    )
    result = asyncio.run(
        browser_tool.BrowserTool().execute(
            {"action": "read", "url": "https://example.com"}
        )
    )
    assert result.ok is True
    assert "Title: Demo" in result.message
