# Roadmap

Detailed tasks and acceptance criteria live in [`PLAN.md`](./PLAN.md). This file is the
milestone-level view.

| Milestone | Slices | Outcome | Status |
|---|---|---|---|
| A — Foundation & MVP | 0–3 | Bootable app, streamed chat, persisted history | **Complete — awaiting Checkpoint A review** |
| B — First operator | 4–7 | Scoped tools, activity center, approvals, terminal | **Complete — awaiting Checkpoint B review** |
| C — Intelligence | 8–11 | Memory, monitoring, MCP, LangGraph | **Complete — awaiting Checkpoint C review** |
| D — Companion | 12–14 | Voice, scheduling, automations | **Complete — awaiting Checkpoint D review** |
| E — Mobile & release | 15–16 | Flutter companion, installer, security audit | **Complete — Checkpoint E** |

## Current status (after Slice 2)

- [x] Slice 0 — toolchain, shell, workspace, docs, git, native window verified
- [x] Slice 1 — shared contract, loopback bridge, token auth, chat panel
- [x] Slice 2 — OpenAI-compatible provider, free-model guard, SSE streaming to UI
- [x] Live bridge verification (`scripts/verify-bridge.ps1`)
- [x] Live Kilo gateway streaming with the stored key; paid model rejected
- [x] Checkpoint A — reviewed; Group B started
- [x] Slice 4 — tool registry, permissions, approval gate, audit log, app launcher
- [x] Slice 5 — scoped file search and read tools with configurable roots
- [x] Slice 6 — persisted task state, Activity Center, cancellation, mode switch
- [x] Checkpoint B — human review completed
- [x] Slice 7 — permission-controlled PowerShell terminal with risk classification
- [x] Slice 8 — structured memory, retrieval, and Memory panel
- [x] Slice 9 — on-demand system monitoring with metric toggles
- [x] Slice 10 — dynamic MCP manager, discovery, routing, per-tool gating
- [x] Checkpoint C — human review completed
- [x] Slice 11 — LangGraph orchestration with verification and bounded retries
- [x] Slice 12 — push-to-talk voice input and spoken replies
- [x] Slice 13 — calendar provider, proposals, conflict detection, approval
- [x] Slice 14 — automations, run logs, retries, deduplicated notifications
- [x] Checkpoint D — human review completed
- [x] Slice 15 — Flutter mobile companion with pairing and remote tasks
- [x] Slice 16 — bundled Python agent, NSIS installer, security audit
- [x] Checkpoint E — all slices complete (pending human final review)

## Environment note

Visual Studio Build Tools 2022 (C++ workload) is installed. Rust commands must run
with the VS environment loaded; use `.\scripts\check-rust.ps1` or a Developer PowerShell.

## Known blockers

None currently.
