"""Screen understanding tool backed by the configured vision model."""

from __future__ import annotations

from personal_agent.vision.screen import DEFAULT_PROMPT, describe_screen

from .base import Tool, ToolDefinition, ToolResult

WINDOW_PROMPT = (
    "Describe this application window for an automation agent. List the visible "
    "controls in reading order (menus, buttons, text fields, list items) with "
    "their approximate SCREEN coordinates using the grid. State the current text "
    "in any input field. Quote any dialog or error message exactly. Be concise."
)


class ScreenCaptureTool(Tool):
    definition = ToolDefinition(
        name="screen_capture",
        description=(
            "Look at the screen through the vision model: active app, window "
            "titles, visible text, controls, dialogs and errors. Pass 'window' "
            "(part of an app's title) to look at just that window — use this "
            "when an app exposes no accessibility elements, or to verify what "
            "an action actually did."
        ),
        parameters={
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "Optional question about the screen.",
                },
                "window": {
                    "type": "string",
                    "description": "Optional window title (or part of it) to capture.",
                },
            },
            "additionalProperties": False,
        },
        action_class="read",
    )

    def risk_for(self, args: dict[str, object]) -> str:
        # Capturing the entire screen can expose private information.
        return "sensitive"

    def resource_for(self, args: dict[str, object]) -> str:
        return str(args.get("window", "")).strip()

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        window = str(args.get("window", "")).strip()
        prompt = str(args.get("prompt", "")).strip()
        if not prompt:
            prompt = WINDOW_PROMPT if window else DEFAULT_PROMPT
        try:
            description = (
                await describe_screen(prompt, window=window)
                if window
                else await describe_screen(prompt)
            )
        except Exception as exc:
            # Apps such as WhatsApp keep hidden tray windows. A failed window
            # capture is often just "not visible", so restore and retry once.
            if window and "No visible window matches" in str(exc):
                try:
                    from personal_agent.tools.desktop_input import _focus_window

                    _focus_window(window)
                    description = await describe_screen(prompt, window=window)
                except Exception as retry_exc:
                    return ToolResult(False, f"Screen capture failed: {retry_exc}")
            else:
                return ToolResult(False, f"Screen capture failed: {exc}")
        return ToolResult(True, description)
