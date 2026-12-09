# Changelog

All notable changes are recorded here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added (Golden Jobs reliability harness, 2026-12-09)

- `scripts/golden_jobs.py`: five representative jobs (write+read-back,
  organize files, project pack, summarize notes, CSV report) run end-to-end
  against an isolated agent. A job passes only when the Job Runner reports
  `succeeded`, its Markdown report exists, and deterministic file/content
  checks pass — model claims never count. Supports `--only` reruns (results
  merge, history kept) and `--local` offline runs on Ollama/LM Studio.
  Results: `docs/golden-jobs/2026-12-09.json` (+ `.md` summary).
- First live run (free gateway): **3 of 5 passed** with strict artifact
  checks (write/verify, organize, project pack). The other two were blocked
  by gateway quota (`PROMOTION_MODEL_LIMIT_REACHED`, 429 across every free
  model probed) — an external limit, recorded honestly — not step logic.
  Offline reruns of those two on local `qwen2.5:1.5b` additionally exposed
  false step success (prose “done”, no file written), which the completion
  gate below now pauses honestly; the 1.5B model still did not reliably
  call tools on retry, so local execution of those jobs remains unproven.
- Fixes the run exposed, all regression-tested:
  - Provider 429 backoff: 6 attempts with 2s/4s/8s/16s/16s waits (was
    0.5s/1s/2s, exhausted before free-router windows reset); job steps also
    cool down 15s before retrying a rate-limited attempt.
  - Planner now prefers fewer, atomic steps: discovery+reading combined,
    writing/creating/moving kept as its own tool-verifiable step.
  - **Step completion gate:** a step no longer succeeds on prose alone. It
    needs a successful tool call this step, and write/create/move-class
    steps need a successful write/execute tool. Local-model runs had
    reported `succeeded` while writing nothing; those now pause honestly.
- Judge/merge/retry logic covered by `tests/test_golden_jobs.py`; full suite
  and live evidence in `docs/golden-jobs/2026-12-09.md`.

### Added (one-click model switcher, 2026-12-08)

- Top bar now shows the current access mode + chat model (e.g.
  “Cloud · kilo-auto/free”). One click opens a popover to switch
  Cloud/Hybrid/Local, the conversation model, and reasoning effort — applied
  immediately, no Settings → dropdown → Save round-trip. Full per-workload
  routing remains under “All model settings →”.
- Fixed Settings: clicking Hybrid no longer silently sets every workload to
  Local; existing per-workload choices are preserved.
- Verified in browser preview (screenshot): button label, popover, pressed
  Access state, model/reasoning selects. Typecheck/lint clean.

### Fixed (misleading local-model error, 2026-12-08)

- A persisted Local mode pointing at a dead LM Studio endpoint (`:8000`)
  failed with “check Ollama”, sending the user to the wrong server. The
  local-provider error now names the actual endpoint and tells the user to
  start that server (Settings → Local models) or switch Access to
  Cloud/Hybrid there if local was not intended. (The reporter's settings
  were switched back to Cloud and verified live; no routing code changed.)

### Added (Cowork-lite Job Runner, 2026-12-08)

- Direction and rationale recorded in `docs/ideas/cowork-lite-job-runner.md`:
  v1 is one user, money is the scarce resource, success = long jobs finish.
  Not a Cowork clone — the same job loop for $0/month on the user's own
  folders, with deterministic code owning reliability.
- Durable jobs (`jobs` table, migration 017): goal → model plan (capped by
  max_steps) → one approval → step execution through the normal registry
  gate → verified Markdown report in the workspace. Every step transition is
  persisted before the next step starts; jobs left running by a restart are
  recovered to `paused` and resume at the first unfinished step.
- Each step is a mini tool loop (up to 6 rounds, one retry): a step only
  succeeds when the model stops calling tools, with per-round failures fed
  back as tool messages so the model can recover inside the step.
- Plan approval grants write/execute tools scoped to the job workspace for
  the deadline. The hard floor is untouched: delete/send/share/admin still
  wait on the approval broker (`needs_approval`) until the user decides.
- Budgets enforced: max steps and a wall-clock deadline; pause/resume/cancel
  endpoints; templates (morning briefing, inbox triage drafts-only, evening
  review) runnable from the panel or as automation `action_kind: "job"`.
- Desktop Jobs panel (Plan group): create/plan, template buttons, per-job
  steps/status/detail/report, approve/pause/resume/cancel, live refresh.
- Live-verified against the free gateway: a two-step job wrote `hello.txt`
  with exact content, read it back, and produced its report (the first live
  run caught and fixed a single-round step bug — see the regression test).
  358 tests pass; ruff/typecheck/lint/`cargo check` clean.

### Added (model reasoning support, 2026-12-08)

- Reasoning-capable cloud models can now be asked to think before answering and
  their reasoning streams live into chat. The provider parses `reasoning` and
  `reasoning_content` deltas (`StreamChunk.reasoning`) and, when configured,
  sends the gateway's OpenRouter-style `reasoning: {effort}` hint. Local
  endpoints never receive the hint.
- New per-workload settings in Model routing: effort (`off`/`low`/`medium`/
  `high`, default `medium`) and which workloads request it (default:
  conversation only). Values are normalized on save and read; unknown efforts
  become `off`.
- Chat shows reasoning in a collapsed "Reasoning" block above the reply while
  it streams. Reasoning is live-only by design: it is capped at 12,000 chars
  per turn, never persisted, never shown in history/reload, and never written
  into the assistant message.
