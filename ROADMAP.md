# Roadmap

Detailed tasks and acceptance criteria live in [`PLAN.md`](./PLAN.md). This file is the
milestone-level view.

| Milestone | Slices | Outcome | Status |
|---|---|---|---|
| A — Foundation & MVP | 0–3 | Bootable app, streamed chat, persisted history | **In progress (Slice 1)** |
| B — First operator | 4–7 | Scoped tools, activity center, approvals, terminal | Planned |
| C — Intelligence | 8–11 | Memory, monitoring, MCP, LangGraph | Planned |
| D — Companion | 12–14 | Voice, scheduling, automations | Planned |
| E — Mobile & release | 15–16 | Flutter companion, installer, security audit | Planned |

## Current status (after Slice 1)

- [x] Slice 0 — toolchain, shell, workspace, docs, git, native window verified
- [x] Shared `ChatRequest`/`ChatResponse` contract (TS + Pydantic, camelCase)
- [x] FastAPI bridge on loopback with per-session bearer-token auth
- [x] Tauri `send_message` command with token held in the native process
- [x] Chat panel with send/input/response rendering
- [ ] Live bridge verification (`scripts/verify-bridge.ps1`)

## Environment note

Visual Studio Build Tools 2022 (C++ workload) is installed. Rust commands must run
with the VS environment loaded; use `.\scripts\check-rust.ps1` or a Developer PowerShell.

## Known blockers

None currently.
