# Colibri (optional local runtime)

Colibri is installed **project-locally** at `tools/colibri/`. It is a third-party
tool and is **gitignored** — we do not vendor or modify its source. Its OpenAI-
compatible API lives at `http://127.0.0.1:8000/v1`.

**Current state:** tooling installed, hardware report run, **no model downloaded**.
There is not enough spare RAM or disk on this machine for a comfortable setup.

## Commands

```powershell
scripts\colibri.ps1 status        # configured / server / install state (JSON)
scripts\colibri.ps1 list          # every model scored against this machine
scripts\colibri.ps1 start         # start the configured server in the background
scripts\colibri.ps1 stop          # stop it
scripts\colibri.ps1 install-model -Model <id> -Yes   # explicit download only
```

`install-model` refuses to run without `-Yes`, because model files are 9 GB–1.5 TB.
Downloads resume if interrupted. The download progress bar in **Settings → Local
models** tracks Ollama pulls; when a Colibri model is installed its `done/total/
rate` values from `coli status --json` can be surfaced the same way.

## Hardware report (2026-11-30)

| Item | Value |
|---|---|
| RAM | 7.24 GB total, 0.43 GB available at measurement |
| Disk | 55 GB free |
| CPU | AMD Ryzen 3 7320U, 4 physical / 8 logical cores, AVX2 |
| GPU | Integrated AMD Radeon, 2 compute units, ~2.6 GB budget |

Of 17 catalog models only two fit, both marked `tight`:

| Model id | Download | Min RAM | Estimated speed |
|---|---:|---:|---:|
| `inkling2-mini-iq2` | 9.1 GB | 4 GB (12 GB recommended) | ~3.6 tok/s |
| `inkling2-mini` | 18.3 GB | 6 GB (21 GB recommended) | ~1.8 tok/s |

Everything else (Qwen3-Coder 30B, Qwen3.6-35B, GLM-5.x, DeepSeek V4, Kimi K3)
requires 8–120 GB RAM and is rejected by Colibri's own checker.

## Wiring in this app

Settings → Local models → **Server** has Ollama and Colibri buttons. Choosing
Colibri sets `http://127.0.0.1:8000/v1` and, if the server is running, fills the
workload dropdowns with its model ids. The same local provider is used for both
servers, so tool calling and streaming work the same way.

No credential is stored for Colibri; the app sends a dummy `local` key, which is
what OpenAI-compatible clients do by convention. Never expose port 8000 outside
the machine — set `COLI_API_KEY` if you must.