- The generated capability manifest now states the reasoning effort/workloads
  in force, so "what models/settings do you use" answers stay truthful.
- Verified live against the gateway's free reasoning model
  (`nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`): `/chat/stream`
  emitted 102 reasoning events; browser preview showed the "Reasoning ·
  thinking…" block streaming before the reply. 350 tests pass;
  ruff/typecheck/lint/`cargo check` clean. Some models emit no reasoning text
  even when asked — that remains model-dependent.

### Changed (system prompt is generated from the live install, 2026-12-04)

- The hand-written "Your toolbox" list is gone. Every turn now appends a
  capability manifest built from the live tool registry: each enabled tool with
  its permission class and one-line description (including MCP tools), marking
  any tool trimmed from this request's schema. Remote claims like "convert
  documents" or "download files" that no tool implemented can no longer drift
  back into the prompt.
- The same manifest states the models actually in force: conversation,
  planning and coding per runtime, the `screen_capture` vision model, STT
  (faster-whisper, installed or not), TTS engine (Piper or Windows SAPI), the
  local endpoint, and whether paid models are allowed. Local vision is labelled
  as configured-but-unwired because `screen_capture` always uses the gateway.
- New "Eligibility and approvals" section states the action-class rules in the
  prompt itself: read runs, write/execute may ask, and delete/send/share/admin
  always ask with no grant or rule able to waive it.
- `tests/test_capabilities.py` covers class labels, trimmed markers, the
  no-tools case, and the models/speech lines.
- The per-request tool cap rose from 24 to 40 so the whole built-in catalogue
  (~30 tools) reaches the model; trimming now only engages with large MCP
  catalogues, and the manifest still names anything that was trimmed.

### Added (prompt improver, 2026-12-04)

- `POST /prompt-improver/questions` and `POST /prompt-improver/improve`: two
  no-tool model turns. Questions are optional and skippable, carry up to four
  *suggested* answers (never facts about the user), and always allow free-form
  text. The rewrite keeps the original text, lists assumptions, uses
  `[FILL IN: …]` for unknowns, and falls back to the unchanged original when
  the model cannot be reached. `questionId` now round-trips with answers.
- Deterministic fidelity guards, not just prompt advice: `preserved` entries
  are kept only when they occur verbatim in the user's own words, and any
  answer the rewrite dropped is appended verbatim under "Requirements from
  your answers". The prompt also forbids inventing methods the user did not
  ask for (e.g. turning "clean my downloads" into "delete files").
- Desktop "Prompt improver" panel: paste → optional questions (suggested
  chips, free-form, skip) → editable improved prompt with Copy, plus
  changed/kept/assumptions/open lists and the original always visible.
- Copy uses `tauri-plugin-clipboard-manager` (declared
  `clipboard-manager:allow-write-text`) with web fallbacks. Live in the browser
  preview: a real click flips the button to "Copied"; the Tauri plugin path is
  compiled but needs a manual click in the desktop window.
- Verified: live `/prompt-improver/*` calls, live panel flow in the browser,
  335 tests pass, `ruff`/typecheck/lint/`cargo check` clean.

### Fixed (cloud mode was silently rewritten to local, 2026-12-01)

- Root cause of "I ask it to do something and it tells me to do it myself": while
  the local runtime stayed enabled, saving `mode: "cloud"` was normalised straight
  back to `"local"`, so every request ran on the small local model even after
  switching to Cloud in Settings. An explicit cloud choice now wins.
- Honest completion: a turn that looks like an action request but runs no tool is
  no longer reported as `succeeded`. The graph retries once and then fails with
  "I did not run any tool, so nothing changed on your PC" instead of marking the
  plan steps "Verified" on the strength of a chat reply.

### Verified (end to end, 2026-12-01)

- Real `/chat/stream` run in cloud mode with `seamless: true`: one approval for
  `file_operations`, folder and file created in Downloads with the requested
  text, task `succeeded`; the test folder was removed afterwards.
- Second live run with the repeat guard and rule 9 in place: 8 tool calls instead
  of 16, no duplicate calls, folder and file verified by read-back, task
  `succeeded`. The model chose `run_terminal` over the file tools and asked for
  approval on each command — correct but noisier than needed.

### Added (personas / toolset bundles, 2026-12-02)

- `PersonaBundle`: a named persona + toolset bundle. `personality` holds
  overrides for any Personality field (applied only when no explicit personality
  is passed); `enabled_tools` is a tool allowlist that filters what the model is
  offered — and a bundle naming only unknown tools offers NO tools, it never
  widens back. Applying a bundle never changes permissions, scope, approvals,
  autonomy rules or pause. Persisted + activated via `/settings/personas`
  (PUT list) and `/settings/persona/active` (POST `{personaId}` / null); unknown
  ids are rejected (422) and clearing a removed active id is automatic. UI not
  added yet; backend + streaming are tested.
- `GET/PUT /settings/personas`, `GET/POST /settings/persona/active`.

### Added (Phase 7 companion check-ins, 2026-12-02)

- `CompanionSettings.checkins_enabled` etc. now have an engine. `companion.py`
  starts with the app, ticks every 30s, and when check-ins are on and due
  (`checkin_minutes`, 15..1440) makes ONE model turn with NO tools, stores a
  `checkin` notification, optionally shows a desktop toast
  (`proactive_notifications`), uses `checkin_prompt`, never fires while the
  agent is paused, marks time before calling the model so a failing provider
  can't hot-loop, and reports honestly if the model can't be reached. Chat and
  all tool execution are unaffected; nothing on the PC is changed by a check-in.

