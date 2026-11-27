"""Preference persistence and its effect on the system prompt."""

from __future__ import annotations

from pathlib import Path

import pytest

from personal_agent.preferences import (
    ModelRouting,
    Personality,
    get_models,
    get_personality,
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


def test_model_routing_roundtrip() -> None:
    assert get_models().conversation == "kilo-auto/free"
    routing = ModelRouting(
        conversation="kilo-auto/efficient",
        planning="kilo-auto/free",
        coding="kilo-auto/free",
        vision="kilo-auto/free",
        allow_paid=True,
    )
    save_models(routing)
    assert get_models() == routing
