# Golden Jobs

Five representative long jobs that prove (or disprove) Job Runner reliability
with strict, deterministic artifact checks. A job passes only when:

1. the Job Runner ends in `succeeded`,
2. the job's Markdown report file exists, and
3. every file/content check for that job passes.

Model claims never count as evidence.

## Run

```powershell
# All five on the free gateway (isolated agent on port 8790, temp DB/workspace)
apps\agent\.venv\Scripts\python.exe scripts\golden_jobs.py --results docs\golden-jobs\2026-12-09.json

# Rerun only the failures after a fix (results merge; history is kept)
apps\agent\.venv\Scripts\python.exe scripts\golden_jobs.py --only summarize_notes,csv_report --results docs\golden-jobs\2026-12-09.json

# Offline on a local Ollama model instead of the gateway
apps\agent\.venv\Scripts\python.exe scripts\golden_jobs.py --local --only csv_report --results docs\golden-jobs\2026-12-09.json
```

Exit code: `0` selected jobs all passed, `1` at least one failed,
`2` harness/agent error. Each run rewrites the sibling `.md` summary table
and merges into the `.json` evidence file.

## The five jobs

| Id | What it proves |
|---|---|
| `write_verify` | Write a file, read it back — exact content |
| `organize_files` | Create folders, move files by extension, write an index |
| `project_pack` | Create a folder with three files of specified content |
| `summarize_notes` | Read several notes, synthesize one facts file |
| `csv_report` | Read a CSV, compute totals, write a correct report |

## 2026-12-09 first run

3 of 5 passed on the free gateway (`write_verify`, `organize_files`,
`project_pack`) with every artifact check green. `summarize_notes` and
`csv_report` were blocked by gateway quota
(`PROMOTION_MODEL_LIMIT_REACHED`, HTTP 429 across all free models probed) —
an external limit, not step logic. The run also exposed and fixed:

- weak 429 backoff in the provider (now 2s/4s/8s/16s/16s over 6 attempts),
- over-fragmented planner steps, and
- false step success on prose alone (steps now require successful tool use;
  write/create/move-class steps require a successful write/execute tool).

Rerun the two blocked jobs with `--only summarize_notes,csv_report` once
gateway quota resets.

Offline reruns of those two on local `qwen2.5:1.5b` (three generations)
exposed the engine's worst failure mode: steps reporting success on prose
alone while writing nothing. The completion gate now pauses such steps
honestly; the 1.5B model still would not reliably use tools on retry, so
those two jobs remain failed (latest entries above, runtime `local`) —
recorded as-is rather than chased with more prompt tuning.
