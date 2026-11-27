"""Open a URL or search query in the default browser, with approval for untrusted links.

The LLM is expected to supply full ``https://`` URLs (or a search query).
``TRUSTED_HTTPS_DOMAINS`` is used *only* for risk classification so well-known
HTTPS destinations open with low risk while arbitrary URLs, plain HTTP links,
and search queries require user approval.
"""

from __future__ import annotations

import asyncio
import re
import urllib.parse
import webbrowser

from .base import Tool, ToolDefinition, ToolResult

# Security allowlist for low-risk auto-open (HTTPS only). Not a name-to-URL map;
# the LLM generates the actual URL dynamically.
TRUSTED_HTTPS_DOMAINS: frozenset[str] = frozenset(
    {
        "youtube.com",
        "youtu.be",
        "google.com",
        "mail.google.com",
        "drive.google.com",
        "docs.google.com",
        "sheets.google.com",
        "calendar.google.com",
        "maps.google.com",
        "meet.google.com",
        "translate.google.com",
        "github.com",
        "stackoverflow.com",
        "wikipedia.org",
        "reddit.com",
        "linkedin.com",
        "x.com",
        "twitter.com",
        "instagram.com",
        "facebook.com",
        "netflix.com",
        "twitch.tv",
        "spotify.com",
        "open.spotify.com",
        "claude.ai",
        "chatgpt.com",
        "chat.openai.com",
        "gemini.google.com",
        "huggingface.co",
        "amazon.in",
        "amazon.com",
        "flipkart.com",
        "bbc.com",
    }
)

_URL_RE = re.compile(
    r"^(https?://)?"
    r"([a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}"
    r"(/[^\s]*)?"
    r"$"
)


def _resolution(target: str) -> tuple[str, str]:
    """Return ``(kind, url)`` where kind is url/domain/search."""
    text = target.strip()
    if text.startswith("http://") or text.startswith("https://"):
        return "url", text
    if _URL_RE.match(text):
        return "domain", "https://" + text
    return "search", "https://www.google.com/search?q=" + urllib.parse.quote(text)


def _resolve_url(target: str) -> str:
    return _resolution(target)[1]


def _is_trusted_https(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower().removeprefix("www.")
    return host in TRUSTED_HTTPS_DOMAINS or any(
        host.endswith("." + domain) for domain in TRUSTED_HTTPS_DOMAINS
    )


class OpenUrlTool(Tool):
    definition = ToolDefinition(
        name="open_url",
        description=(
            "Open any website, URL, or web search in the user's default browser. "
            "Pass a full URL (e.g. 'https://www.youtube.com', "
            "'https://github.com/trending', 'https://news.ycombinator.com') whenever "
            "you know the destination, or pass a plain search query to Google it. "
            "Prefer this over launch_application for anything web/browser related."
        ),
        parameters={
            "type": "object",
            "properties": {
                "target": {
                    "type": "string",
                    "description": (
                        "Full https:// URL (preferred), domain (e.g. 'github.com'), "
                        "or plain-text search query."
                    ),
                }
            },
            "required": ["target"],
            "additionalProperties": False,
        },
        action_class="execute",
    )

    def risk_for(self, args: dict[str, object]) -> str:
        kind, url = _resolution(str(args.get("target", "")))
        if kind in ("url", "domain") and _is_trusted_https(url):
            return "low"
        return "sensitive"

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        target = str(args.get("target", "")).strip()
        if not target:
            return ToolResult(False, "No target specified.")
        url = _resolve_url(target)
        try:
            # webbrowser can block briefly; keep the event loop responsive.
            await asyncio.to_thread(webbrowser.open, url)
        except Exception as exc:
            return ToolResult(False, f"Could not open browser: {exc}")
        return ToolResult(True, f"Opened {url}")
