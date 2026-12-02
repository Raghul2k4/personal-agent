# Personal Agent — Final Project Summary

This document records everything built from the initial architecture plan through the
final Windows installer. It is a snapshot at **Checkpoint E: all 16 slices complete**.

---

## 1. What this project is

A Windows-first desktop AI companion and personal operator that:

- holds natural conversations with a streaming OpenAI-compatible model,
- remembers explicit preferences separately from raw chat history,
- calls permission-controlled tools (files, terminal, apps, calendar, system info, MCP),
- shows every task and execution step in an Activity Center,
- supports push-to-talk voice input and spoken replies,
- runs scheduled automations with logs and notifications,
- pairs with a Flutter mobile companion for remote tasks and approvals,
- ships as an installable Windows `.exe` with its Python runtime bundled.

The guiding rule was incremental vertical slices: each slice delivered a working,
testable path through the stack, with verification before moving on.

---

## 2. Current state

| Item | Status |
|---|---|
| Slices | **16 / 16 complete** (Checkpoint E reached) |
| Git | Working tree on `main`; see `git log` for the latest post-release fix commit |
| Python tests | **92 passed** (`pytest`) |
| Rust tests | **5 integration tests passed** (`cargo test --test bridge`) |
| TypeScript | `typecheck`, `lint`, production `build` all pass |
| Flutter | `flutter analyze` clean, `flutter test` passes, debug APK builds |
| Installer | NSIS `.exe` built, silently installed, launched, bridge verified |
| Active model | `kilo-auto/free` (free models only, enforced in code) |

---

## 3. Technology stack (as shipped)

| Layer | Technology |
|---|---|
| Desktop UI | Tauri 2, React 19, TypeScript, Tailwind 4, Framer Motion, Zustand, shadcn-style primitives, self-hosted Inter Variable |
| Native shell | Rust (Tauri commands, process lifecycle, native status) |
| AI runtime | Python 3.10, FastAPI, uvicorn, LangGraph 1.x |
| Model provider | OpenAI-compatible adapter → Kilo Gateway (`kilo-auto/free`) |
| Tool registry | Python, one enforcement point for permissions/approvals/audit |
| Local storage | SQLite (8 migrations, all with rollback paths) |
| Voice | Web Speech API behind a replaceable `SpeechProvider` interface |
| Calendar | Provider interface: local SQLite + Google Calendar (OAuth token) |
| Mobile | Flutter 3.47 (Android), local paired relay |
| Packaging | PyInstaller (Python bundle) + Tauri NSIS installer |

---

## 4. The 16 slices

| # | Slice | Outcome |
|---|---|---|
| 0 | Toolchain foundation | npm workspace, Tauri window, Python venv, docs, git, MSVC linker installed |
| 1 | Hello pipeline | Chat message → Tauri command → FastAPI → echo reply |
| 2 | Model + streaming | OpenAI-compatible provider, SSE streaming, free-model guard, 429 retries |
| 3 | Persistence | SQLite conversations/messages, history sidebar |
| 4 | Tool registry | Permissions, approval gate, audit log, allowlisted app launcher |
| 5 | Scoped files | `search_files`, `read_file`, `list_directory`, `file_operations` (create/write/append/copy/move/rename/delete/zip), allowed roots and exclusions |
| 6 | Activity Center | Persisted tasks/steps, cancellation, Companion/Operator modes |
| 7 | Terminal | PowerShell risk classifier, confined cwd, timeout, cancellation, streamed output |
| 8 | Memory | Structured memories, offline embedder, retrieval, Memory panel |
| 9 | Monitoring | On-demand psutil metrics, per-metric toggles, no background collection |
| 10 | MCP | Dynamic server config, stdio discovery, tool routing, per-tool enablement |
| 11 | LangGraph | plan → execute → verify → retry/report, checkpoints, honest failures |
| 12 | Voice | Push-to-talk, TTS, interruption, capability detection |
| 13 | Calendar | Scheduling proposals, conflict detection, suggest/read-only modes |
| 14 | Automations | Interval/once scheduler, run logs, retries, deduplicated notifications |
| 15 | Mobile | Flutter companion, pairing codes, device-isolated relay, remote approvals |
| 16 | Release | PyInstaller bundle, NSIS installer, security audit, release docs |

Checkpoints A–D were reviewed between phases; Checkpoint E marks the completed release.

---

## 5. How to run and build

### Development

```powershell
cd C:\projects\01_code\ai-ml\chat_bot_1\personal-agent
.\scripts\dev.ps1
```

This:
1. generates a bridge session token,
2. starts the Python agent on `127.0.0.1:8787`,
3. loads the Visual Studio environment,
4. launches the Tauri window.

Optional browser preview: open `http://localhost:1420` while `dev.ps1` is running.
It uses a dev-only HTTP bridge (no Tauri IPC) and the non-streaming limits are documented
in `README.md`; use the Tauri window for the full experience.

