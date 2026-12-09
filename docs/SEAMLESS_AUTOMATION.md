# Seamless Automation — design and implementation plan

**Status:** all slices 0–6 implemented and verified on **2026-11-27**, with a
desktop-control repair pass verified live on **2026-11-28** (§9). Line
references are from the original audit and will drift as files change — treat
them as entry points, not permanent addresses.

The chat composer has a **Seamless on/off** toggle. When on, each turn uses the
verified step loop, persists real step ids, routes sensitive tools through the
approval broker with Once/Task/Always scopes, checkpoints state for resume, and
protects repeated side effects with idempotency keys.

This is a living document. Update its status table whenever a slice lands, and
never mark a slice complete without a passing test that exercises the behaviour.

---

## 1. What "seamless" means in this project

Seamless is **not** "no approvals" and **not** "one prompt that does everything".
It means five properties:

| # | Property | Definition |
|---|---|---|
| 1 | Continuity | Execution state survives across tool calls; the agent does not re-derive the world from chat history every round. |
| 2 | Verified progress | Every action is checked against an expected outcome before the next step runs. |
| 3 | Transparent waiting | While working or waiting for approval, the user sees the exact current step. |
| 4 | Interruption economy | Approval is requested once per meaningful boundary, not once per mouse click. |
| 5 | Recovery | A failed step retries or asks; a cancelled or paused task can resume. |

The guiding rule: **the agent must never claim a task is complete without
checking the result.** (AGENTS.md §21 and §5.)

---

## 2. Current state — honest audit

### 2.1 What already works

- React → Tauri IPC → `POST /chat/stream` → SSE → LangGraph → provider stream →
  tool registry → approval broker → UI → audit → tasks/steps → automation engine →
  notifications.
- Tool registry is a single enforcement point: `apps/agent/src/personal_agent/tools/registry.py:59-135`.
- Permission decisions and approval memory: `security/permissions.py:24-70`.
- Audit log: `security/audit.py:29-109`.
- Cancellation flags and approval broker: `runtime.py:39-97`.
- Task and step persistence: `storage/tasks.py:39-123`.
- Automation engine with cron/file/app triggers and retry: `automation/engine.py:164-308`.
- Desktop interaction tools: `ui_automation.py`, `desktop_input.py`,
  `pyautogui_fallback.py`, `tools/screen.py`, `tools/windows.py`, `tools/terminal.py`.

### 2.2 What blocks seamless operation

| # | Gap | Evidence | Consequence |
|---|---|---|---|
| 1 | Automation tools bypass permissions | `automation/engine.py:65-97` calls `tool.execute()` directly | No approval, no audit, no cancellation for scheduled tool actions. **Highest priority.** |
| 2 | Verification is a string check | `agent/graph.py:80-92` | A non-empty reply passes verification even when no action was verified. |
| 3 | Tool errors can become success | `api/streaming.py:301-307` | Raw tool error text is promoted to the reply, satisfying gap 2. |
| 4 | No shared execution state | `agent/graph.py:72-78` discards tool results; `streaming.py:150-184` rebuilds context from SQLite | No "clicked X, expecting Y", no observations, no step index. |
| 5 | Hardcoded plan | `agent/graph.py:60-70` returns `["execute", "verify"]` | Multi-step tasks are not planned; retry replays the whole turn. |
| 6 | Request-local checkpoints | `agent/graph.py:133-144` creates a new `MemorySaver()` per request | Resume is nominal only; no `get_state`/`update_state` anywhere. |
| 7 | No post-action observation | `ui_automation.py:157-170`, `desktop_input.py:370-451` return only "Invoked …" / "Typed N characters" | No confirmation that the UI changed. |
| 8 | Approval friction | `streaming.py:246` blocks per sensitive call; up to 5 rounds (`streaming.py:39`); `permissions.py:50-70` remembers only `(tool, action_class)` in process memory | Up to five prompts for one task; a single denial blocks that tool/class for the session. |
| 9 | Cancellation leaks | `CancellationRegistry.clear()` never called (`runtime.py:84-97`); six tools ignore `should_cancel`; `ui_automation.py:213` runs in a worker thread | Cancelled IDs accumulate; some tools cannot be stopped mid-action. |
| 10 | Step events invisible | `ChatPanel.tsx:168-247` ignores `task-step`; `ActivityCenter.tsx:20-59` polls | The user cannot see live progress where they are working. |
| 11 | Contract drift | `packages/contracts/src/index.ts:55-68` types only `interval|once` / `notify|prompt`; backend supports `cron|file|app` / `os_notify|tool` | The modified `AutomationPanel.tsx` uses local type workarounds. |
| 12 | Mobile approvals dropped | `app.py:523-558` collects only `delta` frames for mobile tasks | A sensitive tool from a mobile task hangs until timeout. |
| 13 | Non-idempotent retries | `graph.py:94-117` and `engine.py:242-274` re-run whole actions | Side-effecting tools can execute twice (launch, send, create event). |
| 14 | `/chat` is a parallel stub | `app.py:824-845` calls the provider directly: no tools, graph, approval, or system prompt | Operator requests sent there silently lose all safety. |

