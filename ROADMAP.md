# Roadmap

Detailed tasks and acceptance criteria live in [`PLAN.md`](./PLAN.md). This file is the
milestone-level view.

| Milestone | Slices | Outcome | Status |
|---|---|---|---|
| A — Foundation & MVP | 0–3 | Bootable app, streamed chat, persisted history | **In progress (Slice 0)** |
| B — First operator | 4–7 | Scoped tools, activity center, approvals, terminal | Planned |
| C — Intelligence | 8–11 | Memory, monitoring, MCP, LangGraph | Planned |
| D — Companion | 12–14 | Voice, scheduling, automations | Planned |
| E — Mobile & release | 15–16 | Flutter companion, installer, security audit | Planned |

## Current status (Slice 0)

- [x] npm workspace root + shared contracts package
- [x] Tauri 2 desktop shell with React 19, TypeScript, Tailwind 4, ESLint
- [x] Python venv, editable install, pytest + Ruff checks
- [x] Repository docs, `.gitignore`, `.env.example`, check script
- [x] Rust native build verified (`cargo check` green after installing VS Build Tools)
- [x] Git repository initialised with four atomic commits on `main`
- [x] `npm run tauri dev` window verified (`personal-agent-desktop.exe` launched)

## Environment note

Visual Studio Build Tools 2022 (C++ workload) is installed. Rust commands must run
with the VS environment loaded; use `.\scripts\check-rust.ps1` or a Developer PowerShell.

## Known blockers

None currently.
