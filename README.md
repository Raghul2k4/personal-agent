# Personal Agent

A Windows-first desktop AI companion and personal operator.

This repository is at **Slice 16** — the final slice. It includes the LangGraph agent,
permission-controlled tools, memory, monitoring, MCP, voice, calendar, automations, and
a Flutter mobile companion, plus a Windows installer that bundles the Python runtime.
See [`ROADMAP.md`](./ROADMAP.md).

## Prerequisites

| Tool | Version | Needed for |
|---|---|---|
| Node.js | >= 20 | Desktop UI and shared contracts |
| Rust + MSVC Build Tools | Rust 1.77+, VS 2022 C++ workload | Tauri native shell |
| Python | >= 3.10 | Local agent runtime |
| Git | any recent | Version control |

> **Windows note:** `cargo` needs `link.exe` from *Visual Studio Build Tools* with the
> **C++ build tools** workload installed. A plain Rust install is not enough. It is
> installed on this machine. Because it is not on the default `PATH`, run Rust commands
> through `.\scripts\check-rust.ps1` (which loads `vcvars64.bat`) or from a *Developer
> PowerShell for VS 2022*.

## Setup

```powershell
# One-time
npm install
python -m venv apps/agent/.venv
Push-Location apps/agent
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Pop-Location

# One-time: store the Kilo gateway key in Windows Credential Manager
.\scripts\set-kilo-key.ps1
```

## Run

```powershell
.\scripts\dev.ps1
```

`dev.ps1` launches the **native Tauri desktop window** (not just a browser tab) via
`npm run tauri dev`, with hot reload. It always uses port **8787** for the bridge;
close the installed app first because only one process can own that port. No
installer rebuild is needed for dev changes — rebuild only when you want to
distribute a new `.exe`.

`dev.ps1` reuses an already-running local bridge when its token still works;
otherwise it starts one with a token saved in the gitignored `.dev-token` file.
If the installed app's `agent.exe` owns port 8787, dev mode stops it (reopen the
installed app later to restore it). It also clears a stale Vite server on 1420.
Use `.\scripts\dev.ps1 -SkipTauri` to start/check only the bridge.

`dev.ps1` loads the Visual Studio environment and then starts Tauri so the MSVC
linker is available. The token lives in the parent shell and the two local
processes for the native app. It is exported as `VITE_AGENT_SESSION_TOKEN`
**only** for the optional browser preview. The Kilo API key is read from Windows Credential Manager by the
Python provider adapter. The model defaults to `kilo-auto/free` (free models only).
The router is retried on HTTP 429; if it stays rate-limited, set `AGENT_MODEL` to a
currently free model ID from the gateway's `GET /models` endpoint.

### Mobile companion

A Flutter app lives in `apps/mobile`. It pairs with the desktop using the 6-character
code shown in the **Mobile** tab, then shows remote tasks, pending approvals, and
notifications. To run it in the Android emulator:

```powershell
cd apps/mobile
flutter run
```

The default bridge URL in the app is `http://10.0.2.2:8787` (emulator → host loopback).
For a physical device you need a reachable relay — Supabase relay is planned but not
implemented yet, so this slice is local-network/emulator only. No port forwarding is
used. Unpaired devices get HTTP 401 on every state/task endpoint.

Debug APK: `apps/mobile/build/app/outputs/flutter-apk/app-debug.apk`.

### Automations

The **Automations** tab can add interval automations (notify or model prompt), pause /
resume them, run them manually, and inspect notifications. Every attempt is written to
`automation_runs`; failures retry up to the configured limit and then raise an
`automation-error` notification. Repeated identical notifications are suppressed for
60 seconds. The scheduler can be disabled with `AGENT_AUTOMATIONS_ENABLED=false`.

### Calendar

The **Calendar** tab shows upcoming events and the scheduling mode. Default mode is
`suggest`: asking "schedule X tomorrow at 3pm" produces a proposal, checks for
conflicts, and requires approval before anything is created. `read-only` blocks all
creation. The default provider is a local SQLite calendar; set
`AGENT_CALENDAR_PROVIDER=google` and store an OAuth token with
`.\scripts\set-google-token.ps1` to use Google Calendar. Tokens never go into files.

### Voice

The chat panel has a **🎤 Talk** push-to-talk button and a **🔊 Auto** toggle for
spoken replies. Voice uses the Web Speech API behind a `SpeechProvider` interface, so
a different STT/TTS backend can replace it. Speech recognition requires a runtime that
exposes it (Chrome does; WebView2 may only support speech synthesis). If recognition is
unavailable, the mic button is disabled with an explanatory note. Starting voice input
interrupts any reply currently being spoken; **Stop speaking** cancels TTS manually.

### Browser preview (optional)