---

## 3. Target architecture

### 3.1 One execution context per task

```python
@dataclass
class ExecutionContext:
    task_id: str
    goal: str
    steps: list[StepRecord]           # persisted via storage/tasks.py
    observations: list[str]           # UIA reads, window state, screenshots
    expected_states: dict[str, str]   # "after this step, X should be true"
    approval_grants: list[Grant]      # scoped, expiring, revocable
    idempotency_keys: set[str]        # prevent double side effects on retry
    cancelled: bool
```

This lives for the whole task, not one tool call. It is persisted with the task,
so it can be inspected, cancelled, and eventually resumed.

### 3.2 The step loop

```
prepare (permission + risk)
  → emit task-step(started)
  → execute (cancel-aware)
  → observe (re-read UIA / screenshot / file state)
  → verify expected state
  → emit task-step(done | failed | needs_approval)
  → decide: continue / retry step / ask user / abort
```

This is the **sense → act → sense** loop. It is what turns a set of tools into an
operator. Retry happens at the **step** level, not the whole turn.

### 3.3 Tool layering (keep what is already built)

1. `ui_automation` — element-based, primary. Use Invoke/Value patterns.
2. `pyautogui_fallback` — **image location only**, when UIA cannot see the target.
   Returns coordinates; it never clicks or types.
3. `desktop_input` — the only click/type path; approval-gated, cancel-aware,
   dangerous-chord blocking, screen-bound checks.
4. `screen_capture` — visual understanding when prose from the accessibility
   tree is not enough.
5. `terminal` / `browser` / `google` — their own domains, same registry gate.

Do not let the model call PyAutoGUI (or any raw coordinate API) to act directly.
That would discard the safety properties already implemented.

### 3.4 Approval scopes

Keep three choices in the approval card:

| Scope | Behaviour |
|---|---|
| Once | Applies to this call only. |
| For this task | A `TaskGrant` keyed by `(tool, action_class, resource_pattern, expires_at)`; expires when the task ends or after a configured TTL; revocable from the UI. |
| Always | Persisted, narrowest resource pattern possible. |

`delete`, `send`, `share`, and `admin` remain **always approve** (AGENTS.md §20).
A denial must not permanently block a tool/class for the whole session — it
should affect only the current call or task.

---

## 4. Implementation slices

Each slice is a thin vertical change with a test. Do not start the next slice
until the previous one passes.

### Slice 0 — Make success honest ✅

**Files:** `apps/agent/src/personal_agent/api/streaming.py:301-307`,
`apps/agent/src/personal_agent/agent/graph.py:80-92`.

- Stop promoting raw tool output/error into the assistant reply.
- `verify_node` must consult step results and observations, not just `reply.strip()`.

**Acceptance:** a tool failure leaves the task `failed`; no test can produce
`completed` from a failed tool call.

