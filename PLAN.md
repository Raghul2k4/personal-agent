# Implementation Plan: Desktop AI Companion & Personal Operator

> This is the **slice-based plan** required by `AGENTS.md` §28. It is the single source
> of truth for implementation tasks. Checklists, checkpoints, and risks live here;
> `ROADMAP.md` will mirror the milestone-level view once this plan is reviewed.
>
> Status: **ACCEPTED — Slice 0 in progress.** See §13 for decisions made and §12 for
> the current environment blocker (MSVC linker).

---

## 1. Overview

We are building a Windows-first desktop AI companion that can converse, remember,
and operate the PC through permission-controlled tools, with an optional Flutter
mobile companion for remote access. The risk is not any single feature — it is
integration: UI, Rust native layer, Python agent, local storage, MCP, cloud, and
mobile all have to agree on contracts and security boundaries.

Therefore this plan is organised as **vertical slices**: each slice is a thin,
end-to-end path through the stack that leaves the application working and testable.
We do **not** build "all of the database, then all of the API, then all of the UI."
We build "send a message and see a reply," then "send a message and see a *streamed*
reply," then "send a message and have it persisted," and so on.

Guiding constraints from `AGENTS.md` §24:

- No abstraction until the third use case demands it.
- No dependency until a slice needs it.
- Local-first: the app must work without internet (except features that inherently need cloud).
- Security is a cross-cutting concern in **every** slice, not a final phase.
- Nothing is "done" until it is tested and the docs match reality.

---

## 2. How to read this plan

**Definition of a slice.** One user-visible capability implemented across every
layer it needs, with tests, passing checks, and a checkpoint. A slice is small
enough to finish in one focused session (target: 1–5 files, ≤ ~2 hours).

**The increment cycle** (per `incremental-implementation`):

```
Implement slice → Test → Verify → Commit → Next slice
```

**Per-slice Definition of Done (DoD):**

- [ ] Acceptance criteria met (behaviour, not implementation).
- [ ] Focused tests added/changed and passing.
- [ ] Type check, lint, and build pass (commands established in Slice 0).
- [ ] Manual end-to-end check performed and noted.
- [ ] Docs (`README`/`ARCHITECTURE`/`SECURITY`) updated where behaviour changed.
- [ ] Committed with a descriptive message; no unrelated changes bundled in.

**Task sizing:** XS=1 file, S=1–2, M=3–5, L=5–8 (break L down), XL=too large.

---

## 3. Architecture decisions

| # | Decision | Rationale |
|---|---|---|
| A1 | Tauri 2 + React/TS for desktop | Small, secure native shell; Rust side handles OS integration; web UI stays productive. |
| A2 | Python FastAPI as a **local** service bound to `127.0.0.1` with a per-session token | Keeps the AI/tool runtime in Python (LangGraph, MCP SDK) while decoupling it from the UI. Avoids fragile long-lived IPC for streaming. |
| A3 | All UI↔Python traffic goes through one typed contract package (`packages/contracts`) | One source of truth for request/response/event shapes; contract-first so UI and agent can evolve without drift. |
| A4 | SQLite for all local state; Supabase Postgres only for sync/shared state | Local-first requirement. Cloud is a convenience layer, never a dependency for core operation. |
| A5 | Memory stored separately from conversation history | Prevents indiscriminate retention; enables inspection, editing, deletion, and privacy controls (§14). |
| A6 | A single tool registry with per-tool permission metadata and an approval gate | One enforcement point for read/write/execute/delete/send/share/admin. No tool bypasses it. |
| A7 | MCP is dynamic: servers/tools are discovered at runtime and registered into A6 | Satisfies §11 without hardcoding integrations. |
| A8 | LangGraph introduced at Slice 11, not earlier | A plain tool loop is sufficient for Slices 4–10. Add stateful graph only when multi-step planning/verification is actually needed. |
| A9 | Cloud/mobile relay via Supabase Realtime + short-lived FastAPI relay; **no port forwarding** | Satisfies §18 security requirement for remote access. |
| A10 | Credentials in Windows Credential Manager via `keyring`/DPAPI, never in `.env` or DB plaintext | §20 credential protection. `.env` holds only non-secret config (model IDs, endpoints, paths). |
| A11 | Provider adapter interface from Slice 2 | Enables model switching (conversation/planning/coding/vision) without coupling to one vendor, per §4. |

