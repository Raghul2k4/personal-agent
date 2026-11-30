"""Permission-controlled Windows mouse and keyboard automation via Win32 SendInput.

Uses ctypes + user32.dll so it works natively on Windows with zero external
dependencies. Reading cursor position is low risk; sending mouse or keyboard
input is sensitive and goes through the approval gate.
"""

from __future__ import annotations

import asyncio
import ctypes
import ctypes.wintypes as wintypes
import sys
import time
from typing import Any

from .base import Tool, ToolDefinition, ToolResult

ACTIONS = ("click", "move", "scroll", "type", "key", "cursor_position")
MOUSE_BUTTONS = ("left", "right", "middle", "double")
MAX_TYPE_CHARS = 2000
MAX_SCROLL_NOTCHES = 50
MAX_CHORD_KEYS = 4

# OS-level escape hatches that must never be triggered via simulated input
# (e.g. prompt-injected Run dialog or Task Manager bypasses).
_DENIED_CHORDS: frozenset[frozenset[str]] = frozenset(
    {
        frozenset({"ctrl", "alt", "delete"}),
        frozenset({"ctrl", "alt", "del"}),
        frozenset({"ctrl", "shift", "esc"}),
        frozenset({"ctrl", "shift", "escape"}),
        frozenset({"win", "r"}),
        frozenset({"win", "x"}),
    }
)
_DESTRUCTIVE_CHORDS: frozenset[frozenset[str]] = frozenset(
    {
        frozenset({"alt", "f4"}),
        frozenset({"win", "l"}),
    }
)
_MODIFIER_ALIASES: dict[str, str] = {
    "control": "ctrl",
    "windows": "win",
    "lwin": "win",
    "rwin": "win",
    "escape": "esc",
    "return": "enter",
}

# Win32 SendInput constants
_INPUT_MOUSE = 0
_INPUT_KEYBOARD = 1
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_UNICODE = 0x0004
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_RIGHTDOWN = 0x0008
_MOUSEEVENTF_RIGHTUP = 0x0010
_MOUSEEVENTF_MIDDLEDOWN = 0x0020
_MOUSEEVENTF_MIDDLEUP = 0x0040
_MOUSEEVENTF_WHEEL = 0x0800
_WHEEL_DELTA = 120

_VK_MAP: dict[str, int] = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "shift": 0x10,
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "pause": 0x13,
    "capslock": 0x14,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "pagedown": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "printscreen": 0x2C,
    "insert": 0x2D,
    "delete": 0x2E,
    "del": 0x2E,
    "win": 0x5B,
    "windows": 0x5B,
    "lwin": 0x5B,
    "rwin": 0x5C,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
}


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


def _user32() -> Any:
    if sys.platform != "win32":
        raise RuntimeError("desktop_input is only available on Windows")
    return ctypes.windll.user32  # type: ignore[attr-defined]


def _send_inputs(items: list[_INPUT]) -> None:
    if not items:
        return
    u32 = _user32()
    arr = (_INPUT * len(items))(*items)
    sent = u32.SendInput(len(items), arr, ctypes.sizeof(_INPUT))
    if sent != len(items):
        raise OSError("SendInput failed to inject all events")


def _resolve_vk(key_name: str) -> int:
    token = key_name.strip().lower()
    if token in _VK_MAP:
        return _VK_MAP[token]
    if len(token) == 1 and ("a" <= token <= "z" or "0" <= token <= "9"):
        return ord(token.upper())
    raise ValueError(f"Unsupported key: {key_name!r}")


def _normalize_chord(keys: list[str]) -> frozenset[str]:
    return frozenset(_MODIFIER_ALIASES.get(k.strip().lower(), k.strip().lower()) for k in keys)


