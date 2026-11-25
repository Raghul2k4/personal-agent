"""Permission-controlled PowerShell execution.

No shell wrapping of model text: PowerShell is invoked with an explicit argv,
a confined working directory, a timeout, cancellation checks, and streamed output.
"""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path

from personal_agent.security.command_risk import classify
from personal_agent.security.scopes import allowed_roots, is_allowed

from .base import CancelCheck, OutputSink, Tool, ToolDefinition, ToolResult

CWD_ENV = "AGENT_TERMINAL_CWD"
TIMEOUT_ENV = "AGENT_TERMINAL_TIMEOUT"
MAX_LINES = 500
POLL_INTERVAL = 0.5


def default_working_directory() -> Path | None:
    configured = os.environ.get(CWD_ENV, "").strip()
    if configured:
        return Path(configured).resolve()
    roots = allowed_roots()
    return roots[0] if roots else None


def _working_directory(args: dict[str, object]) -> Path | None:
    raw = args.get("working_directory")
    if isinstance(raw, str) and raw.strip():
        return Path(raw).resolve()
    return default_working_directory()


def _timeout() -> int:
    try:
        return max(1, int(os.environ.get(TIMEOUT_ENV, "30")))
    except ValueError:
        return 30


class TerminalTool(Tool):
    definition = ToolDefinition(
        name="run_terminal",
        description="Run a PowerShell command inside the configured working directory.",
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "PowerShell command."},
                "working_directory": {
                    "type": "string",
                    "description": "Optional directory inside an allowed root.",
                },
            },
            "required": ["command"],
            "additionalProperties": False,
        },
        action_class="execute",
    )

    def scope_allowed(self, args: dict[str, object]) -> bool:
        if not isinstance(args.get("command"), str) or not args["command"].strip():
            return False
        directory = _working_directory(args)
        return directory is not None and is_allowed(directory)

    def risk_for(self, args: dict[str, object]) -> str:
        return classify(str(args.get("command", "")))

    async def execute(
        self,
        args: dict[str, object],
        on_output: OutputSink | None = None,
        should_cancel: CancelCheck | None = None,
    ) -> ToolResult:
        directory = _working_directory(args)
        if directory is None or not is_allowed(directory):
            return ToolResult(False, "working directory is outside the allowed scope")

        timeout = _timeout()
        command = str(args["command"])
        process = await asyncio.create_subprocess_exec(
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=str(directory),
        )
        lines: list[str] = []
        started = time.monotonic()
        reason: str | None = None

        try:
            while True:
                if should_cancel is not None and should_cancel():
                    reason = "command cancelled"
                    break
                if time.monotonic() - started > timeout:
                    reason = f"command timed out after {timeout}s"
                    break
                if len(lines) >= MAX_LINES:
                    reason = f"output exceeded {MAX_LINES} lines"
                    break
                try:
                    raw = await asyncio.wait_for(
                        process.stdout.readline(), timeout=POLL_INTERVAL
                    )
                except asyncio.TimeoutError:
                    continue
                if not raw:
                    break
                text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                lines.append(text)
                if on_output is not None:
                    on_output(text + "\n")
        finally:
            if process.returncode is None:
                process.kill()
            await process.wait()

        if reason is not None:
            return ToolResult(False, reason)
        code = process.returncode or 0
        summary = f"exit {code}\n" + "\n".join(lines)
        return ToolResult(code == 0, summary)
