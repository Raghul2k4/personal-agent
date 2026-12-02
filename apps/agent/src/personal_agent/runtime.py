"""Process-wide runtime objects shared by the bridge endpoints."""

from __future__ import annotations

import asyncio
import os
import secrets
import time
from collections.abc import Callable

from personal_agent.security.monitoring import MonitoringSettings, from_environment
from personal_agent.tools.browser import BrowserTool
from personal_agent.tools.calendar import CalendarCreateTool, CalendarListTool
from personal_agent.tools.desktop_input import DesktopInputTool
from personal_agent.tools.documents import ReadDocumentTool
from personal_agent.tools.file_operations import FileOperationsTool, ListDirectoryTool
from personal_agent.tools.google import (
    GoogleCalendarEventsTool,
    GoogleDocCreateTool,
    GoogleDriveSearchTool,
    GoogleGmailDraftTool,
    GoogleGmailSearchTool,
)
from personal_agent.tools.launch_app import LaunchApplicationTool
from personal_agent.tools.list_apps import ListInstalledAppsTool
from personal_agent.tools.open_url import OpenUrlTool
from personal_agent.tools.planner import ApplyScheduleTool, PlanScheduleTool
from personal_agent.tools.pyautogui_fallback import PyAutoGUIFallbackTool
from personal_agent.tools.read_file import ReadFileTool
from personal_agent.tools.registry import ToolRegistry
from personal_agent.tools.reports import CreateReportTool
from personal_agent.tools.screen import ScreenCaptureTool
from personal_agent.tools.search_files import SearchFilesTool
from personal_agent.tools.system import SystemStatusTool
from personal_agent.tools.terminal import TerminalTool
from personal_agent.tools.ui_automation import UIAutomationTool
from personal_agent.tools.whatsapp import WhatsAppMessageTool
from personal_agent.tools.windows import WindowControlTool


class ApprovalBroker:
    """Bridges a waiting stream generator to the user's approval response."""

    def __init__(self) -> None:
        self._pending: dict[str, asyncio.Future[tuple[bool, str]]] = {}

    def register(self, approval_id: str) -> None:
        loop = asyncio.get_running_loop()
        self._pending[approval_id] = loop.create_future()

    async def wait(self, approval_id: str) -> tuple[bool, str]:
        future = self._pending.get(approval_id)
        if future is None:
            return (False, False)
        try:
            return await future
        finally:
            self._pending.pop(approval_id, None)

    async def wait_until(
        self,
        approval_id: str,
        cancelled: Callable[[], bool],
    ) -> tuple[bool, str] | None:
        """Wait for a decision while remaining cancellable."""
        future = self._pending.get(approval_id)
        if future is None:
            return None
        while not cancelled():
            done, _ = await asyncio.wait({future}, timeout=0.5)
            if future in done:
                result = future.result()
                self._pending.pop(approval_id, None)
                return result
        self._pending.pop(approval_id, None)
        return None

    def decide(
        self, approval_id: str, approved: bool, remember: bool | str
    ) -> bool:
        future = self._pending.get(approval_id)
        if future is None or future.done():
            return False
        scope = remember if isinstance(remember, str) else (
            "always" if remember else "once"
        )
        future.set_result((approved, scope))
        return True

    def deny_all(self) -> int:
        """Reject every pending approval (used by the global pause switch)."""
        count = 0
        for future in list(self._pending.values()):
            if future.done():
                continue
            future.set_result((False, "once"))
            count += 1
        return count


class CancellationRegistry:
    """Tracks running tasks and the task ids the user asked to cancel."""

    def __init__(self) -> None:
        self._cancelled: set[str] = set()
        self._active: set[str] = set()

    def start(self, task_id: str) -> None:
        self._active.add(task_id)

    def cancel(self, task_id: str) -> None:
        self._cancelled.add(task_id)

    def cancel_all(self) -> list[str]:
        """Cancel every running task; returns the ids that were active."""
        ids = sorted(self._active)
        self._cancelled.update(ids)
        return ids

    def is_cancelled(self, task_id: str) -> bool:
        return task_id in self._cancelled

    def clear(self, task_id: str) -> None:
        self._cancelled.discard(task_id)
        self._active.discard(task_id)


broker = ApprovalBroker()
cancellations = CancellationRegistry()
monitoring: MonitoringSettings = from_environment()
calendar_mode: str = os.environ.get("AGENT_CALENDAR_MODE", "suggest").strip().lower()
pairing_code: str = secrets.token_hex(3).upper()
pairing_expires_at: float = time.time() + 900


def rotate_pairing_code() -> str:
    """Issue a fresh single-use pairing window (15 minutes)."""
    global pairing_code, pairing_expires_at
    pairing_code = secrets.token_hex(3).upper()
    pairing_expires_at = time.time() + 900
    return pairing_code

registry = ToolRegistry()
registry.register(OpenUrlTool())          # web/URL first — most common need
registry.register(LaunchApplicationTool())
registry.register(ListInstalledAppsTool())  # so the model never guesses app names
registry.register(SearchFilesTool())
registry.register(ScreenCaptureTool())
registry.register(WindowControlTool())
registry.register(UIAutomationTool())
registry.register(DesktopInputTool())
registry.register(PyAutoGUIFallbackTool())  # image search only; never clicks
registry.register(ReadDocumentTool())
registry.register(BrowserTool())
registry.register(PlanScheduleTool())
registry.register(ApplyScheduleTool())
registry.register(ReadFileTool())
registry.register(ListDirectoryTool())
registry.register(FileOperationsTool())
registry.register(CreateReportTool())
registry.register(TerminalTool())
registry.register(SystemStatusTool())
registry.register(CalendarListTool())
registry.register(CalendarCreateTool())
registry.register(GoogleCalendarEventsTool())
registry.register(GoogleGmailSearchTool())
registry.register(GoogleGmailDraftTool())
registry.register(GoogleDocCreateTool())
registry.register(GoogleDriveSearchTool())
registry.register(WhatsAppMessageTool())
