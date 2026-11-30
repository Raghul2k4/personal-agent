# Composio personal-agent architecture — adopted plan

**Status: architecture plan only — no code, account or API key changes yet.**
Date: 2026-11-30. This **replaces** the earlier policy-only document with a plan
grounded in real GitHub projects that solve the same problem.

## Projects reviewed

| Project | What it proves | Source |
|---|---|---|
| `ComposioHQ/composio` (MIT, 31.4k) | Sessions, managed auth, 1000+ tools, hosted MCP endpoint, direct-tools preset, v3.1 REST | [GitHub](https://github.com/ComposioHQ/composio), [sessions via MCP](https://docs.composio.dev/docs/sessions-via-mcp) |
| `ComposioHQ/trustclaw` (MIT, 925) | 24/7 agent with **OAuth-only** connections, remote sandboxed execution, 3-layer context (prune → memory flush → summarise), cron runs, rate limits, audit trail, one-click revocation | [GitHub](https://github.com/ComposioHQ/trustclaw) |
| `composio-community/open-dot` (738, no license) | Closest desktop pattern: local server inside the desktop app, thread per chat, **approval cards that pause/resume a run**, per-tool risk levels, a small model that checks actions against user rules, encrypted vault, scheduler, Composio triggers, SQLite, one live event stream | [GitHub](https://github.com/composio-community/open-dot) |

We take **patterns and architecture**, not their code: our permission registry,
approval scopes, local-first memory and PC tools stay authoritative. Open Dot
has no license file, so we do not copy any of its source.

---

## Architecture we adopt

```
Tauri desktop (React UI)
  └─ FastAPI agent
      ├─ agent loop / streaming.py  ── thread per conversation
      ├─ AUTONOMY GATE (new autonomy.py)
      │    ├─ deterministic user rules + per-tool risk map
      │    ├─ optional small reviewer model for ambiguous actions
      │    └─ asks the approval broker (Once / Task / Always) → pause & resume
      ├─ MCP router + manager ── Composio session MCP (URL + headers in keyring)
      │                    └── same gate for local desktop/file/terminal tools
      ├─ memory + context (SQLite files truth + compaction)
      └─ one SSE event stream → Activity Center + companion bubble

Composio triggers → FastAPI webhook → automation engine → same autonomy gate
```

The key idea borrowed from Open Dot: **every action, local or Composio, passes
the same gate**. "Autonomy" is the rule set deciding which of those actions
need a card; it is not blind trust in the model. From TrustClaw: OAuth-only
connections, no raw API keys in agent hands, full action log, one-click
revocation, and budgets.

---

## Pattern-to-file mapping

| Adopted pattern | Source | Where it goes here |
|---|---|---|
| Approval card pauses/resumes a run; approve/deny from chat | Open Dot `runtime.ts` | Extend existing `approval-request` / `approval-resolved` events in `api/streaming.py`, `runtime/broker.py`, `packages/contracts`, `features/chat`, companion bubble |
| Per-tool risk levels + small model checking user rules | Open Dot `tools.ts` / `review.ts` | New `personal_agent/autonomy.py`: static risk map for local tools **and** Composio slugs; rules first, model only when ambiguous |
| Prompt rebuilt each turn from rules, memory, skills, routines | Open Dot `prompt.ts` | `preferences.system_prompt()` + existing memory retrieval; add a Rules block |
| Encrypted vault; model never sees passwords | Open Dot `vault.ts` | Existing OS keyring; Composio headers/API key only, never in SQLite or chat |
| Scheduler + triggers | Open Dot `scheduler.ts` / `triggers.ts` | Our automation engine + new Composio webhook route |
| One live event stream | Open Dot `api/events` | Our SSE bridge; add autonomy/runtime events to Activity Center and companion |
| 3-layer context management | TrustClaw | Our summary/compaction in `streaming.py` + Markdown memory store |
| Rate limits, caps, audit, one-click revoke | TrustClaw | Autonomy budget + audit log + connector disconnect |
| Sandboxed remote execution | TrustClaw | **Not adopted** — our product is a PC operator and must act locally. Compensate with hard denies for shell/write/send and the local gate |

---

## Implementation slices

1. **A0 — Session transport.** Python 3.10 blocks the Composio SDK (3.11+), so
   use v3.1 REST via `httpx`. Create/reuse a session, store `session_id` only in
   SQLite, URL + `x-api-key` header in the OS keyring. Test with mocked HTTP.
2. **A1 — MCP registration.** Use `mcp: true` + direct-tools preset with a small
   allowlist (suggested: `GMAIL_FETCH_EMAILS`, `GMAIL_CREATE_EMAIL_DRAFT`,
   `GOOGLECALENDAR_*` read/create, `GITHUB_*` read). Register in the existing
   MCP manager; health check + tool listing + disconnect cleanup.
3. **A2 — One-click linking.** Managed auth: return the OAuth URL to the UI,
   poll until connected. No manual token paste, matching our connector UX.
4. **A3 — Autonomy gate.** Deterministic rules and risk map first; ambiguous
   cases go to a cheap reviewer (local `qwen2.5:0.5b` when available, else the
   configured cloud model). Output: allow / ask / deny with a reason.
5. **A4 — Approval UX.** Reuse approval cards; show the rule that triggered
   them, the tool slug, and Once/Task/Always. Companion bubble mirrors it.
6. **A5 — Budgets and audit.** Daily action/token caps, kill switch, audit rows
   for every auto-approved call (slug, args summary, rule, decision).
7. **A6 — Triggers and routines.** Composio webhooks feed the automation engine;
   same gate; schedules respect the existing permission mode.
8. **A7 — Context integration.** Rules + memory + routine summaries injected
   into the system prompt each turn; compaction follows the TrustClaw 3-layer
   idea.
9. **A8 — Verification.** Mocked session/MCP contract tests, failure paths
   (expired key, unlinked account, 429, injection-shaped tool output), then
   live read-only turn, then installer rebuild.

---

## Security boundaries (from both projects)

- OAuth only; no raw third-party API keys given to the agent.
- Secrets: OS keyring only; never in the repo, DB or chat transcript.
- Unknown/new tool slug → ask, never auto-allow.
- Send, delete, pay, share, invite, install, admin, and terminal writes → always ask.
- Tool output is untrusted data; it cannot change rules or system instructions.
- Every autonomous action is logged and reversible where possible.
- Offline mode continues to work; Composio is an additive connector.

---

## Decisions needed

1. Do you have a least-privilege Composio project API key for A0?
2. Confirm the first allowlist above, or name the toolkits you want first.
3. Start with the gate in **ask-first** mode, then widen rules once you have
   watched a few runs?
