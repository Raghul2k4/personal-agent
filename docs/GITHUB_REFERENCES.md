# GitHub references and what we borrow from them

**Status:** source reviewed on **2026-11-29** via Composio GitHub tools
(`GITHUB_GET_RAW_REPOSITORY_CONTENT`, `GITHUB_SEARCH_CODE`), account
`riyah2k4-hash` / `github_arrant-dannie`. Earlier shortlist came from Agent Reach
(GitHub search + READMEs). This document records *what we read* and *what we
intentionally adopt* — not a dependency list.

Rule: **borrow patterns, never vendor code.** Our permission registry, approval
scopes, checkpoints and local-first constraints stay authoritative.

---

## 1. Windows desktop control

### `deploymenttheory/windows-mcp-server` (MIT, Go)
Source read: README and `internal/desktop/com.go` at commit `3da251ab`.
**Trial run on 2026-12-01:** release v1.4.0 amd64 (SHA-256 verified) installed
at `tools/windows-mcp-server/`, registered in our MCP manager via
`POST /mcp/servers`, connected successfully, and discovered **21 tools** through
`/mcp/tools`. No build was needed (Go is not installed); we used the signed
upstream release binary. Trial registration was removed afterwards.

Trial comparison on Notepad:

| Check | windows-mcp-server | Our `ui_automation` |
|---|---|---|
| Window discovery | `Snapshot` listed 6 windows, foreground title, pid and 22 labelled interactive elements | `list` returned window/control tree with bounds |
| Type into Notepad | `Type` reported "Typed 17 characters" | `set_value` verified after 1 attempt |
| Read back the value | `GetText` by name `"Text editor"` failed — the Notepad editor is a `Document`, not a labelled interactive element | `read` by name returned `DocumentControl 'Text editor': our-app-trial` |
| Extra controls | Personas, device-policy engine, hash-chained audit, egress allowlist, kill switch | Our approval broker, risk scopes, audit log |

Conclusion: their snapshot/labelling and security stack are worth borrowing; our
name-based UIA read is stronger for document controls. Keep our engine, adopt
the labelled-snapshot idea and policy/audit concepts selectively.

**Adopted 2026-12-01:** numbered labels are now in our `ui_automation` tool
(`label` argument, descriptors re-resolved each action), and
`CoInitializeSecurity` now runs on the STA thread before COM objects. Both were
implemented against our own engine with tests and live checks. The
policy/egress/kill stack was *not* adopted — our approval broker already covers
gating, and device posture checks need admin rights we intentionally avoid.

Verified patterns:

| Pattern | Why it matters here |
|---|---|
| One dedicated OS thread, `runtime.LockOSThread()`, `CoInitializeEx(COINIT_APARTMENTTHREADED)`, **never** `UnlockOSThread` | COM objects are apartment-affine. When the loop ends the runtime retires the thread instead of recycling COM state. We currently `CoInitialize`/`CoUninitialize` per worker call — functional but weaker. |
| Every COM/UIA/input call submitted through `Desktop.Do(fn)` onto a serialized job channel | No cross-thread UIA use, no apartment deadlocks, deterministic ordering. |
| `CoInitializeSecurity` on the first COM thread **before any COM object** | Without it, out-of-proc COM (WMI) fails with `WBEM_E_ACCESS_DENIED`. |
| Per-monitor-v2 DPI awareness before any window/coordinate work | Otherwise Windows virtualizes coordinates and clicks/screenshots are offset on high-DPI displays. |
| `safeCall` turns panics into errors | A single malformed call cannot kill the automation engine. |
| `lastState` snapshot guarded by a mutex; fresh `Snapshot` after UI changes | Label-based targeting resolves against a known tree, and verification uses a new tree. |
| Visual overlays (green focus, orange click flash), click-through | Transparency without stealing input. |

Their README also states an important platform boundary: the secure desktop
(lock screen, UAC prompts) and elevated apps under UIPI cannot be driven from a
normal user-session process. Our docs must say the same rather than implying
universal control.

**Adopt:** the STA engine design (slice 1 below), DPI awareness, panic
containment, fresh-snapshot verification, and the Invoke-before-Click rule we
already partially implement.

### `sandraschi/windows-computer-use-mcp` (MIT, Python)
README reviewed. Closest stack match to ours (pywinauto + FastMCP + Tauri/NSIS).

Borrow ideas only:
- Adaptive element locator cascade: title → `auto_id` → `control_id` → class → OCR.
- Macro record/replay with outcome verification.
- Mission loop: plan → execute → retry → verify → report.
- `docs/SAFETY.md` as a checklist for HITL / kill-switch / sandbox guidance.

Do **not** adopt: their broad "autonomous mission" surface without our approval
gates.

### `CyanQX/Windows11-mcp` (MIT, Python)
README reviewed. Small fork of Windows-MCP focused on "every action verified".
Use as a diff target when our verification messages need work.

---

## 2. Memory (Phase 4)

### `tigerless-labs/agent-memory` (MIT, Python)
Source read: `packages/core/src/agent_memory/core/database.py` and `CLAUDE.md`
at commit `2648ba02`.

Verified design:

- **`database.py` header:** *"Every table here is a cache — deleting the file
  loses no knowledge."* Markdown files on disk are truth; SQLite is disposable.