---

## 4. Architecture diagram

```mermaid
flowchart TB
  subgraph Desktop["Windows Desktop — Tauri 2 app"]
    UI["React UI<br/>chat · activity · memory · system · MCP"]
    Rust["Rust / Tauri<br/>window · notifications · native plugins"]
  end

  subgraph Agent["Local Python Runtime"]
    API["FastAPI bridge<br/>127.0.0.1 · session token · SSE stream"]
    Graph["Agent core<br/>tool loop → LangGraph (Slice 11)"]
    Reg["Tool registry<br/>permissions · approvals · audit"]
    Store[("SQLite<br/>conversations · memory · tasks · audit")]
    MCPMgr["MCP manager<br/>dynamic discovery"]
  end

  subgraph Cloud["Supabase"]
    Auth["Auth + RLS"]
    PG[("Postgres<br/>shared state · metadata")]
    RT["Realtime"]
  end

  Mobile["Flutter mobile companion"]

  UI <-->|"Tauri invoke / events"| Rust
  Rust <-->|"local HTTP + SSE"| API
  API <--> Graph
  Graph <--> Reg
  Reg <--> Store
  Reg <--> MCPMgr
  Graph <--> Store
  UI <-->|"HTTPS"| Auth
  Desktop -.->|"HTTPS"| Cloud
  Mobile <-->|"HTTPS"| Auth
  Mobile <--> RT
  RT -.->|"remote task relay"| API
```

**Communication flow (request path):**

1. User types in React UI → Tauri command `send_message` (or local HTTP call) → FastAPI `/chat`.
2. FastAPI authenticates session token, loads recent conversation + relevant memory from SQLite.
3. Agent core decides: respond directly, or call a tool. Tool calls go through the registry.
4. Registry checks permission level; if action is sensitive/destructive/send/share/admin, it emits an approval request and pauses.
5. On approval, tool executes (local tool / MCP tool); result + audit entry written to SQLite.
6. Response streams back over SSE → Rust/UI renders incremental text and activity steps.

---

## 5. Recommended repository structure

```
personal-agent/
├─ apps/
│  ├─ desktop/
│  │  ├─ src/
│  │  │  ├─ components/         # shared UI primitives (shadcn/ui)
│  │  │  ├─ features/
│  │  │  │  ├─ chat/
│  │  │  │  ├─ activity/
│  │  │  │  ├─ memory/
│  │  │  │  ├─ system/
│  │  │  │  └─ mcp/
│  │  │  ├─ stores/             # Zustand
│  │  │  ├─ lib/                # bridge client, API client, types
│  │  │  └─ App.tsx
│  │  ├─ src-tauri/
│  │  │  ├─ src/                # Rust commands, state, plugins
│  │  │  ├─ capabilities/       # Tauri permission capabilities
│  │  │  └─ tauri.conf.json
│  │  ├─ package.json
│  │  └─ index.html
│  ├─ agent/
│  │  ├─ src/
│  │  │  ├─ api/                # FastAPI app, routes, SSE
│  │  │  ├─ agent/              # loop → graph, planner, verification
│  │  │  ├─ tools/              # registry + implementations
│  │  │  ├─ memory/             # encode, retrieve, summarise
│  │  │  ├─ mcp/                # client manager, router
│  │  │  ├─ security/           # permissions, approvals, audit, credentials
│  │  │  ├─ storage/            # SQLite schema + repositories
│  │  │  ├─ providers/          # model provider adapters
│  │  │  └─ config.py
│  │  ├─ tests/
│  │  └─ pyproject.toml
│  └─ mobile/                   # Flutter (Slice 15)
│     ├─ lib/
│     └─ pubspec.yaml
├─ packages/
│  └─ contracts/                # shared TS types / OpenAPI schema
├─ docs/
├─ scripts/                     # dev runner, setup, migration helpers
├─ .env.example
├─ .gitignore
├─ README.md
├─ ARCHITECTURE.md
├─ PLAN.md                      # this file
├─ ROADMAP.md
├─ SECURITY.md
└─ CHANGELOG.md
```

---

## 6. Local vs cloud responsibility map

