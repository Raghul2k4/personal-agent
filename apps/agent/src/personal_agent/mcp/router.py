"""Select a small, relevant subset of tools for each model request."""

from __future__ import annotations

import re

DEFAULT_MAX_TOOLS = 24

# Questions about the agent's own capabilities must expose the whole catalogue,
# otherwise the model truthfully reports only the few tools it was shown and
# claims it has no calendar/Gmail/Drive access.
CAPABILITY_PATTERN = re.compile(
    r"what can you do|what tools|which tools|do you have access|can you access"
    r"|what access|capabilit|available tools|what can you see|what do you have"
)

# Extra terms per tool so natural phrasings match the description.
SYNONYMS: dict[str, tuple[str, ...]] = {
    "google_calendar_events": (
        "calendar schedule scheduling meeting meetings appointment appointments "
        "availability agenda event events plan day time free busy"
    ).split(),
    "google_gmail_search": "email emails inbox mail messages message gmail".split(),
    "google_drive_search": "drive documents document files file docs".split(),
    "calendar_list": "calendar schedule scheduling meeting meetings agenda events".split(),
    "calendar_create": "schedule meeting appointment event calendar".split(),
    "system_status": "device computer cpu memory disk battery network monitoring status".split(),
    "search_files": "find locate lookup search files".split(),
    "read_file": "open read show file document contents".split(),
    "launch_application": "open launch start app application program".split(),
    "run_terminal": "command terminal powershell execute run script".split(),
    "desktop_input": (
        "mouse keyboard click double right scroll cursor move type key hotkey "
        "press shortcut screen"
    ).split(),
    "screen_capture": "screen screenshot see look visual error dialog".split(),
    "window_control": "window focus minimize maximize close switch".split(),
    "create_report": (
        "report write create spreadsheet excel xlsx csv document save export table"
    ).split(),
    "ui_automation": (
        "uia accessibility element control button edit field click invoke type "
        "fill value focus control by name dialog app"
    ).split(),
}


def _text(definition: dict[str, object]) -> str:
    function = definition.get("function", {})
    if not isinstance(function, dict):
        return ""
    name = str(function.get("name", ""))
    description = str(function.get("description", ""))
    extras = " ".join(SYNONYMS.get(name, ()))
    return f"{name} {description} {extras}".lower()


def select_tools(
    message: str,
    definitions: list[dict[str, object]],
    max_tools: int = DEFAULT_MAX_TOOLS,
) -> list[dict[str, object]]:
    """Return all tools when the catalog fits; otherwise rank by relevance.

    Only trims when the total number of registered tools (e.g. with many MCP
    servers) exceeds ``max_tools``, so the LLM is never artificially blinded to
    available tools because of phrasing.
    """
    if len(definitions) <= max_tools or CAPABILITY_PATTERN.search(message.lower()):
        return list(definitions)

    tokens = {token for token in re.findall(r"\w+", message.lower()) if len(token) > 2}
    scored: list[tuple[int, int, dict[str, object]]] = []
    for index, definition in enumerate(definitions):
        text = _text(definition)
        score = sum(1 for token in tokens if token in text)
        scored.append((score, index, definition))

    matched = [item[2] for item in sorted(scored, key=lambda x: (-x[0], x[1])) if item[0] > 0]
    if matched:
        return matched[:max_tools]
    return definitions[:max_tools]
