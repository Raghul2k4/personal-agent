"""Allowlisted application launcher.

Only explicitly named Windows executables can be started; no shell, no paths,
no arbitrary command lines. A model cannot turn this tool into a terminal.
"""

from __future__ import annotations

import subprocess

from .base import Tool, ToolDefinition, ToolResult

ALLOWED_APPS = {
    "notepad": "notepad.exe",
    "calc": "calc.exe",
    "calculator": "calc.exe",
    "paint": "mspaint.exe",
}


class LaunchApplicationTool(Tool):
    definition = ToolDefinition(
        name="launch_application",
        description="Launch an allowed Windows application by name.",
        parameters={
            "type": "object",
            "properties": {
                "app": {
                    "type": "string",
                    "enum": sorted(ALLOWED_APPS),
                    "description": "Name of an allowed application.",
                }
            },
            "required": ["app"],
            "additionalProperties": False,
        },
        action_class="execute",
    )

    def scope_allowed(self, args: dict[str, object]) -> bool:
        app = args.get("app")
        return isinstance(app, str) and app.strip().lower() in ALLOWED_APPS

    def risk_for(self, args: dict[str, object]) -> str:
        # Starting a GUI application has an external side effect but is reversible.
        return "sensitive"

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        app = str(args["app"]).strip().lower()
        executable = ALLOWED_APPS[app]
        try:
            subprocess.Popen([executable], shell=False)
        except OSError as exc:
            return ToolResult(False, f"could not launch {app}: {exc}")
        return ToolResult(True, f"launched {app}")
