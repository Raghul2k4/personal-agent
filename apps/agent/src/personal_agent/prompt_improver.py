"""Prompt improver: turn a rough instruction into a detailed, faithful prompt.

Two honest steps, no tools:

1. `clarifying_questions(original)` -> short questions that remove ambiguity.
   Every question carries **optional** suggested answers (suggestions, never
   facts about you), is always skippable, and free-form answers are always
   allowed. Nothing is invented about the user.
2. `improve_prompt(original, answers)` -> a rewritten, detailed prompt that
   preserves the original intent and every fact the user supplied, marks
   explicit assumptions, leaves `[FILL IN: ...]` placeholders where a required
   detail is still unknown, and never fabricates context.

Both calls make a single model turn with no tools. The original text is never
lost: it is returned alongside the improved version.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from personal_agent.providers.base import Message
from personal_agent.providers.factory import get_provider

# Inspired by the repo's interview-me / idea-refine skills, but self-contained:
# no skill files are read or required at runtime.

QUESTIONS_PROMPT = """\
You help a user write a clearer, more detailed prompt for an AI. Given their
rough instruction below, produce up to 5 clarifying questions whose answers
would most improve the prompt. Questions must be short, specific, and
answerable. For each, give up to 4 SUGGESTED optional answers (common choices,
NOT facts about the user); suggested answers are optional and the user may also
answer freely or skip. Do not invent facts about the user. Return ONLY JSON:

{
  "questions": [
    {
      "id": "q1",
      "question": "...",
      "why": "what this changes",
      "suggested_answers": ["...", "..."],
      "allow_freeform": true,
      "skippable": true
    }
  ],
  "notes": "one short honest note or empty string"
}

ROUGH INSTRUCTION:
"""

IMPROVE_PROMPT = """\
You are a prompt editor. Rewrite the user's instruction below into a clear,
detailed, well-structured prompt for an AI assistant. Rules:
- Preserve intent and EVERY fact, constraint, name, number and preference the
  user provided, including their own answers to clarifying questions.
- Use their wording where possible; do not add facts, do not invent context,
  identity, audience, tools, or requirements.
- Turn implied but unstated requirements into explicit ones only when safe;
  list those in "assumptions".
- Where a detail is required but unknown, insert `[FILL IN: ...]` and list it
  in "open_questions".
- Keep any safety/approval constraints; never weaken them.
Return ONLY JSON:

{
  "improved_prompt": "...",
  "assumptions": ["..."],
  "open_questions": ["..."],
  "changes": ["what you changed and why"],
  "preserved": ["facts/constraints kept verbatim"]
}

USER INSTRUCTION:
"""


@dataclass(frozen=True)
class ClarifyingQuestion:
    id: str
    question: str
    why: str = ""
    suggested_answers: list[str] = field(default_factory=list)
    allow_freeform: bool = True
    skippable: bool = True


@dataclass(frozen=True)
class ClarifyResult:
    questions: list[ClarifyingQuestion]
    notes: str = ""
    honest_fallback: bool = False


@dataclass(frozen=True)
class ImprovedPrompt:
    original: str
    improved_prompt: str
    assumptions: list[str] = field(default_factory=list)
    open_questions: list[str] = field(default_factory=list)
    changes: list[str] = field(default_factory=list)
    preserved: list[str] = field(default_factory=list)
    answered: list[tuple[str, str]] = field(default_factory=list)
    honest_fallback: bool = False


def _extract_json(text: str) -> dict[str, object] | None:
    text = text.strip()
    if not text:
        return None
    candidates = [text]
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        candidates.insert(0, match.group(0))
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def _str_list(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


async def _model_json(instructions: str, body: str) -> dict[str, object] | None:
    provider = get_provider(allow_paid=False)
    parts: list[str] = []
    async for chunk in provider.stream([Message(role="user", content=instructions + body)]):
        if chunk.text:
            parts.append(chunk.text)
    return _extract_json("".join(parts))


async def clarifying_questions(original: str) -> ClarifyResult:
    """Generate optional, suggested-answer clarifying questions."""
    original = (original or "").strip()
    if not original:
        return ClarifyResult(
            questions=[
                ClarifyingQuestion(
                    id="q1",
                    question="What do you want the AI to do, and what should the result look like?",
                    suggested_answers=["Summarize", "Rewrite", "Plan", "Code", "Analyze"],
                )
            ],
            notes="Your instruction was empty; start with the goal.",
        )
    try:
        payload = await _model_json(QUESTIONS_PROMPT, original)
    except Exception:
        payload = None
    if payload is None:
        return ClarifyResult(
            questions=[],
            notes="Could not generate questions; proceed with what you have.",
            honest_fallback=True,
        )
    raw_questions = payload.get("questions")
    questions: list[ClarifyingQuestion] = []
    if isinstance(raw_questions, list):
        for index, item in enumerate(raw_questions):
            if not isinstance(item, dict):
                continue
            text = str(item.get("question", "")).strip()
            if not text:
                continue
            questions.append(
                ClarifyingQuestion(
                    id=str(item.get("id", f"q{index + 1}")),
                    question=text,
                    why=str(item.get("why", "")).strip(),
                    suggested_answers=_str_list(item.get("suggested_answers"))[:4],
                    allow_freeform=bool(item.get("allow_freeform", True)),
                    skippable=bool(item.get("skippable", True)),
                )
            )
    return ClarifyResult(
        questions=questions[:5],
        notes=str(payload.get("notes", "")).strip(),
    )


async def improve_prompt(
    original: str, answers: list[dict[str, str]] | None = None
) -> ImprovedPrompt:
    """Rewrite the instruction into a detailed, faithful prompt."""
    original = (original or "").strip()
    cleaned: list[tuple[str, str]] = []
    for answer in answers or []:
        question = str(answer.get("question", "")).strip()
        value = str(answer.get("answer", "")).strip()
        if question and value:
            cleaned.append((question, value))

    context = original
    if cleaned:
        qa = "\n".join(f"Q: {q}\nA: {a}" for q, a in cleaned)
        context = (
            f"{original}\n\nClarifying answers the user chose "
            f"(optional; honor them, do not invent beyond them):\n{qa}"
        )

    honest_fallback = False
    try:
        payload = await _model_json(IMPROVE_PROMPT, context)
    except Exception:
        payload = None
    if payload is None or not str(payload.get("improved_prompt", "")).strip():
        honest_fallback = True
        improved = original
        assumptions: list[str] = []
        open_questions: list[str] = []
        changes = ["Could not reach the model; returned your original unchanged."]
        preserved = [original] if original else []
    else:
        improved = str(payload.get("improved_prompt", "")).strip()
        assumptions = _str_list(payload.get("assumptions"))
        open_questions = _str_list(payload.get("open_questions"))
        changes = _str_list(payload.get("changes"))
        preserved = _str_list(payload.get("preserved"))

    return ImprovedPrompt(
        original=original,
        improved_prompt=improved,
        assumptions=assumptions,
        open_questions=open_questions,
        changes=changes,
        preserved=preserved,
        answered=cleaned,
        honest_fallback=honest_fallback,
    )