def _get_virtual_bounds() -> tuple[int, int, int, int]:
    """Return (left, top, width, height) of the Windows virtual screen."""
    u32 = _user32()
    left = int(u32.GetSystemMetrics(76))   # SM_XVIRTUALSCREEN
    top = int(u32.GetSystemMetrics(77))    # SM_YVIRTUALSCREEN
    width = int(u32.GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
    height = int(u32.GetSystemMetrics(79)) # SM_CYVIRTUALSCREEN
    return left, top, width, height


def _check_bounds(x: int, y: int) -> None:
    left, top, width, height = _get_virtual_bounds()
    if not (left <= x < left + width and top <= y < top + height):
        raise ValueError(
            f"Coordinates ({x}, {y}) are outside screen bounds "
            f"[{left}..{left + width - 1}, {top}..{top + height - 1}]"
        )


def _focus_window(title: str) -> str:
    """Bring a matching window to the foreground before sending input.

    Simulated keystrokes go to the focused window. Without this step the agent
    can type the right text into the wrong app, which is the most common cause
    of "typing did not work" reports.
    """
    u32 = _user32()
    wanted = title.strip().lower()
    if not wanted:
        raise ValueError("A window title is required to focus a window")

    found: list[int] = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback_type
    def enumerate(hwnd: int, _param: int) -> bool:  # type: ignore[arg-type]
        length = int(u32.GetWindowTextLengthW(hwnd))
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        u32.GetWindowTextW(hwnd, buffer, length + 1)
        if wanted in buffer.value.lower():
            found.append(int(hwnd))
        return True

    u32.EnumWindows(enumerate, 0)
    if not found:
        raise ValueError(f"No window matches '{title}'")

    # Apps such as WhatsApp keep several top-level windows, some hidden in the
    # tray. Prefer the one that is actually on screen and largest; SW_RESTORE
    # alone cannot reveal a window that is hidden rather than minimised.
    u32.IsWindowVisible.argtypes = [wintypes.HWND]
    u32.IsWindowVisible.restype = wintypes.BOOL
    u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    u32.GetWindowRect.restype = wintypes.BOOL

    def rank(handle: int) -> tuple[int, int]:
        rect = wintypes.RECT()
        area = 0
        try:
            if u32.GetWindowRect(handle, ctypes.byref(rect)):
                area = max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)
        except Exception:
            pass
        return (1 if u32.IsWindowVisible(handle) else 0, area)

    hwnd = max(found, key=rank)
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    u32.ShowWindow(hwnd, 5)  # SW_SHOW — required for hidden tray windows
    u32.ShowWindow(hwnd, 9)  # SW_RESTORE — then un-minimise

    # Windows blocks SetForegroundWindow from background processes. Attaching
    # to the foreground thread (then detaching) is the documented workaround.
    current_thread = int(kernel32.GetCurrentThreadId())
    foreground = int(u32.GetForegroundWindow() or 0)
    foreground_thread = int(u32.GetWindowThreadProcessId(foreground, None) or 0)
    attached = False
    if foreground_thread and foreground_thread != current_thread:
        attached = bool(u32.AttachThreadInput(current_thread, foreground_thread, True))
    try:
        u32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0003)  # HWND_TOPMOST
        u32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0043)  # HWND_NOTOPMOST | SHOWWINDOW
        u32.BringWindowToTop(hwnd)
        u32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            u32.AttachThreadInput(current_thread, foreground_thread, False)

    time.sleep(0.15)
    if int(u32.GetForegroundWindow() or 0) != hwnd:
        raise OSError(
            f"Windows refused to focus '{title}'. Bring the app forward, then retry."
        )
    return f"Focused window '{title}'."


def _get_cursor_and_screen() -> tuple[int, int, int, int]:
    u32 = _user32()
    pt = wintypes.POINT()
    u32.GetCursorPos(ctypes.byref(pt))
    width = int(u32.GetSystemMetrics(0))
    height = int(u32.GetSystemMetrics(1))
    return int(pt.x), int(pt.y), width, height


def _move_cursor(x: int, y: int) -> None:
    _check_bounds(x, y)
    u32 = _user32()
    if not u32.SetCursorPos(int(x), int(y)):
        raise OSError(f"SetCursorPos({x}, {y}) failed")


def _mouse_click(button: str, x: int | None, y: int | None) -> str:
    if x is not None and y is not None:
        _move_cursor(x, y)
    if button == "left":
        events = [_MOUSEEVENTF_LEFTDOWN, _MOUSEEVENTF_LEFTUP]
    elif button == "right":
        events = [_MOUSEEVENTF_RIGHTDOWN, _MOUSEEVENTF_RIGHTUP]
    elif button == "middle":
        events = [_MOUSEEVENTF_MIDDLEDOWN, _MOUSEEVENTF_MIDDLEUP]
    elif button == "double":
        events = [
            _MOUSEEVENTF_LEFTDOWN,
            _MOUSEEVENTF_LEFTUP,
            _MOUSEEVENTF_LEFTDOWN,
            _MOUSEEVENTF_LEFTUP,
        ]
    else:
        raise ValueError(f"Unsupported mouse button: {button!r}")

    # Apps that poll mouse state (Electron, browsers) miss back-to-back
    # down/up events. A short pause makes the click reliably register.
    for index, flag in enumerate(events):
        _send_inputs(
            [_INPUT(type=_INPUT_MOUSE, union=_INPUT_UNION(mi=_MOUSEINPUT(dwFlags=flag)))]
        )
        if index < len(events) - 1:
            time.sleep(0.08 if button == "double" else 0.04)
    pos = f" at ({x}, {y})" if x is not None and y is not None else ""
    return f"Clicked {button}{pos}."


