"""Preference persistence and its effect on the system prompt."""

from __future__ import annotations

from pathlib import Path

import pytest

from personal_agent.preferences import (
    TEXT_MODEL,
    VISION_MODEL,
    CompanionSettings,
    LocalModelSettings,
    ModelRouting,
    Personality,
    get_companion,
    get_local_model,
    get_models,
    get_personality,
    save_companion,
    save_local_model,
    save_models,
    save_personality,
    system_prompt,
)
from personal_agent.storage import database


@pytest.fixture(autouse=True)
def fresh_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "agent.db"))
    database.initialize()


def test_personality_roundtrip_and_prompt() -> None:
    assert get_personality().name == "Companion"
    saved = Personality(
        name="Nova",
        tone="calm",
        verbosity="short",
        boundaries="Never send email without approval.",
        instructions="Call me boss.",
    )
    save_personality(saved)
    loaded = get_personality()
    assert loaded == saved
    prompt = system_prompt()
    assert "Nova" in prompt
    assert "Call me boss." in prompt
    assert "Never send email" in prompt


def test_companion_settings_roundtrip_and_bounds(tmp_path: Path) -> None:
    defaults = get_companion()
    assert defaults.checkins_enabled is False
    assert defaults.checkin_minutes == 120

    saved = save_companion(
        CompanionSettings(
            checkins_enabled=True,
            checkin_minutes=9999,
            checkin_prompt="Ask about my focus",
            proactive_notifications=False,
        )
    )
    assert saved.checkin_minutes == 1440
    loaded = get_companion()
    assert loaded.checkins_enabled is True
    assert loaded.checkin_prompt == "Ask about my focus"
    assert loaded.proactive_notifications is False
    assert loaded.presence_enabled is False
    assert loaded.sass == "playful"
    assert loaded.presence_preset == "blob"


def test_companion_preset_is_validated() -> None:
    saved = save_companion(CompanionSettings(presence_preset="Dragon"))
    assert saved.presence_preset == "blob"
    saved = save_companion(CompanionSettings(presence_preset=" Ghost "))
    assert saved.presence_preset == "ghost"
    assert get_companion().presence_preset == "ghost"


def test_hybrid_local_settings_roundtrip() -> None:
    saved = save_local_model(
        LocalModelSettings(
            mode="hybrid",
            workloads={
                "conversation": "local",
                "planning": "cloud",
                "coding": "local",
                "vision": "cloud",
            },
        )
    )
    assert saved.enabled is True
    loaded = get_local_model()
    assert loaded.mode == "hybrid"
    assert loaded.workloads["conversation"] == "local"
    assert loaded.workloads["planning"] == "cloud"


def test_model_routing_roundtrip() -> None:
    assert get_models().conversation == TEXT_MODEL
    assert get_models().vision == VISION_MODEL
    routing = ModelRouting(
        conversation="kilo-auto/efficient",
        planning="kilo-auto/free",
        coding="kilo-auto/free",
        vision="kilo-auto/free",
        allow_paid=True,
    )
    save_models(routing)
    assert get_models() == routing


def test_vision_alias_normalizes_to_gateway_id() -> None:
    save_models(
        ModelRouting(
            conversation="kilo-auto/free",
            planning="kilo-auto/free",
            coding="kilo-auto/free",
            vision="nvidia/nemotron3.5 super vl",
            allow_paid=False,
        )
    )
    assert get_models().vision == VISION_MODEL
