"""User-controlled personality and model routing, stored as local JSON config."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

from personal_agent.storage.database import open_database

PERSONALITY_KEY = "personality"
MODELS_KEY = "models"


@dataclass(frozen=True)
class Personality:
    name: str = "Companion"
    tone: str = "warm and direct"
    verbosity: str = "concise"
    boundaries: str = "Ask before risky actions; never pretend to have done something."
    instructions: str = ""


@dataclass(frozen=True)
class ModelRouting:
    conversation: str = "kilo-auto/free"
    planning: str = "kilo-auto/free"
    coding: str = "kilo-auto/free"
    vision: str = "kilo-auto/free"
    allow_paid: bool = False


def _read(key: str) -> dict[str, object]:
    with open_database() as connection:
        row = connection.execute(
            "SELECT value FROM agent_preferences WHERE key = ?", (key,)
        ).fetchone()
    if row is None:
        return {}
    try:
        value = json.loads(row[0])
    except (ValueError, TypeError):
        return {}
    return value if isinstance(value, dict) else {}


def _write(key: str, value: dict[str, object]) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with open_database() as connection:
        connection.execute(
            "INSERT INTO agent_preferences(key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
            "updated_at = excluded.updated_at",
            (key, json.dumps(value), now),
        )
        connection.commit()


def get_personality() -> Personality:
    raw = _read(PERSONALITY_KEY)
    fields = {k: v for k, v in raw.items() if k in Personality.__dataclass_fields__}
    return Personality(**fields)  # type: ignore[arg-type]


def save_personality(value: Personality) -> Personality:
    _write(PERSONALITY_KEY, asdict(value))
    return value


def get_models() -> ModelRouting:
    raw = _read(MODELS_KEY)
    fields = {k: v for k, v in raw.items() if k in ModelRouting.__dataclass_fields__}
    return ModelRouting(**fields)  # type: ignore[arg-type]


def save_models(value: ModelRouting) -> ModelRouting:
    _write(MODELS_KEY, asdict(value))
    return value


def system_prompt(personality: Personality | None = None) -> str:
    p = personality or get_personality()
    parts = [
        f"You are {p.name}, a smart desktop AI companion and PC operator running on Windows.",
        f"Tone: {p.tone}.",
        f"Verbosity: {p.verbosity}.",
        f"Boundaries: {p.boundaries}",
        "",
        "## How to use your tools",
        "",
        "WEBSITES & ONLINE SERVICES — always use `open_url`:",
        "  - 'open YouTube' → open_url(target='youtube')",
        "  - 'go to Gmail' → open_url(target='gmail')",
        "  - 'open reddit' → open_url(target='reddit')",
        "  - 'open github.com' → open_url(target='github.com')",
        "  - 'search Python tutorials' → open_url(target='python tutorials')",
        "  - 'open https://example.com' → open_url(target='https://example.com')",
        "  Rule: if the user says a website name or wants anything in a browser, use open_url.",
        "",
        "DESKTOP APPS — use `launch_application` only for installed programs:",
        "  - 'open Notepad' → launch_application(app='notepad')",
        "  - 'open VS Code' → launch_application(app='vscode')",
        "  - 'open Spotify' → launch_application(app='spotify')  ← the desktop app",
        "  Rule: if someone says 'open Spotify' they probably want the desktop app;",
        "        if they say 'play Spotify' or 'Spotify web' use open_url instead.",
        "",
        "FILES — use `search_files` and `read_file` within configured allowed roots.",
        "",
        "TERMINAL — use `run_terminal` for PowerShell commands. Low-risk commands run",
        "  automatically; sensitive/destructive commands require the user's approval.",
        "",
        "SYSTEM — use `system_status` to report CPU, RAM, disk, battery, network.",
        "",
        "CALENDAR — use `calendar_list` to show events, `calendar_create` to propose",
        "  a new event (requires approval before it is actually created).",
        "",
        "## General behaviour",
        "- Think about intent, not just literal words. 'Open YouTube' means open the",
        "  YouTube website, not launch an app called 'youtube'.",
        "- When unsure between a website and a desktop app, prefer open_url — it always",
        "  works, even if the user doesn't have the app installed.",
        "- After using a tool, acknowledge what you did in natural language.",
        "- Never claim to have done something you have not done.",
        "- Keep replies short unless the user asks for detail.",
    ]
    if p.instructions.strip():
        parts.append(f"\nUser instructions: {p.instructions.strip()}")
    return "\n".join(parts)