### Checks

```powershell
.\scripts\check.ps1
.\scripts\check-rust.ps1
.\scripts\verify-bridge.ps1
.\scripts\verify-tools.ps1
.\scripts\verify-files.ps1
.\scripts\verify-terminal.ps1
.\scripts\verify-mcp.ps1
```

### Production installer

```powershell
.\scripts\build-windows.ps1
```

Output:

```
apps/desktop/src-tauri/target/release/bundle/nsis/Companion_0.1.0_x64-setup.exe
```

The installed app creates `%LOCALAPPDATA%\Companion`, spawns its bundled `agent.exe`,
and stores SQLite state under the Tauri app-data directory.

### Mobile

```powershell
cd apps\mobile
flutter run
```

Default relay URL: `http://10.0.2.2:8787` (Android emulator → host loopback).
Pair with the 6-character code shown in the desktop **Mobile** tab.

---

## 6. Verification evidence

After Checkpoint E, a hands-on review found two blocking defects in the shipped
build: the gateway rejected JWT credentials sent as `Authorization: Bearer`, and
the SSE parser ignored the standard nested `function` shape of tool calls. Both
were fixed and re-verified with live gateway traffic: chat replies stream, an
approval prompt appears, the tool runs, and the task finishes as `succeeded`.
The installer was rebuilt with the fixes.

| Check | Result |
|---|---|
| `pytest` | 92 passed |
| `cargo test --test bridge` | 5 passed (chat, history, tasks, memory, monitoring) |
| `ruff check .` | clean |
| `npm run typecheck / lint / build` | pass |
| `cargo check` | pass |
| `flutter analyze` | no issues |
| `flutter test` | pass |
| `flutter build apk --debug` | APK produced |
| PyInstaller bundle | `agent.exe` produced; `/health` verified |
| NSIS installer | silent install exit 0; installed app launched; bundled agent spawned; `/health` OK |
| Live Kilo gateway | free-model streaming works; 429 retried; paid models rejected |
| Real MCP server | discovered, called, tool disabled |
| Browser UI | streaming, approvals, history, memory, calendar, automations verified |

---

## 7. Security architecture

- One tool registry: models receive tool metadata, never callable handlers.
- Action classes: `read`, `write`, `execute`, `delete`, `send`, `share`, `admin`.
- Destructive/admin actions and calendar writes always require approval; sensitive
  actions can be remembered per session; low-risk commands run without a prompt.
- Every decision is written to an audit log with a timestamp.
- File and terminal scopes are configurable, default-deny, resolved before use.
- Terminal uses explicit `powershell.exe` argv, no `Invoke-Expression`, with timeout,
  cancellation, and output limits.
- Bridge binds loopback only; non-loopback `AGENT_HOST` is rejected.
- Kilo key and Google OAuth token live in Windows Credential Manager, never in files.
- Mobile requires pairing with a rotating code; unpaired devices get 401.
- Free-model guard reads gateway pricing and rejects paid models.
- Release audit checklist is in `SECURITY.md`; tracked files scanned — no secrets found.

---

## 8. Known limitations

| Limitation | Notes |
|---|---|
| Installer unsigned | Windows SmartScreen warns until a code-signing certificate is added |
| No independent pentest | `SECURITY.md` audit is self-performed |
| Supabase relay not implemented | Mobile works on emulator/local loopback only; no physical-device cloud path |
| No FCM push | Mobile polls the relay every 3 seconds |
| In-memory LangGraph checkpoints | Durable progress comes from task steps; no cross-restart graph resume |
| In-app notifications | Not OS-level toast notifications |
| Simple scheduling parser | Handles basic "schedule X tomorrow at 3pm" patterns |
| Automation triggers | Interval/once only; no file/event triggers |
| Google OAuth | Live consent verified with a Desktop OAuth client; unverified apps show a Google warning until the OAuth app is published |
| Voice recognition | Depends on runtime Web Speech support; WebView2 may only support TTS |

These are documented honestly rather than presented as working features.

---

## 9. Repository map

```
apps/desktop/     Tauri shell, React UI, all feature panels
apps/agent/       Python runtime (API, graph, tools, security, memory, MCP, automation, mobile relay)
apps/mobile/      Flutter Android companion
packages/contracts/  Shared TypeScript types
scripts/          Dev, verification, credential, and build scripts
docs/             This summary
README.md         Setup, run, build, testing
ARCHITECTURE.md   Layers and communication flow
SECURITY.md       Permission model and release audit
ROADMAP.md        Milestone status
PLAN.md           Slice plan and checkpoints
CHANGELOG.md      Feature history
```

---

## 10. Final note

The project was built incrementally and never claimed a feature worked before it was
tested. Every slice left the system runnable, with verification recorded in
`CHANGELOG.md`. The final artifact is a working installable Windows application, not a
collection of disconnected demos.
