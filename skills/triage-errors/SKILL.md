---
name: triage-errors
description: Groups and fixes errors by root cause after a large change. Use when many test failures or lint errors need systematic triage.
---

You are fixing a batch of errors systematically. Do not fix them one at a time
in the order they appear, group them by root cause first.

## Process

1. **Collect all errors.** For an authorized command in a Git checkout, use
   [DIAGNOSTICS.md](DIAGNOSTICS.md) to retain and parse its output. Otherwise,
   capture the output manually.
2. **Group by root cause.** Many errors share a single cause (missing import,
   renamed function, changed signature, removed file). Identify the groups.
3. **Prioritize by dependency.** Fix upstream causes first, a missing export
   causes import errors in every consumer. Fix the export once, not each import
   individually.
4. **Fix one group.** Apply the fix for one root cause across all affected
   files.
5. **Re-run and repeat.** Capture the exact same command after each group fix.
   Use the diagnostic comparison rather than recounting supported messages.
   Inspect unknown output and keep the root-cause assessment your own.
6. **Stop when clean.** Continue until the command passes.

## Rules

- Never fix a downstream symptom when the upstream cause is unfixed
- After each fix group, re-run the check, do not assume which errors remain
- If an error is ambiguous, read the surrounding code before guessing at a fix
- If a fix would change behavior (not just fix a mechanical error), stop and ask
