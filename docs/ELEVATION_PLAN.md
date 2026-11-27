# Elevation Plan — from working prototype to an impressive product

This is an honest plan, written after auditing the shipped app. It assumes the
current baseline: the desktop shell, Python agent, tool registry, SQLite history,
memory, MCP, LangGraph, automations, voice, Flutter mobile, Google connector, and
the NSIS installer all run, with 101 Python tests passing.

The goal is not "more features". It is to make the companion feel **present,
continuously aware, transparent, and genuinely useful** — and to make the product
look and behave like something you can confidently show a client.

---

## 1. What is good today

- Streaming chat with Markdown, tool traces and approval cards.
- One-click Google connector (Calendar/Gmail/Drive) with PKCE OAuth and tokens in
  Windows Credential Manager; the agent really calls those APIs.
- Pure-black monochrome UI with a design system, Inter Variable, motion and a
  proper shell (icon rail, history, context panel).
- Permission-bound tools, audit log, cancellation, task activity timeline.
- Installable Windows app that starts its own bundled Python agent.

## 2. What still feels weak

| # | Problem | Impact |
|---|---|---|
| 1 | Conversation history was not sent to the model (fixed in this slice) | The agent forgot the previous message |
| 2 | Memory is silent: no timeline, no edit/delete UI, no "why do I know this" | Feels like magic or creepy, not controllable |
| 3 | No personality or model-selection UI | "Configurable personality" is env-var only |
| 4 | Tool selection is keyword-based; no visible plan before execution | Operator mode feels unpredictable |
| 5 | Activity Center has no live tool timeline with timings/retries | Hard to trust autonomous actions |
| 6 | Calendar is read-mostly with a simple parser | Scheduling promise is not delivered |
| 7 | Automations: interval/once only, in-app notifications only | Not a real automation engine |
| 8 | No screen understanding, window control, or browser automation | Cannot operate the PC beyond launch/files/terminal |
| 9 | Mobile uses a loopback relay; no Supabase/FCM | Cannot be used on a real phone away from home |
| 10 | Installer unsigned, no onboarding, no diagnostics export | Client-facing polish and trust gap |

---

## 3. Target experience

> You talk to it naturally. It remembers what matters, shows what it is doing,
> asks before risky actions, works with your Google account, and can be reached
> from your phone — without ever feeling like a generic dashboard.

---

## 4. Phased roadmap

### P0 — Continuity and trust — **implemented**
1. ✅ Conversation context window: last 24 turns, 4k-char cap, no duplicate
   current message.
2. ✅ Rolling summaries: after 16 new turns, a model-generated summary is stored
   in SQLite (migration `010_summaries`) and older turns leave the prompt; the
   chat header shows a "summarized" indicator with the summary on hover.
3. ✅ Memory panel: search, category filters, source, timestamps, inline edit,
   and confirmed delete.
4. ✅ Approximate token/message counter in the chat header.
5. ✅ Error polish: retry on failure, cancel the running task, stale errors
   cleared on successful refresh.
6. Verification: 103 Python tests including summary generation and context
   endpoint; UI checked in the browser with a real memory entry.

### P1 — Presence and personality — **implemented**
1. ✅ Personality editor: name, tone, verbosity, boundaries and custom
   instructions stored in SQLite (migration `011_preferences`) and applied to
   every system prompt.
2. ✅ Model routing panel: conversation / planning / coding / vision selections
   from the gateway model list, free by default with an explicit paid opt-in.
   Conversation and planning/summary calls now use their routed models.
3. ✅ Rich tool timeline: collapsible calls with arguments, duration and result;
   approval cards now explain why the action needs permission.
4. ✅ Context-aware suggestions: Google Calendar/Gmail prompts appear when the
   connector is connected.
5. Acceptance: personality and model changes take effect on the next message
   with no env vars; every tool call is explainable after the fact. Vision and
   coding routing are stored but only used once those workloads exist.

### P2 — Real operator capability — **in progress**
1. ✅ Window control: list/focus/minimize/maximize/close (close requires approval).
2. ✅ Screen capture + vision: pure-GDI PNG capture sent to the configured
   vision model (`nvidia/nemotron-3.5-super-vl:free`); capture is approval-gated.
   Verified live against the gateway.
3. ✅ Browser automation: Playwright driving the installed Chrome; `read`
   extracts page text, `fill`/`click` require approval. Verified live on
   example.com.
4. ✅ File intelligence: `read_document` extracts PDF, DOCX, XLSX, CSV, JSON and
   text inside configured scopes, with the same allowance checks as `read_file`.
5. ✅ Terminal/tool UX: risk badge, arguments, duration and result on every tool
   call; cancel on running tasks was added in P0.
