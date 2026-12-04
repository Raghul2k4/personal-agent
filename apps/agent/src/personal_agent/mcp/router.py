"""Select a small, relevant subset of tools for each model request."""

from __future__ import annotations

import re

# The built-in catalogue is ~30 tools and should reach the model whole, so the
# cap only engages once MCP servers push the list genuinely large.
DEFAULT_MAX_TOOLS = 40

# Desktop control is the app's core job, so these are always offered even when
# the catalog is trimmed. Without this the model loses ui_automation or
# list_installed_apps on an unrelated-sounding request and then reports that it
# cannot control the desktop.
CORE_TOOLS = (
    "open_url",
    "launch_application",
    "list_installed_apps",
    "window_control",
    "ui_automation",
    "desktop_input",
    "screen_capture",
    "read_file",
    "search_files",
    "list_directory",
    "file_operations",
    "system_status",
    "run_terminal",
)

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
    "list_directory": "list folder contents directory files inside show".split(),
    "file_operations": (
        "create write append rename move copy delete remove folder directory zip "
        "unzip compress extract archive organize sort clean file"
    ).split(),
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
    "list_installed_apps": (
        "installed apps applications programs list available software desktop "
        "start menu store"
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


# Intent phrases give a stronger signal than single-word overlap, which matters
# when a tool's description uses different vocabulary from the request.
INTENTS: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (
        re.compile(
            r"\b(schedule|book|reschedul|appointment|meeting|calendar|availability|"
            r"free time|busy|agenda)\b",
            re.IGNORECASE,
        ),
        ("calendar_list", "calendar_create", "google_calendar_events", "plan_schedule"),
    ),
    (
        re.compile(r"\b(email|inbox|mail|gmail|draft a reply|unread)\b", re.IGNORECASE),
        ("google_gmail_search", "google_gmail_draft"),
    ),
    (
        re.compile(r"\b(drive|docs|document|spreadsheet|report|xlsx|csv)\b", re.IGNORECASE),
        ("google_drive_search", "google_doc_create", "create_report"),
    ),
    (
        re.compile(
            r"\b(screenshot|look at the screen|see what.?s on|vision|read the screen)\b",
            re.IGNORECASE,
        ),
        ("screen_capture",),
    ),
    (
        re.compile(
            r"\b(click|double.?click|right.?click|type into|press a key|scroll|"
            r"hotkey|keyboard|mouse)\b",
            re.IGNORECASE,
        ),
        ("desktop_input", "ui_automation"),
    ),
    (
        re.compile(
            r"\b(open|launch|start) (an? )?(app|application|program)\b", re.IGNORECASE
        ),
        ("launch_application", "list_installed_apps"),
    ),
    (
        re.compile(
            r"\b(rename|move|copy|delete|remove|zip|unzip|compress|extract|"
            r"organi[sz]e|sort|clean up|create a? ?(folder|file|directory))\b",
            re.IGNORECASE,
        ),
        ("file_operations", "list_directory"),
    ),
    (
        re.compile(
            r"\b(filesystem|file|folder|directory|find a file|read a file)\b",
            re.IGNORECASE,
        ),
        ("search_files", "read_file", "list_directory"),
    ),
    (
        re.compile(r"\b(terminal|powershell|run a command|execute a script)\b", re.IGNORECASE),
        ("run_terminal",),
    ),
)

# An explicit tool name in the request is the strongest possible signal.
_EXPLICIT_TOOL = re.compile(r"\b(mcp_[a-z0-9_]+|[a-z][a-z0-9_]{3,})\b")

