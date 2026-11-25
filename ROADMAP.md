# Roadmap

Detailed tasks and acceptance criteria live in [`PLAN.md`](./PLAN.md). This file is the
milestone-level view.

| Milestone | Slices | Outcome | Status |
|---|---|---|---|
| A — Foundation & MVP | 0–3 | Bootable app, streamed chat, persisted history | **Complete — awaiting Checkpoint A review** |
| B — First operator | 4–7 | Scoped tools, activity center, approvals, terminal | Planned |
| C — Intelligence | 8–11 | Memory, monitoring, MCP, LangGraph | Planned |
| D — Companion | 12–14 | Voice, scheduling, automations | Planned |
| E — Mobile & release | 15–16 | Flutter companion, installer, security audit | Planned |

## Current status (after Slice 2)

- [x] Slice 0 — toolchain, shell, workspace, docs, git, native window verified
- [x] Slice 1 — shared contract, loopback bridge, token auth, chat panel
- [x] Slice 2 — OpenAI-compatible provider, free-model guard, SSE streaming to UI
- [x] Live bridge verification (`scripts/verify-bridge.ps1`)
- [x] Live Kilo gateway streaming with the stored key; paid model rejected
- [x] Slice 3 — SQLite migrations, repository, history endpoints and sidebar
- [ ] Checkpoint A — human review before Group B (tool registry)

## Environment note

Visual Studio Build Tools 2022 (C++ workload) is installed. Rust commands must run
with the VS environment loaded; use `.\scripts\check-rust.ps1` or a Developer PowerShell.

## Known blockers

None currently.