def _mouse_scroll(amount: int, x: int | None, y: int | None) -> str:
    if x is not None and y is not None:
        _move_cursor(x, y)
    delta = _WHEEL_DELTA if amount > 0 else -_WHEEL_DELTA
    for index in range(abs(amount)):
        _send_inputs(
            [
                _INPUT(
                    type=_INPUT_MOUSE,
                    union=_INPUT_UNION(
                        mi=_MOUSEINPUT(
                            mouseData=wintypes.DWORD(delta).value, dwFlags=_MOUSEEVENTF_WHEEL
                        )
                    ),
                )
            ]
        )
        if index < abs(amount) - 1:
            time.sleep(0.03)
    return f"Scrolled {amount} notches."


def _type_text(text: str) -> str:
    """Type text with paced UTF-16 events so fast apps register every character."""

    def vk_events(vk: int) -> list[_INPUT]:
        return [
            _INPUT(type=_INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk))),
            _INPUT(
                type=_INPUT_KEYBOARD,
                union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk, dwFlags=_KEYEVENTF_KEYUP)),
            ),
        ]

    encoded = text.encode("utf-16-le")
    units = [
        int.from_bytes(encoded[index : index + 2], "little")
        for index in range(0, len(encoded), 2)
    ]
    pending: list[_INPUT] = []
    for index, unit in enumerate(units):
        ch = chr(unit)
        if ch in {"\n", "\r"}:
            pending.extend(vk_events(_VK_MAP["enter"]))
        elif ch == "\t":
            pending.extend(vk_events(_VK_MAP["tab"]))
        elif unit < 32:
            raise ValueError(f"Disallowed control character in text: {unit:#x}")
        else:
            pending.extend(
                [
                    _INPUT(
                        type=_INPUT_KEYBOARD,
                        union=_INPUT_UNION(
                            ki=_KEYBDINPUT(wScan=unit, dwFlags=_KEYEVENTF_UNICODE)
                        ),
                    ),
                    _INPUT(
                        type=_INPUT_KEYBOARD,
                        union=_INPUT_UNION(
                            ki=_KEYBDINPUT(
                                wScan=unit, dwFlags=_KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP
                            )
                        ),
                    ),
                ]
            )
        # Send in small batches with a pause. Without this, Chromium/Electron
        # input fields silently drop characters from long strings.
        if (index + 1) % 32 == 0:
            _send_inputs(pending)
            pending = []
            time.sleep(0.03)
        else:
            time.sleep(0.004)
    _send_inputs(pending)
    return f"Typed {len(text)} characters."


def _press_keys(keys: list[str]) -> str:
    vks = [_resolve_vk(k) for k in keys]
    down = [
        _INPUT(type=_INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk)))
        for vk in vks
    ]
    up = [
        _INPUT(
            type=_INPUT_KEYBOARD,
            union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk, dwFlags=_KEYEVENTF_KEYUP)),
        )
        for vk in reversed(vks)
    ]
    _send_inputs(down)
    time.sleep(0.03)
    _send_inputs(up)
    return f"Pressed {' + '.join(keys)}."