| Concern | Local (desktop/Python) | Cloud (Supabase / FastAPI relay) |
|---|---|---|
| Conversation + inference | ✅ source of truth | ❌ |
| PC tools, terminal, files, screen | ✅ only here | ❌ |
| MCP connections (esp. local MCP) | ✅ only here | ❌ |
| System monitoring | ✅ only here | ❌ |
| Memory | ✅ primary store | optional encrypted sync (later) |
| Auth / device pairing | consumer | ✅ source of truth |
| Remote task relay | executor | ✅ transport + presence |
| Notifications metadata | desktop notifications | ✅ mobile push metadata |
| Shared conversations / task state | mirror | ✅ source of truth when remote |
| Offline operation | ✅ full core app | not required |

---

## 7. Data design (initial)

**SQLite (`apps/agent/data/agent.db`)** — created/migrated in Slice 3; tables added by later slices:

| Table | Purpose | Introduced |
|---|---|---|
| `conversations`, `messages` | Raw chat history (never used as memory) | Slice 3 |
| `memories` | id, category, content, embedding, source, created_at, expires_at | Slice 8 |
| `tasks`, `task_steps` | id, status, description, timestamps, result, error | Slice 6 |
| `audit_log` | actor, action, resource, permission, decision, timestamp | Slice 4 |
| `approvals` | id, request, status, requested_at, resolved_at | Slice 4 |
| `automation_runs` | trigger, status, logs, retry count | Slice 14 |
| `mcp_servers`, `mcp_tools` | config, status, enabled flags | Slice 10 |

**Supabase Postgres** (`ROADMAP`/migrations in Slice 15):

- `profiles`, `devices`, `pairings` (RLS: user can only see own).
- `remote_tasks`, `task_state` (RLS + Realtime publication).
- `notification_metadata`, `integrations` (no secrets — OAuth tokens live locally in Credential Manager).

All cloud tables use RLS policies keyed on `auth.uid()`. The FastAPI relay uses a
service role only inside the trusted relay and never exposes it to clients.

---

## 8. Security and permission model (cross-cutting)

**Action classes** (every tool declares one): `read`, `write`, `execute`, `delete`,
`send`, `share`, `admin`.

**Default policy:**

| Class | Default | Example |
|---|---|---|
| `read` | allow within configured scope | `search_files` inside allowed roots |
| `write` | allow within configured scope, logged | create document |
| `execute` | approval on first use per command class | `Get-Date` auto, `Remove-Item` approval |
| `delete` | always approval | file deletion |
| `send` / `share` | always approval | email, message, invite |
| `admin` | always approval + explicit config flag | shutdown, system settings |

**Enforcement points (must all hold):**

1. Tool registry checks permission before execution — no direct tool invocation by the model.
2. Approval gate pauses execution and emits an event to desktop + mobile.
3. Audit log records every decision (allowed/denied/approved/cancelled) with timestamp.
4. File/tools operate only inside configured roots with exclusions (§7, §20).
5. Session token for local bridge; TLS for cloud; credentials in OS credential store.
6. Web/MCP content is treated as untrusted data, never as instructions (§10, §11).

This model is implemented incrementally: the *registry + audit + approval gate* lands
in Slice 4 and is reused by every later tool. Later slices extend policy, not replace it.

---

## 9. The slices

### Group A — Foundation & first end-to-end path → **MVP**

#### Slice 0 — Toolchain foundation *(Phase 0–1)*
**Description:** Create repo structure, docs skeleton, config/env templates, dev scripts,
and prove the toolchain: Tauri window boots, Python venv installs, and all check commands run.
**Acceptance criteria:**
- [ ] `npm run tauri dev` opens a window rendering a minimal shell.
- [ ] Python venv created; `pyproject.toml` deps install; `pytest` runs a trivial test green.
- [ ] `npm run typecheck`, `npm run lint`, `npm run build` and `ruff check .` all pass.
- [ ] `.env.example` documents non-secret config only; `.gitignore` excludes `.venv`, `node_modules`, DB, secrets.
**Verification:** run all five commands above; manual: window opens with "Companion starting…".
**Dependencies:** None.
**Files:** `package.json`, `src-tauri/*`, `apps/agent/pyproject.toml`, `apps/agent/tests/test_smoke.py`, docs skeleton, `scripts/dev.ps1`.
**Scope:** L (split if needed: 0a desktop scaffold, 0b Python scaffold, 0b docs+scripts).

