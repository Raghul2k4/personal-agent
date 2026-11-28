"""Permission-controlled Windows window management.

Window lookup is deliberately forgiving. A window's title is not stable: text
editors put the document name in it, browsers put the page title in it, and
media players put the track in it. Once a window has been resolved for a given
name, that HWND (and its process) is remembered so later calls keep working
after the title changes.
"""

from __future__ import annotations

import re

from .base import Tool, ToolDefinition, ToolResult

ACTIONS = ("list", "focus", "restore", "minimize", "maximize", "close")

# name (lowercased) -> (hwnd, pid)
_WINDOW_CACHE: dict[str, tuple[int, int]] = {}


def _process_name(handle: int) -> str:
    try:
        import psutil
        import win32process

        _, pid = win32process.GetWindowThreadProcessId(handle)
        return psutil.Process(pid).name()
    except Exception:
        return ""


def _pid_of(handle: int) -> int:
    try:
        import win32process

        _, pid = win32process.GetWindowThreadProcessId(handle)
        return int(pid)
    except Exception:
        return 0


def _windows() -> list[tuple[int, str]]:
    try:
        import win32gui
    except ImportError as exc:
        raise RuntimeError("window control is only available on Windows") from exc
    found: list[tuple[int, str]] = []

    def visit(handle: int, _: object) -> None:
        if win32gui.IsWindowVisible(handle) and win32gui.GetWindowTextLength(handle):
            found.append((handle, win32gui.GetWindowText(handle)))

    win32gui.EnumWindows(visit, None)
    return found


def _tokens(text: str) -> list[str]:
    return [token for token in re.split(r"[^a-z0-9]+", text.lower()) if len(token) >= 3]


def _window_rank(handle: int, title: str, exact: bool = False) -> tuple[int, ...]:
    """Sort key preferring the window a person would mean.

    A minimised or zero-area window must never win over the app window that is
    actually on screen, which happens when an app keeps a hidden host window
    with the same title (Notepad and other UWP shells do this). An exact title
    match wins over a substring match when both are equally visible.
    """
    try:
        import win32gui

        minimized = 1 if win32gui.IsIconic(handle) else 0
        left, top, right, bottom = win32gui.GetWindowRect(handle)
        area = max(0, right - left) * max(0, bottom - top)
    except Exception:
        minimized, area = 0, 0
    return (minimized, 0 if exact else 1, -area, len(title))


def _best(candidates: list[tuple[int, str]], exact: bool = False) -> tuple[int, str]:
    return min(candidates, key=lambda pair: _window_rank(*pair, exact=exact))


def resolve_window(name: str) -> tuple[int, str] | None:
    """Resolve a window name to (hwnd, current title), tolerating title drift."""
    wanted = name.strip().lower()
    if not wanted:
        return None
    windows = _windows()
    if not windows:
        return None

    def remember(handle: int, title: str) -> tuple[int, str]:
        _WINDOW_CACHE[wanted] = (handle, _pid_of(handle))
        return handle, title

    exact = [(handle, title) for handle, title in windows if title.lower() == wanted]
    substring = [
        (handle, title)
        for handle, title in windows
        if wanted in title.lower() and (handle, title) not in exact
    ]
    candidates = [(handle, title, True) for handle, title in exact]
    candidates.extend((handle, title, False) for handle, title in substring)
    if candidates:
        handle, title, _ = min(
            candidates, key=lambda item: _window_rank(item[0], item[1], item[2])
        )
        return remember(handle, title)

    # The title changed since this name was first resolved (very common while
    # editing a document). Reuse the remembered HWND, then its process.
    cached = _WINDOW_CACHE.get(wanted)
    if cached:
        handle, pid = cached
        for candidate, title in windows:
            if candidate == handle:
                return candidate, title
        if pid:
            same_process = [
                (candidate, title)
                for candidate, title in windows
                if _pid_of(candidate) == pid
            ]
            if same_process:
                handle, title = _best(same_process)
                return remember(handle, title)

    # Last resort: match the most distinctive word (usually the app name at the
    # end of "Document - App"), preferring titles that end with it.
    for token in reversed(_tokens(wanted)):
        hits = [(handle, title) for handle, title in windows if token in title.lower()]
        if not hits:
            continue
        ending = [pair for pair in hits if pair[1].lower().rstrip().endswith(token)]
        handle, title = _best(ending or hits)
        return remember(handle, title)
    return None


def _find(name: str) -> tuple[int, str] | None:
    return resolve_window(name)


def _focus_window(title: str) -> str:
    """Bring a window to the foreground reliably (shared Win32 technique)."""
    from personal_agent.tools.desktop_input import _focus_window as focus

    return focus(title)


class WindowControlTool(Tool):
    definition = ToolDefinition(
        name="window_control",
        description=(
            "List open windows (with process names) or focus, restore, minimize, "
            "maximize and close one by name. Use 'list' first to see exactly "
            "which apps are open, then 'focus' before reading or controlling one."
        ),
        parameters={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": list(ACTIONS)},
                "name": {"type": "string", "description": "Window title or part of it."},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        action_class="execute",
    )

    def risk_for(self, args: dict[str, object]) -> str:
        return "sensitive" if args.get("action") == "close" else "low"

    def resource_for(self, args: dict[str, object]) -> str:
        return str(args.get("name", "")).strip()

    def is_mutating(self, args: dict[str, object]) -> bool:
        return str(args.get("action", "")).strip().lower() != "list"

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        action = str(args.get("action", "")).strip().lower()
        if action not in ACTIONS:
            return ToolResult(False, f"Unknown window action: {action}")
        try:
            if action == "list":
                rows: list[str] = []
                for handle, title in _windows()[:60]:
                    process = _process_name(handle)
                    rows.append(f"- {title}" + (f" ({process})" if process else ""))
                return ToolResult(True, "\n".join(rows) or "No visible windows.")
            name = str(args.get("name", "")).strip()
            if not name:
                return ToolResult(False, "A window name is required")
            match = _find(name)
            if match is None:
                return ToolResult(
                    False,
                    f"No open window matches '{name}'. Call action='list' to see "
                    "the current window titles.",
                )
            handle, title = match
            if action in {"focus", "restore"}:
                # SetForegroundWindow silently fails from a background process;
                # the shared helper attaches to the foreground thread instead.
                message = _focus_window(title)
                return ToolResult(True, f"{action} -> {title}. {message}")
            try:
                import win32con
                import win32gui

                if action == "minimize":
                    win32gui.ShowWindow(handle, win32con.SW_MINIMIZE)
                elif action == "maximize":
                    win32gui.ShowWindow(handle, win32con.SW_MAXIMIZE)
                elif action == "close":
                    win32gui.PostMessage(handle, win32con.WM_CLOSE, 0, 0)
            except ImportError as exc:
                return ToolResult(False, f"Window control unavailable: {exc}")
            return ToolResult(True, f"{action} -> {title}")
        except RuntimeError as exc:
            return ToolResult(False, str(exc))
