"""Tests for DesktopInputTool (mouse/keyboard automation)."""

from __future__ import annotations

import asyncio

import pytest

from personal_agent.tools.desktop_input import DesktopInputTool, _resolve_vk


def test_risk_classification() -> None:
    tool = DesktopInputTool()
    assert tool.risk_for({"action": "cursor_position"}) == "low"
    assert tool.risk_for({"action": "click"}) == "sensitive"
    assert tool.risk_for({"action": "type", "text": "hi"}) == "sensitive"
    assert tool.risk_for({"action": "key", "keys": ["ctrl", "c"]}) == "sensitive"


def test_key_resolution() -> None:
    assert _resolve_vk("ctrl") == 0x11
    assert _resolve_vk("enter") == 0x0D
    assert _resolve_vk("a") == ord("A")
    assert _resolve_vk("F5") == 0x74
    with pytest.raises(ValueError):
        _resolve_vk("not_a_real_key_name")


def test_desktop_input_actions_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, object]] = []
    monkeypatch.setattr(
        "personal_agent.tools.desktop_input._get_cursor_and_screen",
        lambda: (120, 240, 1920, 1080),
    )
    monkeypatch.setattr(
        "personal_agent.tools.desktop_input._mouse_click",
        lambda btn, x, y: calls.append(("click", (btn, x, y))) or f"Clicked {btn}",
    )
    monkeypatch.setattr(
        "personal_agent.tools.desktop_input._type_text",
        lambda text: calls.append(("type", text)) or f"Typed {len(text)}",
    )
    monkeypatch.setattr(
        "personal_agent.tools.desktop_input._press_keys",
        lambda keys: calls.append(("key", keys)) or f"Pressed {keys}",
    )

    tool = DesktopInputTool()
    pos = asyncio.run(tool.execute({"action": "cursor_position"}))
    assert pos.ok and "120, 240" in pos.message and "1920x1080" in pos.message

    click = asyncio.run(tool.execute({"action": "click", "x": 50, "y": 60, "button": "double"}))
    assert click.ok

    typed = asyncio.run(tool.execute({"action": "type", "text": "hello"}))
    assert typed.ok

    pressed = asyncio.run(tool.execute({"action": "key", "keys": ["ctrl", "s"]}))
    assert pressed.ok

    assert calls == [
        ("click", ("double", 50, 60)),
        ("type", "hello"),
        ("key", ["ctrl", "s"]),
    ]


def test_input_focuses_requested_window(monkeypatch: pytest.MonkeyPatch) -> None:
    focused: list[str] = []
    monkeypatch.setattr(
        "personal_agent.tools.desktop_input._focus_window",
        lambda title: focused.append(title) or f"Focused {title}",
    )
    monkeypatch.setattr(
        "personal_agent.tools.desktop_input._type_text",
        lambda text: f"Typed {len(text)}",
    )

    result = asyncio.run(
        DesktopInputTool().execute({"action": "type", "text": "hi", "window": "Notepad"})
    )
    assert result.ok
    assert focused == ["Notepad"]


def test_desktop_input_validation() -> None:
    tool = DesktopInputTool()
    assert not asyncio.run(tool.execute({"action": "move", "x": 10})).ok
    assert not asyncio.run(tool.execute({"action": "click", "x": 10})).ok
    assert not asyncio.run(tool.execute({"action": "scroll", "amount": 0})).ok
    assert not asyncio.run(tool.execute({"action": "scroll", "amount": 500})).ok
    assert not asyncio.run(tool.execute({"action": "type", "text": ""})).ok
    assert not asyncio.run(tool.execute({"action": "type", "text": "bad\x00char"})).ok
    assert not asyncio.run(tool.execute({"action": "key", "keys": []})).ok
    assert not asyncio.run(tool.execute({"action": "key", "keys": ["a", "a"]})).ok
    assert not asyncio.run(tool.execute({"action": "key", "keys": ["win", "r"]})).ok
    assert not tool.scope_allowed({"action": "key", "keys": ["ctrl", "shift", "esc"]})
    assert tool.risk_for({"action": "key", "keys": ["alt", "f4"]}) == "destructive"
    assert tool.risk_for({"action": "key", "keys": ["win", "d"]}) == "destructive"


def test_out_of_bounds_coordinates_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "personal_agent.tools.desktop_input._get_virtual_bounds",
        lambda: (0, 0, 1920, 1080),
    )
    tool = DesktopInputTool()
    res = asyncio.run(tool.execute({"action": "move", "x": 5000, "y": 500}))
    assert not res.ok
    assert "outside screen bounds" in res.message