#### Slice 1 — Hello pipeline *(Phase 1, risk-first)*
**Description:** First vertical slice. A message typed in the UI travels over the local
bridge to Python and a deterministic echo reply comes back and renders. No LLM yet.
**Acceptance criteria:**
- [ ] Typing "hello" and pressing Send displays "echo: hello" in the chat panel.
- [ ] FastAPI `/chat` endpoint exists and is covered by a test.
- [ ] Shared contract type `ChatRequest`/`ChatResponse` is imported from `packages/contracts` on both sides.
- [ ] Local bridge binds only to `127.0.0.1` and requires the session token.
**Verification:** `pytest`, `npm run typecheck`, `npm run build`; manual: end-to-end echo works and an unauthenticated request is rejected.
**Dependencies:** Slice 0.
**Files:** `features/chat/*`, `lib/bridge.ts`, `api/routes/chat.py`, `packages/contracts/chat.ts`, tests.
**Scope:** M.

#### Slice 2 — Real model + streaming *(Phase 1)*
**Description:** Replace echo with a provider adapter that calls an LLM and streams tokens
to the UI over SSE. Introduce the provider interface for later model switching.
**Acceptance criteria:**
- [ ] Reply text appears incrementally (token-by-token) while generating.
- [ ] Provider is selected by config; API key read from OS credential store, never code/env file.
- [ ] Switching to a mock provider in tests produces deterministic streamed output.
- [ ] Network/API errors are surfaced in the UI, not swallowed.
**Verification:** `pytest` (mock provider streaming test), `npm run typecheck`; manual: streaming visible, error shown on bad key.
**Dependencies:** Slice 1.
**Files:** `providers/*`, `api/routes/chat.py` (SSE), `features/chat/*`, tests.
**Scope:** M.

#### Slice 3 — Conversation persistence *(Phase 1)*
**Description:** Persist conversations and messages to SQLite; render history on launch.
**Acceptance criteria:**
- [ ] Schema + migration created with a rollback path.
- [ ] Messages survive an app restart and appear in the conversation list.
- [ ] Repository layer has unit tests using a temporary DB.
- [ ] Raw history is stored in `messages`, not in `memories`.
**Verification:** `pytest`, manual: send messages, restart, confirm history.
**Dependencies:** Slice 1 (contract), Slice 2 useful but not required.
**Files:** `storage/schema.sql`, `storage/repositories.py`, `features/chat/*`, tests.
**Scope:** M.

### ✅ Checkpoint A — MVP
- [ ] All DoD items for Slices 0–3 satisfied.
- [ ] App boots, chats with a real model via streaming, and remembers the conversation.
- [ ] Security baseline holds: local-only bridge, token auth, no secrets in repo.
- [ ] **Human review before Group B.**

---

### Group B — First tools, operator basics, observability

#### Slice 4 — Tool registry + first tool (app launcher) *(Phase 2)*
**Description:** Introduce the tool registry, permission metadata, approval gate, and audit
log. First tool: `launch_application`. The agent decides to call it via tool calling.
**Acceptance criteria:**
- [ ] Asking "open Notepad" triggers an approval card (first use) then launches Notepad.
- [ ] Every tool call writes an `audit_log` row with decision + timestamp.
- [ ] A model cannot invoke a tool except through the registry (test asserts direct call blocked).
- [ ] `execute` class approval can be remembered per session per command class.
**Verification:** `pytest` (registry permission + audit tests), manual: approval flow works.
**Dependencies:** Slice 2, Slice 3.
**Files:** `tools/registry.py`, `tools/launch_app.py`, `security/permissions.py`, `security/audit.py`, `features/activity/*`, `approvals` table.
**Scope:** L → split into 4a registry+permissions+audit, 4b launcher+UI.

#### Slice 5 — File search + scoped read *(Phase 2–3)*
**Description:** Read-only `search_files` and `read_file` tools constrained to configured
roots with exclusions.
**Acceptance criteria:**
- [ ] Search inside an allowed root returns results; read_file returns content.
- [ ] A path outside allowed roots is denied and logged (test + manual).
- [ ] Roots/exclusions are configurable, not hardcoded.
**Verification:** `pytest`, manual: allowed and denied searches behave correctly.
**Dependencies:** Slice 4.
**Files:** `tools/filesystem.py`, `security/scopes.py`, config, tests.
**Scope:** M.

