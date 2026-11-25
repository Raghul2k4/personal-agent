# Architecture

> Source of truth for design decisions and the slice plan: [`PLAN.md`](./PLAN.md).
> This document describes the intended architecture and marks what exists today.

## Layers

| Layer | Technology | Status |
|---|---|---|
| Desktop shell | Tauri 2 + Rust | Slice 0: window + `get_status` command |
| Desktop UI | React 19 + TypeScript + Tailwind 4 + shadcn-style primitives | Slice 0: shell status panel |
| Shared contracts | `packages/contracts` (TypeScript) | Slice 0: `ShellStatus` |
| Agent runtime | Python 3.10+, FastAPI (planned) | Slice 0: package + health probe only |
| Local storage | SQLite (planned) | Not implemented |
| MCP manager | Python MCP SDK (planned) | Not implemented |
| Cloud | Supabase (planned) | Not implemented |
| Mobile | Flutter (planned) | Not implemented |

## Communication flow (intended)

1. React UI calls a Tauri command.
2. The Rust shell forwards requests to a FastAPI service bound to `127.0.0.1` with a
   per-session token. Responses stream back to the UI over SSE.
3. The Python agent loads recent conversation + relevant memory from SQLite, then
   either answers directly or calls a tool through the single tool registry.
4. The registry checks the tool's permission class; sensitive/destructive/send/share/admin
   actions pause at an approval gate and write an audit row before execution.
5. Results are persisted and rendered in the Activity Center.

Slice 0 implements only step 1's local IPC path (`get_status`); the bridge in step 2
arrives in Slice 1.

## Boundaries

- **Local-first:** conversations, memory, tools, terminal, file access, MCP connections,
  and system monitoring stay on the desktop. The app must work offline.
- **Cloud is a convenience:** Supabase handles auth, pairing, sync metadata, and the
  mobile relay. It is never required for core operation.
- **One execution path:** models cannot call OS capabilities directly. Every tool goes
  through the registry, which is the single enforcement point for permissions and audit.
- **Memory ≠ history:** raw conversation history and structured memory are separate stores.

## Repository layout

See [`PLAN.md`](./PLAN.md) §5. The npm workspace root owns `apps/desktop` and
`packages/contracts`; the Python package lives in `apps/agent` with its own venv.
