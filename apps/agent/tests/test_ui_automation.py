"""UI Automation tool tests using a fake accessibility tree."""

from __future__ import annotations

import asyncio
import sys
import types

import pytest

from personal_agent.tools import ui_automation as uia_tool


class FakeRect:
    """Mirrors ``uiautomation.Rect``: edges as attributes, size as *methods*."""

    def __init__(self, left: int = 10, top: int = 20, right: int = 110, bottom: int = 50):
        self.left, self.top, self.right, self.bottom = left, top, right, bottom

    def width(self) -> int:
        return self.right - self.left

    def height(self) -> int:
        return self.bottom - self.top


class FakePattern:
    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.calls: list[object] = []
        self.value = ""

    def Invoke(self) -> None:
        self.calls.append("invoke")

    def SetValue(self, value: str) -> None:
        self.calls.append(value)
        self.value = value

    @property
    def Value(self) -> str:
        return self.value


class FakeElement:
    def __init__(self, name: str, role: str) -> None:
        self.Name = name
        self.ControlTypeName = role
        self.AutomationId = name.lower()
        self.BoundingRectangle = FakeRect()
        self.patterns: dict[int, FakePattern] = {}

    def GetChildren(self) -> list[FakeElement]:
        return []

    def GetPattern(self, pattern_id: int) -> FakePattern | None:
        return self.patterns.get(pattern_id)

    def SetFocus(self) -> None:
        self.patterns[-1] = FakePattern("focus")

    def Click(self) -> None:
        self.patterns[-2] = FakePattern("click")


@pytest.fixture(autouse=True)
def fake_uia(monkeypatch: pytest.MonkeyPatch) -> None:
    module = types.ModuleType("uiautomation")
    module.PatternId = types.SimpleNamespace(InvokePattern=10000, ValuePattern=10002)
    root = FakeElement("Desktop 1", "PaneControl")
    window = FakeElement("Notepad", "WindowControl")
    children = [
        FakeElement("Save", "ButtonControl"),
        FakeElement("Text Editor", "EditControl"),
    ]
    window.GetChildren = lambda: children  # type: ignore[method-assign]
    root.GetChildren = lambda: [window]  # type: ignore[method-assign]
    module.GetRootControl = lambda: root
    module.GetForegroundControl = lambda: window
    monkeypatch.setitem(sys.modules, "uiautomation", module)


def test_list_elements() -> None:
    result = asyncio.run(
        uia_tool.UIAutomationTool().execute({"action": "list", "window": "Note"})
    )
    assert result.ok is True
    assert "[0]" in result.message
    assert "[1]" in result.message
    assert "Save" in result.message
    assert "Text Editor" in result.message


def test_click_by_snapshot_label() -> None:
    auto = sys.modules["uiautomation"]
    window = auto.GetForegroundControl()
    save = window.GetChildren()[0]
    pattern = FakePattern("invoke")
    save.patterns[auto.PatternId.InvokePattern] = pattern
    tool = uia_tool.UIAutomationTool()
    import re

    listed = asyncio.run(tool.execute({"action": "list", "window": "Note"}))
    match = re.search(r"\[(\d+)\] ButtonControl: 'Save'", listed.message)
    assert match is not None
    result = asyncio.run(tool.execute({"action": "click", "label": int(match.group(1))}))
    assert result.ok is True
    assert pattern.calls == ["invoke"]


def test_stale_label_is_refused() -> None:
    result = asyncio.run(uia_tool.UIAutomationTool().execute({"action": "click", "label": 99}))
    assert result.ok is False
    assert "stale" in result.message


def test_click_uses_invoke_pattern() -> None:
    auto = sys.modules["uiautomation"]
    window = auto.GetForegroundControl()
    save = window.GetChildren()[0]
    pattern = FakePattern("invoke")
    save.patterns[auto.PatternId.InvokePattern] = pattern
    result = asyncio.run(uia_tool.UIAutomationTool().execute({"action": "click", "name": "Save"}))
    assert result.ok is True
    assert pattern.calls == ["invoke"]


def test_set_value_uses_value_pattern() -> None:
    auto = sys.modules["uiautomation"]
    window = auto.GetForegroundControl()
    editor = window.GetChildren()[1]
    pattern = FakePattern("value")
    editor.patterns[auto.PatternId.ValuePattern] = pattern
    result = asyncio.run(
        uia_tool.UIAutomationTool().execute(
            {"action": "set_value", "name": "Text Editor", "value": "hello"}
        )
    )
    assert result.ok is True
    assert pattern.calls == ["hello"]


def test_set_value_fails_when_readback_never_matches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Slice 3: a silent set_value failure must never be reported as success."""
    auto = sys.modules["uiautomation"]
    editor = auto.GetForegroundControl().GetChildren()[1]

    class BrokenPattern(FakePattern):
        def SetValue(self, value: str) -> None:
            self.calls.append(value)

    editor.patterns[auto.PatternId.ValuePattern] = BrokenPattern("value")
    result = asyncio.run(
        uia_tool.UIAutomationTool().execute(
            {"action": "set_value", "name": "Text Editor", "value": "hello"}
        )
    )
    assert result.ok is False
    assert "not verified" in result.message
    assert len(editor.patterns[auto.PatternId.ValuePattern].calls) == 3


def test_risk_levels() -> None:
    tool = uia_tool.UIAutomationTool()
    assert tool.risk_for({"action": "list"}) == "low"
    assert tool.risk_for({"action": "click", "name": "Save"}) == "sensitive"


def test_rect_bounds_handles_method_style_size() -> None:
    """Regression: uiautomation.Rect exposes width()/height() as methods.

    Reading ``rect.width`` returned a bound method, so every element looked
    zero-sized, ``_is_hidden`` hid all of them and the accessibility tree came
    back empty for every app.
    """
    assert uia_tool.rect_bounds(FakeElement("Save", "ButtonControl")) == (10, 20, 100, 30)

    class EmptyRect:
        left = top = right = bottom = 0

    element = FakeElement("Hidden", "ButtonControl")
    element.BoundingRectangle = EmptyRect()
    assert uia_tool.rect_bounds(element) == (0, 0, 0, 0)
    assert uia_tool._is_hidden(element) is True


def test_collect_prefers_exact_name_over_substring() -> None:
    """Regression: 'Edit' must not resolve to the 'Text editor' document."""
    auto = sys.modules["uiautomation"]
    window = auto.GetForegroundControl()
    menu = FakeElement("Edit", "MenuItemControl")
    existing = window.GetChildren()
    window.GetChildren = lambda: [*existing, menu]  # type: ignore[method-assign]
    invoke = FakePattern("invoke")
    menu.patterns[auto.PatternId.InvokePattern] = invoke

    result = asyncio.run(
        uia_tool.UIAutomationTool().execute({"action": "click", "name": "Edit"})
    )
    assert result.ok is True
    assert invoke.calls == ["invoke"]
    assert "MenuItemControl" in result.message


def test_text_comparison_normalises_windows_line_endings() -> None:
    assert uia_tool._same_text("a\rb\rc", "a\nb\nc") is True
    assert uia_tool._same_text("a\r\nb", "a\nb") is True
    assert uia_tool._same_text("different", "expected") is False


def test_icon_font_glyphs_are_stripped_from_names() -> None:
    element = FakeElement("\ue711 Close", "ButtonControl")
    assert uia_tool._name_of(element) == "Close"
    assert uia_tool._clean("plain") == "plain"