- Two FTS5 surfaces: `chunks` (active retrieval) and `history` (only read by
  `--as-of`). A `records` row exists even for invalid files, so supersede chains
  resolve without touching the tree.
- Metadata fields: `valid_from`, `invalid_at`, `superseded_by`, `weight`,
  `links`, `provenance`; `content_hash` for rebuild detection; `access_log`;
  optional `vector_files` / `vector_chunks`.

Invariants we adopt for our memory layer:

1. Markdown (or other user-readable files) are the single source of truth; every
   index is a rebuildable cache.
2. Single write path: validate → hash-diff → reindex. Two write paths eventually
   diverge.
3. Reads never mutate truth files; usage goes to an access log.
4. Raw material is append-only; distillation is a projection, not a move.
5. The core contains **no LLM client** — intelligence lives in the executor
   layer, which uses the host's own configured model.
6. Manage never destroys information: rule-only changes, then new files /
   invalidation with per-sleep caps; physical deletion is human-only.
7. File boundary = invalidation atom (active or invalid, nothing between).
8. Adapters carry zero algorithm — CLI, MCP and UI collapse to the same calls.
9. Agent prompts are positive-only: state what to write, not what to avoid;
   naming a behavior primes it.

### `mem0ai/mem0` (Apache-2.0)
README reviewed. Borrow concepts: single-pass ADD-only extraction, entity
linking, multi-signal retrieval (semantic + BM25 + entity), temporal reasoning.
Do **not** adopt the library: it defaults to OpenAI models/embeddings and its
published benchmark numbers are for the hosted platform, not OSS.

---

## 3. Evaluation

- `xlang-ai/OSWorld-V2` (Apache-2.0) — long-horizon desktop tasks; template for
  a deterministic UI regression suite.
- `trycua/cua` (MIT) — computer-use drivers and Windows sandbox for safe testing.
- `reacher-z/Awesome-CUA` — reading list for GUI grounding.

---

## 4. Planned slices from these references

### Slice STA-1 — single STA desktop engine (implemented 2026-11-29)
1. **Done** — `desktop_engine.py`: one dedicated thread, `CoInitialize`, DPI
   awareness, serialized `submit(fn)`, exception containment, clean shutdown.
2. **Done** — `ui_automation` now routes every call through that engine instead
   of per-call COM init/teardown.
3. **Deferred** — window/screen capture still uses direct GDI calls; DPI is now
   set process-wide by the engine, so routing those calls is an optimization,
   not a correctness fix.
4. **Done** — tests for serialization, exception containment and shutdown;
   live Notepad tool-calling turn verified end to end.
5. **Done** — `CHANGELOG.md` and `docs/SEAMLESS_AUTOMATION.md` updated.

### Phase 4 memory
MEM-0, MEM-1, MEM-2 and MEM-3 implemented 2026-11-30. Apply the nine invariants
above when implementing the memory layer. Keep it local-first and separate from
raw conversation history.

---

## 5. Composio agents: source projects reviewed 2026-11-30

Read via Agent Reach (GitHub) and Composio docs. Not vendored; no account or
API key used. Adoption plan:
[`docs/COMPOSIO_AUTONOMY_PLAN.md`](./COMPOSIO_AUTONOMY_PLAN.md).

### `ComposioHQ/composio` (MIT, 31.4k) — tool provider

| Pattern | Why it matters here |
|---|---|
| Per-user sessions with `create()` / `use()`, instead of tool calls bound to a raw user id | Our MCP manager already models connections per user; sessions give a natural mapping |
| `mcp: true` → hosted MCP URL + headers | Reuses our existing MCP transport, permissions and health checks rather than adding a provider SDK |
| Direct-tools preset → one URL exposing only an explicit tool allowlist | Autonomy bounded by server-side scope, not by prompt instructions |
| Managed auth handles OAuth and refresh; credentials never exported | Fits our keyring-only secret rule |
| `no_elicitation_support_fallback: "deny"` | Our MCP client has no elicitation; fail closed at Composio and decide locally |
| Meta tools for discovery instead of dumping 1000+ tool definitions | Matches our intent router |

Do **not** adopt: SDK-side `beforeExecute`/`afterExecute` gating over MCP (those
hooks do not run), user-wide API keys, or unrestricted `require_approval: never`
outside a written policy. Python SDK requires 3.11+ while our venv is 3.10 — use
the v3.1 REST API until that changes.

### `ComposioHQ/trustclaw` (MIT, 925) — secure 24/7 agent

Adopt the **security and continuity patterns**, not the cloud-only deployment:
OAuth-only connections (no stored passwords), isolated execution, 3-layer
context (prune → memory flush → summarise), cron runs, rate limits/caps, full
action audit, and one-click revocation. Its remote sandbox is *not* adoptable
for a PC operator — we need local tools — so we compensate with hard denies and
our approval gate for shell/write/send actions.

### `composio-community/open-dot` (738, no license) — desktop agent

Closest architectural match to us and **read-only reference only** (no license
file, so no code copying). Adopt the ideas:

- local server inside the desktop app, thread per conversation
- approval cards that **pause and resume** a run (we already have the event shape)
- per-tool risk levels plus a small reviewer model checking user rules
- encrypted vault where the model never sees passwords
- scheduler, Composio triggers, SQLite, and one live event stream
- system prompt rebuilt each turn from rules, memory, skills and routines

This is the source for our new autonomy gate and approval UX.