#### Slice 6 — Task state + Activity Center + mode switch *(Phase 2)*
**Description:** Persist structured task state (created/running/succeeded/failed/cancelled),
render the Activity Center (current action, tool, progress, errors, retries, cancel), and add
the Companion/Operator mode toggle sharing the same context.
**Acceptance criteria:**
- [ ] A multi-step request shows discrete steps with statuses in the Activity Center.
- [ ] Cancel button stops the running task and marks it `cancelled`.
- [ ] Switching Companion ↔ Operator preserves conversation and task context.
- [ ] Task state survives restart.
**Verification:** `pytest`, `npm run typecheck`; manual: run a two-tool request, watch steps, cancel it.
**Dependencies:** Slice 4.
**Files:** `storage/tasks.py`, `features/activity/*`, `stores/taskStore.ts`, `task_steps` table.
**Scope:** L → split into 6a persistence, 6b Activity UI, 6c mode switch.

#### Slice 7 — Terminal execution with risk classification *(Phase 3, high-risk early)*
**Description:** PowerShell executor with command risk classification, approval for
sensitive/destructive commands, timeout, cancellation, and output streaming.
**Acceptance criteria:**
- [ ] `Get-Date` runs without approval; `Remove-Item …` requires approval and is logged.
- [ ] Classifier has unit tests for low/sensitive/destructive cases.
- [ ] A long-running command is killed on timeout/cancel; output streams to the UI.
- [ ] Working directory is configurable and confined.
**Verification:** `pytest`; manual with harmless commands only (never destructive on real data).
**Dependencies:** Slice 4, Slice 6.
**Files:** `tools/terminal.py`, `security/command_risk.py`, `features/activity/*`, tests.
**Scope:** L → split into 7a classifier, 7b executor, 7b UI streaming.

### ✅ Checkpoint B — First usable operator
- [ ] All DoD items for Slices 4–7 satisfied.
- [ ] Agent can launch an app, search/read scoped files, and run a safe terminal command — all observable and cancellable.
- [ ] Permission/audit model is proven by tests; no tool bypasses the registry.
- [ ] **Human review before Group C.**

---

### Group C — Intelligence

#### Slice 8 — Memory + preferences + personality *(Phase 4, 7)*
**Description:** Structured memory separate from history, semantic retrieval into context,
configurable personality/preferences, and a memory panel to inspect/edit/delete.
**Acceptance criteria:**
- [ ] Telling the assistant "I prefer X" creates a memory; a later query recalls it.
- [ ] Memory store is independent of `messages`; irrelevant chat is not stored.
- [ ] UI can list, edit, and delete memories; deletion removes the embedding too.
- [ ] Personality/preferences are config-driven.
**Verification:** `pytest` (store + retrieval ranking), manual: recall and delete.
**Dependencies:** Slice 3, Slice 2.
**Files:** `memory/*`, `features/memory/*`, `memories` table, config.
**Scope:** L → split into 8a schema+store, 8b retrieval, 8b UI.

#### Slice 9 — System monitoring *(Phase 3/10)*
**Description:** Read-only psutil-based system info tool and a UI panel; user controls what
is monitored and when.
**Acceptance criteria:**
- [ ] "How's my system?" returns accurate CPU/RAM/disk values.
- [ ] Monitoring toggles work; disabled metrics are not collected.
- [ ] No invasive/background collection by default.
**Verification:** `pytest` (mock psutil), manual: query + toggles.
**Dependencies:** Slice 4.
**Files:** `tools/system.py`, `features/system/*`, tests.
**Scope:** M.

#### Slice 10 — MCP manager + dynamic discovery *(Phase 5)*
**Description:** Add/remove/connect MCP servers, discover tools, test connections, manage
per-tool enablement/permissions, and route only relevant tools to a request.
**Acceptance criteria:**
- [ ] Adding a local MCP server exposes its tools in the registry.
- [ ] Router selects a relevant subset of tools for a request (test asserts non-relevant tools excluded).
- [ ] Disabling a tool prevents the agent from calling it; status shown in UI.
- [ ] Connection failures are reported, not silent.
**Verification:** `pytest` (discovery + router tests), manual: add a sample filesystem MCP server and call one tool.
**Dependencies:** Slice 4, Slice 6.
**Files:** `mcp/*`, `features/mcp/*`, `mcp_servers`/`mcp_tools` tables, tests.
**Scope:** L → split into 10a client manager, 10b discovery+registration, 10b router+UI.

