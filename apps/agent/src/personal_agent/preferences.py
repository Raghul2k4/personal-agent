"""User-controlled personality and model routing, stored as local JSON config."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from personal_agent.storage.database import open_database

PERSONALITY_KEY = "personality"
MODELS_KEY = "models"
SCHEDULING_KEY = "scheduling"
LOCAL_MODEL_KEY = "local_model"
COMPANION_KEY = "companion"
ROOTS_KEY = "allowed_roots"
EXCLUDED_KEY = "excluded_paths"

# Free gateway models. Beam is the default text model (reasoning + tool calling);
# vision stays on the dedicated VL model because Beam is text-only.
TEXT_MODEL = "reflection/beam-free"
VISION_MODEL = "nvidia/nemotron-3.5-super-vl:free"
VISION_ALIASES = {
    "nvidia/nemotron3.5 super vl",
    "nvidia/nemotron-3.5-super-vl",
    "nvidia/nemotron3.5supervl",
    "nemotron-3.5-super-vl",
    "nemotron3.5 super vl",
}


@dataclass(frozen=True)
class Personality:
    name: str = "Companion"
    tone: str = "warm and direct"
    verbosity: str = "concise"
    boundaries: str = "Ask before risky actions; never pretend to have done something."
    instructions: str = ""


@dataclass(frozen=True)
class LocalModelSettings:
    """Optional local OpenAI-compatible endpoint (Ollama / LM Studio)."""

    enabled: bool = False
    mode: str = "cloud"  # cloud | local | hybrid
    workloads: dict[str, str] = field(
        default_factory=lambda: {
            "conversation": "cloud",
            "planning": "cloud",
            "coding": "cloud",
            "vision": "cloud",
        }
    )
    base_url: str = "http://127.0.0.1:11434/v1"
    conversation: str = "llama3.2:latest"
    planning: str = "llama3.2:latest"
    coding: str = "qwen2.5-coder:1.5b"
    vision: str = "moondream:1.8b"
    stt: str = "faster-whisper-small"
    tts: str = "piper-en"


@dataclass(frozen=True)
class CompanionSettings:
    """Phase 7: how the companion behaves between explicit requests."""

    checkins_enabled: bool = False
    checkin_minutes: int = 120
    checkin_prompt: str = "Check in: what should I focus on next?"
    proactive_notifications: bool = True
    presence_enabled: bool = False
    sass: str = "playful"
    presence_preset: str = "blob"


PRESENCE_PRESETS = ("blob", "cat", "ghost", "robot")


@dataclass(frozen=True)
class SchedulingSettings:
    """Boundaries the planner must respect when allocating work."""

    mode: str = "suggest"  # suggest | controlled | read_only
    work_start: str = "09:00"
    work_end: str = "18:00"
    max_daily_hours: float = 6.0
    protected_blocks: str = "12:00-13:00"
    allow_moving_meetings: bool = False


@dataclass(frozen=True)
class ModelRouting:
    conversation: str = TEXT_MODEL
    planning: str = TEXT_MODEL
    coding: str = TEXT_MODEL
    vision: str = VISION_MODEL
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
    vision = value.vision.strip()
    if vision.lower().replace("-", "") in {
        alias.lower().replace("-", "") for alias in VISION_ALIASES
    }:
        vision = VISION_MODEL
    normalized = ModelRouting(
        conversation=value.conversation,
        planning=value.planning,
        coding=value.coding,
        vision=vision,
        allow_paid=value.allow_paid,
    )
    _write(MODELS_KEY, asdict(normalized))
    return normalized


def _normalize_local(value: LocalModelSettings) -> LocalModelSettings:
    mode = str(value.mode).strip().lower()
    if mode not in {"cloud", "local", "hybrid"}:
        mode = "local" if value.enabled else "cloud"
    # Older clients only sent `enabled`; treat that as the local mode.
    if mode == "cloud" and value.enabled:
        mode = "local"
    raw_workloads = value.workloads if isinstance(value.workloads, dict) else {}
    workloads = {
        key: "local" if str(raw_workloads.get(key, "cloud")).strip().lower() == "local" else "cloud"
        for key in ("conversation", "planning", "coding", "vision")
    }
    return LocalModelSettings(
        **{**asdict(value), "enabled": mode != "cloud", "mode": mode, "workloads": workloads}
    )


def get_local_model() -> LocalModelSettings:
    raw = _read(LOCAL_MODEL_KEY)
    fields = {
        k: v
        for k, v in raw.items()
        if k in LocalModelSettings.__dataclass_fields__  # type: ignore[attr-defined]
    }
    if "mode" not in fields:
        fields["mode"] = "local" if fields.get("enabled") else "cloud"
    return _normalize_local(LocalModelSettings(**fields))  # type: ignore[arg-type]


def save_local_model(value: LocalModelSettings) -> LocalModelSettings:
    normalized = _normalize_local(value)
    _write(LOCAL_MODEL_KEY, asdict(normalized))
    return normalized


def get_allowed_roots() -> list[str]:
    raw = _read(ROOTS_KEY).get("paths", [])
    return [str(item) for item in raw] if isinstance(raw, list) else []


def save_allowed_roots(paths: list[str]) -> list[str]:
    cleaned = [str(path).strip() for path in paths if str(path).strip()]
    _write(ROOTS_KEY, {"paths": cleaned})
    return cleaned


def get_excluded_paths() -> list[str]:
    raw = _read(EXCLUDED_KEY).get("paths", [])
    return [str(item) for item in raw] if isinstance(raw, list) else []


def save_excluded_paths(paths: list[str]) -> list[str]:
    cleaned = [str(path).strip() for path in paths if str(path).strip()]
    _write(EXCLUDED_KEY, {"paths": cleaned})
    return cleaned


def get_scheduling() -> SchedulingSettings:
    raw = _read(SCHEDULING_KEY)
    fields = {
        k: v
        for k, v in raw.items()
        if k in SchedulingSettings.__dataclass_fields__  # type: ignore[attr-defined]
    }
    return SchedulingSettings(**fields)  # type: ignore[arg-type]


def save_scheduling(value: SchedulingSettings) -> SchedulingSettings:
    _write(SCHEDULING_KEY, asdict(value))
    return value


def get_companion() -> CompanionSettings:
    raw = _read(COMPANION_KEY)
    fields = {k: v for k, v in raw.items() if k in CompanionSettings.__dataclass_fields__}
    try:
        minutes = max(15, min(int(fields.get("checkin_minutes", 120)), 1440))
    except (TypeError, ValueError):
        minutes = 120
    fields["checkin_minutes"] = minutes
    sass = str(fields.get("sass", "playful")).lower()
    fields["sass"] = sass if sass in {"off", "playful", "spicy"} else "playful"
    fields["presence_enabled"] = bool(fields.get("presence_enabled", False))
    preset = str(fields.get("presence_preset", "blob")).lower()
    fields["presence_preset"] = preset if preset in PRESENCE_PRESETS else "blob"
    return CompanionSettings(**fields)  # type: ignore[arg-type]


@dataclass(frozen=True)
class AutonomyRule:
    """A user rule that tightens or relaxes one class of tool action.

    ``tool`` may be ``*``, an exact tool name, or a prefix ending in ``*``.
    ``deny`` always wins; rules can never allow a delete/send/share/admin action
    or a destructive/admin risk without approval.
    """

    id: str
    tool: str
    action_class: str
    effect: str
    note: str = ""


def get_autonomy_rules() -> list[AutonomyRule]:
    raw = _read("autonomy_rules").get("rules", [])
    rules: list[AutonomyRule] = []
    for index, item in enumerate(raw if isinstance(raw, list) else []):
        if not isinstance(item, dict):
            continue
        effect = str(item.get("effect", "")).strip().lower()
        if effect not in {"ask", "deny", "allow"}:
            continue
        rules.append(
            AutonomyRule(
                id=str(item.get("id", f"rule-{index + 1}")),
                tool=str(item.get("tool", "*")).strip() or "*",
                action_class=str(item.get("action_class", "*")).strip().lower() or "*",
                effect=effect,
                note=str(item.get("note", ""))[:200],
            )
        )
    return rules


def save_autonomy_rules(rules: list[AutonomyRule]) -> list[AutonomyRule]:
    cleaned = [
        AutonomyRule(
            id=rule.id.strip() or f"rule-{index + 1}",
            tool=rule.tool.strip() or "*",
            action_class=rule.action_class.strip().lower() or "*",
            effect=rule.effect.strip().lower()
            if rule.effect.strip().lower() in {"ask", "deny", "allow"}
            else "ask",
            note=rule.note.strip()[:200],
        )
        for index, rule in enumerate(rules)
    ]
    _write("autonomy_rules", {"rules": [asdict(rule) for rule in cleaned]})
    return cleaned


def save_companion(value: CompanionSettings) -> CompanionSettings:
    preset = str(value.presence_preset).strip().lower()
    normalized = CompanionSettings(
        checkins_enabled=bool(value.checkins_enabled),
        checkin_minutes=max(15, min(int(value.checkin_minutes), 1440)),
        checkin_prompt=str(value.checkin_prompt).strip()[:200]
        or "Check in: what should I focus on next?",
        proactive_notifications=bool(value.proactive_notifications),
        presence_enabled=bool(value.presence_enabled),
        sass=str(value.sass).strip().lower()
        if str(value.sass).strip().lower() in {"off", "playful", "spicy"}
        else "playful",
        presence_preset=preset if preset in PRESENCE_PRESETS else "blob",
    )
    _write(COMPANION_KEY, asdict(normalized))
    return normalized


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
        "DESKTOP APPS — use `launch_application` for installed programs:",
        "  - 'open Notepad' → launch_application(app='notepad')",
        "  - 'open WhatsApp' → launch_application(app='WhatsApp')",
        "  - 'open VS Code' → launch_application(app='vscode')",
        "  - 'open Spotify' → launch_application(app='spotify')  ← the desktop app",
        "  Rule: if someone says 'open Spotify' they probably want the desktop app;",
        "        if they say 'play Spotify' or 'Spotify web' use open_url instead.",
        "  If the name is unclear, call `list_installed_apps` first. Never guess and",
        "  never claim an app is missing without checking that list.",
        "",
        "CONTROLLING AN APP'S UI — use `ui_automation`, not coordinates:",
        "  - window_control(action='list') → which windows are open",
        "  - ui_automation(action='list', window='WhatsApp') → controls",
        "  - ui_automation(action='set_text', window='Notepad', name='Text editor', value='hi')",
        "  - ui_automation(action='keys', window='WhatsApp', name='Search', keys=['ctrl','f'])",
        "  - ui_automation(action='read', window='Notepad') → what the app shows now",
        "  - ui_automation(action='wait', window='...', name='Send') → wait for a control",
        "  Always pass window=<part of the title>. Restore/minimise is handled for you.",
        "  If the app exposes no elements (Electron/WebView2), use",
        "  screen_capture(window='...') then desktop_input(window='...', x=..., y=...).",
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
        "",
        "## Execution policy",
        "- If the user asks you to do something on the computer, do it with tools first.",
        "- Do not answer with instructions for the user to follow unless they ask 'how do I' "
        "or no tool exists for it.",
        "- If a tool fails, report the failure and try one reasonable alternative; "
        "do not pivot to telling the user to do it manually.",
        "- Never say 'I can't do that' without first attempting the available tool "
        "or naming the specific missing capability.",
    ]
    if p.instructions.strip():
        parts.append(f"\nUser instructions: {p.instructions.strip()}")
    parts.append(
        "\nTool discipline: act, then verify. Use ui_automation by element "
        "name/role instead of pixel coordinates, and read the result back before "
        "claiming success. Keep replies short — never paste raw tool output or "
        "element lists to the user."
    )
    return "\n".join(parts)
