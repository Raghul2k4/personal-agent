"""Windows UI Automation: find and control elements by name/role, not coordinates.

Uses the accessibility tree via uiautomation. Invoke/Value/Toggle/Expand/Select
patterns let the agent act on controls without guessing pixel positions, and
``read`` returns the real text of a control so results can be verified. Windows
that are minimised are restored and focused first, because a minimised app
exposes an empty accessibility tree (the cause of "the agent sees nothing").
"""

from __future__ import annotations

import asyncio
import ctypes
import os
import re
import sys
import time
import traceback
from typing import Any

from .base import Tool, ToolDefinition, ToolResult

MAX_ELEMENTS = 1500
MAX_DEPTH = 12

# Labeled snapshot, borrowed from deploymenttheory/windows-mcp-server: an
# action can target "[3]" from the last `list` instead of a fragile name match.
# We store (role, name) descriptors, never live UIA elements, then re-find the
# control on the current tree so a stale label fails loudly rather than acting
# on a dead element.
_LABELS: dict[str, dict[int, tuple[str, str]]] = {}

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
    "tab": ("TabItemControl", "TabControl"),
    "link": ("HyperlinkControl",),
    "image": ("ImageControl",),
    "slider": ("SliderControl",),
    "tree": ("TreeItemControl", "TreeControl"),
}

ACTIONS = (
    "windows",
    "list",
    "read",
    "click",
    "right_click",
    "double_click",
    "invoke",
    "set_value",
    "set_text",
    "focus",
    "keys",
    "scroll",
    "toggle",
    "expand",
    "select",
    "wait",
)


# Visual overlays default to on in real use and off under pytest, so tests do not
# paint the developer's screen. Set UI_OVERLAY=0 to disable at runtime.
_OVERLAY_ENABLED = (
    sys.platform == "win32"
    and os.environ.get("UI_OVERLAY", "1") != "0"
    and "PYTEST_CURRENT_TEST" not in os.environ
)


def _flash(bounds: tuple[int, int, int, int], color: int, seconds: float = 0.25) -> None:
    """Draw a click-through, top-most outline on screen. Best-effort only."""
    if not _OVERLAY_ENABLED:
        return
    left, top, width, height = bounds
    if width <= 0 or height <= 0:
        return
    try:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        gdi32 = ctypes.windll.gdi32  # type: ignore[attr-defined]
        dc = user32.GetDC(0)
        if not dc:
            return
        pen = gdi32.CreatePen(0, 4, color)  # PS_SOLID
        old_pen = gdi32.SelectObject(dc, pen)
        old_brush = gdi32.SelectObject(dc, gdi32.GetStockObject(5))  # NULL_BRUSH
        gdi32.Rectangle(dc, left, top, left + width, top + height)
        time.sleep(seconds)
        gdi32.SelectObject(dc, old_pen)
        gdi32.SelectObject(dc, old_brush)
        gdi32.DeleteObject(pen)
        user32.ReleaseDC(0, dc)
    except Exception:
        pass


def _safe_int(value: object, default: int) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


# Icon fonts expose glyphs from the Unicode private-use area (U+E000-U+F8FF).
# They are meaningless to the model and break console/JSON round-trips, so they
# are removed from every name and value we report.
_GLYPH = re.compile(r"[\ue000-\uf8ff]")


def _clean(text: str) -> str:
    return _GLYPH.sub("", text).strip()


def _name_of(element: Any) -> str:
    """Cleaned accessible name; never raises for stale/removed elements."""
    try:
        return _clean(element.Name or "")
    except Exception:
        return ""


def _automation() -> Any:
    try:
        import uiautomation as auto
    except ImportError as exc:
        raise RuntimeError("UI Automation is only available on Windows") from exc
    return auto


def _pattern_id(auto: Any, name: str) -> int | None:
    return getattr(auto.PatternId, name, None)


def _windows(auto: Any) -> list[Any]:
    return [
        item
        for item in auto.GetRootControl().GetChildren()
        if item.ControlTypeName == "WindowControl"
    ]


def _matches(window: Any, wanted: str) -> bool:
    return wanted in _name_of(window).lower()


