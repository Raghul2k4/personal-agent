"""Desktop context snapshot tests with fake Windows APIs."""

from __future__ import annotations

import sys
import types

import pytest
from fastapi.testclient import TestClient

from personal_agent.api.app import create_app
from personal_agent.desktop_context import snapshot

TOKEN = "ctx-token"


@pytest.fixture(autouse=True)
def token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PERSONAL_AGENT_SESSION_TOKEN", TOKEN)
    monkeypatch.setenv("AGENT_PROVIDER", "mock")


def test_snapshot_reads_window_clipboard_and_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    gui = types.ModuleType("win32gui")
    gui.GetForegroundWindow = lambda: 1
    gui.GetWindowText = lambda handle: "Notepad"
    monkeypatch.setitem(sys.modules, "win32gui", gui)

    clipboard = types.ModuleType("win32clipboard")
    clipboard.CF_UNICODETEXT = 13
    clipboard.OpenClipboard = lambda: None
    clipboard.CloseClipboard = lambda: None
    clipboard.GetClipboardData = lambda kind: "copied text"
    monkeypatch.setitem(sys.modules, "win32clipboard", clipboard)

    auto = types.ModuleType("uiautomation")
    auto.PatternId = types.SimpleNamespace(TextPattern=10004)

    class FakeRange:
        def GetText(self, count: int) -> str:
            return "selected text"

    class FakePattern:
        def GetSelection(self) -> list[FakeRange]:
            return [FakeRange()]

    control = types.SimpleNamespace(
        GetPattern=lambda pattern_id: FakePattern() if pattern_id == 10004 else None
    )
    auto.GetFocusedControl = lambda: control
    monkeypatch.setitem(sys.modules, "uiautomation", auto)

    result = snapshot()
    assert result.window_title == "Notepad"
    assert result.clipboard_text == "copied text"
    assert result.selected_text == "selected text"


def test_context_endpoint_requires_auth(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "agent.db"))
    client = TestClient(create_app())
    assert client.get("/desktop/context").status_code == 401
    response = client.get(
        "/desktop/context", headers={"Authorization": f"Bearer {TOKEN}"}
    )
    assert response.status_code == 200
    assert set(response.json()) == {
        "windowTitle",
        "clipboardText",
        "selectedText",
    }