While `dev.ps1` is running, you can open `http://localhost:1420` in a browser. A
dev-only HTTP bridge is used instead of Tauri IPC. It uses the non-streaming chat
endpoint, so tokens appear at once and approval cards are not available there —
use the Tauri window for the full experience. This fallback is disabled in
production builds.

## Google connector (Connectors tab)

The Connectors tab connects a Google account through OAuth so the agent can use
Calendar, Gmail and Drive tools. From the end user's point of view it is one click:
**Connect** → sign in to Google → approve → done.

One-time administrator setup (the same thing ChatGPT does internally):

1. In [Google Cloud Console](https://console.cloud.google.com/apis/credentials),
   create an OAuth client of type **Desktop app** and enable the Calendar, Gmail
   and Drive APIs.
2. Put the client ID in `%APPDATA%\com.personalagent.desktop\connectors.json`:
   ```json
   { "googleClientId": "xxxxxxxx.apps.googleusercontent.com" }
   ```
   Alternatively set `GOOGLE_CLIENT_ID` in the environment, or paste it once into
   **Connectors → Administrator setup**. Google also requires the **client secret**
   for token exchange; paste that once into the same hidden setup panel. It goes
   straight into Windows Credential Manager, never into a file.

Until the OAuth app is verified by Google, the consent screen shows an
"unverified app" warning. Add your account as a test user in the consent screen
for development.

After that, users only click **Connect**. The browser opens Google's consent screen
and the callback is captured on `http://127.0.0.1:8790/callback`. The card then shows
the account and the tools the agent can call: `google_calendar_events`,
`google_gmail_search`, `google_drive_search`.

Enable the corresponding Google APIs in your Cloud project. Tokens are stored in
Windows Credential Manager and refreshed automatically; **Disconnect** deletes them.
OAuth was implemented and its URL/state/PKCE flow verified locally, but a live
consent flow needs your own Google client ID and account and has not been run here.

## Build the Windows installer

```powershell
.\scripts\build-windows.ps1
```

This bundles the Python agent with PyInstaller into `apps/agent-dist/agent`, then runs
Tauri's NSIS bundler. The installer is written to:

```
apps/desktop/src-tauri/target/release/bundle/nsis/
```

On first launch the installed app starts its own bundled agent process with a random
session token and stores its SQLite database under `%APPDATA%\com.personalagent.desktop`.
No separate Python installation or terminal is required. The installer is **unsigned**;
Windows SmartScreen will warn until a code-signing certificate is configured.

## Verify everything

```powershell
.\scripts\check.ps1        # TypeScript + Python checks
.\scripts\check-rust.ps1   # cargo check
.\scripts\verify-bridge.ps1 # live Python + Rust end-to-end echo and auth checks
.\scripts\verify-tools.ps1  # tool call -> approval -> execution -> audit trail
.\scripts\verify-files.ps1  # scoped search/read and denial audit
.\scripts\verify-terminal.ps1 # risk classification, gating, confined execution
.\scripts\verify-mcp.ps1      # add a real MCP server, discover/call/disable its tool
```

Configure `AGENT_ALLOWED_ROOTS` (comma-separated absolute paths) in your environment
before using file tools. An empty value denies all file access by design.

## Layout

```
apps/desktop/    Tauri 2 + React + TypeScript UI
apps/agent/      Python runtime (FastAPI bridge, agent, tools, memory, storage)
packages/contracts/  Shared TypeScript contracts
scripts/         Developer helpers
```

A complete record of everything built, verified, and known-limited is in
[`docs/PROJECT_SUMMARY.md`](./docs/PROJECT_SUMMARY.md). The prioritised plan for
making the project substantially better is in
[`docs/ELEVATION_PLAN.md`](./docs/ELEVATION_PLAN.md). The design for a continuous,
verified operator loop is in
[`docs/SEAMLESS_AUTOMATION.md`](./docs/SEAMLESS_AUTOMATION.md).

The latest daily status is in
[`docs/EOD_UPDATE_2026-11-30.md`](./docs/EOD_UPDATE_2026-11-30.md). The previous
update is at
[`docs/EOD_UPDATE_2026-11-27.md`](./docs/EOD_UPDATE_2026-11-27.md).

## Documentation

- [`docs/COLIBRI.md`](./docs/COLIBRI.md) — optional project-local Colibri runtime and hardware report
- [`docs/COMPOSIO_AUTONOMY_PLAN.md`](./docs/COMPOSIO_AUTONOMY_PLAN.md) — architecture adopted from ComposioHQ/trustclaw and composio-community/open-dot, with a scoped autonomy gate
- [`PLAN.md`](./PLAN.md) — slice-by-slice implementation plan (source of truth)
- [`ARCHITECTURE.md`](./ARCHITECTURE.md) — architecture and communication flow
- [`SECURITY.md`](./SECURITY.md) — permission and approval model
- [`ROADMAP.md`](./ROADMAP.md) — milestone status
- [`AGENTS.md`](./AGENTS.md) — project vision and engineering rules