def rect_bounds(element: Any) -> tuple[int, int, int, int]:
    """Return (left, top, width, height) for a control.

    ``uiautomation`` exposes ``Rect`` with ``left/top/right/bottom`` attributes
    and ``width()``/``height()`` *methods*. Reading ``rect.width`` therefore
    yields a bound method, which silently made every element look zero-sized
    and emptied the whole accessibility tree. Always derive size from the edges.
    """
    try:
        rect = element.BoundingRectangle
    except Exception:
        return (0, 0, 0, 0)
    if rect is None:
        return (0, 0, 0, 0)
    left = _safe_int(getattr(rect, "left", 0), 0)
    top = _safe_int(getattr(rect, "top", 0), 0)
    right = _safe_int(getattr(rect, "right", left), left)
    bottom = _safe_int(getattr(rect, "bottom", top), top)
    return (left, top, max(0, right - left), max(0, bottom - top))


def _is_hidden(element: Any) -> bool:
    """A control is unclickable when it has no area or Windows says it is offscreen."""
    _, _, width, height = rect_bounds(element)
    if width <= 0 or height <= 0:
        return True
    try:
        return bool(element.IsOffscreen)
    except Exception:
        return False


def _is_minimized(window: Any) -> bool:
    """True when a top-level window is minimised (Win32 is authoritative)."""
    handle = _safe_int(getattr(window, "NativeWindowHandle", 0), 0)
    if handle:
        try:
            import win32gui

            return bool(win32gui.IsIconic(handle))
        except Exception:
            pass
    left, top, _, _ = rect_bounds(window)
    # Minimised windows report a large negative origin.
    return left <= -30000 or top <= -30000


def _find_window(auto: Any, title: str) -> Any | None:
    """Locate a top-level window by title, preferring Win32 enumeration.

    The UIA root's child cache misses freshly created and minimised windows, so
    the real HWND list is checked first and converted into a UIA control. The
    shared Win32 resolver also survives titles that change while an app is being
    edited ("Untitled - Notepad" becomes "line one - Notepad").
    """
    for attempt in range(16):
        try:
            from personal_agent.tools.windows import resolve_window

            match = resolve_window(title)
        except Exception:
            match = None
        if match is not None:
            handle, _real_title = match
            try:
                control = auto.ControlFromHandle(handle)
            except Exception:
                control = None
            if control is not None:
                return control
        wanted = title.strip().lower()
        for window in _windows(auto):
            if _matches(window, wanted):
                return window
            # Some packaged apps nest their real window one level down.
            try:
                children = window.GetChildren()
            except Exception:
                children = []
            for child in children:
                if child.ControlTypeName == "WindowControl" and _matches(child, wanted):
                    return child
        if attempt < 15:
            time.sleep(0.5)
    return None


def _prepare_window(auto: Any, window: Any, title: str) -> Any:
    """Restore and focus a window so its accessibility tree is populated."""
    if _is_minimized(window) or _is_hidden(window):
        # Restoring through Win32 is more reliable than the UIA Window pattern
        # for Electron/WebView2 shells, and it also brings the app forward.
        from personal_agent.tools.desktop_input import _focus_window

        _focus_window(title)
        time.sleep(0.5)
        refreshed = _find_window(auto, title)
        if refreshed is not None:
            window = refreshed
    else:
        try:
            window.SetFocus()
        except Exception:
            pass
    return window


def _match_score(name: str, query: str) -> int:
    """Rank how well a control name matches the requested name.

    0 exact, 1 prefix, 2 whole word, 3 substring, 9 no match.
    """
    if not query:
        return 0
    lowered = name.lower()
    if lowered == query:
        return 0
    if lowered.startswith(query):
        return 1
    if re.search(rf"\b{re.escape(query)}\b", lowered):
        return 2
    if query in lowered:
        return 3
    return 9


def _collect(root: Any, name: str = "", role: str = "") -> list[Any]:
    """Depth-first search for matching controls, best match first.

    Zero-sized containers are still traversed: many apps (and every UWP shell)
    wrap real controls in panes that report no bounding rectangle, so pruning
    them would hide the controls underneath.

    Matches are ranked so that ``Edit`` selects the menu item named exactly
    "Edit" instead of the text box named "Text editor".
    """
    query = name.strip().lower()
    wanted_roles = ROLE_ALIASES.get(role.strip().lower())
    found: list[tuple[int, int, Any]] = []
    seen = 0
    order = 0
    stack: list[tuple[Any, int]] = [(root, 0)]
    while stack and seen < MAX_ELEMENTS:
        element, depth = stack.pop()
        seen += 1
        if not _is_hidden(element):
            element_name = _name_of(element)
            role_match = (
                not role
                or (wanted_roles is not None and element.ControlTypeName in wanted_roles)
                or (wanted_roles is None and role.lower() in element.ControlTypeName.lower())
            )
            if role_match:
                score = _match_score(element_name, query)
                if score < 9:
                    found.append((score, order, element))
            order += 1
        if depth < MAX_DEPTH:
            try:
                children = element.GetChildren()
            except Exception:
                children = []
            for child in reversed(children):
                stack.append((child, depth + 1))
    found.sort(key=lambda item: (item[0], item[1]))
    return [element for _, _, element in found]


