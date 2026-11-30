# End-of-day update — 30 Nov 2026

## Status

Before this update, `main` was clean at `f9c0cd3`. **19 feature/fix commits
landed today.** 253 Python tests pass; Ruff, `npm run typecheck`, `npm run lint`
and `cargo check` are clean.

The current source is ahead of the last installer:
`Companion_0.1.0_x64-setup.exe` (112.91 MiB) was built earlier today and contains
the animated companion and the Ollama download fix, but **not** the Colibri
tooling, download progress bar, or hybrid routing. Rebuild when you want those
in a distributable `.exe`.

---

## What shipped today

| Area | Highlights |
|---|---|
| Companion presence | Frameless always-on-top window, four SVG designs (Blob/Cat/Ghost/Robot), slow sleepy blink, no mouths, Alt+Shift+P show/hide and Alt+Shift+O design cycle |
| Interactive bubbles | Approval bubbles resolve through the real broker with Once/Task/Always/Deny; question chips send real chat messages; contextual and idle questions; plain-text bubble content only |
| Local models | Fixed the `/v1` bug that made **every** download fail; valid Ollama tags; installed-tag dropdowns instead of hand-typed IDs; auto-select after download |
| Routing | Cloud / Hybrid / Local switch; hybrid picks local or cloud per workload; failed runtime retries once on the other with visible activity events |
| Downloads | Background jobs with percentage + MB/s progress bar; two simultaneous pulls are queued, not interleaved |
| Colibri | Project-local tooling at `tools/colibri/` (gitignored), `scripts\colibri.ps1`, hardware report. **No model downloaded** — 7.24 GB RAM with 0.43 GB free; only two models fit and both are tight |
| MCP / memory | Remote transports, per-tool permissions, intent routing, OAuth PKCE, and the Markdown-truth memory layer landed earlier in the day |

Key commits: `823559e` (vision tags), `1f36594` (presence), `1e29d7e` (Ollama
root fix), `31dda32` (presets + bubbles), `c0a2795` (slow blink), `063bb91`
(square Blob), `868e074` (local ids + pickers), `3610565` (Colibri + progress),
`f9c0cd3` (hybrid + queue). Full history: `git log --oneline -19`.

---

## Live verification performed

- Downloaded `moondream:1.8b` (1.7 GB) through `/models/pull`; catalog marked it
  installed; the model answered a chat completion.
- Local chat streamed a verified reply from `llama3.2:latest` with local mode on.
- Hybrid turn emitted `runtime-selected: local`, then `runtime-fallback` after
  the local tag was missing, then streamed the cloud reply.
- Two pull jobs started together: the second reported `queued`; progress polled
  from `pulling manifest` through 100%.
- Browser harness screenshots checked all four presets, approval/question
  bubbles, X eyes on error, happy eyes on done, and the progress bar (mocked
  status, no download started).
- Installer built and printed: `Companion_0.1.0_x64-setup.exe`, 112.91 MiB.

---

## Known limitations

- Installer is stale relative to the last three commits and unsigned.
- Your saved chat model points at a tag that is not installed; hybrid fell back
  to cloud. Pick an installed tag in Settings → Local models → Chat.
- Colibri has no model installed. RAM (7.24 GB total, ~0.43 GB free) and the
  integrated Radeon (2 compute units) make even the fitted models slow.
- PyInstaller emitted optional hidden-import warnings; the installed build has
  not been smoke-tested after installation.
- Companion visual checks were done in the browser harness, not inside the
  packaged Tauri window.

---

## Next

1. Rebuild the Windows installer with the hybrid/queue/Colibri code.
2. Select an installed tag for chat (and confirm vision) in Settings.
3. Only if RAM/storage improves: install `inkling2-mini-iq2` (9.1 GB) with
   `scripts\colibri.ps1 install-model -Model inkling2-mini-iq2 -Yes`.
4. Resume Phase 7: make check-ins actually run, then voice controls.