### Slice 1 — Close the automation permission bypass ✅

**Files:** `apps/agent/src/personal_agent/automation/engine.py:65-97`,
`apps/agent/src/personal_agent/api/app.py:523-558`.

- Wrap `run_tool_action` with `registry.prepare(name, json.dumps(args))` and
  `registry.finish(...)`, using the same `ApprovalBroker` as chat.
- Forward automation approval requests to desktop and mobile.

**Acceptance:** a scheduled `sensitive` tool call emits `approval-request` and
does not execute until resolved; an audit row is written.

**Constraint:** extend the user's uncommitted automation work; do not replace it.

### Slice 2 — Real execution state and persisted steps ✅

**Files:** `agent/graph.py:21-35`, `agent/graph.py:60-70`,
`storage/tasks.py:39-123`.

- Add `context`/`steps`/`observations` to `AgentState`.
- Replace the hardcoded plan with a validated step list.
- Use real persisted step IDs, not the negative pseudo-IDs at `graph.py:49`.

**Acceptance:** a two-step task produces two persisted steps with statuses.

### Slice 3 — Post-action verification ✅

**Files:** `tools/ui_automation.py:157-170`, `tools/desktop_input.py:370-451`,
`api/streaming.py:224-299`.

- After `click`/`set_value`, re-read the element (ValuePattern value, existence
  of an expected element, window title change) and include it in `ToolResult`.
- After input, optionally re-read UIA state or compare a small screen region.
- Retry the step at most twice with a short backoff; then ask the user with a
  screenshot instead of claiming success.

**Acceptance:** a simulated silent failure of `set_value` results in `failed`
after retries, never `completed`.

### Slice 4 — Approval scopes and cancellation cleanup ✅

**Files:** `security/permissions.py:24-70`, `tools/registry.py:59-86`,
`runtime.py:84-97`, plus the approval card in
`apps/desktop/src/features/chat/ChatPanel.tsx`.

- Add `TaskGrant`; persist it; revoke on task completion/cancel.
- Call `CancellationRegistry.clear()` on task finish/cancel.
- Add `should_cancel` to tools that currently ignore it, or mark them as
  non-interruptible in the activity UI.

**Acceptance:** one task grant covers three sensitive calls and expires with the
task; a cancelled task no longer appears in the cancellation set.

### Slice 5 — Visibility streaming ✅

**Files:** `ChatPanel.tsx:168-247`, `ActivityCenter.tsx:20-59`,
`packages/contracts/src/index.ts:55-68`.

- Handle `task-step` and `memory-saved` frames in chat as a compact progress strip.
- Switch Activity Center from polling to SSE.
- Align shared contracts with the backend's expanded trigger/action kinds,
  then remove the local type workarounds in `AutomationPanel.tsx`.

**Acceptance:** a step appears in chat within one second of execution; the same
step appears in Activity Center without a polling delay.

### Slice 6 — Resume and idempotency ✅

**Files:** `agent/graph.py:133-144`, `storage/database.py`, `api/app.py`.

- Replace per-request `MemorySaver()` with a SQLite checkpointer keyed by `task_id`.
- Add idempotency keys to side-effecting tools.
- Add `resume_task` endpoint and a Resume button.

**Acceptance:** kill the process mid-task, restart, resume → execution continues
from the last completed step and side effects are not duplicated.

---

## 5. Minimum viable seamless version

Slices **0–3 + 5**. That delivers honest status, real steps, verified actions,
and live visibility — the parts a user actually feels. Slices 4 and 6 can follow
once the loop is trustworthy and observable.

---

## 6. Explicit non-goals

- No fully autonomous mode that removes approvals (AGENTS.md §20).
- No coordinate-first automation; UIA first, image location second, hardened
  `desktop_input` for the actual input.
- No new agent framework; enrich the existing LangGraph state.

---

## 7. Hardening pass (2026-11-28)

After live use, three problems remained: plan steps stayed `pending`, identical
tool calls on retry failed instead of replaying, and desktop input frequently
landed in the wrong window or dropped characters.