def _element_value(auto: Any, element: Any) -> str:
    """Best-effort readable text for one control."""
    value_id = _pattern_id(auto, "ValuePattern")
    if value_id is not None:
        try:
            pattern = element.GetPattern(value_id)
            if pattern:
                value = _clean(str(pattern.Value or ""))
                if value:
                    return value
        except Exception:
            pass
    # Documents (Notepad, Word, browser views) expose their whole text through
    # the TextPattern's document range, not through the current selection.
    text_id = _pattern_id(auto, "TextPattern")
    if text_id is not None:
        try:
            pattern = element.GetPattern(text_id)
            if pattern:
                document = _clean(str(pattern.DocumentRange.GetText(-1) or ""))
                if document:
                    return document
        except Exception:
            pass
        try:
            pattern = element.GetPattern(text_id)
            if pattern:
                parts = [
                    _clean(str(item.GetText(-1) or ""))
                    for item in pattern.GetSelection()[:20]
                ]
                joined = "\n".join(part for part in parts if part)
                if joined:
                    return joined
        except Exception:
            pass
    return _name_of(element)


def _describe(auto: Any, element: Any) -> dict[str, object]:
    left, top, width, height = rect_bounds(element)
    name = _name_of(element)
    try:
        automation_id = element.AutomationId
    except Exception:
        automation_id = ""
    preview = ""
    if element.ControlTypeName in {"EditControl", "DocumentControl", "TextControl"}:
        preview = _element_value(auto, element)[:80]
    return {
        "name": name,
        "role": element.ControlTypeName,
        "automation_id": automation_id,
        "bounds": [left, top, width, height],
        "value": preview,
    }


