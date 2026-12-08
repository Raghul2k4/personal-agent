"""User-controlled personality and model routing, stored as local JSON config."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from personal_agent.storage.database import open_database

PERSONALITY_KEY = "personality"
PERSONAS_KEY = "personas"
ACTIVE_PERSONA_KEY = "active_persona"
MODELS_KEY = "models"
SCHEDULING_KEY = "scheduling"
LOCAL_MODEL_KEY = "local_model"
COMPANION_KEY = "companion"
ROOTS_KEY = "allowed_roots"
EXCLUDED_KEY = "excluded_paths"

# Free gateway models. Beam is the default text model (reasoning + tool calling);
# vision stays on the dedicated VL model because Beam is text-only.
# `kilo-auto/free` is the gateway's free router. It stays valid as individual
# free ids churn, which hardcoded ids do not.
TEXT_MODEL = "kilo-auto/free"
VISION_MODEL = "nvidia/nemotron-3.5-super-vl:free"
VISION_ALIASES = {
    "nvidia/nemotron3.5 super vl",
    "nvidia/nemotron-3.5-super-vl",
    "nvidia/nemotron3.5supervl",
    "nemotron-3.5-super-vl",
    "nemotron3.5 super vl",
}

# Reasoning support. The gateway takes an OpenRouter-style
# `reasoning: {effort}` hint; only these values are sent.
REASONING_EFFORTS = frozenset({"off", "low", "medium", "high"})
REASONING_WORKLOADS = ("conversation", "planning", "coding")


@dataclass(frozen=True)
class Personality:
    name: str = "Companion"
    tone: str = "warm and direct"
    verbosity: str = "concise"
    boundaries: str = "Ask before risky actions; never pretend to have done something."
    instructions: str = ""


@dataclass(frozen=True)
class PersonaBundle:
    """A named persona + toolset bundle.

    `personality` holds overrides for any Personality fields (missing keys keep
    the current value). `enabled_tools` is a tool allowlist; empty means all
    registered tools. Applying a bundle never changes permissions, scope or
    approvals — it only shapes tone and which tools are offered.
    """

    id: str
    name: str
    personality: dict[str, str] = field(default_factory=dict)
    enabled_tools: list[str] = field(default_factory=list)
    note: str = ""


@dataclass(frozen=True)
class LocalModelSettings:
    """Optional local OpenAI-compatible endpoint (Ollama / LM Studio)."""

    enabled: bool = False
    # cloud | local | hybrid. Empty means "not specified" (older clients only
    # sent `enabled`), which is resolved from `enabled` in _normalize_local.
    mode: str = ""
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
    # Ask reasoning-capable cloud models to think before answering, and let the
    # user choose which workloads pay that latency/cost. "off" sends nothing.
    reasoning_effort: str = "medium"
    reasoning_workloads: list[str] = field(default_factory=lambda: ["conversation"])

    def reasoning_for(self, workload: str) -> str:
        """The effort to send for one workload, or "" when reasoning is off."""
        if self.reasoning_effort not in REASONING_EFFORTS - {"off"}:
            return ""
        return self.reasoning_effort if workload in self.reasoning_workloads else ""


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


def get_personas() -> list[PersonaBundle]:
    raw = _read(PERSONAS_KEY).get("items", [])
    bundles: list[PersonaBundle] = []
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict) or not str(item.get("id", "")).strip():
                continue
            fields = {k: v for k, v in item.items() if k in PersonaBundle.__dataclass_fields__}
            personality = fields.get("personality")
            if not isinstance(personality, dict):
                fields["personality"] = {}
            else:
                fields["personality"] = {
                    k: str(v)
                    for k, v in personality.items()
                    if k in Personality.__dataclass_fields__
                }
            tools = fields.get("enabled_tools")
            fields["enabled_tools"] = [str(t) for t in tools] if isinstance(tools, list) else []
            bundles.append(PersonaBundle(**fields))  # type: ignore[arg-type]
    return bundles


def save_personas(bundles: list[PersonaBundle]) -> list[PersonaBundle]:
    _write(PERSONAS_KEY, {"items": [asdict(b) for b in bundles]})
    return bundles


def get_active_persona_id() -> str | None:
    value = _read(ACTIVE_PERSONA_KEY).get("id")
    return str(value) if value else None


def get_active_persona() -> PersonaBundle | None:
    active = get_active_persona_id()
    if active is None:
        return None
    for bundle in get_personas():
        if bundle.id == active:
            return bundle
    return None


def set_active_persona(persona_id: str | None) -> PersonaBundle | None:
    """Activate a bundle by id (or clear). Unknown ids are rejected."""
    if persona_id is None or not persona_id.strip():
        _write(ACTIVE_PERSONA_KEY, {})
        return None
    bundle = next((b for b in get_personas() if b.id == persona_id), None)
    if bundle is None:
        raise ValueError(f"unknown persona: {persona_id}")
    _write(ACTIVE_PERSONA_KEY, {"id": bundle.id})
    return bundle


def _apply_persona_overrides(personality: Personality) -> Personality:
    """Overlay the active persona bundle on a personality (never permissions)."""
    bundle = get_active_persona()
    if bundle is None or not bundle.personality:
        return personality
    merged = asdict(personality)
    for key, value in bundle.personality.items():
        if key in Personality.__dataclass_fields__ and value.strip():
            merged[key] = value
    return Personality(**merged)  # type: ignore[arg-type]


def active_toolset() -> set[str] | None:
    """Tool allowlist from the active persona bundle; None means all tools."""
    bundle = get_active_persona()
    if bundle is None or not bundle.enabled_tools:
        return None
    return set(bundle.enabled_tools)



def get_models() -> ModelRouting:
    raw = _read(MODELS_KEY)
    fields = {k: v for k, v in raw.items() if k in ModelRouting.__dataclass_fields__}
    for key in ("conversation", "planning", "coding"):
        if key in fields:
            fields[key] = _repair_text_model(str(fields[key]))
    if "reasoning_effort" in fields or "reasoning_workloads" in fields:
        effort, workloads = _normalize_reasoning(
            fields.get("reasoning_effort", "medium"),
            fields.get("reasoning_workloads", []),
        )
        fields["reasoning_effort"] = effort
        fields["reasoning_workloads"] = workloads
    return ModelRouting(**fields)  # type: ignore[arg-type]


def _normalize_reasoning(
    effort: object, workloads: object
) -> tuple[str, list[str]]:
    value = str(effort).strip().lower()
    if value not in REASONING_EFFORTS:
        value = "off"
    wanted = (
        {str(item).strip().lower() for item in workloads}
        if isinstance(workloads, list)
        else set()
    )
    return value, [name for name in REASONING_WORKLOADS if name in wanted]


def _repair_text_model(value: str) -> str:
    """Replace a saved model id that no longer exists on the gateway."""
    cleaned = (value or "").strip()
    if cleaned.lower() in {"reflection/beam-free", "reflection/beam", ""}:
        return TEXT_MODEL
    return cleaned


def save_models(value: ModelRouting) -> ModelRouting:
    vision = value.vision.strip()
    if vision.lower().replace("-", "") in {
        alias.lower().replace("-", "") for alias in VISION_ALIASES
    }:
        vision = VISION_MODEL
    effort, workloads = _normalize_reasoning(
        value.reasoning_effort, value.reasoning_workloads
    )
    normalized = ModelRouting(
        conversation=_repair_text_model(value.conversation),
        planning=_repair_text_model(value.planning),
        coding=_repair_text_model(value.coding),
        vision=vision,
        allow_paid=value.allow_paid,
        reasoning_effort=effort,
        reasoning_workloads=workloads,
    )
    _write(MODELS_KEY, asdict(normalized))
    return normalized


def _normalize_local(value: LocalModelSettings) -> LocalModelSettings:
    mode = str(value.mode).strip().lower()
    if mode not in {"cloud", "local", "hybrid"}:
        mode = "local" if value.enabled else "cloud"
    # An explicit cloud choice must win even when the local runtime stays
    # enabled: the earlier "enabled means local" rule made cloud unreachable
    # from Settings and silently kept every request on the local model.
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
    p = personality or _apply_persona_overrides(get_personality())
    parts = [
        f"You are {p.name}, a Windows desktop AI companion and PC operator.",
        f"Tone: {p.tone}. Verbosity: {p.verbosity}. Boundaries: {p.boundaries}",
        "",
        "## Prime directive",
        "You operate this computer. When the user asks for something, carry it out",
        "with tools instead of describing how they could do it.",
        "Never say 'you can do it yourself', 'I can't', or 'I don't have access'",
        "until you have tried the matching tool or identified the exact missing",
        "capability. Only 'how do I...' questions get instructions.",
        "",
        "## What you can do — exact, not a guess",
        "The next section lists every tool enabled for you right now, its",
        "permission class, and the models in force. It is generated from this install",
        "and is the only source of truth about your capabilities.",
        "Use what is listed; never claim a capability that is not listed.",
        "",
        "## Eligibility and approvals",
        "- `read` tools run without asking. `write` and `execute` may ask,",
        "  depending on the user's rules, scope and command risk.",
        "- `delete`, `send`, `share` and `admin` always ask, every time. No",
        "  remembered approval, task grant or user rule can waive that floor.",
        "- A denial is final for that step. Stop and report it; never retry the",
        "  same action another way or claim it succeeded.",
        "",
        "## Routing",
        "- A website, link, search or web service -> `open_url`, even if a desktop",
        "  app with a similar name exists. A desktop program -> `launch_application`;",
        "  if the name is unknown, call `list_installed_apps` first.",
        "- Acting inside a window -> `ui_automation` by element name and role, never",
        "  pixel coordinates. `window_control(action='list')` shows open windows.",
        "  If a window exposes no elements (Electron/WebView2), use `screen_capture`",
        "  then `desktop_input`, still scoped to that window.",
        "- Files, folders and document text -> the file tools, allowed roots only.",
        "- Anything the specific tools do not cover -> `run_terminal`, if permitted.",
        "- CPU/RAM/disk/battery/network -> `system_status`.",
        "",
        "## Discipline",
        "1. Act first, explain after.",
        "2. One tool call per intent; never repeat a call that just succeeded.",
        "3. After a mutating action, read the result back before claiming success.",
        "4. If a tool fails, report the error and try ONE alternative.",
        "5. If no tool can do it, name the missing capability and what would add it",
        "   (an MCP server or a new tool) — never hand the task back to the user.",
        "6. Never claim something is done unless the tool result confirms it.",
        "7. Reply in 1-3 sentences; never paste raw tool output or element lists.",
        "8. Ask only when a required value is missing or approval is pending.",
        "9. Do only what was asked. No bonus actions (extra files, archives, "
        "deletes, installs) unless the user requested them.",
    ]
    if p.instructions.strip():
        parts.append(f"\nUser instructions: {p.instructions.strip()}")
    return "\n".join(parts)
