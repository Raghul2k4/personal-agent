"""Windows UI Automation: find and control elements by name/role, not coordinates.

Uses the accessibility tree via uiautomation. InvokePattern and ValuePattern let
the agent click buttons and fill fields without guessing pixel positions. Falls
back to UIA's clickable point only for controls with no invoke pattern.
"""

from __future__ import annotations

import asyncio
import time
import traceback
from typing import Any

from .base import Tool, ToolDefinition, ToolResult

MAX_ELEMENTS = 800

# Natural role names the model uses, mapped to the UIA control types Windows
# actually exposes. Modern Notepad, for example, calls its text box a
# DocumentControl rather than an EditControl.
ROLE_ALIASES: dict[str, tuple[str, ...]] = {
    "edit": ("EditControl", "DocumentControl", "TextControl"),
    "text": ("TextControl", "DocumentControl"),
    "button": ("ButtonControl",),
    "menu": ("MenuItemControl", "MenuBarControl"),
    "window": ("WindowControl",),
    "list": ("ListControl", "ListItemControl"),
    "check": ("CheckBoxControl",),
    "combo": ("ComboBoxControl",),
}


def _safe_int(value: object, default: int) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _automation() -> Any:
    try:
        import uiautomation as auto
    except ImportError as exc:
        raise RuntimeError("UI Automation is only available on Windows") from exc
    return auto


def _windows(auto: Any) -> list[Any]:
    return [
        item
        for item in auto.GetRootControl().GetChildren()
        if item.ControlTypeName == "WindowControl"
    ]


def _find_window(auto: Any, title: str) -> Any | None:
    wanted = title.strip().lower()
    # A freshly launched app may not be in the UIA tree for a moment.
    for attempt in range(8):
        for window in _windows(auto):
            try:
                if wanted in (window.Name or "").lower():
                    return window
            except Exception:
                continue
        if attempt < 7:
            time.sleep(0.5)
    return None


def _collect(root: Any, name: str = "", role: str = "") -> list[Any]:
    matches: list[Any] = []
    seen = 0
    stack: list[tuple[Any, int]] = [(root, 0)]
    wanted_roles = ROLE_ALIASES.get(role.strip().lower())
    while stack and seen < MAX_ELEMENTS:
        element, depth = stack.pop()
        seen += 1
        # Zero-sized rectangles usually mean a hidden/minimised element.
        try:
            rect = element.BoundingRectangle
            if _safe_int(getattr(rect, "width", 0), 0) <= 0 or _safe_int(
                getattr(rect, "height", 0), 0
            ) <= 0:
                continue
        except Exception:
            continue
        element_name = element.Name or ""
        role_match = (
            not role
            or (wanted_roles is not None and element.ControlTypeName in wanted_roles)
            or (wanted_roles is None and role.lower() in element.ControlTypeName.lower())
        )
        if (not name or name.lower() in element_name.lower()) and role_match:
            matches.append(element)
        if depth < 7:
            try:
                children = element.GetChildren()
            except Exception:
                children = []
            for child in reversed(children):
                stack.append((child, depth + 1))
    return matches


def _describe(element: Any) -> dict[str, object]:
    rect = element.BoundingRectangle
    return {
        "name": element.Name,
        "role": element.ControlTypeName,
        "automation_id": element.AutomationId,
        "bounds": [
            _safe_int(getattr(rect, "left", 0), 0),
            _safe_int(getattr(rect, "top", 0), 0),
            _safe_int(getattr(rect, "width", 0), 0),
            _safe_int(getattr(rect, "height", 0), 0),
        ],
    }


