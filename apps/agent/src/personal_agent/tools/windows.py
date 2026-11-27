"""Permission-controlled Windows window management."""

from __future__ import annotations

from .base import Tool, ToolDefinition, ToolResult

ACTIONS = ("list", "focus", "minimize", "maximize", "close")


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


def _find(name: str) -> tuple[int, str] | None:
    wanted = name.strip().lower()
    for handle, title in _windows():
        if title.lower() == wanted:
            return handle, title
    for handle, title in _windows():
        if wanted in title.lower():
            return handle, title
    return None


class WindowControlTool(Tool):
    definition = ToolDefinition(
        name="window_control",
        description=(
            "List open windows or focus, minimize, maximize and close one by "
            "name. Use 'list' with no name to see window titles."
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

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        action = str(args.get("action", "")).strip().lower()
        if action not in ACTIONS:
            return ToolResult(False, f"Unknown window action: {action}")
        try:
            if action == "list":
                titles = [title for _, title in _windows()]
                return ToolResult(
                    True,
                    "\n".join(f"- {title}" for title in titles[:60])
                    or "No visible windows.",
                )
            name = str(args.get("name", "")).strip()
            if not name:
                return ToolResult(False, "A window name is required")
            match = _find(name)
            if match is None:
                return ToolResult(False, f"No open window matches '{name}'")
            handle, title = match
            try:
                import win32con
                import win32gui

                if action == "focus":
                    win32gui.ShowWindow(handle, win32con.SW_RESTORE)
                    win32gui.SetForegroundWindow(handle)
                elif action == "minimize":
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
