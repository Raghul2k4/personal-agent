# Personal Agent

A Windows-first desktop AI companion and personal operator.

This repository is in **Slice 0** of the plan in [`PLAN.md`](./PLAN.md). The current
build is a Tauri shell that reports its native status; the Python agent, model bridge,
tools, memory, MCP, and mobile companion are not implemented yet. See
[`ROADMAP.md`](./ROADMAP.md) for what lands next.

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
```

## Run

```powershell
.\scripts\dev.ps1
```

`dev.ps1` loads the Visual Studio environment before starting Tauri so the MSVC
linker is available.

## Verify everything

```powershell
.\scripts\check.ps1
```

This runs TypeScript typecheck, lint, production build, Python tests, and Ruff.
It does **not** compile the Rust shell; use `cargo check` in `apps/desktop/src-tauri`
for that.

## Layout

```
apps/desktop/    Tauri 2 + React + TypeScript UI
apps/agent/      Python runtime (FastAPI bridge, agent, tools, memory, storage)
packages/contracts/  Shared TypeScript contracts
scripts/         Developer helpers
```

## Documentation

- [`PLAN.md`](./PLAN.md) — slice-by-slice implementation plan (source of truth)
- [`ARCHITECTURE.md`](./ARCHITECTURE.md) — architecture and communication flow
- [`SECURITY.md`](./SECURITY.md) — permission and approval model
- [`ROADMAP.md`](./ROADMAP.md) — milestone status
- [`AGENTS.md`](./AGENTS.md) — project vision and engineering rules
