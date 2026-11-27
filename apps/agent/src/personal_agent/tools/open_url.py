"""Open a URL or website in the default browser, with approval for unknown links.

Handles natural requests like "open YouTube", "go to reddit", "open gmail",
as well as explicit URLs like "https://example.com". Known sites are low risk;
arbitrary URLs, bare domains and search queries require approval because the
model's output is untrusted and web content can contain prompt injection.
"""

from __future__ import annotations

import asyncio
import re
import urllib.parse
import webbrowser

from .base import Tool, ToolDefinition, ToolResult

KNOWN_SITES: dict[str, str] = {
    # Video
    "youtube": "https://www.youtube.com",
    "netflix": "https://www.netflix.com",
    "twitch": "https://www.twitch.tv",
    "primevideo": "https://www.primevideo.com",
    "prime video": "https://www.primevideo.com",
    "hotstar": "https://www.hotstar.com",
    "disney+": "https://www.disneyplus.com",
    "disneyplus": "https://www.disneyplus.com",
    # Social
    "facebook": "https://www.facebook.com",
    "instagram": "https://www.instagram.com",
    "twitter": "https://www.twitter.com",
    "x": "https://www.x.com",
    "reddit": "https://www.reddit.com",
    "linkedin": "https://www.linkedin.com",
    "tiktok": "https://www.tiktok.com",
    "whatsapp": "https://web.whatsapp.com",
    "telegram web": "https://web.telegram.org",
    # Google
    "gmail": "https://mail.google.com",
    "google": "https://www.google.com",
    "google maps": "https://maps.google.com",
    "maps": "https://maps.google.com",
    "google drive": "https://drive.google.com",
    "drive": "https://drive.google.com",
    "google docs": "https://docs.google.com",
    "docs": "https://docs.google.com",
    "google sheets": "https://sheets.google.com",
    "sheets": "https://sheets.google.com",
    "google translate": "https://translate.google.com",
    "translate": "https://translate.google.com",
    "google calendar": "https://calendar.google.com",
    "calendar": "https://calendar.google.com",
    "meet": "https://meet.google.com",
    "google meet": "https://meet.google.com",
    # Microsoft
    "outlook": "https://outlook.live.com",
    "onedrive": "https://onedrive.live.com",
    "office": "https://www.office.com",
    "teams web": "https://teams.microsoft.com",
    "bing": "https://www.bing.com",
    # Shopping (India-first)
    "amazon": "https://www.amazon.in",
    "flipkart": "https://www.flipkart.com",
    "myntra": "https://www.myntra.com",
    "meesho": "https://www.meesho.com",
    "ebay": "https://www.ebay.com",
    # News
    "bbc": "https://www.bbc.com",
    "cnn": "https://www.cnn.com",
    "ndtv": "https://www.ndtv.com",
    "times of india": "https://timesofindia.indiatimes.com",
    "the hindu": "https://www.thehindu.com",
    # Dev / tech
    "github": "https://github.com",
    "stackoverflow": "https://stackoverflow.com",
    "stack overflow": "https://stackoverflow.com",
    "chatgpt": "https://chat.openai.com",
    "claude": "https://claude.ai",
    "gemini": "https://gemini.google.com",
    "huggingface": "https://huggingface.co",
    "kaggle": "https://www.kaggle.com",
    "colab": "https://colab.research.google.com",
    # Finance
    "zerodha": "https://kite.zerodha.com",
    "groww": "https://groww.in",
    "paytm": "https://paytm.com",
    "phonepe": "https://www.phonepe.com",
    # Misc
    "wikipedia": "https://www.wikipedia.org",
    "spotify web": "https://open.spotify.com",
    "zoom": "https://zoom.us",
}

_URL_RE = re.compile(
    r"^(https?://)?"
    r"([a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}"
    r"(/[^\s]*)?"
    r"$"
)


def _resolution(target: str) -> tuple[str, str]:
    """Return ``(kind, url)`` where kind is known/domain/url/search."""
    text = target.strip()
    if text.startswith("http://") or text.startswith("https://"):
        return "url", text
    key = text.lower()
    if key in KNOWN_SITES:
        return "known", KNOWN_SITES[key]
    if _URL_RE.match(text):
        return "domain", "https://" + text
    return "search", "https://www.google.com/search?q=" + urllib.parse.quote(text)


def _resolve_url(target: str) -> str:
    return _resolution(target)[1]


class OpenUrlTool(Tool):
    definition = ToolDefinition(
        name="open_url",
        description=(
            "Open a website or URL in the default browser. "
            "Use this for ANY request involving a website, online service, or web page. "
            "Accepts: site names ('YouTube', 'Gmail', 'Reddit', 'GitHub', 'Instagram'), "
            "bare domains ('github.com'), or full URLs ('https://example.com'). "
            "Examples: 'open youtube' -> target='youtube', "
            "'go to gmail' -> target='gmail', "
            "'search python tutorials' -> target='python tutorials' (will Google it). "
            "Prefer this over launch_application for anything browser/web related."
        ),
        parameters={
            "type": "object",
            "properties": {
                "target": {
                    "type": "string",
                    "description": (
                        "The website to open. Can be a name ('YouTube'), "
                        "a domain ('youtube.com'), a full URL, or a search query."
                    ),
                }
            },
            "required": ["target"],
            "additionalProperties": False,
        },
        action_class="execute",
    )

    def risk_for(self, args: dict[str, object]) -> str:
        # Known HTTPS destinations are predictable. Anything else can be a
        # model-generated or injected link, so the user must approve it.
        kind, url = _resolution(str(args.get("target", "")))
        if kind == "known" and url.startswith("https://"):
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
