"""List installed applications so the agent never has to guess app names."""

from __future__ import annotations

from .app_catalog import installed_apps, search_apps
from .base import Tool, ToolDefinition, ToolResult

MAX_LIMIT = 400


class ListInstalledAppsTool(Tool):
    definition = ToolDefinition(
        name="list_installed_apps",
        description=(
            "List applications installed on this PC (Start Menu and Microsoft "
            "Store apps). Use this before launch_application when you are unsure "
            "of an app's exact name. Optional 'query' filters by name."
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Optional name filter, e.g. 'whats' or 'photo'.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum apps to return (default 150).",
                },
                "refresh": {
                    "type": "boolean",
                    "description": "Re-scan the Start Menu instead of using the cache.",
                },
            },
            "additionalProperties": False,
        },
        action_class="read",
    )

    def risk_for(self, args: dict[str, object]) -> str:
        return "low"

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        query = str(args.get("query", "")).strip()
        try:
            limit = int(args.get("limit", 150))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            limit = 150
        limit = max(1, min(limit, MAX_LIMIT))

        if bool(args.get("refresh")):
            apps = installed_apps(refresh=True)
            if query:
                wanted = query.lower()
                apps = [app for app in apps if wanted in app.name.lower()]
        else:
            apps = search_apps(query, limit=limit)

        if not apps:
            if query:
                return ToolResult(
                    True,
                    f"No installed app matches {query!r}. "
                    "Try list_installed_apps with no query.",
                )
            return ToolResult(False, "Could not read the installed-app list.")

        total = len(apps)
        shown = apps[:limit]
        lines = "\n".join(f"- {app.name}" for app in shown)
        suffix = ""
        if total > len(shown):
            suffix = f"\n({total - len(shown)} more — add a query to narrow it down.)"
        return ToolResult(True, f"{total} installed app(s):\n{lines}{suffix}")
