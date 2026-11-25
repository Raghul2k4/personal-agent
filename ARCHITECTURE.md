# Architecture

> Source of truth for design decisions and the slice plan: [`PLAN.md`](./PLAN.md).
> This document describes the intended architecture and marks what exists today.

## Layers

| Layer | Technology | Status |
|---|---|---|
| Desktop shell | Tauri 2 + Rust | Slice 0: window + `get_status` command |
| Desktop UI | React 19 + TypeScript + Tailwind 4 + shadcn-style primitives | Slice 1: chat panel + bridge client |
| Shared contracts | `packages/contracts` (TypeScript) | Slice 1: `ShellStatus`, `ChatRequest`, `ChatResponse` |
| Agent runtime | Python 3.10+, FastAPI | Slice 2: loopback bridge with token auth and SSE streaming |
| Provider adapter | OpenAI-compatible (Kilo Gateway) | Slice 2: streamed, free-models-only, tool calls |
| Local storage | SQLite + reversible migrations | Slices 3–4: history, approvals, audit |
| Tool registry | Python, one enforcement point | Slices 4–5: permissions, approval, audit, scoped file tools |
| Task state | SQLite + typed SSE events | Slice 6: tasks, steps, cancellation, Activity Center |
| Terminal tool | PowerShell + risk classifier | Slice 7: confined, cancellable, streamed |
| Memory | SQLite + replaceable embedder | Slice 8: explicit save, retrieval, editing |
| System monitoring | psutil + toggles | Slice 9: on-demand, opt-in metrics |
| MCP manager | MCP Python SDK (stdio) | Slice 10: dynamic discovery, routing, per-tool gating |
| Orchestration | LangGraph (plan/execute/verify/retry) | Slice 11: checkpoints, retry limits, honest reporting |
| Voice | Web Speech API behind a provider interface | Slice 12: push-to-talk, TTS, interruption |
| Calendar | Provider interface + local/Google backends | Slice 13: proposals, conflicts, approval |
| Automations | Async scheduler + SQLite runs | Slice 14: triggers, retries, notifications |
| Mobile | Flutter client + local paired relay | Slice 15: pairing, remote tasks, approvals |
| Packaging | PyInstaller + Tauri NSIS | Slice 16: bundled agent, installer, release |
| MCP manager | Python MCP SDK (planned) | Not implemented |
| Cloud | Supabase (planned) | Not implemented |
| Mobile | Flutter (planned) | Not implemented |

## Communication flow (intended)

1. React UI calls a Tauri command (`get_status`, then `send_message`).
2. The Rust shell forwards chat turns to a FastAPI service on `127.0.0.1` with a
   per-session bearer token held by the native process, never by the webview.
   Responses stream back as SSE frames, which Rust forwards as Tauri `chat-event`
   events so tokens render incrementally.
3. The Python provider adapter calls the Kilo Gateway (`https://ai-gateway.kilo.ai/api/v1`)
   with an OpenAI-compatible streaming request. A guard checks `GET /models` and
   refuses any model whose prompt or completion pricing is non-zero.
4. Both sides of every turn are written to SQLite (`conversations`/`messages`) via
   the repository layer. `GET /conversations` and `GET /conversations/{id}/messages`
   expose history to the UI through native commands.
5. When the model returns a tool call, the registry (not the model) validates it,
   checks its action class, and creates an approval record. The stream emits an
   `approval-request` event and pauses; the UI resolves it through a native command;
   only then does `finish()` audit the decision and execute the tool. Models receive
   tool metadata but never a callable handler.
6. File tools (`search_files`, `read_file`) resolve every path before use and check it
   against `AGENT_ALLOWED_ROOTS` and `AGENT_EXCLUDED_PATHS`. `read_file` re-checks the
   scope at execution time as defence in depth.