6. Acceptance: "check my screen" and "read this PDF/XLSX and summarize it" now
   work; report generation/spreadsheets are not yet implemented.

Note: free vision models can misread small text and occasionally hallucinate
UI details. Screen descriptions should be treated as assistive, not authoritative.

### P3 — Productivity — **in progress**
1. ✅ Scheduling engine: protected blocks, working hours, max daily load,
   conflict detection, and suggest/controlled/read-only modes. `plan_schedule`
   proposes; `apply_schedule` writes only after approval.
2. ✅ Google write actions: calendar events, Gmail drafts and Google Docs, all
   approval-gated. Drafts/docs need a one-time reconnect to grant the new scopes.
3. ✅ Automations: interval/once plus cron (`*/N * * * *`, `M H * * *`) and
   file-change triggers, with run history, retries and failure notifications.
4. ✅ OS notifications on task completion/failure and approval requests.
5. Acceptance: planning verified live; event creation, drafts and Docs are
   covered by tests and approval paths, not run against real user data here.

App-event triggers (process start) and report generation (TXT/MD/CSV/XLSX)
were added in the same slice.

Also in this slice: file access is configurable in Settings and now defaults to
Downloads/Documents/Desktop, so file tools work without an environment variable.

### P4 — Mobile and cloud (3–4 weeks)
1. Supabase Auth + Postgres + Realtime for device sync and remote task state.
2. Secure relay (authenticated, end-to-end encrypted payloads) — no port forwarding.
3. FCM push for approvals and task completion.
4. Flutter UX: pairing QR, task detail, approvals, file preview, PC status.
5. Acceptance: pair a phone over the internet, send a task, approve a tool from
   the phone, see the result without the PC being on the same Wi-Fi.

### P5 — Release quality (2 weeks)
1. Code signing + verified installer; auto-updater.
2. Onboarding flow: key setup, Google connector, permissions tour.
3. Diagnostics export (redacted) and structured local logs.
4. Accessibility pass, keyboard shortcuts, responsive layout.
5. Demo script and short product video; update all docs.

### P6 — Standalone market-leading differentiators
1. ✅ **OS-level presence (Global Hotkey + Context Overlay):** `Alt+Space`
   summons a frameless always-on-top Tauri overlay showing the active window,
   clipboard and UIA selection, with a quick question box that sends context to
   the agent via the same bridge.
2. ✅ **Windows UI Automation (UIA):** `ui_automation` inspects and controls
   native buttons, menus and inputs by name/role via InvokePattern/ValuePattern,
   falling back to `screen_capture` + `desktop_input` for custom/canvas apps.
3. ✅ **Offline voice:** local `faster-whisper` STT and offline TTS (Piper voice
   when configured, Windows SAPI otherwise), plus `Ctrl+Shift+M` push-to-talk.
   First STT use downloads the small Whisper model; TTS is immediately offline.
4. **Proactive event-driven briefs:** folder/clipboard watchers (e.g., auto-sort
   or summarize new `Downloads` PDFs), pre-meeting briefs combining Calendar +
   Gmail + Drive 15 minutes before events, and long-task completion alerts.
5. ✅ **Local-first AI (Ollama / LM Studio):** offline local provider with a
   settings library for per-workload selection (chat, planning, coding, vision,
   STT, TTS), in-app model browsing/download/removal and sub-2B mobile picks.
6. **Semantic local knowledge (Approved-Folder RAG):** index user-approved
   folders (Docs, Notes, Projects) into a local vector store for instant
   natural-language document recall without brute-force scanning.

---

## 5. Differentiators worth showcasing

- **One-click Connectors** with real OAuth and scoped tools (already working).
- **Living Activity timeline** — the agent's reasoning steps, tool calls, results
  and approvals are visible, not hidden.
- **Memory you can inspect and edit** — privacy as a feature.
- **Screen-aware operator** — it can see what you see, with approval.
- **Model routing** — the right model for conversation vs planning vs vision.

## 6. How success will be measured

- Continuity: recall a fact after 40 turns and 2 restarts.
- Trust: every destructive action has an approval record in the audit log.
- Reliability: 95%+ of tool calls finish with an explicit status.
- Product feel: a new user completes setup and first real task in under 5 minutes.
- Quality: all checks green, installer signed, zero secrets in tracked files.

---

## 7. Recommended next step

Do **P0.2–P0.3** next: conversation summaries and a controllable Memory panel.
They directly address "memory lag" and make the existing memory system visible
and trustworthy before adding more capability. Then P1 personality/model routing,
which changes how the companion *feels* more than any new tool would.
