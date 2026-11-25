# Security

## Status

Slice 0 establishes the repository hygiene baseline. The permission and approval
architecture described here is **planned** and lands in Slice 4; it is not yet implemented.

## Baseline (Slices 0–1)

- `.gitignore` excludes `.env`, virtualenvs, build output, local databases, and caches.
- `.env.example` holds non-secret configuration only (host, port, model IDs, scopes).
- API keys and OAuth tokens will be stored in the Windows Credential Manager, never in
  source, `.env`, or the local database.
- The Python bridge binds to loopback only: a non-loopback `AGENT_HOST` is rejected
  before uvicorn starts.
- Every `/chat` request requires a bearer token, compared in constant time via
  `hmac.compare_digest`. Missing or wrong tokens get 401. `/health` is unauthenticated
  for readiness checks only.
- `scripts/dev.ps1` generates a fresh random token per run and passes it only to the
  Python and Rust processes. The webview calls a Tauri command and never handles the token.
- Desktop/mobile remote access will use Supabase auth + pairing, never port forwarding.

## Permission model (target)

Every tool declares one action class:

| Class | Default | Example |
|---|---|---|
| `read` | allow within configured scope | search files |
| `write` | allow within scope, logged | create document |
| `execute` | approval for sensitive/destructive commands | terminal |
| `delete` | always approval | file deletion |
| `send` / `share` | always approval | email, message, invite |
| `admin` | always approval + explicit config flag | shutdown, system settings |

Enforcement rules:

1. Tools are invoked only through the registry — no direct model access to OS capabilities.
2. Sensitive actions pause at an approval gate and surface on desktop and mobile.
3. Every decision (allow/deny/approve/cancel) is written to an audit log.
4. File and terminal tools operate inside configured roots with exclusions.
5. Web, file, and MCP content is treated as untrusted data, never as instructions.
6. High-risk actions are never auto-approved by default.

## Known gaps

- The session token is passed via process environment, not the OS credential store.
  This is acceptable for a local dev slice but must be replaced before release.
- No audit log yet (lands with the tool registry in Slice 4).
- The chat endpoint currently echoes input; no model, tools, or persistence yet.
