"""WhatsApp Web messaging tool using Playwright.

Requirements:
- Chrome must be installed.
- WhatsApp Web must already be logged in inside the default Chrome profile.
  (The tool reuses that session — no QR scan needed.)

Supported actions:
  - send_whatsapp_message(contact, message)
"""

from __future__ import annotations

import asyncio
import os

from .base import Tool, ToolDefinition, ToolResult

# Chrome user-data dir — reuses the profile that already has WA logged in.
# Override with AGENT_CHROME_PROFILE env var if yours is elsewhere.
_DEFAULT_CHROME_PROFILES = [
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "User Data"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Edge", "User Data"),
]


def _chrome_user_data() -> str:
    override = os.environ.get("AGENT_CHROME_PROFILE", "").strip()
    if override:
        return override
    for path in _DEFAULT_CHROME_PROFILES:
        if path and os.path.isdir(path):
            return path
    return ""


async def _send_whatsapp(contact: str, message: str) -> str:
    """
    Open WhatsApp Web in the user's existing Chrome session and send a message.
    Returns a status string.
    """
    from playwright.async_api import TimeoutError as PWTimeout
    from playwright.async_api import async_playwright

    user_data = _chrome_user_data()
    if not user_data:
        return (
            "Could not find a Chrome or Edge profile. Install Chrome and log in "
            "to WhatsApp Web first."
        )

    async with async_playwright() as pw:
        # Launch Chrome with the existing profile so WA Web is already logged in
        try:
            browser = await pw.chromium.launch_persistent_context(
                user_data_dir=user_data,
                channel="chrome",          # uses installed Chrome, not Chromium
                headless=False,            # must be visible for WA Web to work
                args=["--no-first-run", "--no-default-browser-check"],
                timeout=30_000,
            )
        except Exception as exc:
            return (
                f"Could not launch Chrome: {exc}. Make sure Chrome is installed "
                "and not already open with --remote-debugging-port."
            )

        page = browser.pages[0] if browser.pages else await browser.new_page()

        try:
            # Navigate to WhatsApp Web
            await page.goto(
                "https://web.whatsapp.com",
                wait_until="domcontentloaded",
                timeout=30_000,
            )

            # Wait for WA to load — either the search box (logged in) or QR code
            try:
                await page.wait_for_selector(
                    'div[contenteditable="true"][data-tab="3"], '
                    'canvas[aria-label="Scan this QR code"]',
                    timeout=20_000,
                )
            except PWTimeout:
                return "WhatsApp Web took too long to load. Try opening it manually first."

            # Check if QR code is showing (not logged in)
            qr = await page.query_selector('canvas[aria-label="Scan this QR code"]')
            if qr:
                return (
                    "WhatsApp Web is not logged in. Please open Chrome, go to "
                    "web.whatsapp.com, scan the QR code, then try again."
                )

            # Click the search box and search for the contact
            search = await page.wait_for_selector(
                'div[contenteditable="true"][data-tab="3"]', timeout=10_000
            )
            await search.click()
            await asyncio.sleep(0.3)
            await search.type(contact, delay=50)
            await asyncio.sleep(1.5)  # let results load

            # Click the first matching contact result
            result = await page.query_selector(f'span[title="{contact}"]')
            if result is None:
                # fuzzy fallback: first search result
                result = await page.query_selector('div[role="listitem"] span[dir="auto"]')
            if result is None:
                return f"Contact '{contact}' not found in WhatsApp. Check the name and try again."

            await result.click()
            await asyncio.sleep(0.5)

            # Find the message input box in the open chat
            msg_box = await page.wait_for_selector(
                'div[contenteditable="true"][data-tab="10"]',
                timeout=10_000,
            )
            await msg_box.click()
            await asyncio.sleep(0.2)
            await msg_box.type(message, delay=30)
            await asyncio.sleep(0.3)

            # Press Enter to send
            await msg_box.press("Enter")
            await asyncio.sleep(0.5)

            return f"Message sent to {contact} on WhatsApp."

        except PWTimeout as exc:
            return f"Timed out waiting for WhatsApp Web: {exc}"
        except Exception as exc:
            return f"WhatsApp error: {exc}"
        finally:
            await browser.close()


class WhatsAppMessageTool(Tool):
    definition = ToolDefinition(
        name="send_whatsapp_message",
        description=(
            "Send a WhatsApp message to a contact using WhatsApp Web. "
            "Requires Chrome to be installed and WhatsApp Web already logged in. "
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
