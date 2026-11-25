# Security

## Status

Slice 0 establishes the repository hygiene baseline. The permission and approval
architecture described here is **planned** and lands in Slice 4; it is not yet implemented.

## Baseline (Slice 0)

- `.gitignore` excludes `.env`, virtualenvs, build output, local databases, and caches.
- `.env.example` holds non-secret configuration only (host, port, model IDs, scopes).
- API keys and OAuth tokens will be stored in the Windows Credential Manager, never in
  source, `.env`, or the local database.
- The Python bridge will bind to `127.0.0.1` only and require a per-session token.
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

- No authentication on any endpoint yet (no endpoints beyond the native shell command).
- No audit log yet.
- No credential store integration yet.
