"""Last-resort image-based fallback for apps with no UI Automation tree.

PyAutoGUI is used only to locate a reference image on screen and report its
coordinates. It never clicks or types: input still goes through the
approval-gated ``desktop_input`` tool, and element-based control stays with
``ui_automation``.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from personal_agent.security.scopes import is_allowed

from .base import Tool, ToolDefinition, ToolResult

ACTIONS = ("locate", "screen_size")
MAX_IMAGE_BYTES = 5_000_000


def _pyautogui() -> Any:
    """Import lazily so the module can be loaded without PyAutoGUI installed."""
    try:
        import pyautogui
    except ImportError as exc:
        raise RuntimeError("PyAutoGUI is not installed") from exc
    return pyautogui


def _screen_size() -> str:
    size = _pyautogui().size()
    return f"Screen is {size.width}x{size.height}."


def _locate(image: str) -> str:
    path = Path(image).resolve()
    # Re-check at execution time, not only during approval (defence in depth).
    if not is_allowed(path):
        raise ValueError("image path is outside the allowed scope")
    if not path.is_file():
        raise ValueError("image path is not a file")
    if path.stat().st_size > MAX_IMAGE_BYTES:
        raise ValueError(f"image exceeds the {MAX_IMAGE_BYTES} byte limit")

    # grayscale is more tolerant of small theme/antialiasing differences than
    # the default exact-colour match. Confidence scoring needs OpenCV and is
    # intentionally not used here.
    box = _pyautogui().locateOnScreen(str(path), grayscale=True)
    if box is None:
        return "Reference image was not found on screen."
    left, top, width, height = box
    return (
        f"Found image at x={left + width // 2}, y={top + height // 2} "
        f"(bounds {left}, {top}, {width}, {height}). "
        "Use desktop_input to click those coordinates."
    )


class PyAutoGUIFallbackTool(Tool):
    definition = ToolDefinition(
        name="pyautogui_fallback",
        description=(
            "Last-resort fallback when ui_automation cannot see a control "
            "(custom-drawn/canvas apps). Locates a reference image on screen and "
            "returns its centre coordinates; use desktop_input to click them. "
            "Actions: locate (requires an image path inside an allowed root), "
            "screen_size. This tool never clicks or types by itself."
        ),
        parameters={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": list(ACTIONS)},
                "image": {
                    "type": "string",
                    "description": "Absolute path to a reference PNG inside an allowed root.",
                },
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        action_class="read",
    )

    def scope_allowed(self, args: dict[str, object]) -> bool:
        if str(args.get("action", "")).strip().lower() == "locate":
            image = args.get("image")
            return isinstance(image, str) and is_allowed(image)
        return True

    def risk_for(self, args: dict[str, object]) -> str:
        # Reading the screen can expose private information, like screen_capture.
        return "sensitive" if str(args.get("action", "")).strip().lower() == "locate" else "low"

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        should_cancel = kwargs.get("should_cancel")
        if callable(should_cancel) and should_cancel():
            return ToolResult(False, "Cancelled before image search.")

        action = str(args.get("action", "")).strip().lower()
        if action not in ACTIONS:
            return ToolResult(False, f"Unknown pyautogui_fallback action: {action}")
        try:
            if action == "screen_size":
                message = await asyncio.to_thread(_screen_size)
            else:
                image = args.get("image")
                if not isinstance(image, str) or not image.strip():
                    return ToolResult(False, "'locate' requires an image path.")
                message = await asyncio.to_thread(_locate, image)
        except Exception as exc:
            return ToolResult(False, f"pyautogui_fallback failed: {exc}")
        return ToolResult(True, message)