### Changed (fewer approvals and a working default model, 2026-12-02)

- **Approval scope "For this task" now means the whole task.** Approving once
  grants that tool for any later call in the same task instead of re-asking for
  every distinct argument set (a 4-call job used to prompt 5 times). Scope roots
  still apply, and the hard floor is unchanged: delete/send/share/admin and
  destructive/admin risk always ask. Plan approval grants every planned step's
  tool for the task. Live re-check: one approval, 4 calls, read-back verified.
- **The default model id was a model that does not exist.** `reflection/beam-free`
  (checked against the live gateway catalog) is replaced by `kilo-auto/free`, and
  any already-saved `reflection/beam-free` / `reflection/beam` conversation,
  planning or coding id is repaired to `kilo-auto/free` on read. The repo's own
  comment said to prefer the router; individual ids churn.
- Approval-noise reduction (per-command `run_terminal` grants) is now the
  implementation of scope=task; next queued items are personas/toolset bundles
  and Phase 7 check-ins.

### Added (global kill switch and tamper-evident audit log, 2026-12-02)

- **Pause agent** (`POST /agent/control {paused}` / `GET /agent/control`, or the
  header button in the app). Pausing blocks every tool at the registry's single
  enforcement point — chat turns, scheduled automations and mobile tasks alike —
  cancels tasks in flight, rejects pending approvals, and persists across
  restarts. Chat itself keeps working so the companion can explain; tools refuse
  with "The agent is paused…". The turn then fails honestly instead of claiming
  nothing happened or that the model is at fault. A pause flipped while an
  approval is on screen still cannot let the call run.