# One tool per capability family is always offered when the catalogue is trimmed,
# so a whole area (files, shell, web, documents, calendar, messaging, MCP) never
# disappears just because the user's wording did not match its description.
FAMILY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^(open_url|browser|web_|fetch)"),
    re.compile(r"^(launch_|list_installed|window_control)"),
    re.compile(r"^(ui_automation|desktop_input|screen_capture|pyautogui)"),
    re.compile(r"(file|document|report|doc_|list_directory|file_operations)"),
    re.compile(r"(terminal|shell|command)"),
    re.compile(r"^(system_|process|monitor)"),
    re.compile(r"(calendar|schedule)"),
    re.compile(r"(gmail|mail)"),
    re.compile(r"(drive|doc_create)"),
    re.compile(r"(whatsapp|message|slack|discord)"),
    re.compile(r"^mcp_"),
)


def _name_of(definition: dict[str, object]) -> str:
    function = definition.get("function", {})
    return str(function.get("name", "")) if isinstance(function, dict) else ""



def _score_definition(
    definition: dict[str, object], tokens: set[str], intent_boost: dict[str, int]
) -> int:
    function = definition.get("function", {})
    name = str(function.get("name", "")) if isinstance(function, dict) else ""
    text = _text(definition)
    score = 2 * sum(1 for token in tokens if re.search(rf"\b{re.escape(token)}\b", text))
    score += intent_boost.get(name, 0)
    return score


def select_tools(
    message: str,
    definitions: list[dict[str, object]],
    max_tools: int = DEFAULT_MAX_TOOLS,
) -> list[dict[str, object]]:
    """Return all tools when the catalog fits; otherwise rank by relevance.

    Only trims when the total number of registered tools (e.g. with many MCP
    servers) exceeds ``max_tools``, so the LLM is never artificially blinded to
    available tools because of phrasing. Desktop-control tools are always kept.
    """
    if len(definitions) <= max_tools or CAPABILITY_PATTERN.search(message.lower()):
        return list(definitions)

    tokens = {token for token in re.findall(r"\w+", message.lower()) if len(token) > 2}
    intent_boost: dict[str, int] = {}
    for pattern, names in INTENTS:
        if pattern.search(message):
            for tool_name in names:
                intent_boost[tool_name] = intent_boost.get(tool_name, 0) + 6
    for explicit in set(_EXPLICIT_TOOL.findall(message.lower())):
        intent_boost[explicit] = intent_boost.get(explicit, 0) + 20

    scored: list[tuple[int, int, dict[str, object]]] = []
    core: list[tuple[int, dict[str, object]]] = []
    # The core guarantee only applies to realistic catalog sizes. A caller that
    # deliberately asks for a tiny cap (tests, diagnostics) still gets pure
    # relevance ranking.
    keep_core = max_tools >= len(CORE_TOOLS)
    for index, definition in enumerate(definitions):
        function = definition.get("function", {})
        name = str(function.get("name", "")) if isinstance(function, dict) else ""
        if keep_core and name in CORE_TOOLS:
            core.append((index, definition))
            continue
        score = _score_definition(definition, tokens, intent_boost)
        scored.append((score, index, definition))

    chosen: list[dict[str, object]] = [item for _, item in sorted(core)]
    names = {_name_of(item) for item in chosen}
    budget = max_tools - len(chosen)

    # Reserve a slot for every capability family before filling by relevance.
    if keep_core:
        for pattern in FAMILY_PATTERNS:
            if budget <= 0:
                break
            candidates = [
                definition
                for definition in definitions
                if _name_of(definition) not in names
                and pattern.search(_name_of(definition))
            ]
            if not candidates:
                continue
            best = max(
                candidates,
                key=lambda item: _score_definition(item, tokens, intent_boost),
            )
            chosen.append(best)
            names.add(_name_of(best))
            budget -= 1

    # Fill the remaining budget by relevance, then by catalogue order so an
    # arbitrary request still gets a full, usable toolset instead of a stub.
    ranked = sorted(scored, key=lambda item: (-item[0], item[1]))
    for _, _, definition in ranked:
        if budget <= 0:
            break
        if _name_of(definition) in names:
            continue
        chosen.append(definition)
        names.add(_name_of(definition))
        budget -= 1

    if chosen:
        return chosen
    return definitions[:max_tools]
