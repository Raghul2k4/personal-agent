"""Exact capability + model manifest for the system prompt.

The prompt must describe what the app can *actually* do on this turn. This
module builds that section from the live tool definitions and the saved model
settings, so it cannot drift into the old hand-written claims ("convert
documents", "download files") that no tool implemented.

Nothing here executes tools or models. It only formats facts.
"""

from __future__ import annotations

import importlib.util
import re
from collections.abc import Mapping

from personal_agent.preferences import get_local_model, get_models

DESCRIPTION_LIMIT = 170

# What each permission class means in practice (see security/permissions.py).
CLASS_MEANING = (
    "`read` runs without asking. `write`/`execute` may ask, depending on the "
    "user's rules and scope. `delete`/`send`/`share`/`admin` always ask, and a "
    "denial is final for that step."
)

WORKLOADS = ("conversation", "planning", "coding", "vision")


def _function(definition: dict[str, object]) -> dict[str, object]:
    value = definition.get("function")
    return value if isinstance(value, dict) else {}


def _one_line(text: object, limit: int = DESCRIPTION_LIMIT) -> str:
    line = " ".join(str(text or "").split())
    if not line:
        return ""
    # Prefer the first real sentence, but never cut a long first sentence
    # mid-word and never mistake "e.g." / "i.e." for the end of one.
    cut = -1
    for match in re.finditer(r"\.\s", line):
        index = match.start()
        if line[max(0, index - 3) : index].lower() in {"e.g", "i.e"}:
            continue
        cut = index
        break
    if 0 < cut <= limit:
        line = line[: cut + 1]
    if len(line) > limit:
        # Cut at a word boundary; never mid-word like "compress (zi…".
        cut = line.rfind(" ", 0, limit - 1)
        line = (line[: cut if cut > 0 else limit - 1].rstrip(" ,;:.") + "…")
    return line


def tool_manifest(
    enabled: list[dict[str, object]],
    offered: set[str] | None = None,
    classes: Mapping[str, str] | None = None,
) -> str:
    """List every enabled tool, marking which ones are in this request's schema.

    `enabled` is the persona-filtered catalogue; `offered` is the router's
    selection that was actually sent to the model, or None for the whole set.
    """
    classes = classes or {}
    lines: list[str] = []
    for definition in enabled:
        function = _function(definition)
        name = str(function.get("name", "")).strip()
        if not name:
            continue
        action = classes.get(name, "")
        label = f"`{name}`" + (f" [{action}]" if action else "")
        description = _one_line(function.get("description"))
        # offered=None means "the whole catalogue was sent", not "nothing was".
        available = offered is None or name in offered
        suffix = "" if available else " — not offered this turn"
        lines.append(f"- {label} — {description}{suffix}" if description else f"- {label}{suffix}")

    if not lines:
        return (
            "## Tools enabled for you\n"
            "No tools are enabled here. Say what capability is missing and do "
            "not claim to have run anything."
        )

    header = "## Tools enabled for you (complete list)"
    return "\n".join(
        [
            header,
            CLASS_MEANING,
            "Tools marked 'not offered this turn' were trimmed from this "
            "request's schema to save space. They are real and still callable "
            "by name when the task needs them.",
            "",
            *lines,
        ]
    )


def _stt_installed() -> bool:
    """Check faster-whisper without importing it (the import is expensive)."""
    try:
        return importlib.util.find_spec("faster_whisper") is not None
    except (ImportError, ValueError):
        return False


def _tts_engine() -> str:
    try:
        from personal_agent.voice.local import tts_engine

        return tts_engine()
    except Exception:
        return "unavailable"


def _workload_line(workload: str, mode: str) -> str:
    routing = get_models()
    local = get_local_model()
    cloud_model = str(getattr(routing, workload))
    local_model = str(getattr(local, workload))
    is_local = mode != "cloud" and local.workloads.get(workload) == "local"
    if is_local:
        return f"{local_model} (local)"
    return f"{cloud_model} (cloud)"


def model_manifest() -> str:
    """The models, speech engines and paid-model policy in force right now."""
    routing = get_models()
    local = get_local_model()
    mode = local.mode if local.mode in {"cloud", "local", "hybrid"} else "cloud"

    lines = [f"## Models and speech configured now (runtime: {mode})"]
    if mode == "cloud":
        lines.append(
            "- Conversation: "
            + f"{routing.conversation}; planning: {routing.planning}; "
            + f"coding: {routing.coding}."
        )
    else:
        lines.append(
            "- Conversation: "
            + _workload_line("conversation", mode)
            + "; planning: "
            + _workload_line("planning", mode)
            + "; coding: "
            + _workload_line("coding", mode)
            + "."
        )
        lines.append(f"- Local endpoint: {local.base_url}")

    lines.append(
        f"- Screen vision (`screen_capture`): {routing.vision} via the gateway "
        "(needs a gateway key; screen_capture never runs locally)."
    )
    local_vision = str(getattr(local, "vision", "")).strip()
    if local.workloads.get("vision") == "local" and local_vision:
        lines.append(
            f"- Local vision model configured: {local_vision} — not wired to "
            "`screen_capture` yet."
        )
    lines.append(
        "- Speech input (STT): faster-whisper small, CPU — "
        + ("installed" if _stt_installed() else "not installed")
        + f"; speech output (TTS): {_tts_engine()} (local)."
    )
    lines.append(
        "- Paid cloud models: "
        + ("allowed" if routing.allow_paid else "not allowed (free models only)")
        + "."
    )
    if routing.reasoning_effort == "off" or not routing.reasoning_workloads:
        lines.append("- Reasoning: off (no reasoning hint is sent).")
    else:
        lines.append(
            f"- Reasoning: {routing.reasoning_effort} requested for "
            + ", ".join(routing.reasoning_workloads)
            + " (cloud only; local endpoints ignore it, and some models "
            "emit no reasoning text)."
        )
    return "\n".join(lines)


def capability_manifest(
    enabled: list[dict[str, object]],
    offered: set[str] | None = None,
    classes: Mapping[str, str] | None = None,
) -> str:
    """The complete, truthful capability section appended to the system prompt."""
    return tool_manifest(enabled, offered, classes) + "\n\n" + model_manifest()


def action_classes(
    enabled: list[dict[str, object]], lookup: Mapping[str, str]
) -> dict[str, str]:
    """Map tool name -> action class, skipping anything the lookup lacks."""
    result: dict[str, str] = {}
    for definition in enabled:
        name = str(_function(definition).get("name", "")).strip()
        if name and name in lookup:
            result[name] = lookup[name]
    return result