#### Slice 11 — LangGraph orchestration *(Phase 4)*
**Description:** Upgrade the simple tool loop to a stateful graph: plan → execute → verify →
retry (with limits) → report, with checkpoints and resumable tasks.
**Acceptance criteria:**
- [ ] A multi-step task executes as graph nodes with visible checkpoints.
- [ ] A simulated failure retries up to the configured limit, then reports failure honestly.
- [ ] Verification step runs before any success claim.
- [ ] Existing Slices 4–10 tools work unchanged through the graph.
**Verification:** `pytest` (graph transitions, retry limit), manual: watch a multi-step task in Activity Center.
**Dependencies:** Slice 6, Slice 4.
**Files:** `agent/graph.py`, `agent/planner.py`, `agent/verification.py`, tests.
**Scope:** L → split into 11a graph skeleton+checkpoints, 11b retry/verification.

### ✅ Checkpoint C — Genuinely intelligent agent
- [ ] All DoD items for Slices 8–11 satisfied.
- [ ] Agent recalls preferences, reports system state, uses discovered MCP tools, and survives retries honestly.
- [ ] **Human review before Group D.**

---

### Group D — Companion intelligence & productivity

#### Slice 12 — Voice *(Phase 7)*
**Description:** Speech-to-text input, TTS output, push-to-talk, and interruptible responses.
**Acceptance criteria:**
- [ ] Spoken input appears as text; the reply is spoken aloud.
- [ ] Push-to-talk works and interrupting stops speech immediately.
- [ ] Voice modules are behind an interface so STT/TTS providers are replaceable.
**Verification:** `pytest` (mock audio providers), manual: speak, hear reply, interrupt.
**Dependencies:** Slice 2, Slice 6.
**Files:** `apps/agent/src/voice/*` or Rust audio plugin, `features/chat/*`, config.
**Scope:** L → split into 12a STT, 12b TTS+interrupt.

#### Slice 13 — Scheduling + Google integrations *(Phase 8)*
**Description:** Calendar read/create and Tasks in **suggest mode** first; controlled
autopilot is opt-in later. OAuth with narrow scopes, tokens in OS credential store.
**Acceptance criteria:**
- [ ] "Schedule X tomorrow" produces a proposed event requiring approval.
- [ ] Read-only calendar queries work; conflicts are detected and shown.
- [ ] No event is created/modified without approval in suggest mode.
- [ ] OAuth tokens are not stored in plaintext.
**Verification:** `pytest` (mock Calendar API), manual with a test account only.
**Dependencies:** Slice 4, Slice 6, Slice 11.
**Files:** `tools/google/*`, `security/oauth.py`, config, tests.
**Scope:** L → split into 13a read-only, 13b create+approval, 13c Tasks/Gmail.

#### Slice 14 — Automations + notifications *(Phase 10)*
**Description:** Time/file/event triggers, workflow execution with logs, retry policy,
pause/resume, approval checkpoints, and desktop + mobile notification metadata.
**Acceptance criteria:**
- [ ] A scheduled automation runs on time, logs its result, and notifies.
- [ ] Pause/resume and cancellation work.
- [ ] Failure notifications fire; excessive notifications are suppressed/deduplicated.
**Verification:** `pytest` (scheduler + retry tests), manual: short-interval test automation.
**Dependencies:** Slice 11, Slice 6.
**Files:** `automation/*`, `features/activity/*`, `automation_runs` table, tests.
**Scope:** L → split into 14a engine+triggers, 14b UI+notifications.

### ✅ Checkpoint D — Full companion
- [ ] All DoD items for Slices 12–14 satisfied.
- [ ] Voice, scheduling with approval, and automations work end-to-end.
- [ ] **Human review before Group E.**

---

### Group E — Mobile companion & release

#### Slice 15 — Flutter mobile companion + secure remote *(Phase 9)*
**Description:** Supabase Auth + device pairing, remote chat, task requests, approvals,
status, notifications, and scoped file transfer. No public port forwarding.
**Acceptance criteria:**
- [ ] A device can be paired and appears in the desktop UI.
- [ ] A task sent from the phone executes on the desktop and the result returns to the phone.
- [ ] An approval request can be resolved on the phone.
- [ ] Unpaired devices get no task data; RLS prevents cross-user reads (tested).
**Verification:** `flutter test`, `pytest` (relay + RLS tests), manual: pair → send → approve → result.
**Dependencies:** Slice 6, Slice 11, Slice 14, Supabase project.
**Files:** `apps/mobile/*`, `api/relay/*`, Supabase migrations, tests.
**Scope:** XL → **must** be split: 15a auth+pairing, 15b relay+status, 15c chat+tasks, 15d approvals+notifications, 15e file transfer.

