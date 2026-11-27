# End-of-day update — 27 Nov 2026

## Status

At the time of writing, `main` was clean at `2a62ee3`; this update was committed
as `85b9b6a`. **27 feature/fix commits landed today.** 156 Python tests pass,
Ruff is clean, `npm run typecheck` / `lint` pass, and `cargo check` passes.

The current source is ahead of the last installer: `Companion_0.1.0_x64-setup.exe`
was built at **15:07** (54.91 MiB). Everything after that time — local models,
offline voice, the global overlay, UIA and several fixes — is currently
**dev-only**. Rebuild when you want a distributable `.exe`.

---

## What was fixed

- Dead model calls: Kilo session JWTs now use `x-api-key`; classic keys use Bearer.
- Tool calls were silently dropped (nested `function` shape) — fixed.
- Capability questions only exposed a few tools — fixed by exposing the full catalogue.
- Installed app token mismatch / 401 and stale agents holding port 8787 — fixed.
- Windowless agent crashed because Uvicorn called `isatty()` on `None` — fixed.
- Raw tool output (60 UIA elements) dumped into chat — capped at 200 chars.
- `dev.ps1` now reuses a live bridge, reclaims stale ports, and supports `-SkipTauri`.

---

## Slices completed today

| Slice | Highlights |
|---|---|
| P0 | Conversation history + rolling summaries, memory panel, context meter, retry/cancel |
| P1 | Personality editor, per-workload model routing, tool risk cards, approval reasons |
| P2 | Screen capture + Nemotron VL, window control, mouse/keyboard, document readers, Playwright browser tool |
| P3 | Scheduling engine, Google writes (events/drafts/Docs), cron/file/app triggers, OS notifications, report generation |
| P6.1 | `Alt+Space` frameless context overlay with window/clipboard/selection awareness |
| P6.2 | `ui_automation` by element name/role via InvokePattern / ValuePattern |
| P6.3 | Offline voice: faster-whisper STT, Piper or Windows SAPI TTS, `Ctrl+Shift+M` push-to-talk |
| P6.5 | Local Ollama/LM Studio provider, in-app model library with sub-2B picks, download/remove |

Local project skills under `.agents/skills` plus `skills-lock.json` are now tracked.

---

## Live verification performed

- Google OAuth consent flow with your account; connected Calendar/Gmail/Drive.
- Real tool calls: Calendar, Gmail search, Drive search, screen capture + vision,
  browser read, document read, Downloads file access.
- UIA found and set the value of Notepad's `Text editor` without coordinates.
- Offline TTS produced a valid 133 KB `RIFF` WAV with no network.
- Installed app: silent install, windowless agent, `/health` OK, no console, no 401.
- `/models/catalog`, `/settings/local-model`, `/voice/status` verified in dev.

---

## Known limitations

- Installer is stale and unsigned (SmartScreen warning).
- Google OAuth app is unverified; consent shows a warning, and drafts/Docs need one reconnect.
- Mobile companion is same-network loopback only; no Supabase/FCM.
- Free vision models can misread small text or hallucinate UI details.
- Electron apps like WhatsApp Desktop may not expose reliable UIA edit controls;
  fallback is screen capture + coordinate input.
- P6.4 proactive briefs, P4 mobile/cloud and P5 release hardening remain.

---

## Next

1. Rebuild and reinstall the installer when you want today's features in the `.exe`.
2. P6.4 proactive briefs (pre-meeting, Downloads digest, long-task alerts).
3. P5 code signing, onboarding and diagnostics.
