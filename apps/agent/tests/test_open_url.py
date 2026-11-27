"""OpenUrl tool: URL resolution, approval policy and browser invocation."""

from __future__ import annotations

import asyncio

import pytest

from personal_agent.security.permissions import decide
from personal_agent.tools.open_url import OpenUrlTool, _resolution, _resolve_url


def test_url_resolution() -> None:
    assert _resolve_url("https://www.youtube.com") == "https://www.youtube.com"
    assert _resolve_url("github.com") == "https://github.com"
    assert _resolve_url("https://example.com/x") == "https://example.com/x"
    assert _resolve_url("python tutorials").startswith(
        "https://www.google.com/search?q=python%20tutorials"
    )


def test_unknown_links_require_approval() -> None:
    tool = OpenUrlTool()
    assert tool.risk_for({"target": "https://www.youtube.com"}) == "low"
    assert tool.risk_for({"target": "github.com"}) == "low"
    assert tool.risk_for({"target": "https://mail.google.com/mail/u/0"}) == "low"
    assert tool.risk_for({"target": "https://example.com"}) == "sensitive"
    assert tool.risk_for({"target": "http://youtube.com"}) == "sensitive"
    assert tool.risk_for({"target": "python tutorials"}) == "sensitive"

    decision = decide(
        "execute", risk=tool.risk_for({"target": "https://example.com"})
    )
    assert decision.requires_approval is True


def test_execute_opens_resolved_url(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(
        "personal_agent.tools.open_url.webbrowser.open",
        lambda url: opened.append(url),
    )
    result = asyncio.run(OpenUrlTool().execute({"target": "https://mail.google.com"}))
    assert result.ok is True
    assert opened == ["https://mail.google.com"]


def test_resolution_kinds() -> None:
    assert _resolution("github.com")[0] == "domain"
    assert _resolution("https://x.com")[0] == "url"
    assert _resolution("hello world")[0] == "search"


@pytest.mark.parametrize("target", ["", "   "])
def test_empty_target_fails(target: str) -> None:
    result = asyncio.run(OpenUrlTool().execute({"target": target}))
    assert result.ok is False
