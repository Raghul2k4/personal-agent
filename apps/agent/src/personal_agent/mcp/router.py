"""Select a small, relevant subset of tools for each model request."""

from __future__ import annotations

import re

DEFAULT_MAX_TOOLS = 6


def _text(definition: dict[str, object]) -> str:
    function = definition.get("function", {})
    if not isinstance(function, dict):
        return ""
    return f"{function.get('name', '')} {function.get('description', '')}".lower()


def select_tools(
    message: str,
    definitions: list[dict[str, object]],
    max_tools: int = DEFAULT_MAX_TOOLS,
) -> list[dict[str, object]]:
    """Rank tools by token overlap with the user's message.

    Only the top matches are exposed. If nothing matches, a small default subset
    is returned rather than the entire catalogue.
    """
    tokens = {token for token in re.findall(r"\w+", message.lower()) if len(token) > 2}
    scored: list[tuple[int, int, dict[str, object]]] = []
    for index, definition in enumerate(definitions):
        text = _text(definition)
        score = sum(1 for token in tokens if token in text)
        scored.append((score, index, definition))

    matched = [item[2] for item in sorted(scored, key=lambda x: (-x[0], x[1])) if item[0] > 0]
    if matched:
        return matched[:max_tools]
    return definitions[:max_tools]