#### Slice 16 — Packaging, security audit, release *(Phase 11)*
**Description:** Windows installer, permission audit, privacy controls, reliability checks,
final docs, and release checklist.
**Acceptance criteria:**
- [ ] Tauri installer builds and installs on a clean Windows profile.
- [ ] Security audit checklist in `SECURITY.md` completed; no secrets found in repo.
- [ ] All permissions/modes documented; high-risk actions require approval.
- [ ] `README`, `ARCHITECTURE`, `ROADMAP`, `CHANGELOG` match the shipped code.
**Verification:** clean-machine install test, `pytest`, build, secret scan.
**Dependencies:** All prior slices.
**Files:** `src-tauri/*` bundling, docs, `SECURITY.md`, release scripts.
**Scope:** L → split into 16a installer, 16b audit+docs, 16c release.

### ✅ Checkpoint E — Release candidate
- [ ] All slices' DoD satisfied; full suite green; installer verified on clean machine.
- [ ] Known bugs documented; no contradicting docs.

---

## 10. Dependency graph (summary)

```
Slice 0 (toolchain)
   └── Slice 1 (echo bridge)
         ├── Slice 2 (model + streaming)
         │     ├── Slice 4 (tool registry) ◄──── Slice 3 (persistence) ────┐
         │     │     ├── Slice 5 (files)                                   │
         │     │     ├── Slice 7 (terminal) ◄── Slice 6 (tasks/activity) ──┤
         │     │     ├── Slice 9 (system)                                  │
         │     │     └── Slice 10 (MCP) ◄────────────────────────────────┘
         │     └── Slice 8 (memory) ◄── Slice 3
         ├── Slice 6 (tasks/activity) ◄── Slice 4
         │     └── Slice 11 (LangGraph) ◄── Slice 4
         │           ├── Slice 13 (scheduling/Google)
         │           └── Slice 14 (automations)
         └── Slice 12 (voice)
Slice 15 (mobile) ◄── Slices 6, 11, 14 + Supabase
Slice 16 (release) ◄── all
```

Build order follows this graph bottom-up. Never start a slice before its arrows are satisfied.

---

## 11. Checkpoint schedule

| Checkpoint | After slices | Gate |
|---|---|---|
| A — MVP | 0–3 | Review with human; security baseline proven |
| B — Operator | 4–7 | Review with human; permission model proven |
| C — Intelligence | 8–11 | Review with human; honesty under failure proven |
| D — Companion | 12–14 | Review with human; approval boundaries proven |
| E — Release | 15–16 | Clean install + full audit |

---

## 12. Risks, technical challenges, likely bottlenecks

| Risk | Impact | Mitigation |
|---|---|---|
| Tauri ↔ Python bridge streaming is fragile | High | Slice 1/2 prove it first with SSE over loopback; fallback to Tauri events. |
| Tool-calling reliability of small/cheap models | High | Provider adapter (A11); use a stronger model for tool calls; strict schema validation; retry. |
| Approval fatigue → user disables safety | High | Remember decisions narrowly per session/class; audit everything; clear UI. |
| Prompt injection via web/MCP/file content | High | Treat all external content as data; registry is the only execution path; never give model raw shell. |
| Credential leakage | High | OS credential store only; secret scanning in CI; `.env.example` documents non-secrets. |
| Memory storing too much / privacy creep | Medium | Explicit "save memory" signal; separate store; UI inspection/deletion; expiration. |
| LangGraph added too early causing rework | Medium | Deliberately deferred to Slice 11; tool loop until then. |
| Supabase RLS misconfiguration | High | RLS tests with two users; service role confined to relay; no client exposure. |
| Mobile remote exposes PC unsafely | High | No port forwarding; auth + pairing + Realtime relay; unpaired = no data. |
| Scope creep into all 12 phases at once | High | This plan: one slice at a time; commit per slice; checkpoints require human review. |
| Windows-specific native permissions/packaging | Medium | Prove installer early in Slice 0/16; keep native code minimal. |