def _centre(element: Any) -> tuple[int, int]:
    left, top, width, height = rect_bounds(element)
    return (left + width // 2, top + height // 2)


def _same_text(observed: str, expected: str) -> bool:
    """Compare text after normalising the line endings Windows rewrites.

    ValuePattern stores ``\r`` for newlines in some controls, so a raw string
    comparison would report a false failure after a perfectly good write.
    """

    def normalize(value: str) -> str:
        return value.replace("\r\n", "\n").replace("\r", "\n").rstrip()

    return normalize(observed) == normalize(expected)


def _call_pattern(auto: Any, element: Any, pattern: str, method: str, *args: object) -> bool:
    pattern_id = _pattern_id(auto, pattern)
    if pattern_id is None:
        return False
    try:
        handler = element.GetPattern(pattern_id)
    except Exception:
        return False
    if not handler:
        return False
    try:
        getattr(handler, method)(*args)
        return True
    except Exception:
        return False


def _foreground_title(auto: Any) -> str:
    try:
        return _name_of(auto.GetForegroundControl())
    except Exception:
        return ""


def _snapshot_key(window_title: str, root: Any) -> str:
    return _name_of(root) or window_title or "foreground"


def _refresh_labels(auto: Any, root: Any, key: str, limit: int = 200) -> list[Any]:
    elements = _collect(root, "", "")[:limit]
    _LABELS[key] = {
        index: (str(element.ControlTypeName or ""), _name_of(element))
        for index, element in enumerate(elements)
    }
    return elements


def _resolve_element(
    auto: Any,
    root: Any,
    key: str,
    args: dict[str, object],
    name: str,
    role: str,
) -> Any:
    """Resolve a target by snapshot label first, then by name/role."""
    raw_label = args.get("label")
    if raw_label not in (None, ""):
        try:
            index = int(raw_label)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            raise ValueError("'label' must be an integer from the last 'list'") from None
        target = _LABELS.get(key, {}).get(index)
        if target is None:
            raise ValueError(f"Label [{index}] is stale — call 'list' again")
        target_role, target_name = target
        matches = _collect(root, target_name, target_role or role)
        if not matches:
            raise ValueError(f"Label [{index}] no longer matches — call 'list' again")
        return matches[0]
    matches = _collect(root, name, role)
    if not matches:
        raise ValueError(f"No UI element matches '{name}'")
    return matches[0]


def _readback(auto: Any, root: Any, key: str, args: dict[str, object], name: str, role: str) -> str:
    """Best-effort read of the affected control after a mutating action.

    Borrowed from windows-mcp-server's 'verify each step' loop: a click is not
    done until the UI state confirms it. We re-snapshot labels first, then
    read the control; if it has no readable text we say so instead of guessing.
    """
    _refresh_labels(auto, root, key)
    try:
        element = _resolve_element(auto, root, key, args, name, role)
        value = _element_value(auto, element)
    except Exception:
        return "Readback unavailable — call read or screen_capture to confirm."
    if value:
        return f"Readback: {value[:160]!r}."
    return "Readback: no readable text — use screen_capture to confirm if needed."


def _run(action: str, args: dict[str, object]) -> str:
    auto = _automation()
    window_title = str(args.get("window", "")).strip()

    if action == "windows":
        lines: list[str] = []
        for window in _windows(auto)[:80]:
            try:
                pid = _safe_int(getattr(window, "ProcessId", 0), 0)
                title = _name_of(window) or "(untitled)"
                lines.append(f"- {title} [pid {pid}]" if pid else f"- {title}")
            except Exception:
                continue
        return "\n".join(lines) or "No windows."

    root = _find_window(auto, window_title) if window_title else auto.GetForegroundControl()
    if root is None:
        raise ValueError(f"No window matches '{window_title}'")
    if window_title:
        root = _prepare_window(auto, root, window_title)

    key = _snapshot_key(window_title, root)
    elements = _refresh_labels(auto, root, key)

    if action in {"list", "read", "wait"}:
        _flash(rect_bounds(root), 0x00FF00, 0.12)

    if action == "list":
        role = str(args.get("role", "")).strip()
        limit = min(_safe_int(args.get("limit"), 60), 200)
        wanted = str(args.get("name", "")).strip().lower()
        results: list[str] = []
        for index, element in enumerate(elements[:limit]):
            described = _describe(auto, element)
            if wanted and wanted not in str(described["name"]).lower():
                continue
            if role and role not in str(described["role"]):
                continue
            results.append(
                f"- [{index}] {described['role']}: {described['name']!r} {described['bounds']}"
                + (f" value={described['value']!r}" if described["value"] else "")
            )
        if not results:
            return (
                "No visible UI elements. The window may still be loading, or it "
                "may be a canvas app with no accessibility tree — use "
                "screen_capture with this window title to see it instead."
            )
        return "\n".join(results)

    name = str(args.get("name", "")).strip()
    role = str(args.get("role", "")).strip()

    if action == "read":
        if name or args.get("label") not in (None, ""):
            element = _resolve_element(auto, root, key, args, name, role)
            text = _element_value(auto, element)
            return (
                f"{element.ControlTypeName} '{_name_of(element)}': "
                f"{text[:2000] if text else '(no readable text)'}"
            )
        # No name: read the window's text-bearing controls in tree order.
        texts: list[str] = []
        for element in _collect(root, "", ""):
            if element.ControlTypeName not in {
                "TextControl",
                "EditControl",
                "DocumentControl",
                "ListItemControl",
            }:
                continue
            text = _element_value(auto, element)
            if text and text not in texts:
                texts.append(text)
            if len(texts) >= 60:
                break
        return "\n".join(texts) or "No readable text in this window."

    if action == "wait":
        if not name:
            raise ValueError("'wait' requires an element name")
        timeout = min(max(_safe_int(args.get("timeout"), 10), 1), 120)
        started = time.time()
        deadline = started + timeout
        while time.time() < deadline:
            if _collect(root, name, role):
                waited = time.time() - started
                return f"'{name}' appeared after {waited:.1f}s."
            time.sleep(0.4)
        raise ValueError(f"'{name}' did not appear within {timeout}s")

    if not name and args.get("label") in (None, ""):
        raise ValueError("An element name or label is required")
    element = _resolve_element(auto, root, key, args, name, role)
    label = _name_of(element)

    if action in {
        "click",
        "right_click",
        "double_click",
        "invoke",
        "toggle",
        "expand",
        "select",
        "set_value",
        "set_text",
        "scroll",
        "keys",
    }:
        _flash(rect_bounds(element), 0x00A5FF, 0.18)

    if action in {"click", "right_click", "double_click", "invoke"}:
        before = _foreground_title(auto)
        used = ""
        if action in {"click", "invoke"} and _call_pattern(
            auto, element, "InvokePattern", "Invoke"
        ):
            used = "Invoked"
        else:
            try:
                if action == "right_click":
                    element.RightClick()
                    used = "Right-clicked"
                elif action == "double_click":
                    element.DoubleClick()
                    used = "Double-clicked"
                else:
                    element.Click()
                    used = "Clicked"
            except Exception:
                x, y = _centre(element)
                from personal_agent.tools.desktop_input import _mouse_click

                if action == "right_click":
                    _mouse_click("right", x, y)
                    used = f"right-clicked at ({x}, {y})"
                elif action == "double_click":
                    _mouse_click("double", x, y)
                    used = f"double-clicked at ({x}, {y})"
                else:
                    _mouse_click("left", x, y)
                    used = f"clicked at ({x}, {y})"
        time.sleep(0.35)
        after = _foreground_title(auto)
        if after and before and after != before:
            change = f"foreground changed from '{before}' to '{after}'"
        else:
            change = "no foreground change observed"
        readback = _readback(auto, root, key, args, name, role)
        return (
            f"{used} {element.ControlTypeName} '{label}'. "
            f"Verification: {change}. {readback}"
        )

    if action == "toggle":
        if not _call_pattern(auto, element, "TogglePattern", "Toggle"):
            raise ValueError(f"Element '{label}' does not support toggle")
        return f"Toggled '{label}'. {_readback(auto, root, key, args, name, role)}"

    if action == "expand":
        if not _call_pattern(auto, element, "ExpandCollapsePattern", "Expand"):
            raise ValueError(f"Element '{label}' cannot be expanded")
        return f"Expanded '{label}'. {_readback(auto, root, key, args, name, role)}"

    if action == "select":
        if not _call_pattern(auto, element, "SelectionItemPattern", "Select"):
            raise ValueError(f"Element '{label}' cannot be selected")
        return f"Selected '{label}'. {_readback(auto, root, key, args, name, role)}"

    if action == "focus":
        element.SetFocus()
        return f"Focused {element.ControlTypeName} '{label}'."

    if action == "keys":
        raw_keys = args.get("keys")
        if not isinstance(raw_keys, list) or not raw_keys:
            raise ValueError("'keys' requires a non-empty list of key names")
        keys = [str(key).strip() for key in raw_keys if str(key).strip()]
        if not keys:
            raise ValueError("'keys' requires valid key names")
        from personal_agent.tools.desktop_input import _focus_window, _press_keys

        if window_title:
            _focus_window(window_title)
        else:
            try:
                element.SetFocus()
            except Exception:
                pass
        time.sleep(0.1)
        readback = _readback(auto, root, key, args, name, role)
        return f"{_press_keys(keys)} (sent to '{label or window_title}'). {readback}"

    if action == "scroll":
        amount = _safe_int(args.get("amount"), 3)
        if amount == 0:
            raise ValueError("'scroll' requires a non-zero amount")
        if _call_pattern(auto, element, "ScrollPattern", "Scroll", 0, amount):
            return f"Scrolled '{label}' by {amount}."
        x, y = _centre(element)
        from personal_agent.tools.desktop_input import _mouse_scroll

        readback = _readback(auto, root, key, args, name, role)
        return _mouse_scroll(max(-50, min(amount, 50)), x, y) + " " + readback

    if action == "set_value":
        value_pattern_id = _pattern_id(auto, "ValuePattern")
        value_pattern = (
            element.GetPattern(value_pattern_id) if value_pattern_id is not None else None
        )
        if not value_pattern:
            raise ValueError(f"Element '{label}' does not support ValuePattern")
        expected = str(args.get("value", ""))
        last = ""
        for attempt in range(3):
            value_pattern.SetValue(expected)
            try:
                last = str(value_pattern.Value or "")
            except Exception:
                last = ""
            if _same_text(last, expected):
                return (
                    f"Set value of '{label}'. "
                    f"Verified after {attempt + 1} attempt(s): {last[:80]!r}."
                )
            time.sleep(0.15 * (attempt + 1))
        raise RuntimeError(
            f"Set value of '{label}' was not verified "
            f"(expected {expected[:40]!r}, observed {last[:40]!r})"
        )

    if action == "set_text":
        expected = str(args.get("value", ""))
        if not expected:
            raise ValueError("A non-empty value is required for set_text")
        value_pattern_id = _pattern_id(auto, "ValuePattern")
        pattern = (
            element.GetPattern(value_pattern_id) if value_pattern_id is not None else None
        )
        if pattern:
            observed = ""
            for attempt in range(3):
                pattern.SetValue(expected)
                observed = str(pattern.Value or "")
                if _same_text(observed, expected):
                    return (
                        f"Set text of '{label}'. "
                        f"Verified after {attempt + 1} attempt(s): {observed[:80]!r}."
                    )
                time.sleep(0.15 * (attempt + 1))
            return (
                f"ValuePattern on '{label}' did not accept the text "
                f"(observed {observed[:60]!r}, expected {expected[:60]!r})."
            )
        # Electron and Chromium apps often expose an editable field without
        # ValuePattern. Focus it and type through the same paced input path.
        from personal_agent.tools.desktop_input import _type_text

        element.SetFocus()
        time.sleep(0.2)
        typed = _type_text(expected)
        return (
            f"Typed into '{label}' using focus because ValuePattern is "
            f"unavailable ({typed}). Text could not be read back for verification."
        )

    raise ValueError(f"Unknown UI action: {action}")


def _run_on_com_thread(action: str, args: dict[str, object]) -> str:
    """Run one UI Automation call on the engine's dedicated STA thread.

    COM objects and UIA elements are apartment-affine. Initializing COM on an
    arbitrary thread-pool worker silently returned empty trees; the shared
    engine keeps one STA thread alive for the whole process and serializes
    every call onto it.
    """
    from personal_agent.tools.desktop_engine import DESKTOP_ENGINE

    return DESKTOP_ENGINE.submit(lambda: _run(action, args))


class UIAutomationTool(Tool):
    definition = ToolDefinition(
        name="ui_automation",
        description=(
            "Inspect and control Windows apps through accessibility elements. "
            "Actions: windows, list, read, click, right_click, double_click, "
            "invoke, set_value, set_text, focus, keys, scroll, toggle, expand, "
            "select, wait. Always pass 'window' (part of the app's title) so the "
            "right app is restored and focused. Use 'list' to discover element "
            "names, 'read' to read what a control says, 'wait' for a control to "
            "appear, and 'keys' for shortcuts. After 'list', use the numbered "
            "[label] to target an element precisely. Prefer this over coordinate clicks."
        ),
        parameters={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": list(ACTIONS)},
                "window": {"type": "string", "description": "Window title or part of it."},
                "name": {"type": "string", "description": "Element name or part of it."},
                "label": {
                    "type": "integer",
                    "description": "Numbered [label] from the last 'list'. Refreshed every action.",
                },
                "role": {"type": "string", "description": "UIA control type filter."},
                "value": {"type": "string", "description": "Value for set_value/set_text."},
                "keys": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Key chord for 'keys', e.g. ['ctrl', 's'].",
                },
                "amount": {"type": "integer", "description": "Scroll notches for 'scroll'."},
                "timeout": {"type": "integer", "description": "Seconds for 'wait'."},
                "limit": {"type": "integer"},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        action_class="execute",
    )

    def risk_for(self, args: dict[str, object]) -> str:
        return "low" if args.get("action") in {"windows", "list", "read", "wait"} else "sensitive"

    def resource_for(self, args: dict[str, object]) -> str:
        # Scope approvals to the app, not the individual control. Otherwise a
        # single task would ask for permission again for every button it clicks.
        return str(args.get("window", "")).strip()

    def is_mutating(self, args: dict[str, object]) -> bool:
        # A read must always observe current state; replaying an earlier result
        # would make verification report stale text after an edit.
        return str(args.get("action", "")).strip().lower() not in {
            "windows", "list", "read", "wait"
        }

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        action = str(args.get("action", "")).strip().lower()
        if action not in ACTIONS:
            return ToolResult(False, f"Unknown UI action: {action}")
        try:
            result = await asyncio.to_thread(_run_on_com_thread, action, args)
        except Exception as exc:
            detail = traceback.format_exc().strip().splitlines()[-1]
            return ToolResult(False, f"UI Automation failed: {exc} ({detail})")
        return ToolResult(True, result)