- **Plan reaches the model.** `derive_plan()` splits the request into ordered
  steps, `graph.py` passes the plan into the model's system prompt, and step rows
  are moved `pending → running → succeeded/failed` in place (real `stepId`s).
- **Safe retries.** `IdempotencyGuard` now remembers successful results and
  replays them; failures are released so a retry can actually run.
- **Reliable input.** `desktop_input` focuses the target window using the
  attach-to-foreground-thread technique, paces click/key/wheel events, emits
  UTF-16 code units (emoji included), and accepts a `window` argument.
  `ui_automation.set_text` verifies through ValuePattern and falls back to
  focused typing for Electron/Chromium fields.
- **WhatsApp without browser conflicts.** `send_whatsapp_message` uses a
  dedicated automation profile and a reusable session, so an existing Chrome
  window is never blocked. The first run opens a visible window for one QR scan.
- **Clearer approvals.** Approval cards explain what will happen, which app is
  involved, the risk, and what Once/Task/Always mean.

**Verification:** `pytest -q` (178 tests), Ruff, `tsc --noEmit`, ESLint, a live
seamless `/chat/stream` run showing step transitions and tool verification, and
scratch-window probes that confirmed focused ASCII/Unicode typing and clicks.
- No replacing in-progress user work in `automation/engine.py`, `automation/store.py`,
  `runtime.py`, or `AutomationPanel.tsx`. Extend through the registry.
- No fake "done" states to make the UI look calm.

---

## 7. Known risks

| Risk | Mitigation |
|---|---|
| Post-action verification can be flaky on custom-drawn UI | Fall back to screenshot + image comparison via `pyautogui_fallback`; ask the user rather than guessing. |
| Task-scoped approval grants could be too broad | Bind to resource patterns, short TTL, and revocation; never include `delete/send/share/admin`. |
| SQLite checkpointer could grow without bound | Prune checkpoints with completed tasks; keep only the last N per conversation. |
| Contract changes may break the desktop build | Run `typecheck` and `build` in the same slice as the contract change. |
| Mobile approval path has no waiting future for some tasks | Extend `ApprovalBroker` to support remote approval before enabling sensitive mobile tools. |

---

## 8. Verification log