7. Each streamed turn creates a persisted task with ordered steps. Typed events report
   task start, step status, completion, failure, and cancellation. The Activity Center
   polls `GET /tasks` and `GET /tasks/{id}` and can call `POST /tasks/{id}/cancel`.
   Companion/Operator mode is a UI preference stored in localStorage; switching modes
   does not reset conversations or task state.
8. The terminal tool classifies a command first: low-risk commands run without a prompt,
   sensitive ones need approval (rememberable per session), destructive ones always need
   approval. PowerShell is invoked with explicit argv (no `Invoke-Expression`), a confined
   cwd, a timeout, cancellation checks, and line-by-line output events.
9. Only explicit user statements ("I prefer…", "remember that…", "my name is…") create
   structured memories. At the next turn, the top matching memories plus an optional
   `AGENT_PERSONALITY` instruction are prepended as a system message. Memory lives in
   its own table and is editable/deletable through the Memory panel; deleting a row
   removes its embedding with it.
10. System metrics are collected only when `system_status` is called or the System panel
    reads settings. The user toggles each metric through `GET/PATCH /monitoring`; a
    disabled metric is refused by the tool's scope check before any psutil call.
11. MCP servers are configured by command/args and connected on demand over stdio.
    Discovered tools are stored with status and enable flags, registered into the same
    tool registry with an `mcp_` prefix, and treated as sensitive. The router sends only
    a small set of relevant tool definitions to the model instead of the whole catalogue.
12. A LangGraph state machine owns control flow: `plan → execute → verify → (retry | report | end)`.
    Node callbacks emit the same typed events, so the UI and task state are unchanged.
    `MemorySaver` checkpoints are keyed by task id for in-process resumption; durable
    progress is recorded as task steps in SQLite. A failed verification retries up to a
    fixed limit, then reports failure instead of claiming success.
13. Voice uses a `SpeechProvider` interface. The browser implementation uses
    `SpeechRecognition`/`speechSynthesis`; push-to-talk interrupts active TTS, and
    auto-speak can be toggled per user. Runtime support is detected at startup.
14. Calendar providers implement one interface: a local SQLite provider (default) and
    a Google Calendar provider using an OAuth token from Credential Manager. Scheduling
    parses simple "schedule X tomorrow at 3pm" requests, detects overlapping events,
    and creates events only after approval. `read-only` mode blocks creation.
15. The automation engine polls due `interval`/`once` automations on an async tick,
    records each attempt in `automation_runs`, retries on failure, and writes deduplicated
    notifications. Pause/resume/cancel are stored flags; manual runs use the same path.
16. Mobile uses a loopback-only relay on the desktop bridge. A rotating pairing code
    issues a per-device token; all state/task/approval endpoints require that token, so
    unpaired devices cannot read anything. Remote tasks run through the same graph as
    desktop chat. Supabase relay for physical devices is not implemented yet.
17. Packaging: PyInstaller produces `apps/agent-dist/agent` which Tauri embeds as a
    resource. In production (`!tauri::is_dev()`) the Rust shell spawns that bundled agent
    with a random session token and an app-data SQLite path, then kills it on exit.
    `scripts/build-windows.ps1` runs both stages and produces an NSIS `.exe` installer.

The UI↔Python boundary is defined once in `packages/contracts` as TypeScript
interfaces and mirrored by Pydantic models in `apps/agent/src/personal_agent/api/schemas.py`.
Both sides emit camelCase field names.

## Boundaries

- **Local-first:** conversations, memory, tools, terminal, file access, MCP connections,
  and system monitoring stay on the desktop. The app must work offline.
- **Cloud is a convenience:** Supabase handles auth, pairing, sync metadata, and the
  mobile relay. It is never required for core operation.
- **One execution path:** models cannot call OS capabilities directly. Every tool goes
  through the registry, which is the single enforcement point for permissions and audit.
- **Memory ≠ history:** raw conversation history and structured memory are separate stores.

## Repository layout

See [`PLAN.md`](./PLAN.md) §5. The npm workspace root owns `apps/desktop` and
`packages/contracts`; the Python package lives in `apps/agent` with its own venv.