class DesktopInputTool(Tool):
    definition = ToolDefinition(
        name="desktop_input",
        description=(
            "Control the Windows mouse and keyboard: move cursor, click/double-click/"
            "right-click, scroll, type text, press keys or hotkeys (e.g. ['ctrl', 'c'], "
            "['alt', 'tab'], ['enter']), or read cursor_position. Prefer ui_automation "
            "for controls with names. For coordinate clicks, call screen_capture first "
            "and verify with cursor_position. Pass 'window' (part of the app's title) "
            "on click/type/key to focus the right app before sending input."
        ),
        parameters={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": list(ACTIONS)},
                "x": {"type": "integer", "minimum": 0, "description": "Screen X coordinate."},
                "y": {"type": "integer", "minimum": 0, "description": "Screen Y coordinate."},
                "button": {
                    "type": "string",
                    "enum": list(MOUSE_BUTTONS),
                    "description": "Mouse button for 'click' (defaults to 'left').",
                },
                "amount": {
                    "type": "integer",
                    "description": "Scroll notches for 'scroll' (positive=up, negative=down).",
                },
                "text": {"type": "string", "description": "Text to type for 'type'."},
                "window": {
                    "type": "string",
                    "description": (
                        "Optional window title or part of it. The window is brought "
                        "to the foreground before input is sent."
                    ),
                },
                "keys": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Key or hotkey chord for 'key', e.g. ['ctrl', 's'] or ['enter']."
                    ),
                },
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        action_class="execute",
    )

    def scope_allowed(self, args: dict[str, object]) -> bool:
        if str(args.get("action", "")).strip().lower() == "key":
            raw_keys = args.get("keys")
            if isinstance(raw_keys, list) and raw_keys:
                chord = _normalize_chord([str(k) for k in raw_keys if str(k).strip()])
                if chord in _DENIED_CHORDS:
                    return False
        return True

    def risk_for(self, args: dict[str, object]) -> str:
        action = str(args.get("action", "")).strip().lower()
        if action == "cursor_position":
            return "low"
        if action == "key":
            raw_keys = args.get("keys")
            if isinstance(raw_keys, list):
                chord = _normalize_chord([str(k) for k in raw_keys if str(k).strip()])
                if chord in _DESTRUCTIVE_CHORDS or "win" in chord:
                    return "destructive"
        return "sensitive"

    def resource_for(self, args: dict[str, object]) -> str:
        # One approval per app/window, not one per click.
        return str(args.get("window", "")).strip()

    def is_mutating(self, args: dict[str, object]) -> bool:
        return str(args.get("action", "")).strip().lower() != "cursor_position"

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        should_cancel = kwargs.get("should_cancel")
        if callable(should_cancel) and should_cancel():
            return ToolResult(False, "Cancelled before input.")
        action = str(args.get("action", "")).strip().lower()
        if action not in ACTIONS:
            return ToolResult(False, f"Unknown desktop_input action: {action}")
        try:
            window = str(args.get("window") or "").strip()
            if window:
                await asyncio.to_thread(_focus_window, window)

            if action == "cursor_position":
                x, y, w, h = await asyncio.to_thread(_get_cursor_and_screen)
                return ToolResult(True, f"Cursor at ({x}, {y}); screen size {w}x{h}.")

            if action == "move":
                x, y = args.get("x"), args.get("y")
                if not isinstance(x, int) or not isinstance(y, int):
                    return ToolResult(False, "'move' requires integer x and y coordinates.")
                await asyncio.to_thread(_move_cursor, x, y)
                return ToolResult(True, f"Moved cursor to ({x}, {y}).")

            if action == "click":
                button = str(args.get("button") or "left").strip().lower()
                if button not in MOUSE_BUTTONS:
                    return ToolResult(False, f"Unsupported mouse button: {button}")
                x = args.get("x")
                y = args.get("y")
                if (x is None) != (y is None):
                    return ToolResult(
                        False, "Provide both x and y, or omit both to click in place."
                    )
                msg = await asyncio.to_thread(
                    _mouse_click,
                    button,
                    int(x) if isinstance(x, int) else None,
                    int(y) if isinstance(y, int) else None,
                )
                return ToolResult(True, msg)

            if action == "scroll":
                amount = args.get("amount")
                if not isinstance(amount, int) or amount == 0:
                    return ToolResult(False, "'scroll' requires a non-zero integer amount.")
                if abs(amount) > MAX_SCROLL_NOTCHES:
                    return ToolResult(
                        False,
                        f"'scroll' amount must be between "
                        f"-{MAX_SCROLL_NOTCHES} and {MAX_SCROLL_NOTCHES}.",
                    )
                x = args.get("x")
                y = args.get("y")
                msg = await asyncio.to_thread(
                    _mouse_scroll,
                    amount,
                    int(x) if isinstance(x, int) else None,
                    int(y) if isinstance(y, int) else None,
                )
                return ToolResult(True, msg)

            if action == "type":
                text = str(args.get("text") or "")
                if not text:
                    return ToolResult(False, "'type' requires non-empty text.")
                if len(text) > MAX_TYPE_CHARS:
                    return ToolResult(False, f"Text exceeds {MAX_TYPE_CHARS} character limit.")
                msg = await asyncio.to_thread(_type_text, text)
                return ToolResult(True, msg)

            # action == "key"
            raw_keys = args.get("keys")
            if not isinstance(raw_keys, list) or not raw_keys:
                return ToolResult(False, "'key' requires a non-empty list of key names.")
            keys = [str(k).strip() for k in raw_keys if str(k).strip()]
            if not keys:
                return ToolResult(False, "'key' requires valid key names.")
            if len(keys) > MAX_CHORD_KEYS:
                return ToolResult(False, f"At most {MAX_CHORD_KEYS} keys allowed in one chord.")
            chord = _normalize_chord(keys)
            if len(chord) != len(keys):
                return ToolResult(False, "Duplicate keys in chord are not allowed.")
            if chord in _DENIED_CHORDS:
                return ToolResult(False, f"Blocked dangerous hotkey: {' + '.join(keys)}")
            msg = await asyncio.to_thread(_press_keys, keys)
            return ToolResult(True, msg)
        except Exception as exc:
            return ToolResult(False, f"desktop_input failed: {exc}")
