# Composio autonomy plan

**Status: research and plan only — nothing implemented, no account linked, no
API key used. Date: 2026-11-30.**

Sources reviewed: [`ComposioHQ/composio`](https://github.com/ComposioHQ/composio)
(31.4k stars, MIT, TypeScript + Python, actively pushed today), Composio docs
for [session configuration](https://docs.composio.dev/docs/configuring-sessions)
and [sessions via MCP](https://docs.composio.dev/docs/sessions-via-mcp), plus the
local `composio-cli` skill. Full reference notes go in
[`docs/GITHUB_REFERENCES.md`](./GITHUB_REFERENCES.md).

---

## What "autonomy" means here

Composio does not give the agent free will. It gives us **managed auth, scoped
tools, tool discovery, and a hosted MCP endpoint**. Autonomy is *our* policy
decision in the approval broker: which tool calls stop asking you.

Our permission registry, Once/Task/Always scopes, audit log, cancellation and
budget limits stay authoritative. Composio is a tool provider, not a policy
engine. We borrow the patterns, never vendor the code.

---

## Research findings that shape the plan

| Finding | Consequence for us |
|---|---|
| `composio.create(user_id)` creates a per-user session; store `session_id` and reuse with `composio.use()` | One session per local user profile, persisted outside conversation history |
| `mcp: true` exposes `session.mcp.url` and `session.mcp.headers` | Best fit: register it as a remote MCP server in our existing MCP manager — no new provider SDK in the agent runtime |
| Direct-tools preset + `mcp: true` → one URL exposing **exactly** the listed tools, no meta/search tools | The cleanest way to bound autonomy: allowlist tools by slug at the server, not just in prompts |
| Sessions can require tool approval; when an MCP client lacks elicitation, `experimental.no_elicitation_support_fallback` can be `"deny"` or `"allow"` | Our MCP client has no elicitation. Keep Composio-side fallback **deny**; make `allow` decisions in *our* broker per tool and risk |
| MCP bypasses SDK `beforeExecute` / `afterExecute` / `modifySchema` hooks and session-bound custom tools | Do not rely on Composio SDK hooks for gating or logging — gate in our own call path and log to our Activity Center |
| Managed auth handles OAuth and token refresh; connected-account reads redact credentials, no token export | Only the Composio project API key lives in our OS keyring; user credentials never enter our DB or repo |
| Project API keys can be scoped; session management + session tool execution are separate permissions | Request least privilege; prefer a project-key session over a user-wide key |
| Python SDK requires **3.11+**; our agent venv is **3.10** | Blocker. Use the v3.1 REST API through `httpx` (no new dependency), or upgrade the venv to 3.11 before using the SDK |
| CLI: `search`, `execute --get-schema`, `execute --dry-run`, `link`, `run`, `proxy` | Use during setup/discovery and for troubleshooting, not as the production runtime path |
| Triggers/webhooks and a sandbox exist but were not deeply reviewed | Later phase, after basic scoped tool execution is verified |

---

## Autonomy tiers

- **Tier 0 — Manual (current).** Every sensitive tool asks. Nothing changes.
- **Tier 1 — Trusted (target).** Auto-approve read-only and reversible actions
  (fetch emails, search Drive, create drafts, read calendar, create a task).
  Still ask for **send, delete, pay, share, invite, install, system changes,
  and any newly seen tool slug**.
- **Tier 2 — Bounded autopilot (later).** Composio triggers can start workflows
  with a daily action/token budget, mandatory verification after side effects,
  and a pause/kill switch. Still hard-deny the irreversible list.
- **Never:** unrestricted "do anything". That is not autonomy, it is removal of
  accountability on a machine with terminal, files and browser access.

---

## Target architecture

```
Settings → Connectors → Composio (one click)
        ↓
FastAPI /connectors/composio/status | /connect | /disconnect
        ↓
session store (session_id, URL, headers → OS keyring only)
        ↓
MCP manager: register remote server "composio" (URL + headers)
        ↓
intent router selects tools → OUR approval broker (tier policy)
        ↓
MCP execute → typed activity events → Activity Center + companion bubble
```

The raw tool result never goes verbatim into chat; it is capped and summarised,
same rule as desktop tools.

---

## Slices (ordered, each independently testable)

1. **C-0 — Runtime decision.** Confirm Python 3.10 → use v3.1 REST via `httpx`;
   no SDK dependency for now. Document the upgrade path to 3.11.
2. **C-1 — Credentials and connector state.** Add `COMPOSIO_API_KEY` to the OS
   keyring using the existing secret store; add status/connect/disconnect
   endpoints. Never persist headers in SQLite.
3. **C-2 — Session + MCP registration.** Create/reuse a per-user session with a
   direct-tools preset for a small allowlist; register it in the MCP manager;
   health check and tool listing; disconnect cleans up.
4. **C-3 — One-click account linking.** Use managed auth: return the OAuth URL
   to the UI, poll until connected, no manual token paste.
5. **C-4 — Autonomy policy.** Risk map for Composio tool slugs, Tier 1 allowlist,
   a daily action/token budget, and a kill switch. Unknown slug → ask.
6. **C-5 — Visibility.** `tool-result` and new autonomy events in the Activity
   Center; companion bubble announces auto-approved actions; audit log records
   tool slug, args summary, reason and decision.
7. **C-6 — Triggers (optional, later).** Webhook → automation engine → workflow
   with the same policy checks.
8. **C-7 — Tests and docs.** Mocked session/MCP contract tests, failure paths
   (expired key, unlinked account, 429, injection-shaped tool output), and an
   installer rebuild.

---

## Security rules (non-negotiable)

- Least-privilege project key; secret in OS keyring only; never in repo/DB/log.
- Composio-side approval fallback = **deny**; local broker decides allowances.
- Send/delete/pay/share/invite/install/admin actions always require approval.
- Tool output is untrusted content; it cannot change policies or user instructions.
- Every auto-approved call is auditable with its reason and risk class.
- Disconnect must revoke the session and clear cached headers.
- Keep local functionality working when Composio or the internet is unavailable.

---

## Risks

- Python 3.10 blocks the Python SDK; REST path avoids it but needs careful schema work.
- MCP bypasses SDK hooks, so local gating is mandatory, not optional.
- Tool catalogue changes can widen an allowlist — pin toolkit versions or
  re-verify slugs on startup.
- An allowlisted tool can still be abused through indirect prompt injection;
  that is why send/delete remain approval-gated.
- Hosted service dependency: offline mode must remain fully local.

---

## Decisions needed before implementation

1. Do you have a Composio project API key, and should it be a least-privilege
   project key?
2. First toolkits — suggested: `gmail` (fetch + create draft only),
   `googlecalendar` (read + create event only), `github` (read only).
3. Start at Tier 1, or stay Tier 0 until you have watched a few runs?

No code changes are included in this plan.