| Date | Check | Result |
|---|---|---|
| 2026-11-27 | PyAutoGUI fallback installed and tested (`test_pyautogui_fallback.py`) | 7 passed; full agent suite 163 passed; `ruff` clean; `uv pip check` clean |
| 2026-11-27 | End-to-end execution path audited | Gaps listed in §2.2; no code changed as part of this design |
| 2026-11-27 | `pytest tests\test_graph.py -q` | 6 passed — failed tools never verify; two planned steps persisted with real ids |
| 2026-11-27 | `pytest tests\test_ui_automation.py -q` | 4 passed (full suite: 170 passed) — silent `set_value` failure fails after 3 retries |
| 2026-11-27 | `pytest tests\test_seamless_slices.py -q` | 4 passed — scheduled tool approval+audit, task grants, cancellation cleanup, checkpoint/resume |
| 2026-11-27 | `npm run typecheck` / `lint` / `cargo check` | pass — ChatPanel step strip, scope buttons, Resume button, backend commands |
| 2026-11-27 | Live `POST /chat/stream` with `seamless:true`, `plan_steps:[Prepare,Reply]` | SSE emitted real persisted step ids 534–540, `task-finished: succeeded`, reply `Hello! How can I help you today?` |
| 2026-11-28 | `pytest -q` + `ruff check src tests` after desktop-control repair | 192 passed; Ruff clean |
| 2026-11-28 | Live `/chat/stream`: app catalogue, launch, UI type + verified readback | `list_installed_apps` found WhatsApp; Notepad `set_text` verified; task `succeeded` with no stale replay |
| 2026-11-28 | Live WhatsApp reply | typed `Hey! Just saw this - what's up?` into Ayshi Rahman's chat, pressed Enter, verified in the conversation (6:51 pm, double-check marks) |
| 2026-11-29 | `pytest -q` + `ruff check src tests` after STA refactor | 197 passed; Ruff clean |
| 2026-11-29 | Live `/chat/stream` STA check | Notepad launched, `set_text` verified by readback (`STA engine works`), task `succeeded` |
| 2026-11-30 | `pytest -q`, Ruff, `npm run typecheck`, `npm run lint`, `cargo check` | 202 passed; all checks clean |
| 2026-11-30 | Live hard UI test (direct primitives, WhatsApp) | search → open `Keerthana Entrans` → read last message → draft typed and cleared, nothing sent |
| 2026-11-30 | Live fast-mode turn | `screen_capture` capped at 2 calls; 79s vs 114s for the same task before the cap |
| 2026-11-30 | `pytest -q` after MEM-0 | 209 passed; full suite back to ~51s after removing per-call index DDL |
| 2026-11-30 | `pytest -q` after MEM-1 | 211 passed; legacy-row migration, idempotence, and FTS-failure fallback covered |
| 2026-11-30 | `pytest -q` after MEM-2 | 218 passed; Manage proposals, caps, approval chain and weight settling covered |
| 2026-11-30 | MEM-3 checks + live bridge | 219 tests, Ruff, typecheck, lint, cargo check pass; `/memories/manage/sleep` and proposals verified live |
| 2026-11-30 | MCP-1 checks + live bridge | 224 tests, Ruff, typecheck, lint, cargo check pass; remote server token absent from API responses and SQLite |
| 2026-11-30 | MCP-2 checks + live bridge | 227 tests, Ruff, typecheck, lint, cargo check pass; live tool PATCH changed permission to `delete`, invalid level rejected |
| 2026-11-30 | MCP-3 checks + live bridge | 231 tests, Ruff, typecheck, lint, cargo check pass; `/mcp/health` and active check of an unreachable server verified |
| 2026-11-30 | MCP-4 checks + live bridge | 234 tests, Ruff, typecheck, lint, cargo check pass; OAuth-capable server recorded, discovery failure returned a clear 400 |
| 2026-11-30 | UX + Phase 7 foundation | 236 tests, Ruff, typecheck, lint, cargo check pass; live local/cloud switch and companion settings verified |
| 2026-11-30 | Local vision catalog fix | 238 tests pass; live `/models/catalog` shows six vision models with valid Ollama tags |
| 2026-11-30 | Animated companion presence | 238 tests, Ruff, typecheck, lint, cargo check pass; live settings expose `presenceEnabled` and `sass` |
| 2026-11-30 | Ollama download repair | Live pull of `moondream:1.8b` succeeds via `/api/pull` at the server root; catalog marks it installed; model answers a chat completion; 241 tests pass |
| 2026-11-30 | Companion designs and bubbles | Four SVG presets and three bubble modes visually checked in a real browser harness (approval, question, error/done faces); live settings round-trip `presencePreset`; 242 tests pass |
| 2026-11-30 | Blob shape and slow blink | Blob restored to a rounded square and all four presets re-checked in the browser; idle blink stretched to a 6.4s gradual droop with a 0.14s eye stagger |
| 2026-11-30 | Mouths removed | All four presets re-checked in the browser harness with no mouth paths; cat keeps only its nose |
| 2026-11-30 | Local mode model routing | Live `/chat/stream` with local enabled streamed a verified reply from `llama3.2:latest`; cloud routing id no longer reaches Ollama; installed-tag dropdowns added; 246 tests pass |
| 2026-11-30 | Colibri tooling + download progress | Hardware list run without downloading; live pull job reported `pulling manifest` → 100%; progress bar visually checked in browser (mocked status, no download); 249 tests pass |
| 2026-11-30 | Hybrid routing + download queue | Live hybrid turn emitted `runtime-selected` then `runtime-fallback` and streamed a cloud reply after local failed; second pull observed in `queued` state; 253 tests pass |
| 2026-12-01 | Hard stress pass | 253 tests + Ruff/typecheck/lint/cargo check clean; live: 3 concurrent pulls (running/queued/queued → all done), hybrid selected local, forced local failure emitted `runtime-fallback` and still completed; settings restored |
| 2026-12-01 | Deep stress pass | Live: 10 concurrent pulls (1 running / 9 queued → all 10 done), 4 concurrent chat streams all completed with zero errors, 24 concurrent settings PUTs all 200, health 200 before and after, settings restored |
| 2026-12-01 | Visual overlays adopted | 261 tests pass; live Notepad list/click/set_value with UI_OVERLAY=1 completed without drawing errors |
| 2026-12-01 | Auto-verification after writes | 261 tests pass; live Notepad set → readback `label-trial`; stale label refused |
| 2026-12-01 | Labelled UI snapshots adopted | 255 tests pass; live Notepad: `[2] DocumentControl 'Text editor'` read → set → re-read by label; stale label refused |
| 2026-12-01 | COM security adopted | `CoInitializeSecurity` on the STA thread; live out-of-proc WMI query returned `Microsoft Windows 11 Home`; 257 tests pass |
| 2026-12-01 | User autonomy rules added | Open Dot-style rules persisted via `/settings/autonomy-rules`, applied in the registry before approval; 261 tests pass |
| 2026-12-01 | Plan-and-apply adopted | Live: one approval for a 2-step plan, `approval-resolved: true`, task succeeded; 261 tests pass |
| 2026-12-01 | Files, honest verify, cloud fix | Added `file_operations` / `list_directory`; action turns with no tool now fail instead of "Verified"; cloud mode no longer rewritten to local. Live seamless run: one approval, folder + file created in Downloads with the requested text, cleaned up |
| 2026-12-02 | Approval noise reduction + stale model fix | scope=task grants the tool for the task (hard floor intact); live re-check halved approvals to 1 for a 4-call job; default model was nonexistent `reflection/beam-free`, now `kilo-auto/free`, saved stale ids repaired; 310 tests pass |
| 2026-12-02 | Kill switch + tamper-evident audit | Live: paused turn ran no tool and created nothing; resume restored; audit chain 409 verified; forged row in SQLite detected at id, restore re-verified; 304 tests pass |
| 2026-12-04 | Honest daily briefing | `POST /companion/briefing` uses only real calendar/task/memory facts, one no-tool turn, raw-facts fallback when the model is down, per-day dedupe, never while paused; 323 tests pass |
| 2026-12-04 | Prompt improver + panel | Live `/prompt-improver/questions` and `/improve`; live browser flow: question → free-form answer → editable rewrite → Copy shows "Copied"; `preserved` filtered to the user's words, dropped answers appended verbatim, no invented methods; 335 tests pass, Ruff/typecheck/lint/cargo check clean |
| 2026-12-04 | Generated capability manifest | System prompt now appends the live tool list (name, action class, trimmed marker) and the models for conversation/planning/coding, vision, STT and TTS. Live cloud-model answer reproduced the manifest exactly, including `screen_capture` vision model and `faster-whisper`/`windows-sapi`; 345 tests pass, Ruff clean |
| 2026-12-08 | Model reasoning support | Provider parses `reasoning`/`reasoning_content` deltas and sends `reasoning:{effort}` (cloud only, per-workload settings, default medium/conversation); reasoning streams live into a collapsed chat block, capped 12k chars, never persisted. Live: isolated `/chat/stream` emitted 102 reasoning events with `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`; browser preview screenshot shows "REASONING · THINKING…" streaming; user settings restored after the test; 350 tests pass, Ruff/typecheck/lint/cargo check clean |
| 2026-12-08 | Cowork-lite Job Runner | Durable jobs (migration 017): plan → one approval (workspace-scoped write/execute grants, hard floor still broker-waits) → multi-round verified steps persisted per transition, budgets, pause/resume/cancel, restart recovery, Markdown report; templates + automation `action_kind:"job"`; Jobs panel. Live isolated run: 2-step job wrote `hello.txt` with exact content and produced its report (first run caught a real single-round-step bug, fixed + regression test); browser panel screenshot verified; 358 tests pass, Ruff/typecheck/lint/cargo check clean |
| 2026-12-09 | Golden Jobs harness | `scripts/golden_jobs.py` runs 5 artifact-verified jobs on an isolated agent (`--only`/`--local` reruns merge results). Live free-gateway run: 3/5 passed all checks (write/verify, organize, project pack); summarize+CSV blocked by `PROMOTION_MODEL_LIMIT_REACHED` 429 across all free models probed — recorded honestly, rerun pending quota. Fixes proven by the run: provider 429 backoff 2/4/8/16/16s over 6 attempts (+15s job-step cooldown), atomic planner steps (write separate from read), and a step completion gate (successful tool required; write-class steps need a write/execute success) after local qwen2.5:1.5b runs falsely `succeeded` writing nothing — gate-verified local reruns now pause those steps honestly, and the 1.5B executor remains unproven on retry tool use. Evidence: `docs/golden-jobs/2026-12-09.{json,md}` |

