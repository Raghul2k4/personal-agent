"""Tests for the PyAutoGUI image-location fallback tool."""

from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path

import pytest

from personal_agent.tools import pyautogui_fallback as fallback


class FakeSize:
    width = 1366
    height = 768


class FakePyAutoGUI(types.ModuleType):
    def __init__(self, box: tuple[int, int, int, int] | None = (100, 200, 40, 20)) -> None:
        super().__init__("pyautogui")
        self.box = box
        self.calls: list[tuple[str, bool]] = []

    def size(self) -> FakeSize:
        return FakeSize()

    def locateOnScreen(
        self, path: str, grayscale: bool = False
    ) -> tuple[int, int, int, int] | None:
        self.calls.append((path, grayscale))
        return self.box


@pytest.fixture(autouse=True)
def fake_pyautogui(monkeypatch: pytest.MonkeyPatch) -> FakePyAutoGUI:
    module = FakePyAutoGUI()
    monkeypatch.setitem(sys.modules, "pyautogui", module)
    monkeypatch.setattr(fallback, "is_allowed", lambda path: True)
    return module


def _image(tmp_path: Path) -> str:
    path = tmp_path / "button.png"
    path.write_bytes(b"png")
    return str(path)


def test_locate_returns_center_and_uses_grayscale(
    tmp_path: Path, fake_pyautogui: FakePyAutoGUI
) -> None:
    image = _image(tmp_path)
    result = asyncio.run(
        fallback.PyAutoGUIFallbackTool().execute({"action": "locate", "image": image})
    )
    assert result.ok is True
    assert "x=120, y=210" in result.message
    assert "desktop_input" in result.message
    assert fake_pyautogui.calls == [(image, True)]


def test_locate_not_found(tmp_path: Path, fake_pyautogui: FakePyAutoGUI) -> None:
    fake_pyautogui.box = None
    result = asyncio.run(
        fallback.PyAutoGUIFallbackTool().execute({"action": "locate", "image": _image(tmp_path)})
    )
    assert result.ok is True
    assert "not found" in result.message.lower()


def test_locate_rejects_out_of_scope_image(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fallback, "is_allowed", lambda path: False)
    result = asyncio.run(
        fallback.PyAutoGUIFallbackTool().execute({"action": "locate", "image": _image(tmp_path)})
    )
    assert result.ok is False
    assert "outside the allowed scope" in result.message


def test_screen_size() -> None:
    result = asyncio.run(fallback.PyAutoGUIFallbackTool().execute({"action": "screen_size"}))
    assert result.ok is True
    assert "1366x768" in result.message


def test_risk_and_scope_levels(tmp_path: Path) -> None:
    tool = fallback.PyAutoGUIFallbackTool()
    assert tool.risk_for({"action": "screen_size"}) == "low"
    assert tool.risk_for({"action": "locate"}) == "sensitive"
    assert tool.scope_allowed({"action": "locate", "image": _image(tmp_path)}) is True
    assert tool.scope_allowed({"action": "locate"}) is False
    assert tool.scope_allowed({"action": "screen_size"}) is True


def test_missing_pyautogui_is_reported(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setitem(sys.modules, "pyautogui", None)
    result = asyncio.run(
        fallback.PyAutoGUIFallbackTool().execute({"action": "locate", "image": _image(tmp_path)})
    )
    assert result.ok is False
    assert "not installed" in result.message


def test_cancellation_before_search(tmp_path: Path) -> None:
    result = asyncio.run(
        fallback.PyAutoGUIFallbackTool().execute(
            {"action": "locate", "image": _image(tmp_path)}, should_cancel=lambda: True
        )
    )
    assert result.ok is False
    assert "Cancelled" in result.message
