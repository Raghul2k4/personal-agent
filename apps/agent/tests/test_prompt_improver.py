"""Prompt improver."""

from __future__ import annotations

import pytest

from personal_agent import prompt_improver
from personal_agent.providers.base import StreamChunk

QUESTIONS_JSON = """
{
  "questions": [
    {
      "id": "q1",
      "question": "Who is the audience?",
      "why": "changes tone",
      "suggested_answers": ["expert", "beginner", "executive"],
      "allow_freeform": true,
      "skippable": true
    },
    {
      "id": "q2",
      "question": "What format?",
      "suggested_answers": ["bullets", "prose", "table"]
    }
  ],
  "notes": "ok"
}
"""

IMPROVE_JSON = """
{
  "improved_prompt": "Write a detailed plan for X aimed at beginners.",
  "assumptions": ["assume no prior knowledge"],
  "open_questions": ["[FILL IN: deadline]"],
  "changes": ["added audience"],
  "preserved": ["X", "no external tools"]
}
"""


class FakeProvider:
    def __init__(self, text: str) -> None:
        self.text = text
        self.seen: list[str] = []

    async def stream(self, messages, tools=None):  # type: ignore[no-untyped-def]
        self.seen.extend(m.content for m in messages)
        yield StreamChunk(text=self.text)


@pytest.fixture()
def fake(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    holder = {}

    def make(text: str) -> FakeProvider:
        provider = FakeProvider(text)
        holder["p"] = provider
        monkeypatch.setattr(prompt_improver, "get_provider", lambda **kw: provider)
        return provider

    return make


def test_clarifying_questions_have_optional_suggested_answers(fake) -> None:  # type: ignore[no-untyped-def]
    provider = fake(QUESTIONS_JSON)
    result = __import__("asyncio").run(prompt_improver.clarifying_questions("write a thing"))
    assert not result.honest_fallback
    assert len(result.questions) == 2
    q1 = result.questions[0]
    assert q1.id == "q1"
    assert q1.question == "Who is the audience?"
    assert q1.suggested_answers == ["expert", "beginner", "executive"]
    assert q1.allow_freeform is True
    assert q1.skippable is True
    # The rough instruction is passed through; no tools.
    assert "write a thing" in provider.seen[0]
    assert provider.seen[0].startswith(prompt_improver.QUESTIONS_PROMPT[:40])


def test_suggested_answers_are_capped_at_four(fake) -> None:  # type: ignore[no-untyped-def]
    payload = QUESTIONS_JSON.replace(
        '["expert", "beginner", "executive"]', '["a", "b", "c", "d", "e", "f"]'
    )
    fake(payload)
    result = __import__("asyncio").run(prompt_improver.clarifying_questions("x"))
    assert len(result.questions[0].suggested_answers) == 4


def test_questions_honest_fallback_on_garbage(monkeypatch: pytest.MonkeyPatch) -> None:
    class BadProvider:
        async def stream(self, messages, tools=None):  # type: ignore[no-untyped-def]
            yield StreamChunk(text="not json at all")

    monkeypatch.setattr(prompt_improver, "get_provider", lambda **kw: BadProvider())
    result = __import__("asyncio").run(prompt_improver.clarifying_questions("x"))
    assert result.questions == []
    assert result.honest_fallback is True


def test_questions_provider_failure_is_honest(monkeypatch: pytest.MonkeyPatch) -> None:
    class Boom:
        async def stream(self, messages, tools=None):  # type: ignore[no-untyped-def]
            raise RuntimeError("down")
            yield

    monkeypatch.setattr(prompt_improver, "get_provider", lambda **kw: Boom())
    result = __import__("asyncio").run(prompt_improver.clarifying_questions("x"))
    assert result.honest_fallback is True


def test_empty_instruction_gets_a_starter_question(fake) -> None:  # type: ignore[no-untyped-def]
    result = __import__("asyncio").run(prompt_improver.clarifying_questions("   "))
    assert len(result.questions) == 1
    assert result.questions[0].suggested_answers


def test_improve_preserves_original_and_honors_answers(fake) -> None:  # type: ignore[no-untyped-def]
    provider = fake(IMPROVE_JSON)
    result = __import__("asyncio").run(
        prompt_improver.improve_prompt(
            "write a plan for X, no external tools",
            [{"question": "Who is the audience?", "answer": "beginner"}],
        )
    )
    assert result.original == "write a plan for X, no external tools"
    assert result.improved_prompt.startswith("Write a detailed plan")
    assert result.assumptions == ["assume no prior knowledge"]
    assert "[FILL IN: deadline]" in result.open_questions[0]
    assert result.preserved == ["X", "no external tools"]
    assert result.answered == [("Who is the audience?", "beginner")]
    assert result.honest_fallback is False
    sent = provider.seen[0]
    assert "write a plan for X, no external tools" in sent
    assert "beginner" in sent
    assert "do not invent" in sent.lower()


def test_improve_ignores_blank_answers(fake) -> None:  # type: ignore[no-untyped-def]
    provider = fake(IMPROVE_JSON)
    __import__("asyncio").run(
        prompt_improver.improve_prompt(
            "x", [{"question": "q", "answer": "  "}, {"question": "", "answer": "a"}]
        )
    )
    assert "Clarifying answers" not in provider.seen[0]


def test_improve_honest_fallback_returns_original_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class BadProvider:
        async def stream(self, messages, tools=None):  # type: ignore[no-untyped-def]
            yield StreamChunk(text="garbage")

    monkeypatch.setattr(prompt_improver, "get_provider", lambda **kw: BadProvider())
    result = __import__("asyncio").run(prompt_improver.improve_prompt("keep me", []))
    assert result.honest_fallback is True
    assert result.improved_prompt == "keep me"
    assert result.original == "keep me"
    assert result.preserved == ["keep me"]
