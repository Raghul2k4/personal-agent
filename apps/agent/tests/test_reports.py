"""Report generation tests inside a scoped root."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from personal_agent.tools.reports import CreateReportTool


@pytest.fixture(autouse=True)
def scoped(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        "personal_agent.tools.reports.is_allowed", lambda path: str(tmp_path) in str(path)
    )


def test_writes_markdown_and_refuses_overwrite(tmp_path: Path) -> None:
    tool = CreateReportTool()
    target = tmp_path / "report.md"
    result = asyncio.run(
        tool.execute({"path": str(target), "format": "md", "content": "# Report\nOK"})
    )
    assert result.ok is True
    assert "OK" in target.read_text(encoding="utf-8")

    again = asyncio.run(
        tool.execute({"path": str(target), "format": "md", "content": "new"})
    )
    assert again.ok is False
    assert "overwrite" in again.message


def test_writes_csv_and_xlsx(tmp_path: Path) -> None:
    tool = CreateReportTool()
    rows = [["a", "1"], ["b", "2"]]
    csv_path = tmp_path / "rows.csv"
    csv_result = asyncio.run(
        tool.execute(
            {
                "path": str(csv_path),
                "format": "csv",
                "headers": ["name", "value"],
                "rows": rows,
            }
        )
    )
    assert csv_result.ok is True
    assert "a,1" in csv_path.read_text(encoding="utf-8")

    xlsx_path = tmp_path / "rows.xlsx"
    xlsx_result = asyncio.run(
        tool.execute(
            {
                "path": str(xlsx_path),
                "format": "xlsx",
                "title": "Numbers",
                "headers": ["name", "value"],
                "rows": rows,
            }
        )
    )
    assert xlsx_result.ok is True
    assert xlsx_path.stat().st_size > 0


def test_outside_scope_rejected() -> None:
    outside = asyncio.run(
        CreateReportTool().execute(
            {"path": "C:\\Windows\\Temp\\evil.csv", "format": "csv"}
        )
    )
    assert outside.ok is False
    assert "scope" in outside.message
