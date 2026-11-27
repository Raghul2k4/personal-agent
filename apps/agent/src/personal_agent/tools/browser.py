"""Structured browser automation using the installed Chrome via Playwright.

Web pages are untrusted data. This tool never executes page-provided
instructions; it only returns text and performs explicit user-approved actions.
"""

from __future__ import annotations

import asyncio
from urllib.parse import urlparse

from .base import Tool, ToolDefinition, ToolResult

MAX_TEXT = 8000


def _validate_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("only http:// and https:// URLs are allowed")
    return url.strip()


def _run(action: str, args: dict[str, object]) -> str:
    from playwright.sync_api import sync_playwright

    url = _validate_url(str(args.get("url", "")))
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            if action == "fill":
                fields = args.get("fields")
                if not isinstance(fields, list):
                    raise ValueError("fields must be a list of {selector, value}")
                for item in fields:
                    if not isinstance(item, dict):
                        raise ValueError("invalid field entry")
                    selector = str(item.get("selector", "")).strip()
                    value = str(item.get("value", ""))
                    if not selector:
                        raise ValueError("field selector is required")
                    page.locator(selector).first.fill(value)
                submit = str(args.get("submit_selector", "")).strip()
                if submit:
                    page.locator(submit).first.click()
                    page.wait_for_load_state("domcontentloaded", timeout=30_000)
            elif action == "click":
                selector = str(args.get("selector", "")).strip()
                if not selector:
                    raise ValueError("selector is required")
                page.locator(selector).first.click()
                page.wait_for_load_state("domcontentloaded", timeout=30_000)

            body = page.locator("body").inner_text(timeout=10_000)
            return f"Title: {page.title()}\nURL: {page.url}\n\n{body[:MAX_TEXT]}"
        finally:
            browser.close()


class BrowserTool(Tool):
    definition = ToolDefinition(
        name="browser",
        description=(
            "Open a web page with a real browser. Actions: read (extract page "
            "text), fill (fill form fields), click. Use read for research. "
            "Fill and click require approval before changing anything."
        ),
        parameters={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["read", "fill", "click"]},
                "url": {"type": "string", "description": "http(s) URL to open."},
                "fields": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "selector": {"type": "string"},
                            "value": {"type": "string"},
                        },
                    },
                },
                "selector": {"type": "string"},
                "submit_selector": {"type": "string"},
            },
            "required": ["action", "url"],
            "additionalProperties": False,
        },
        action_class="execute",
    )

    def risk_for(self, args: dict[str, object]) -> str:
        return "low" if args.get("action") == "read" else "sensitive"

    async def execute(self, args: dict[str, object], **kwargs: object) -> ToolResult:
        action = str(args.get("action", "read")).strip().lower()
        if action not in {"read", "fill", "click"}:
            return ToolResult(False, f"Unknown browser action: {action}")
        try:
            result = await asyncio.to_thread(_run, action, args)
        except Exception as exc:
            return ToolResult(False, f"Browser action failed: {exc}")
        return ToolResult(True, result)