Update this table every time a slice lands. A row should name the command run and
the exact result — never just "done".

---

## 9. Desktop control repair (2026-11-28)

Live use exposed that the agent could launch apps but could not reliably see or
drive their UI. Each root cause was reproduced with a scratch probe before a fix
was written.

| Symptom | Root cause | Fix |
|---|---|---|
| Every `ui_automation list` said "no visible elements" | `uiautomation.Rect` exposes `width()`/`height()` as **methods**; reading `rect.width` returned a bound method, so `_is_hidden()` treated every control as zero-sized | `rect_bounds()` derives size from `left/top/right/bottom`; zero-sized containers are traversed but never matched |
| UIA tree intermittently empty | COM was not initialised on the `asyncio.to_thread` worker, so `UIAutomationCore` silently loaded nothing | Each call now runs inside `pythoncom.CoInitialize()`/`CoUninitialize()` |
| `click Edit` clicked "Text editor" | substring-only name matching | exact → prefix → whole word → substring ranking in `_collect()` |
| Window vanished after typing | editors put document text in the title ("Untitled - Notepad" → "*draft - Notepad") | `windows.resolve_window()` remembers HWND + PID and follows title changes; minimised/phantom windows lose to on-screen ones |
| `set_text` reported false failure | Windows rewrites `\n` to `\r` in ValuePattern | `_same_text()` normalises line endings before comparison |
| Store apps (WhatsApp etc.) denied as "outside allowed scope" | hardcoded allowlist + narrow registry lookup | installed-app catalog from `Get-StartApps` + Start Menu shortcuts, with `list_installed_apps`; UWP apps launch via `shell:AppsFolder` |
| Repeated verification reads returned stale text | idempotency replay applied to read actions | `Tool.is_mutating()` hook; reads always re-execute |
| A failed optional screenshot failed the whole task | sticky `tool_failed` boolean | failure is now "last tool failed" or "unresolved action failure"; a later successful action clears it |
| `screen_capture(window=...)` raised `OverflowError` | `PrintWindow`/`GetWindowDC` had no ctypes argtypes, truncating 64-bit HDCs | declarative `_set_argtypes()` for every GDI/Win32 call used |
| Vision returned the literal text `None` | reasoning models can consume the whole token budget and return null content | retry with a shorter prompt and a larger budget; clear error if still empty |

**Verification:** 192 agent tests pass; Ruff clean. Live `/chat/stream` runs
confirmed: `list_installed_apps` finds WhatsApp, `launch_application` opens it
and returns its real window title, `ui_automation.set_text` verifies by readback,
window title drift is survived, and a failed screenshot no longer fails a
verified task. A real WhatsApp reply to Ayshi Rahman was typed, sent, and
confirmed visible in the conversation (6:51 pm, double-check marks).
