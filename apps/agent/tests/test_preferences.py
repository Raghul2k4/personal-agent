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


def test_prompt_forces_action_over_instructions() -> None:
    prompt = system_prompt()
    # The model must act with tools instead of handing the task back.
    assert "carry it out" in prompt
    assert "you can do it yourself" in prompt
    assert "Act first, explain after" in prompt
    assert "try ONE alternative" in prompt
    assert "name the missing capability" in prompt


def test_prompt_is_capability_general_not_app_specific() -> None:
    """Guard against drifting back to a Notepad/Spotify demo prompt."""
    prompt = system_prompt().lower()
    for brand in ("notepad", "whatsapp", "spotify", "youtube", "gmail", "discord"):
        assert brand not in prompt
    assert "generated from this install" in prompt
    assert "only source of truth" in prompt
    # Capabilities come from the live manifest, so the prompt must not hardcode
    # a feature list that no tool implements.
    assert "download files" not in prompt
    assert "convert;" not in prompt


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


def test_cloud_mode_wins_over_enabled_local_runtime() -> None:
    """Regression: cloud was silently rewritten to local while enabled=true."""
    saved = save_local_model(LocalModelSettings(enabled=True, mode="cloud"))
    assert saved.mode == "cloud"
    assert get_local_model().mode == "cloud"


def test_legacy_enabled_only_record_still_means_local() -> None:
    from personal_agent.preferences import LOCAL_MODEL_KEY, _write

    _write(LOCAL_MODEL_KEY, {"enabled": True})
    assert get_local_model().mode == "local"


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


def test_persona_bundle_overrides_tone_and_filters_tools() -> None:
    from personal_agent.preferences import (
        PersonaBundle,
        active_toolset,
        get_active_persona,
        save_personas,
        set_active_persona,
    )

    save_personas(
        [
            PersonaBundle(
                id='dev',
                name='Developer',
                personality={'tone': 'terse', 'name': 'Snip'},
                enabled_tools=['run_terminal', 'read_file', 'does_not_exist'],
                note='coding mode',
            )
        ]
    )
    set_active_persona('dev')
    assert get_active_persona() is not None
    assert active_toolset() == {'run_terminal', 'read_file', 'does_not_exist'}
    prompt = system_prompt()
    assert 'You are Snip' in prompt
    assert 'Tone: terse' in prompt
    set_active_persona(None)
    assert active_toolset() is None
    assert 'You are Companion' in system_prompt() or 'Tone: warm and direct' in system_prompt()


def test_set_active_persona_rejects_unknown_id() -> None:
    from personal_agent.preferences import set_active_persona

    with pytest.raises(ValueError, match='unknown persona'):
        set_active_persona('nope')


def test_reasoning_defaults_to_conversation_only() -> None:
    routing = get_models()
    assert routing.reasoning_effort == "medium"
    assert routing.reasoning_workloads == ["conversation"]
    assert routing.reasoning_for("conversation") == "medium"
    assert routing.reasoning_for("planning") == ""
    assert routing.reasoning_for("vision") == ""


def test_reasoning_is_normalized_and_roundtrips() -> None:
    saved = save_models(
        ModelRouting(
            reasoning_effort="HIGH",
            reasoning_workloads=["coding", "bogus", "coding"],
        )
    )
    assert saved.reasoning_effort == "high"
    assert saved.reasoning_workloads == ["coding"]
    assert saved.reasoning_for("coding") == "high"
    assert saved.reasoning_for("conversation") == ""
    assert get_models().reasoning_workloads == ["coding"]

    off = save_models(
        ModelRouting(reasoning_effort="nonsense", reasoning_workloads=["conversation"])
    )
    assert off.reasoning_effort == "off"
    assert off.reasoning_for("conversation") == ""
