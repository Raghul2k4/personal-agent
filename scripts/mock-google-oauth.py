"""Local Google stand-in for demonstrating the connector flow in a browser.

Serves a consent page, token exchange, userinfo and a sample Calendar response.
Never used in production; enable it with GOOGLE_AUTH_URL / GOOGLE_TOKEN_URL /
GOOGLE_USERINFO_URL environment overrides.
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse, urlencode

PORT = 8791
REDIRECT = "http://127.0.0.1:8790/callback"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        query = parse_qs(urlparse(self.path).query)
        if path == "/auth":
            state = (query.get("state") or [""])[0]
            target = REDIRECT + "?" + urlencode({"code": "demo-code", "state": state})
            self._html(
                "<div style='font-family:system-ui;background:#000;color:#fff;"
                "min-height:100vh;display:grid;place-items:center;margin:0'>"
                "<div style='border:1px solid #333;border-radius:14px;padding:32px;"
                "max-width:420px;text-align:center'>"
                "<div style='font-size:28px;margin-bottom:8px'>G</div>"
                "<h2 style='font-weight:500'>Companion wants access</h2>"
                "<p style='opacity:.6;font-size:13px;line-height:1.6'>"
                "Calendar, Gmail and Drive (read-only). This is a local demo "
                "connector — no real account is involved.</p>"
                f"<a href='{quote(target, safe=':/?=&')}' style='display:inline-block;"
                "margin-top:16px;padding:10px 24px;border-radius:8px;background:#fff;"
                "color:#000;text-decoration:none;font-size:13px'>Allow</a>"
                "</div></div>"
            )
        elif path == "/userinfo":
            self._json({"email": "demo@example.com"})
        elif path == "/calendar/events":
            self._json(
                {
                    "items": [
                        {
                            "id": "demo-1",
                            "summary": "Design review",
                            "start": {"dateTime": "2026-12-01T10:00:00Z"},
                            "end": {"dateTime": "2026-12-01T11:00:00Z"},
                        }
                    ]
                }
            )
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        if urlparse(self.path).path == "/token":
            self._json(
                {
                    "access_token": "demo-access-token",
                    "refresh_token": "demo-refresh-token",
                    "expires_in": 3600,
                    "scope": "calendar gmail drive",
                }
            )
        else:
            self.send_response(404)
            self.end_headers()

    def _html(self, body: str) -> None:
        raw = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _json(self, payload: dict[str, object]) -> None:
        self._html(json.dumps(payload))

    def log_message(self, format: str, *args: object) -> None:
        return


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
