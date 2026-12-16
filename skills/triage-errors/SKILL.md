---
name: triage-errors
description: Use when many test failures or lint errors need systematic triage. Groups and fixes errors by root cause after a large change.
metadata:
  author: Mark Jubenville
  tags: [errors, triage, debugging]
---

# Triage errors

You are fixing a batch of errors systematically. Do not fix them one at a time
in the order they appear, group them by root cause first.

## Process

1. **Collect all errors.** For an authorized command in a Git checkout, use
   [DIAGNOSTICS.md](DIAGNOSTICS.md) to retain and parse its output. Otherwise,
   capture the output manually.
   If a comparable result is readily available from base-branch CI or an
   existing base worktree, report errors already present there separately
   in one line and do not fix them as fallout. If no comparable result is
   available, report the baseline as unknown, not clean. Never stash or switch
   branches over the user's work to obtain it.
2. **Group by root cause.** Many errors share a single cause (missing import,
   renamed function, changed signature, removed file). Identify the groups.
3. **Prioritize by dependency.** Fix upstream causes first, a missing export
   causes import errors in every consumer. Fix the export once, not each import
   individually.
4. **Fix one group.** Apply the fix for one root cause across all affected
   files.
5. **Verify each group fix.** Capture the exact same command and compare it
   with the capture immediately before the fix. Use the diagnostic comparison
   for supported messages and inspect unknown output manually. Keep the fix
   only if the evidence shows that the group's errors cleared and no new
   errors appeared. Otherwise undo only that group's own edits, never restore
   whole files, and recheck the grouping before a later attempt. The helper
   supplies diagnostic evidence, not a root-cause or rollback decision.
6. **Bound the retries.** A pass attempts each currently eligible group at
   most once. Stop when the command passes, no eligible groups remain, or
   two consecutive passes do not demonstrate a reduction in outstanding errors.
   Report the remaining groups with evidence, including deferred groups
   and any checks that could not be compared.

## Rules

- Never fix a downstream symptom when the upstream cause is unfixed
- If an error is ambiguous, read the surrounding code before guessing at a fix
- If a fix would change behavior rather than correct a mechanical error,
  defer that group, record why with evidence, and continue the other groups.
  If a human is available, ask about the decision without blocking other work.