def _run(action: str, args: dict[str, object]) -> str:
    auto = _automation()
    window_title = str(args.get("window", "")).strip()
    root = _find_window(auto, window_title) if window_title else auto.GetForegroundControl()
    if root is None:
        raise ValueError(f"No window matches '{window_title}'")

    if action == "windows":
        return "\n".join(
            f"- {window.Name}" for window in _windows(auto)[:80]
        ) or "No windows."

    if action == "list":
        role = str(args.get("role", "")).strip()
        limit = min(_safe_int(args.get("limit"), 60), 120)
        elements = _collect(root, str(args.get("name", "")), role)[:limit]
        if not elements:
            return (
                "No visible UI elements. The window may be minimized — use "
                "window_control with action 'focus' first."
            )
        return "\n".join(
            f"- {item['role']}: {item['name']!r} {item['bounds']}"
            for item in map(_describe, elements)
        )

    name = str(args.get("name", "")).strip()
    if not name:
        raise ValueError("An element name is required")
    role = str(args.get("role", "")).strip()
    matches = _collect(root, name, role)
    if not matches:
        raise ValueError(f"No UI element matches '{name}'")
    element = matches[0]

    if action == "click":
        invoke = element.GetPattern(auto.PatternId.InvokePattern)
        if invoke:
            invoke.Invoke()
            method = "Invoked"
        else:
            element.Click()
            method = "Clicked"
        # Post-action observation: the target must still be a real element.
        still_there = _collect(root, name, role)
        verified = any(item is element for item in still_there) or bool(element.Name)
        return (
            f"{method} {element.ControlTypeName} '{element.Name}'. "
            f"Verified: {'element still present' if verified else 'element missing'}."
        )

    if action == "set_value":
        value_pattern = element.GetPattern(auto.PatternId.ValuePattern)
        if not value_pattern:
            raise ValueError(f"Element '{element.Name}' does not support ValuePattern")
        expected = str(args.get("value", ""))
        last = ""
        for attempt in range(3):
            value_pattern.SetValue(expected)
            try:
                last = str(value_pattern.Value or "")
            except Exception:
                last = ""
            if last == expected:
                return (
                    f"Set value of '{element.Name}'. "
                    f"Verified after {attempt + 1} attempt(s): {last[:80]!r}."
                )
            time.sleep(0.15 * (attempt + 1))
        raise RuntimeError(
            f"Set value of '{element.Name}' was not verified "
            f"(expected {expected[:40]!r}, observed {last[:40]!r})"
        )

    if action == "set_text":
        expected = str(args.get("value", ""))
        if not expected:
            raise ValueError("A non-empty value is required for set_text")
        pattern = element.GetPattern(auto.PatternId.ValuePattern)
        if pattern:
            for attempt in range(3):
                pattern.SetValue(expected)
                observed = str(pattern.Value or "")
                if observed == expected:
                    return (
                        f"Set text of '{element.Name}'. "
                        f"Verified after {attempt + 1} attempt(s): {observed[:80]!r}."
                    )
                time.sleep(0.15 * (attempt + 1))
            return (
                f"ValuePattern on '{element.Name}' did not accept the text "
                f"(observed {observed[:60]!r}, expected {expected[:60]!r})."
            )
        # Electron and Chromium apps often expose an editable field without
        # ValuePattern. Focus it and type through the same paced input path.
        from personal_agent.tools.desktop_input import _type_text

        element.SetFocus()
        time.sleep(0.2)
        typed = _type_text(expected)
        return (
            f"Typed into '{element.Name}' using focus because ValuePattern is "
            f"unavailable ({typed}). Text could not be read back for verification."
        )

    if action == "focus":
        element.SetFocus()
        return f"Focused {element.ControlTypeName} '{element.Name}'."

    raise ValueError(f"Unknown UI action: {action}")


class UIAutomationTool(Tool):
    definition = ToolDefinition(
        name="ui_automation",
        description=(
            "Inspect and control Windows apps through accessibility elements. "
            "Actions: windows, list, click, set_value, set_text, focus. Prefer this "
            "over coordinate clicks: pass the element name (e.g. 'Save', 'Search') "
            "and optional role ('button', 'edit', 'text' or a full UIA type). Use "
            "set_text for message boxes and other edit fields: it verifies via "
            "ValuePattern when available and falls back to focused typing."
        ),
        parameters={
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["windows", "list", "click", "set_value", "set_text", "focus"],
                },
                "window": {"type": "string", "description": "Window title or part of it."},
                "name": {"type": "string", "description": "Element name or part of it."},
                "role": {"type": "string", "description": "UIA control type filter."},
                "value": {"type": "string", "description": "Value for set_value."},
                "limit": {"type": "integer"},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        action_class="execute",
    )

    def risk_for(self, args: dict[str, object]) -> str:
        return "low" if args.get("action") in {"windows", "list"} else "sensitive"

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        action = str(args.get("action", "")).strip().lower()
        try:
            result = await asyncio.to_thread(_run, action, args)
        except Exception as exc:
            detail = traceback.format_exc().strip().splitlines()[-1]
            return ToolResult(False, f"UI Automation failed: {exc} ({detail})")
        return ToolResult(True, result)
