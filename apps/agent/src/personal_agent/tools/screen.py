"""Screen understanding tool backed by the configured vision model."""

from __future__ import annotations

from personal_agent.vision.screen import DEFAULT_PROMPT, describe_screen

from .base import Tool, ToolDefinition, ToolResult


class ScreenCaptureTool(Tool):
    definition = ToolDefinition(
        name="screen_capture",
        description=(
            "Take a screenshot and describe what is on screen: active app, "
            "window titles, visible text and error messages. Use when the user "
            "asks what is on their screen or why something failed visually."
        ),
        parameters={
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "Optional question about the screen.",
                }
            },
            "additionalProperties": False,
        },
        action_class="read",
    )

    def risk_for(self, args: dict[str, object]) -> str:
        # Capturing the entire screen can expose private information.
        return "sensitive"

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        prompt = str(args.get("prompt", "")).strip() or DEFAULT_PROMPT
        try:
            description = await describe_screen(prompt)
        except Exception as exc:
            return ToolResult(False, f"Screen capture failed: {exc}")
        return ToolResult(True, description)
