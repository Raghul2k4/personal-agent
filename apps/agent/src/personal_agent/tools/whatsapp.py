"""WhatsApp Web messaging tool using Playwright.

Uses a dedicated automation profile so it never fights with an already-open
Chrome window. The first run opens a visible window for a one-time QR scan;
later runs reuse that logged-in session.

Supported actions:
  - send_whatsapp_message(contact, message)
"""

from __future__ import annotations

import asyncio
import os

from .base import Tool, ToolDefinition, ToolResult

_DEFAULT_PROFILE = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "PersonalAgent",
    "whatsapp-profile",
)

# A Playwright context must stay alive across calls to reuse the login.
_session: dict[str, object] = {}


def _chrome_user_data() -> str:
    override = os.environ.get("AGENT_WHATSAPP_PROFILE", "").strip()
    if override:
        return override
    return _DEFAULT_PROFILE


def _chrome_installed() -> bool:
    override = os.environ.get("AGENT_CHROME_CHANNEL", "").strip()
    if override:
        return True
    for program_files in (
        os.environ.get("PROGRAMFILES", r"C:\Program Files"),
        os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
        os.environ.get("LOCALAPPDATA", ""),
    ):
        for relative in (
            r"Google\Chrome\Application\chrome.exe",
            r"Microsoft\Edge\Application\msedge.exe",
        ):
            if os.path.isfile(os.path.join(program_files, relative)):
                return True
    return False


async def _open_browser(user_data: str) -> tuple[object, object, object]:
    """Open (or reuse) a visible Chrome window with the automation profile."""
    from playwright.async_api import async_playwright

    if "context" in _session:
        return _session["playwright"], _session["context"], _session["page"]

    channel = os.environ.get("AGENT_CHROME_CHANNEL", "").strip() or None
    playwright = await async_playwright().start()
    try:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=user_data,
            channel=channel,
            headless=False,
            args=["--no-first-run", "--no-default-browser-check"],
            timeout=30_000,
        )
    except Exception:
        await playwright.stop()
        raise
    page = context.pages[0] if context.pages else await context.new_page()
    _session.update(playwright=playwright, context=context, page=page)
    return playwright, context, page


async def _close_browser() -> None:
    context = _session.pop("context", None)
    if context is not None:
        try:
            await context.close()  # type: ignore[attr-defined]
        except Exception:
            pass
    playwright = _session.pop("playwright", None)
    if playwright is not None:
        try:
            await playwright.stop()  # type: ignore[attr-defined]
        except Exception:
            pass
    _session.pop("page", None)


async def _send_whatsapp(contact: str, message: str) -> str:
    """Send a message through a dedicated, reusable WhatsApp Web session."""
    from playwright.async_api import TimeoutError as PWTimeout

    if not _chrome_installed():
        return (
            "Chrome or Edge was not found. Install one of them to use WhatsApp Web."
        )

    user_data = _chrome_user_data()
    try:
        _, _, page = await _open_browser(user_data)
    except Exception as exc:
        return (
            f"Could not launch the WhatsApp browser: {exc}. The dedicated profile "
            f"is at {user_data}."
        )

    try:
        await page.goto(  # type: ignore[attr-defined]
            "https://web.whatsapp.com", wait_until="domcontentloaded", timeout=30_000
        )
        try:
            await page.wait_for_selector(  # type: ignore[attr-defined]
                'div[contenteditable="true"][data-tab="3"], '
                'canvas[aria-label="Scan this QR code"]',
                timeout=20_000,
            )
        except PWTimeout:
            await _close_browser()
            return "WhatsApp Web took too long to load. Try again."

        qr = await page.query_selector(  # type: ignore[attr-defined]
            'canvas[aria-label="Scan this QR code"]'
        )
        if qr:
            # Leave the window open so the user can scan once. The next call
            # reuses this context and the now-logged-in profile.
            return (
                "A dedicated Chrome window is open at web.whatsapp.com. Scan its "
                "QR code once, then repeat your request. Your normal Chrome "
                "session was not touched."
            )

        search = await page.wait_for_selector(  # type: ignore[attr-defined]
            'div[contenteditable="true"][data-tab="3"]', timeout=10_000
        )
        await search.click()
        await asyncio.sleep(0.3)
        await search.type(contact, delay=50)
        await asyncio.sleep(1.5)

        result = await page.query_selector(  # type: ignore[attr-defined]
            f'span[title="{contact}"]'
        )
        if result is None:
            result = await page.query_selector(  # type: ignore[attr-defined]
                'div[role="listitem"] span[dir="auto"]'
            )
        if result is None:
            return (
                f"Contact '{contact}' was not found in WhatsApp. Check the exact "
                "name as it appears in the app."
            )

        await result.click()
        await asyncio.sleep(0.5)

        msg_box = await page.wait_for_selector(  # type: ignore[attr-defined]
            'div[contenteditable="true"][data-tab="10"]', timeout=10_000
        )
        await msg_box.click()
        await asyncio.sleep(0.2)
        await msg_box.type(message, delay=30)
        await asyncio.sleep(0.3)
        await msg_box.press("Enter")
        await asyncio.sleep(0.5)

        return f"Message sent to {contact} on WhatsApp."

    except PWTimeout as exc:
        await _close_browser()
        return f"Timed out waiting for WhatsApp Web: {exc}"
    except Exception as exc:
        await _close_browser()
        return f"WhatsApp error: {exc}"


class WhatsAppMessageTool(Tool):
    definition = ToolDefinition(
        name="send_whatsapp_message",
        description=(
            "Send a WhatsApp message to a contact using WhatsApp Web in a dedicated "
            "browser profile, so an already-open Chrome is never disturbed. The first "
            "run opens a visible window for a one-time QR scan. "
            "Examples: 'message John on WhatsApp: hey!', "
            "'send a WhatsApp to Priya saying I'm on my way', "
            "'WhatsApp mom that dinner is ready'."
        ),
        parameters={
            "type": "object",
            "properties": {
                "contact": {
                    "type": "string",
                    "description": (
                        "The contact name exactly as it appears in WhatsApp "
                        "(e.g. 'John', 'Mom', 'Priya Sharma')."
                    ),
                },
                "message": {
                    "type": "string",
                    "description": "The message text to send.",
                },
            },
            "required": ["contact", "message"],
            "additionalProperties": False,
        },
        action_class="send",
    )

    def risk_for(self, args: dict[str, object]) -> str:
        return "sensitive"   # always asks for approval before sending

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        contact = str(args.get("contact", "")).strip()
        message = str(args.get("message", "")).strip()

        if not contact:
            return ToolResult(False, "A contact name is required.")
        if not message:
            return ToolResult(False, "A message is required.")

        result = await _send_whatsapp(contact, message)
        ok = result.startswith("Message sent")
        return ToolResult(ok, result)
