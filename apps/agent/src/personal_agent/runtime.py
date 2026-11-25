"""Process-wide runtime objects shared by the bridge endpoints."""

from __future__ import annotations

import asyncio

from personal_agent.tools.launch_app import LaunchApplicationTool
from personal_agent.tools.read_file import ReadFileTool
from personal_agent.tools.registry import ToolRegistry
from personal_agent.tools.search_files import SearchFilesTool


class ApprovalBroker:
    """Bridges a waiting stream generator to the user's approval response."""

    def __init__(self) -> None:
        self._pending: dict[str, asyncio.Future[tuple[bool, bool]]] = {}

    def register(self, approval_id: str) -> None:
        loop = asyncio.get_running_loop()
        self._pending[approval_id] = loop.create_future()

    async def wait(self, approval_id: str) -> tuple[bool, bool]:
        future = self._pending.get(approval_id)
        if future is None:
            return (False, False)
        try:
            return await future
        finally:
            self._pending.pop(approval_id, None)

    def decide(self, approval_id: str, approved: bool, remember: bool) -> bool:
        future = self._pending.get(approval_id)
        if future is None or future.done():
            return False
        future.set_result((approved, remember))
        return True


broker = ApprovalBroker()
registry = ToolRegistry()
registry.register(LaunchApplicationTool())
registry.register(SearchFilesTool())
registry.register(ReadFileTool())
