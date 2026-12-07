# Commit an owned change

Use the pinned helper only for the active draft-first `commit` assignment.
Write private JSON with `message` (the intended conventional commit message
under the consuming project's rules) and `paths` (the exact Git-relative files
to commit, including both sides of a rename). Use an empty list only when
there is nothing to stage and HEAD already identifies the accepted revision.
Do not include unrelated staged or unstaged changes. The helper verifies the
assigned worktree, approval and source bindings before staging. It invokes
normal Git hooks and signing and does not push, merge, amend, or reset.
If a hook rewrites the message, the helper verifies the commit against this
attempt's Git reflog entry and records the observed message digest.

Copy the returned `data` into the existing report. On interruption or a lost
response, inspect the retained `operations/<assignment>/commit.json` in the
run store and reuse the exact request. A matching observed commit is returned
without another write to Git. A failed hook leaves owned staging available
for recovery: correct the hook environment and retry without changing the
message, path list, or verified snapshot. If HEAD, source, or unrelated
staging changed, report the actual state and follow the run's existing
reconciliation procedure; never discard work to clear a mismatch.

For an older or disabled helper, use the existing manual commit role under
the same ownership and approval constraints.
