"""Window resolution must survive title changes and prefer on-screen windows."""

from __future__ import annotations

import sys
import types

import pytest

from personal_agent.tools import windows
from personal_agent.tools.desktop_input import DesktopInputTool
from personal_agent.tools.ui_automation import UIAutomationTool
from personal_agent.tools.windows import WindowControlTool


@pytest.fixture(autouse=True)
def clear_cache() -> None:
    windows._WINDOW_CACHE.clear()


def _fake_win32(monkeypatch: pytest.MonkeyPatch, iconic: set[int] | None = None) -> None:
    iconic = iconic or set()

    def rect(handle: int) -> tuple[int, int, int, int]:
        # Handle 1 is a tiny phantom host; handle 2 is the real, large app window.
        return (0, 0, 100, 100) if handle == 1 else (0, 0, 1200, 800)

    fake = types.ModuleType("win32gui")
    fake.IsIconic = lambda handle: handle in iconic
    fake.GetWindowRect = rect
    fake.IsWindowVisible = lambda handle: True
    fake.GetWindowTextLength = lambda handle: 0
    fake.GetWindowText = lambda handle: ""
    fake.EnumWindows = lambda cb, _: None
    fake.ShowWindow = lambda h, c: None
    fake.PostMessage = lambda h, m, w, unused: None
    monkeypatch.setitem(sys.modules, "win32gui", fake)
    monkeypatch.setattr(windows, "_pid_of", lambda handle: 4242)


def test_resolution_survives_title_change(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_win32(monkeypatch)
    monkeypatch.setattr(
        windows, "_windows", lambda: [(2, "Untitled - Notepad")]
    )

    first = windows.resolve_window("Untitled - Notepad")
    assert first is not None
    assert first[0] == 2

    # Editing content changes the title. The cached HWND must still resolve.
    monkeypatch.setattr(windows, "_windows", lambda: [(2, "*line one - Notepad")])
    second = windows.resolve_window("Untitled - Notepad")
    assert second is not None
    assert second[0] == 2
    assert second[1] == "*line one - Notepad"


def test_resolution_follows_pid_when_hwnd_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_win32(monkeypatch)
    monkeypatch.setattr(windows, "_windows", lambda: [(2, "Untitled - Notepad")])
    assert windows.resolve_window("Untitled - Notepad") is not None

    # Some apps recreate their top-level window while remaining the same process.
    monkeypatch.setattr(windows, "_windows", lambda: [(7, "*edited - Notepad")])
    match = windows.resolve_window("Untitled - Notepad")
    assert match is not None
    assert match == (7, "*edited - Notepad")


def test_on_screen_window_beats_minimised_duplicate(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_win32(monkeypatch, iconic={1})
    monkeypatch.setattr(
        windows,
        "_windows",
        lambda: [(1, "Notepad"), (2, "*draft - Notepad")],
    )
    match = windows.resolve_window("Notepad")
    assert match is not None
    assert match[0] == 2


def test_read_actions_are_never_replayed_by_idempotency() -> None:
    """A repeated verification read must observe current state, not a cache."""
    ui = UIAutomationTool()
    for action in ("windows", "list", "read", "wait"):
        assert ui.is_mutating({"action": action}) is False
    for action in ("click", "set_text", "keys", "scroll"):
        assert ui.is_mutating({"action": action}) is True

    assert WindowControlTool().is_mutating({"action": "list"}) is False
    assert WindowControlTool().is_mutating({"action": "close"}) is True
    assert DesktopInputTool().is_mutating({"action": "cursor_position"}) is False
    assert DesktopInputTool().is_mutating({"action": "click"}) is True
