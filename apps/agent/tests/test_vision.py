"""P2 screen understanding and window control tests."""

from __future__ import annotations

import asyncio
import struct
import sys
import types

import httpx
import pytest

from personal_agent.tools.screen import ScreenCaptureTool
from personal_agent.tools.windows import WindowControlTool
from personal_agent.vision import screen


def test_screen_capture_restores_hidden_window_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def fake_describe(prompt: str, window: str = "") -> str:
        calls.append(window)
        if len(calls) == 1:
            raise RuntimeError("No visible window matches 'WhatsApp'")
        return "A chat list"

    monkeypatch.setattr(
        "personal_agent.tools.screen.describe_screen", fake_describe
    )
    monkeypatch.setattr(
        "personal_agent.tools.desktop_input._focus_window", lambda title: "focused"
    )
    result = asyncio.run(
        ScreenCaptureTool().execute({"window": "WhatsApp"})
    )
    assert result.ok is True
    assert result.message == "A chat list"
    assert calls == ["WhatsApp", "WhatsApp"]


def test_png_encoder_produces_valid_header() -> None:
    data = screen.encode_png(2, 1, bytes([255, 0, 0, 0, 255, 0]))
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    width, height = struct.unpack(">II", data[16:24])
    assert (width, height) == (2, 1)
    assert b"IEND" in data


def test_screen_tool_is_approval_gated(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_describe(prompt: str) -> str:
        return "A dialog says: disk full"

    monkeypatch.setattr(
        "personal_agent.tools.screen.describe_screen", fake_describe
    )
    tool = ScreenCaptureTool()
    assert tool.risk_for({}) == "sensitive"
    result = asyncio.run(tool.execute({}))
    assert result.ok is True
    assert "disk full" in result.message


def test_describe_screen_posts_image_to_vision_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = request.read()
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "A browser window"}}]},
        )

    monkeypatch.setattr(screen, "get_kilo_key", lambda: "test-key")
    monkeypatch.setattr(screen, "capture_screen_base64", lambda: "data:image/png;base64,AAA")
    async def no_op_guard(self: object, model: str) -> None:
        return None

    monkeypatch.setattr(
        "personal_agent.vision.screen.FreeModelGuard.ensure_free", no_op_guard
    )

    real_client = httpx.AsyncClient

    def client_factory(*args: object, **kwargs: object) -> httpx.AsyncClient:
        return real_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(screen.httpx, "AsyncClient", client_factory)

    result = asyncio.run(screen.describe_screen("what is open?"))
    assert result == "A browser window"
    body = seen["body"]
    assert b"data:image/png;base64,AAA" in body
    assert b"nvidia/nemotron-3.5-super-vl:free" in body


def test_window_control(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, object]] = []

    fake_gui = types.ModuleType("win32gui")
    fake_gui.IsWindowVisible = lambda h: True
    fake_gui.GetWindowTextLength = lambda h: len("Notepad")
    fake_gui.GetWindowText = lambda h: "Notepad"
    fake_gui.EnumWindows = lambda cb, _: cb(1, None)
    fake_gui.ShowWindow = lambda h, c: calls.append(("show", c))
    fake_gui.PostMessage = lambda h, m, w, low: calls.append(("close", h))
    fake_con = types.ModuleType("win32con")
    fake_con.SW_RESTORE = 9
    fake_con.SW_MINIMIZE = 6
    fake_con.SW_MAXIMIZE = 3
    fake_con.WM_CLOSE = 0x0010
    monkeypatch.setitem(sys.modules, "win32gui", fake_gui)
    monkeypatch.setitem(sys.modules, "win32con", fake_con)
    monkeypatch.setattr(
        "personal_agent.tools.windows._focus_window",
        lambda title: calls.append(("focus", title)) or f"Focused {title}",
    )

    tool = WindowControlTool()
    assert tool.risk_for({"action": "close", "name": "Notepad"}) == "sensitive"
    listed = asyncio.run(tool.execute({"action": "list"}))
    assert "Notepad" in listed.message
    focused = asyncio.run(tool.execute({"action": "focus", "name": "note"}))
    assert focused.ok is True
    assert ("focus", "Notepad") in calls
    closed = asyncio.run(tool.execute({"action": "close", "name": "Notepad"}))
    assert closed.ok is True
    assert any(item[0] == "close" for item in calls)


def test_prompt_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[str] = []

    async def fake(prompt: str = "") -> str:
        captured.append(prompt)
        return "ok"

    monkeypatch.setattr("personal_agent.tools.screen.describe_screen", fake)
    asyncio.run(ScreenCaptureTool().execute({"prompt": "why did it fail?"}))
    assert captured == ["why did it fail?"]


@pytest.mark.parametrize("width,height", [(0, 1), (1, 0)])
def test_capture_rejects_bad_dimensions(
    monkeypatch: pytest.MonkeyPatch, width: int, height: int
) -> None:
    fake_user32 = types.SimpleNamespace(GetSystemMetrics=lambda index: 0)
    monkeypatch.setattr(
        screen.ctypes,
        "windll",
        types.SimpleNamespace(user32=fake_user32, gdi32=types.SimpleNamespace()),
    )
    with pytest.raises(RuntimeError):
        screen.capture_screen_base64()
