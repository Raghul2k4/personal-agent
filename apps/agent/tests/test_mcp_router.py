"""MCP-3: intent-aware tool selection."""

from __future__ import annotations

from personal_agent.mcp.router import DEFAULT_MAX_TOOLS, select_tools


def _definition(name: str, description: str = "") -> dict[str, object]:
    return {
        "type": "function",
        "function": {"name": name, "description": description or name},
    }


def test_intent_phrase_beats_generic_keyword_overlap() -> None:
    definitions = [
        _definition("calendar_create", "Creates an event"),
        _definition("notes_write", "Write a note about meetings and scheduling"),
        _definition("gmail_search", "Find email messages"),
    ]
    chosen = select_tools(
        "Book a meeting with the design team next Tuesday",
        definitions,
        max_tools=2,
    )
    names = [item["function"]["name"] for item in chosen]  # type: ignore[index]
    assert "calendar_create" in names


def test_explicit_tool_name_is_preferred() -> None:
    definitions = [
        _definition("mcp_remote_delete_file", "Delete a file on a remote server"),
        _definition("calendar_create", "Create a calendar event"),
        _definition("gmail_search", "Search email"),
    ]
    chosen = select_tools(
        "Use mcp_remote_delete_file to clean up the folder",
        definitions,
        max_tools=2,
    )
    names = [item["function"]["name"] for item in chosen]  # type: ignore[index]
    assert "mcp_remote_delete_file" in names


def test_capability_question_still_exposes_full_catalog() -> None:
    definitions = [_definition(f"tool_{index}") for index in range(DEFAULT_MAX_TOOLS + 5)]
    assert len(select_tools("What tools do you have?", definitions)) == len(definitions)


def test_trimming_keeps_one_tool_per_capability_family() -> None:
    definitions = [
        _definition(f"tool_{index}")
        for index in range(DEFAULT_MAX_TOOLS - 6)
    ]
    definitions += [
        _definition("open_url", "Open a website"),
        _definition("run_terminal", "Run PowerShell"),
        _definition("calendar_create", "Create an event"),
        _definition("google_gmail_search", "Search email"),
        _definition("read_document", "Read a PDF"),
        _definition("mcp_demo_echo", "Echo text"),
    ]
    # Vague wording: relevance alone would keep nothing useful.
    chosen = select_tools("hello there", definitions)
    names = [item["function"]["name"] for item in chosen]  # type: ignore[index]
    assert len(names) == DEFAULT_MAX_TOOLS
    assert len(set(names)) == len(names)
    for expected in (
        "open_url",
        "run_terminal",
        "calendar_create",
        "google_gmail_search",
        "read_document",
        "mcp_demo_echo",
    ):
        assert expected in names
