"""Best-effort snapshot of the user's current desktop context for the overlay."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DesktopContext:
    window_title: str
    clipboard_text: str
    selected_text: str


def _window_title() -> str:
    try:
        import win32gui

        handle = win32gui.GetForegroundWindow()
        return win32gui.GetWindowText(handle) or ""
    except Exception:
        return ""


def _clipboard() -> str:
    try:
        import win32clipboard

        win32clipboard.OpenClipboard()
        try:
            value = win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
        return str(value)[:4000] if value else ""
    except Exception:
        return ""


def _selection() -> str:
    try:
        import uiautomation as auto

        control = auto.GetFocusedControl()
        pattern = control.GetPattern(auto.PatternId.TextPattern)
        if not pattern:
            return ""
        parts: list[str] = []
        for item in pattern.GetSelection()[:4]:
            parts.append(item.GetText(-1))
        return "\n".join(parts)[:4000]
    except Exception:
        return ""


def snapshot() -> DesktopContext:
    return DesktopContext(
        window_title=_window_title(),
        clipboard_text=_clipboard(),
        selected_text=_selection(),
    )