- **Tamper-evident audit log.** Every `audit_log` row stores `prev_hash` +
  `entry_hash` (SHA-256 over its own fields and the previous row's hash);
  appends are serialized (`BEGIN IMMEDIATE`). `GET /audit/verify` recomputes the
  whole chain and reports the first broken id. Migration `016_audit_chain`
  backfills hashes for existing rows; `initialize` re-chains any row missing a
  hash. Verified live: forging a row in SQLite is reported (`brokenId`, "was
  modified after it was written"), restoring the file verifies again.
- Pause/resume themselves are audited (`agent/admin/paused|resumed`).

### Added (real filesystem capability, 2026-12-01)

- The agent could search and read files but not create, rename, move, copy,
  delete or archive them, so file requests ended with the model telling the user
  to do it by hand. Added `list_directory` (read) and `file_operations`
  (create_folder, write, append, copy, move, rename, delete, compress, extract)
  inside the configured roots. Writes use the normal write approval, deletes are
  classed destructive and always ask, and an allowed root itself cannot be
  deleted. Approvals are scoped per folder so a multi-file job prompts once.
- Deleted files are gone for good — the recycle bin is not wired yet.
- The turn now lists the allowed file roots in the system prompt, so the model
  stops inventing a folder. Live cloud run (`scaledown/toolcall:free`) answered
  the "create a folder in Downloads" task with
  `file_operations({"action":"create_folder","path":"C:\\Users\\Raven\\Downloads\\agent-live-check"})`.

### Changed (general, capability-driven prompt, 2026-12-01)

- The system prompt was a Notepad/WhatsApp/Spotify script, which anchored the
  model on a few demo apps. It is now categorical (web, desktop apps, files,
  shell, system, calendar, MCP) and states the gap rule: if no tool fits, name
  the missing capability instead of handing the task back.
- A direct action request now gets an `ACTION REQUIRED` directive for that turn.
  If the model still replies with advice, the advice is not shown: it is dropped
  and the model is nudged once to call the tool (`Act instead of advising`).
  "how do I..." questions are untouched.
- Tool routing keeps at least one tool per capability family (web, apps, UI,
  files, shell, system, calendar, mail, drive, messaging, MCP) when the catalogue
  is trimmed, so large MCP installs cannot hide a whole ability.

### Fixed (repeat-call loop and unrequested actions, 2026-12-01)

- Live run showed a weak free model calling the same successful tool with the
  same arguments ten times and also compressing a folder nobody asked it to
  touch. The turn now skips an identical call that already succeeded, tells the
  model once not to repeat it, and stops with an honest "I stopped because the
  model kept repeating a step" note after two skips (`MAX_DUPLICATE_CALLS`).
  Prompt rule 9 states: do only what was asked, no bonus actions.
- `mode` on local-model settings now defaults to "not specified" instead of
  "cloud", so a client that only sends `enabled: true` still means local while
  an explicit `mode: "cloud"` always wins.

### Added (visual overlays, 2026-12-01)

- Borrowed windows-mcp-server's green-focus / orange-click overlays: a
  click-through, top-most outline is drawn on screen during `list`, `read`,
  `wait`, `keys`, `scroll`, `click`, `invoke`, `toggle`, `expand`, `select`,
  `set_value` and `set_text`. Best-effort only, disabled under pytest or with
  `UI_OVERLAY=0`.
- Live Notepad run completed without drawing errors.

### Added (auto-verification after writes, 2026-12-01)

- Mutating UI actions now refresh the labelled snapshot and read the affected
  control back, so `click`, `invoke`, `toggle`, `expand`, `select`, `scroll`
  and `keys` report `Readback: ...` instead of claiming success from the call
  alone. Live Notepad verified: set → readback `label-trial`.

### Added (plan-and-apply, 2026-12-01)

- In seamless mode a multi-tool proposal is adjudicated once up front: a single
  `approval-request` with `tool: "plan"` lists every step, and only runs the
  sequence after approval. Each step is granted task scope, so no second prompt
  appears. A denial skips every step.
- Live verified: one approval for a 2-step plan, `approval-resolved: true`,
  `task-finished: succeeded`.

### Added (user autonomy rules, 2026-12-01)

- Open Dot-style user rules: add/remove rules in Settings → Autonomy rules.
  Each rule targets a tool (`*`, exact name, or prefix ending in `*`) and
  action class, with effect ask / deny / allow and a note.
- Rules run in `tools/registry.py:prepare()` before the built-in permission
  decision. `deny` always wins; rules can never relax the hard floor for
  delete/send/share/admin or destructive/admin risk.
- Persisted via `/settings/autonomy-rules`, exposed through the bridge and
  Tauri, with a Settings UI. 261 tests pass.

### Fixed (COM security, 2026-12-01)

- The desktop engine now calls `CoInitializeSecurity` on the STA thread before
  any COM object is created, using the local Connect/Identify defaults. Failure
  is a recorded note, not a startup error, because security is process-wide and
  may already be set.
- Live verified: WMI `Win32_OperatingSystem.Caption` returned
  `Microsoft Windows 11 Home` through the engine with security status `ok`.
  257 tests pass.

### Added (labelled UI snapshots, 2026-12-01)

- Borrowed the numbered-snapshot pattern from
  `deploymenttheory/windows-mcp-server`: `ui_automation list` now prints
  `[N] Role: 'Name' bounds`, and any action can target `[N]` via a `label`
  argument instead of a name match.
- Labels are stored as role/name descriptors and re-resolved on the current
  tree every action, so a stale label fails with "call 'list' again" rather
  than acting on a dead element. No live UIA objects are cached.
- Verified live on Notepad: listed `[2] DocumentControl 'Text editor'`, read,
  set and re-read by label; stale label refused. 255 tests pass.

### Added (hybrid routing, 2026-11-30)

- **Cloud / Hybrid / Local** switch at the top of Settings. Hybrid picks the
  runtime per workload (chat, planning, coding, vision) with four dropdowns.
- If the selected runtime fails in hybrid mode, the request retries once on the
  other runtime. A `runtime-selected` / `runtime-fallback` event is emitted;
  the Activity Center lists the switch with the reason and the companion says
  it in a bubble.
- Live verified: hybrid chat selected local, local failed on a missing tag,
  fell back to cloud, streamed the reply, and restored the prior mode.

### Fixed (downloads, 2026-11-30)

- Two simultaneous downloads no longer interleave: the second is queued and
  starts automatically when the first finishes. Download buttons stay disabled
  per model, and only the active job owns the progress bar.
- A completed download now selects the model for the matching workload and
  saves it, so "downloaded but not used" no longer happens.
- Model-name resolution no longer invents a tag when Ollama cannot be queried
  during a download; it reports the name you actually selected.

### Added (Colibri tooling and download progress, 2026-11-30)

- Colibri is installed project-locally at `tools/colibri/` (gitignored, source
  unmodified). `scripts\colibri.ps1` exposes `status`, `list`, `start`, `stop`
  and `install-model`; the last one refuses to download without `-Yes`.
- Hardware report recorded in `docs/COLIBRI.md`: 7.24 GB RAM (0.43 GB free at
  measurement), 55 GB disk. Only `inkling2-mini-iq2` (9.1 GB) and
  `inkling2-mini` (18.3 GB) fit, both "tight". **No model was downloaded.**
- Settings → Local models has **Ollama / Colibri** server buttons. The model
  dropdowns read `/api/tags` from Ollama or `/v1/models` from the configured
  OpenAI-compatible endpoint.
- Downloads now run as background jobs with a real progress bar showing
  percentage and transfer speed in Settings. Ollama's `/api/pull` stream feeds
  the job; `POST /models/pull/start` and `GET /models/pull/status/{id}` are
  exposed through the bridge and Tauri.

### Added (companion designs + interactive bubbles, 2026-11-30)

- Four switchable designs — Blob, Cat, Ghost, Robot — drawn as inline SVG with
  named parts. One Framer Motion rig handles breathing, blinking, thinking,
  working, verifying, error (X eyes) and done (happy eyes). All monochrome.
  No mouths are drawn; the faces are eyes only. The Blob is a rounded square
  again — closer to the original look — not a circle. The blink is a slow,
  slightly staggered sleepy droop.
- Settings → Companion → **Design** applies a preset live and persists it.
  **Alt+Shift+O** cycles designs without opening Settings; **Alt+Shift+P**
  still shows/hides the companion.
- The bubble is now interactive: approval requests show the tool and reason
  with **Once / This task / Always / Deny** buttons wired to the real approval
  broker. Question bubbles offer quick replies that send real chat messages.
- After a task finishes or fails, the companion asks a contextual follow-up.
  When idle, it occasionally asks a short question from a tone-aware bank.
  Open approvals are never overwritten by idle chatter.
- Dev-only visual harness at `/?preset=cat&bubble=approval&mood=done` so the
  designs can be inspected in a browser without the Tauri window.

### Fixed (local mode, 2026-11-30)

- Switching to local no longer sends the cloud routing id
  (`reflection/beam-free`) to Ollama. Local mode now always uses the
  per-workload local model, resolving bare names and old UI labels such as
  `Moondream 1.8B mobile` to installed tags (`moondream:1.8b`).
- Local requests get a 600s read timeout for cold model loads, and failures
  name the model and endpoint instead of the misleading "gateway returned".
- Local model fields in Settings are now dropdowns of installed tags, with a
  Refresh button and a clear "(not installed)" marker. No more hand-typed IDs.
- Verified live: with local mode enabled, `/chat/stream` streamed a verified
  local reply from `llama3.2:latest` (no 404).

### Fixed (Ollama downloads never worked, 2026-11-30)

- **Root cause:** the local model endpoint is stored as the OpenAI-compatible
  URL (`http://127.0.0.1:11434/v1`), and the download/list/delete calls were
  appending `/api/...` to it, producing `POST /v1/api/pull` → bare `404`. Every
  model download failed, and the 404 was misreported as "Ollama has no model
  tag '…'".
- Native Ollama calls now strip the `/v1` suffix first, so the library list,
  download, and delete always hit the server root (`/api/tags`, `/api/pull`,
  `/api/delete`).
- 404s are now classified: an empty/non-JSON 404 reports a wrong endpoint and
  names the URL it tried; a JSON manifest error still reports a bad tag.
- Verified live: `POST /models/pull` downloaded `moondream:1.8b` (1.7 GB), the
  catalog marks it installed, and the model answers a chat completion.
- All catalog tags re-checked against the Ollama registry manifest API (`200`
  for every entry), so the list itself is valid.

### Added (animated companion presence, 2026-11-30)

- New frameless, always-on-top `companion` window with a monochrome animated
  presence (breathing/blinking/wobble) and speech bubbles.
- Bubbles react to real agent events: thinking, working, verifying, approval
  requests, errors, completions, memory writes, and direct chat replies.
- "How it talks" setting: neutral, playful, or spicy. Approval bubbles ask
  permission; failures and successes get a playful tease. The bubble renders
  plain text only.
- Toggle in Settings → Companion, or press **Alt+Shift+P**. The input field in
  the companion window lets you talk to the agent directly.

### Fixed (local vision catalog, 2026-11-30)

- `moondream` was not a valid Ollama tag (caused `Ollama returned 404`). Fixed
  to `moondream:1.8b`; bare names now retry with `:latest` and produce an
  actionable error if no tag matches.
- Added small vision models to the library: Qwen3-VL 2B, LLaVA-Phi3 3.8B,
  Qwen2.5-VL 3B, and Gemma 3 4B, all marked mobile-friendly.

### Added (UX + Phase 7 foundation, 2026-11-30)

- Settings now opens with a prominent **Cloud / Local** switch and a plain
  explanation of each mode. The toggle saves immediately and applies to the
  next model call. The buried checkbox in the Local models section now uses the
  same switch.
- Added a **Companion** section: proactive check-in enable/interval/prompt and
  notification preference, persisted locally and exposed through the bridge.
- Phase 7 foundation only: check-in settings are stored but no scheduler sends
  them yet — that is the next slice.

### Added (MCP-4 OAuth, 2026-11-30)

- Remote MCP servers can use OAuth 2.1 PKCE: metadata discovery, dynamic client
  registration, a local loopback redirect, code exchange, and token refresh.
- Client registration and tokens are stored only in the OS credential store;
  SQLite records just the auth mode.
- Added `authMode` to the server contract/UI and OAuth start/finish/cancel
  endpoints. Added migration `015_mcp_auth_mode`.

### Added (MCP-3 intent routing + health, 2026-11-30)

- Tool selection now scores intent phrases and explicit tool names in addition
  to keyword overlap, so requests like "book a meeting" surface calendar tools
  even when the description uses different words.
- Added an active `POST /mcp/servers/{id}/check` reachability check and a
  `GET /mcp/health` monitoring view; the MCP panel shows reachability counts and
  a Check button.

### Added (MCP-2 per-tool permissions, 2026-11-30)

- Discovered MCP tools now carry a permission level (`read`, `write`, `execute`,
  `delete`, `admin`) which drives their action class and risk level instead of
  treating every external tool as generically "sensitive".
- New tools get a conservative inferred level from name/description; users can
  override it in the MCP panel.
- Added migration `014_mcp_tool_permission`; the tool PATCH endpoint accepts
  `permission` as well as `enabled`.

### Added (MCP-1 remote transports, 2026-11-30)

- MCP servers can now use `stdio`, Streamable HTTP, or SSE transports. Remote
  bearer tokens are stored only in the OS credential store; the API reports
  `hasToken` instead of the secret and SQLite never contains it.
- Connection state improved: `lastConnectedAt`, `toolCount`, status, and
  explicit reconnect/disconnect endpoints. Connections remain per-operation.
- MCP panel supports transport/URL/token entry and reconnect/disconnect.
- Added migration `013_mcp_transport`.

### Added (MEM-3 memory UI, 2026-11-30)

- Memory panel now supports reviewed replacement (supersede), running a Manage
  check, and approving or rejecting Manage proposals.
- New bridge endpoints: `POST /memories/{id}/supersede`, `GET
  /memories/proposals`, `POST /memories/manage/sleep`, and proposal
  approve/reject. Mirrored in the TypeScript contract and Tauri commands.

### Added (MEM-2 Manage layer, 2026-11-30)

- Sleep-time Manage pass settles access-log counts into memory weights and
  writes consolidation/expiry **proposals**; it never invalidates truth
  unattended. Only explicit approval applies a proposal, with supersede chains
  preserved and per-sleep caps.
- Retrieval now logs which memories were returned, giving Manage a real signal.

### Added (MEM-1 memory migration + RRF, 2026-11-30)

- One-time migration turns legacy database-only `memories` rows into Markdown
  files (idempotent, provenance-tagged), run at app startup.
- Retrieval now uses reciprocal rank fusion of FTS5 BM25 and embedding cosine
  ranks instead of adding incomparable raw scores, and degrades to semantic-only
  ranking when FTS is unavailable.
- Added a global test fixture so no test writes into the real memory directory.

### Added (MEM-0 memory foundation, 2026-11-30)

- Memory truth now lives in human-readable Markdown files under
  `data/memory/`; the SQLite/FTS5 index and the main `memories` table are
  rebuildable caches. Deleting the index loses no knowledge.
- Single write path (validate → hash-diff → reindex), archive-on-delete,
  supersede chains, expiry, and strict frontmatter validation.
- `save_memory` / `search_memories` and the API contract are unchanged.
- Added `docs/ADR-MEMORY-TRUTH-CACHE.md` recording the decision and invariants.

### Added (fast mode + window reliability, 2026-11-30)

- New `fast` flag on chat requests and a **Fast** toggle in the composer. Fast
  mode caps `screen_capture` at two calls per turn and instructs the model to
  derive all coordinates from the first capture, then verify once at the end.
- Focusing a window now restores hidden tray windows (`SW_SHOW` + `SW_RESTORE`)
  and prefers the largest on-screen window when several titles match.
- `screen_capture(window=...)` retries once after restoring a hidden window.
- `launch_application` now prefers a newly created window with matching words
  over an existing browser tab that merely mentions the app (e.g. Spotify Web
  Player), and restores an already-running app from the tray.

### Changed (STA desktop engine, 2026-11-29)

- UI Automation now runs on one dedicated STA thread with process-wide
  per-monitor DPI awareness, replacing per-call COM init/teardown on arbitrary
  worker threads. Jobs are serialized, exceptions are contained, and COM is
  initialized once and uninitialized only at shutdown.
- Added `docs/GITHUB_REFERENCES.md` recording source-level patterns borrowed
  from `deploymenttheory/windows-mcp-server` and `tigerless-labs/agent-memory`.

### Changed (model routing, 2026-11-29)

- Default conversation/planning/coding model is now `reflection/beam-free`
  (Reflection Beam 1.0, free, reasoning + tool calling) instead of
  `kilo-auto/free`; vision remains on the dedicated free VL model.
- The model picker now keeps every free gateway model before truncating, so
  Beam is no longer hidden behind 200 paid entries.

### Fixed (desktop control, 2026-11-28)

- Installed-app catalog (`Get-StartApps` + Start Menu shortcuts) with a new
  `list_installed_apps` tool. Store apps such as WhatsApp, Telegram, VLC and
  Office now launch by friendly name; dangerous host utilities remain denied.
- UI Automation now actually returns controls: COM is initialised on the worker
  thread, geometry uses the real `Rect` edges, zero-sized container panes are
  traversed, and names are matched exact-first instead of by loose substring.
  Added `read`, `wait`, `right_click`, `double_click`, `keys`, `scroll`,
  `toggle`, `expand` and `select` actions with honest verification.
- Window lookup survives title changes (editors put content in the title) and
  prefers the on-screen window over minimised/phantom duplicates. Restoring a
  minimised window before reading now works.
- `set_text`/`set_value` verify after normalising Windows line endings; repeated
  verification reads are never replayed from idempotency cache.
- Window-scoped screen capture with a coordinate grid, fixed 64-bit HDC
  argument types, and a retry when a vision model returns empty content.
- One failed optional tool call no longer fails an otherwise verified task;
  unresolved action failures still do.

### Changed (UX and reliability pass)

- Simplified navigation into labelled groups, added searchable conversation
  history with readable titles, larger type, clear "New chat" and labelled
  composer controls, and a plain-language approval card with scope explanations.
- Collapsed Settings into scannable sections; added filters, status and a step
  timeline to Activity Center; labelled the MCP and Automation forms.
- Seamless tasks now pass a real ordered plan to the model, move plan steps
  through `pending → running → verified/failed`, and replay successful side
  effects instead of failing on retry.
- Desktop input focuses the intended window, paces events, and types full
  Unicode text; UI Automation gained a verified `set_text` fallback.
- WhatsApp messaging uses a dedicated browser profile and reusable session, so
  it no longer fails when Chrome is already open.

### Added (Seamless automation)

- Chat composer toggle for verified, resumable step execution.
- Honest success (failed tools cannot verify), persisted plan steps with real ids,
  post-action value readback with retries, task-scoped approval grants and
  Once/Task/Always approval choices, SQLite checkpoints with a Resume button,
  idempotency keys, SSE step visibility in chat and Activity Center, and the
  automation tool runner routed through the same approval/audit gate as chat.
- All seven slices in `docs/SEAMLESS_AUTOMATION.md` completed; 170 tests pass.

### Added (P6.3 — offline voice)

- Local `faster-whisper` speech-to-text and offline text-to-speech (Piper voice
  when configured, Windows SAPI otherwise), with `Ctrl+Shift+M` push-to-talk
  and a headphone toggle in the chat composer. No WebView2 Web Speech dependency.

### Added (P3 completion + P6.5 local models)

- App-event automation triggers (process start), and `create_report` for
  TXT/MD/CSV/XLSX output inside allowed roots.
- Local Ollama/LM Studio provider with per-workload model selection including
  STT/TTS, an in-app model library with sub-2B mobile-friendly picks, and
  download/remove controls.

### Added (P6.1 — global hotkey overlay)

- `Alt+Space` toggles a frameless always-on-top Tauri overlay with active window,
  clipboard and selected-text context and an instant question box.
- Local project skills are now tracked under `.agents/skills` with `skills-lock.json`.

### Added (P3 — productivity, part 2)

- Approval-gated Gmail drafts and Google Docs creation, with consent scopes for
  compose/documents (requires reconnecting the Google connector once).
- Cron and file-change automation triggers alongside interval/once.
- OS notifications for task completion/failure and approval requests.

### Added (P3 — productivity, part 1)

- Scheduling engine with working hours, protected blocks, max daily load,
  conflict detection and suggest/controlled/read-only modes. `plan_schedule`
  proposes; `apply_schedule` writes events only after approval.
- Google Calendar is selected automatically when the connector is connected.
- File access is configurable in Settings and now defaults to Downloads,
  Documents and Desktop, so file tools work without environment variables.

### Added (P2 — operator capability, part 1)

- `screen_capture`: dependency-free Windows GDI screenshot encoded as PNG and
  described by the configured vision model; approval-gated because it captures
  the whole screen.
- `window_control`: list/focus/minimize/maximize/close windows by name; closing
  requires approval.
- Tool cards now display the risk class alongside arguments, duration and result.
- `read_document` extracts PDF, DOCX, XLSX, CSV, JSON and text from allowed roots.
- `browser` uses Playwright with the installed Chrome for page reading; form
  filling and clicking require approval. Web content is treated as untrusted data.

### Added (Open URL tool)

- `open_url` resolves site names, bare domains, full URLs and search queries,
  and opens them in the default browser. Known HTTPS sites are low risk;
  arbitrary links and searches require approval because model output and web
  content are untrusted. Browser calls run off the event loop.

### Added (P1 — presence and personality)

- Personality editor and per-workload model routing stored in SQLite
  (migration `011_preferences`), with gateway model discovery and free-by-default
  enforcement.
- Vision routing defaults to the gateway's free `nvidia/nemotron-3.5-super-vl:free`
  model, with friendly aliases normalized to that id.
- Rich tool call cards in chat showing arguments, duration and result.
- Approval prompts explain why a tool needs permission.
- Context-aware suggestions when the Google connector is connected.

### Added (P0 — continuity and trust)

- Rolling conversation summaries stored in SQLite (migration `010_summaries`),
  injected into the model prompt once 16 new turns accumulate.
- `GET /conversations/{id}/context` and a chat-header badge showing approximate
  context size plus a "summarized" indicator.
- Memory panel with search, category filters, source, timestamps, inline edit
  and confirmed delete.
- Retry on failed turns and cancel on running tasks; stale bridge errors clear
  after a successful refresh.

### Fixed (conversation continuity)

- The model now receives recent conversation turns instead of only the latest
  message, so it remembers what was said earlier in the session. Context is
  capped at 24 turns / 4000 characters per message.

### Added (planning)

- `docs/ELEVATION_PLAN.md`: prioritised roadmap from continuity and trust through
  personality, operator depth, productivity, mobile/cloud and release quality.

### Added (Google connector)

- Claude-style **Connectors** tab with a Google connector card, scoped tool list,
  connection status, and connect/disconnect controls.
- Desktop OAuth 2.0 authorization-code flow with PKCE and a loopback callback on
  `127.0.0.1:8790`; client ID stored locally, client secret and token set stored
  only in Windows Credential Manager, with automatic refresh.
- Verified live against Google: consent → callback → token exchange → connected
  account, then real `google_calendar_events`, `google_gmail_search` and
  `google_drive_search` tool calls.
- Agent tools: `google_calendar_events`, `google_gmail_search`,
  `google_drive_search`. Migration `009_connectors` stores non-secret config.

### Changed (UI rebuild)

- Rebuilt the desktop shell as a pure-black monochrome interface with a global
  icon rail, collapsible conversation rail, animated presence orb, and a
  slide-out context panel. No hues or gray pigments; hierarchy is white opacity.
- Self-hosted Inter Variable font so typography is consistent offline.
- Chat now renders Markdown, tool traces, streaming cursors, approval cards,
  suggestion chips, and a textarea composer (Enter to send, Shift+Enter newline).
- Added Framer Motion transitions and a Zustand UI store.

### Fixed (post-release audit)

- Gateway auth now follows the credential shape: JWT/session tokens use
  `x-api-key`, classic keys use `Authorization: Bearer`. Previously JWT keys
  were rejected with `401 INVALID_TOKEN` on every model call, so the installed
  app could not answer anything or run any tool.
- Tool-call parsing accepts the standard nested `function: {name, arguments}`
  shape. Previously every tool call was silently dropped, so Operator mode
  never executed a tool. Verified end-to-end: approval → launch app → result.
- A failed model call no longer leaves its Activity step stuck at `running`.
- Settings panel added to the side rail so the gateway key can be replaced in
  the app instead of only via a PowerShell script. The key goes straight to
  Windows Credential Manager and is never returned to the UI.
- Side rail no longer overflows horizontally; tabs wrap into a grid and the
  conversation list uses the first message as its title.

### Added

- Initial repository structure with npm workspaces for `apps/desktop` and
  `packages/contracts`, and an editable Python package in `apps/agent`.
- Tauri 2 desktop shell with React 19, TypeScript, Tailwind 4, shadcn-style
  `Button` primitive, ESLint, and a `get_status` native command.
- Python runtime skeleton with a health probe, pytest smoke tests, and Ruff config.
- Project docs: `README.md`, `ARCHITECTURE.md`, `PLAN.md`, `ROADMAP.md`,
  `SECURITY.md`, `.env.example`, `.gitignore`, and `scripts/check.ps1`.

### Added (Documentation)

- `docs/PROJECT_SUMMARY.md`: consolidated record of all 16 slices, verification,
  security architecture, run/build instructions, and known limitations.

### Added (Slice 16)

- PyInstaller bundle for the Python agent and a Windows NSIS installer build script.
- Native shell lifecycle management for the bundled agent in production builds.
- Release security audit checklist and documented unsigned-installer limitation.

### Added (Slice 15)

- Flutter mobile companion with pairing, remote tasks, approvals, and notifications.
- Loopback relay with rotating pairing codes and per-device token isolation.
- Mobile panel on desktop showing the code and paired devices.

### Added (Slice 14)

- Async automation scheduler with interval/once triggers, retries, and run logs.
- Deduplicated notifications, pause/resume/cancel, manual runs, and an Automations panel.

### Added (Slice 13)

- Calendar provider interface with local SQLite and Google Calendar backends.
- Natural-language scheduling proposals, conflict detection, and mode selector.
- Always-approved event creation and a Calendar panel.

### Added (Slice 12)

- Push-to-talk voice input and spoken replies behind a replaceable `SpeechProvider`.
- Auto-speak toggle, manual "Stop speaking", and interruption on new voice input.
- Runtime capability detection with a graceful message when STT is unavailable.

### Fixed

- Tauri command arguments now use camelCase keys, fixing conversation history and
  other native commands after sending a message.
- Browser preview no longer fails with `window.__TAURI_INTERNALS__` errors; a dev-only
  HTTP bridge is used when Tauri is absent.
- HTTP 429 from the free-model router is retried with backoff instead of failing the turn.

### Added (Slice 11)

- LangGraph state machine with plan/execute/verify/retry/report nodes.
- In-memory checkpoints keyed by task id and bounded retry limits.
- Honest failure reporting when verification cannot be achieved.

### Added (Slice 10)

- MCP server configuration with on-demand stdio connections and status tracking.
- Dynamic tool discovery, registration into the shared registry, and per-tool enable flags.
- Tool router that exposes only relevant definitions to the model.
- MCP panel and native commands for add/remove/test/toggle.

### Added (Slice 9)

- `system_status` tool with CPU, memory, disk, battery, and network metrics.
- Per-metric toggles, a System panel, and native monitoring commands.
- On-demand-only collection: no background monitoring process.

### Added (Slice 8)

- Structured memory with an offline, replaceable embedder and similarity retrieval.
- Explicit-signal extraction so only stated preferences become memories.
- Memory endpoints, native commands, and a Memory panel with edit/delete controls.
- Optional `AGENT_PERSONALITY` system instruction.

### Added (Slice 7)

- PowerShell terminal tool with fail-closed command risk classification and approval gating.
- Confined working directory, timeout, cancellation, output cap, and streamed output lines.

### Added (Slice 6)

- Persisted tasks and execution steps with a reversible migration.
- Typed task events in the stream, native task commands, and a cancel endpoint.
- Activity Center panel showing task history, steps, and cancellation controls.
- Companion/Operator mode toggle that preserves conversation and task context.

### Added (Slice 5)

- `search_files` and `read_file` tools confined to configurable allowed roots and exclusions.
- Path resolution guard against traversal, with denial auditing.

### Added (Slice 4)

- Single tool registry with action-class permissions, approval gating, and an audit log.
- `launch_application` tool restricted to a fixed allowlist.
- Tool-call streaming from the model, an in-stream approval card in the UI, and a
  native approval decision command.
- Tool-call support in the OpenAI-compatible provider, including streamed tool-call deltas.

### Added (Slice 3)

- SQLite conversation history with a reversible initial migration.
- Repository layer and history endpoints, with tests for persistence across restarts.
- Conversation sidebar in the desktop UI.

### Added (Slice 2)

- OpenAI-compatible provider adapter for the Kilo AI Gateway with streamed deltas.
- Free-model guard that rejects any model with non-zero pricing.
- Kilo key storage in Windows Credential Manager via `scripts/set-kilo-key.ps1`.
- SSE streaming from Python through Rust Tauri events into the chat panel.

### Added (Slice 1)

- `ChatRequest`/`ChatResponse` in the shared contract package, mirrored by Pydantic
  models with camelCase aliases.
- FastAPI bridge with loopback-only binding and constant-time bearer-token auth.
- Tauri `send_message` command; the session token stays in the native process.
- Chat panel in the desktop UI and `scripts/verify-bridge.ps1` for live end-to-end checks.

### Fixed

- Vite dev server could not resolve the `@/` import alias, which TypeScript resolved
  correctly. Added the matching Vite alias.