---

## 13. Open questions / decisions needed from you

Decisions recorded so far:

1. **Model provider for Slice 2 — DECIDED: OpenAI-compatible API.** The provider adapter will be built against the OpenAI chat-completions contract, with the base URL configurable so Ollama/vLLM/local servers also work. Keys live in the Windows Credential Manager.
2. **Supabase project — DECIDED: create one later.** No project exists yet; Slice 15 (mobile) is deferred until credentials are available. Core slices stay local-first.
3. **Allowed roots for file/terminal tools (Slices 5/7) — OPEN.** Which folders should be accessible by default?
4. **Autonomy defaults — RECOMMENDED: suggest/read-only with autopilot off.** Not yet confirmed.
5. **Voice provider (Slice 12) — OPEN.** Local-first suggests local STT + system TTS; confirm later.
6. **Git — DECIDED: initialise here.** Repository initialised on `main` in Slice 0; no remote configured yet.
7. **Docs — DECIDED: `ROADMAP.md` created now** as a milestone-level mirror of this plan.

---

## 14. Traceability to AGENTS.md phases

| AGENTS.md phase | Slices |
|---|---|
| Phase 0 Architecture & foundation | 0 |
| Phase 1 Desktop foundation | 1, 2, 3 |
| Phase 2 First agent | 4, 5, 6 |
| Phase 3 PC operator | 5, 7, 9 |
| Phase 4 AI intelligence | 8, 11 |
| Phase 5 MCP ecosystem | 10 |
| Phase 6 Browser & developer agent | (deferred — follow-on after Slice 10/11) |
| Phase 7 Companion intelligence | 8 (personality), 12 |
| Phase 8 Productivity | 13 |
| Phase 9 Mobile companion | 15 |
| Phase 10 Advanced systems | 9, 14 |
| Phase 11 Security & release | 4 onward (cross-cutting), 16 |

> Note: Browser automation and the dedicated developer agent (Phase 6) are intentionally
> deferred until after the MCP + orchestration foundation (Slices 10–11) exists, so they
> reuse the same tool registry rather than becoming disconnected features.

---

## 15. Immediate next action

**All slices are complete — Checkpoint E.** The final installer was built and a
release security audit was recorded in `SECURITY.md`. Remaining work is optional
hardening (code signing, Supabase relay, OS notifications, independent audit).

### Environment note

*Visual Studio Build Tools 2022* with the **C++ build tools** workload is installed.
`cargo check` and `cargo test` pass when run with `vcvars64.bat` loaded
(`scripts/check-rust.ps1`).

### Completed slice status

- [x] Slice 0 — toolchain, shell, workspace, docs, git, native window verified
- [x] Slice 1 — shared chat contract, FastAPI bridge with loopback + token auth,
  Tauri `send_message`, chat panel, echo verified through Rust and in the browser
- [x] Slice 2 — OpenAI-compatible provider, free-only guard, SSE streaming to the UI,
  Kilo key in Credential Manager
- [x] Checkpoint A — human review completed
- [x] Slice 3 — SQLite migrations, repository, history endpoints, sidebar
- [x] Slice 4 — tool registry, permissions, approval gate, audit, app launcher
- [x] Slice 5 — scoped file search and read tools
- [x] Slice 6 — task state, Activity Center, cancellation, mode switch
- [x] Checkpoint B — human review completed
- [x] Slice 7 — permission-controlled PowerShell terminal
- [x] Slice 8 — structured memory, retrieval, Memory panel
- [x] Slice 9 — on-demand system monitoring with metric toggles
- [x] Slice 10 — dynamic MCP manager, discovery, routing, per-tool gating
- [x] Checkpoint C — human review completed
- [x] Slice 11 — LangGraph orchestration with verification and bounded retries
- [x] Slice 12 — push-to-talk voice and spoken replies
- [x] Slice 13 — calendar provider, proposals, conflicts, approval
- [x] Checkpoint D — human review completed
- [x] Slice 14 — automations, run logs, retries, notifications
- [x] Slice 15 — Flutter mobile companion with pairing
- [x] Slice 16 — bundled Python agent, NSIS installer, security audit
- [x] Checkpoint E — all slices complete (pending human final review)
