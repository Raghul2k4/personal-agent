# Cowork-Lite Job Runner

## Problem Statement
How might we, with only free models and one developer, reliably finish long
multi-step desktop/office jobs end-to-end with as little babysitting as Claude
Cowork — for an audience of exactly one (the developer, daily)?

## Recommended Direction
**Durable Job Runner.** Do not clone Cowork; Cowork's moat is frontier paid
models. Win the different fight: the same job loop for $0/month, on the user's
own folders/data, inside pre-approved boundaries, with deterministic glue code
owning reliability.

Chat stays for talking. A new **Job** object owns long work: goal → user-approved
plan → persisted steps → pause/resume/cancel → step + time budgets → final
verified report. Execution reuses the existing seamless machinery
(plan-and-apply approvals, task grants, per-step verification, LangGraph
checkpoints, audit chain). Scheduled templates reuse the automation engine.
Intelligence is spent sparingly: a free reasoning model for planning and final
verification (two calls), cheaper/free models for step execution — money is the
scarce resource, so retries and verification calls are budgeted, not unlimited.

## Key Assumptions to Validate
- [ ] Free gateway models follow 10+ step plans well enough with per-step
      verification + bounded retries. Test: 5 golden jobs run end-to-end.
- [ ] Pinning one specific free model per job avoids router swaps
      (`kilo-auto/free` is a router) wrecking mid-job consistency.
- [ ] The user will pre-approve a scope (folder + tool classes) per job
      template; the hard floor (`delete/send/share/admin` always ask) remains.
- [ ] Windows is awake when scheduled jobs fire; sleep is reported as a missed
      run, never silently swallowed.
- [ ] Persisted job state survives app restart/crash and resumes at the correct
      step. Test: kill mid-job, restart, resume.

## MVP Scope
- Job lifecycle: create (goal + workspace folder + budgets) → generated plan →
  one approval → execution with per-step verification → pause/resume/cancel →
  final verified report (Markdown in the workspace folder).
- Durable SQLite job/step state; running jobs are resumable after restart.
- Scheduled templates for the developer's real routines: morning
  briefing + plan, inbox triage (draft-only), evening review.
- Weekly golden-job harness: 5 representative jobs, pass/fail log.
- Desktop Jobs panel: create, list, approve plan, pause/resume/cancel, report.

## Not Doing (and Why)
- Public release/distribution — v1 is one user; support would eat the time budget.
- Polished slide/doc generation — artifacts are evidence (report file), not the product.
- Unlimited autonomy — hard floor and scope grants stay; trust is earned via the harness.
- Training/fine-tuning a local model — free gateway models + routing are enough to test the thesis.
- Mobile job-start — companion exists; remote job control comes after the engine proves reliable.
- Vector-store/memory overhaul — current Markdown-truth memory is sufficient.

## Open Questions
- Which 5 golden jobs define "long tasks finish"? (Pick from real weekly work.)
- Default per-job budgets: max steps? max minutes? max model calls?
- Should scheduled jobs pin a specific free model, or accept router variance?
