# Security

## Status

Slice 0 establishes the repository hygiene baseline. The permission and approval
architecture described here is **planned** and lands in Slice 4; it is not yet implemented.

## Baseline (Slices 0–4)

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
- The Kilo gateway key is stored in Windows Credential Manager by
  `scripts/set-kilo-key.ps1` and read only by `personal_agent.credentials`. It never
  appears in source, `.env`, git history, or process arguments.
- A free-model guard reads gateway pricing metadata and refuses any model with
  non-zero prompt or completion pricing. This enforces the "free models only" rule
  in code, not just configuration.
- Upstream SSE payloads are validated with Pydantic before use; they are treated as
  untrusted data.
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

## Tool enforcement (Slice 4)

- Exactly one registry (`personal_agent.runtime.registry`) validates and executes tools.
  The model receives OpenAI-compatible tool metadata only; the API layer exposes no
  callable tool handlers.
- The first tool, `launch_application`, is restricted to a fixed allowlist
  (`notepad`, `calc`, `paint`). It uses `subprocess.Popen([exe], shell=False)` — no
  shell, no paths, no arbitrary arguments.
- Command risk is classified before execution. Low-risk `execute` commands run without
  a prompt; sensitive ones require approval on first use and can be remembered for the
  runtime session; destructive/admin ones always require approval. `delete`, `send`,
  `share`, and `admin` action classes always require approval.
- Every decision (allow, deny, approve, cancel, error) is written to `audit_log`
  with a timestamp and exposed via `GET /audit`.
- File tools are confined to `AGENT_ALLOWED_ROOTS` minus `AGENT_EXCLUDED_PATHS`.
  Paths are resolved before comparison, so `..` and symlinks cannot escape, and
  `read_file` re-checks scope at execution time. No roots configured means no access.
- The terminal tool uses an explicit `powershell.exe -NoProfile -NonInteractive -Command`
  argv (never a shell string or `Invoke-Expression`), a working directory inside the
  allowed roots, a configurable timeout, cancellation checks, and an output line cap.
  Compound commands are classified by their highest-risk segment; unknown verbs fail
  closed as sensitive, and `-EncodedCommand` is always destructive.

## Release security audit (Slice 16)

- [x] Tracked files scanned for API keys / JWTs / session tokens — none found.
- [x] Secrets live in Windows Credential Manager (Kilo key, Google token), never in
      source, `.env`, `.env.example`, git history, or process arguments.
- [x] The bridge binds to loopback only; `AGENT_HOST` rejects non-loopback values.
- [x] Every tool call goes through one registry; models receive metadata, not handlers.
- [x] `delete`, `send`, `share`, `admin`, destructive commands, calendar writes, and MCP
      tools require approval; approval decisions can be remembered only for reversible
      sensitive actions.
- [x] File and terminal scopes are configurable, default-deny, and resolved before use.
- [x] Mobile access requires pairing; unpaired devices get 401 and no task data.
- [x] Automation actions are safe built-ins with logs and retry limits.
- [x] Audit log records all permission decisions with timestamps.
- [x] Bundled Python runtime is launched by the native shell with a random per-run token.
- [ ] Signed installer / code-signing certificate — not done (costs money and a certificate).
- [ ] Independent penetration test — not done. This is a self-audit, not a certification.

## Known gaps

- The short-lived session token is passed via process environment rather than the OS
  credential store. It is random per run and never leaves the machine, but should be
  hardened before release.
- Conversation history and task state are stored in a gitignored local SQLite file with
  an explicit migration/rollback path, separate from the future memory store.
- Mobile pairing requires a rotating 6-character code (15-minute window, single use).
  Each paired device gets a random token; every state/task/approval endpoint checks it,
  and unpaired devices receive 401. The relay is loopback-only — no public port forwarding.
- Automation actions are limited to safe built-ins (`notify`, `prompt` with no tools).
  Every attempt is recorded; identical notifications are deduplicated for 60 seconds to
  prevent notification floods.
- Calendar creation is action class `send`, so it always requires approval. `read-only`
  mode additionally refuses the tool at the scope check. Google OAuth tokens are stored
  in Windows Credential Manager via `scripts/set-google-token.ps1`, never in files.
- The orchestrator never claims success without a verification node passing. Retries are
  bounded; an exhausted retry reports an honest failure rather than a fabricated result.
- MCP tools are untrusted. Each is registered as `sensitive`, so it requires approval
  before execution, and can be disabled entirely from the MCP panel. Servers are
  connected per operation (stdio subprocess), with connection status and last error
  stored for inspection. MCP content is treated as data, never as instructions.
- Monitoring is on-demand only: no background collector exists. Battery and network
  metrics are off by default; the user enables them in the System panel, and the tool
  refuses disabled metrics before calling `psutil`.
- Memory is opt-in from explicit user statements; ordinary chat is never stored there.
  Memories live in a separate table from `messages`, are inspectable in the UI, and
  deleting one removes its embedding in the same operation. Embeddings never leave
  the local runtime through the API.
- The default embedder is offline and deterministic (`HashEmbedder`), so memory search
  requires no external service. It is replaceable behind the `Embedder` protocol.
- The user can cancel a running task from the Activity Center. Cancellation is checked
  between stream chunks and while waiting for approval; the final status is `cancelled`.
- Companion/Operator mode switching is local UI state and never grants additional
  permissions — all capabilities still flow through the tool registry.
- Tool arguments are checked by each tool's scope method, not yet by a shared schema
  validator. The terminal tool arrives in Slice 7.
