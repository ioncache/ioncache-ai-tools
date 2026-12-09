# Maintained discovery ledger

From the reviewed Git worktree, run `../../scripts/review_triage_ledger.py`
relative to the installed skill, with `python3` and its resolved absolute
path. The helper never launches a model or edits the reviewed worktree. For
non-Git targets, an explicitly selected `REVIEW_LEDGER.md`, or an opt-out on
`init`, follow [LEDGER.md](LEDGER.md). Never start a replacement run to bypass
an unreadable or incomplete checkpoint.

`init [--max-rounds N]` takes JSON on stdin with `scope` (`target`, `base`,
`exclusions`), the original `invocation`, and `support`, the list of absolute
local evidence paths. Resolve `target` to a precise reviewer-readable scope,
including comparison roles for branch or PR reviews. Use `null` for `base`
when there is no comparison. The helper pins Git's whole tracked and
non-ignored worktree snapshot conservatively, even for a narrower target.
Use `--storage` only to select a durable private location outside repositories.

`status ABSOLUTE_LEDGER` replays the saved history and reports changed input
flags. Do not reuse decisions or launch another round against a changed
target. Recheck mutable external evidence separately; it is not contacted by
the helper. Cite versions, locations and observed facts in assessment evidence.

Use `apply ABSOLUTE_LEDGER --revision N` with one JSON event on stdin. Reuse
the prior event and revision after a lost response, not a fresh reservation.

| `type` | Additional fields and effect |
| --- | --- |
| `reserve` | None. Consumes a round and returns the exact assignment under `round.assignment`. Send only that text to the fresh read-only reviewer. |
| `register` | `round`, `worker` (observed native identity or `null`). A reserved or reviewing round is not permission to relaunch. Recover its original launch or mark it incomplete when the response cannot be recovered. |
| `response` | `round`, the untouched `response`, and `candidates`, an ordered list of candidate strings. Use `fail` instead for missing or partial responses. |
| `assess` | `round`, zero-based `candidate` index, and `assessment`. Checkpoint every candidate, including rejected and duplicate observations. |
| `finish` | `round`. Only when all candidates have been assessed and required verification is complete. Computes newly reportable IDs, material updates, totals, and quiet streak. |
| `fail` | `round`, `reason`, and `response` (retained partial response or `null`). Keeps the round spent and resets the streak. Stop and report the gap; only an explicit resume can continue discovery. |
| `delivered` | `round`. After delivering the finished or incomplete round report, record delivery. Read the new `outcome` before reserving. |
| `resume` | The user's explicit resume `invocation`. Clears a blocked checkpoint after delivery without refunding its round. Omit when the helper is already ready or recovering validation. |
| `cap` | Explicit new total `cap` and the user's `invocation`. Does not reset rounds or override a quiet stop. |
| `invalidate` | Refreshed absolute supporting `paths` and evidence-backed `reason`. Preserves history, marks conclusions stale, and resets the quiet streak. Finish or fail an in-flight round before invalidating. |
| `reassess` | `assessment` for one stale issue. Revalidates saved evidence without spending a round. |

An `assessment` contains `issue` (stable underlying-issue key), `summary`,
`location`, `trigger`, `consequence`, `evidence` (text list), `validity`, `kind`,
`reachability`, `risk`, `confidence`, `priority` (`P0`, `P1`, `P2`, `P3`, or
`none`), `action` (`Act`, `Decide`, `Investigate`, or `None`), `known` (Boolean:
belongs in Known issues not fixed here), `next_action`, `material_update`
(Boolean), and `reason`. Provide the judgments defined in WORKFLOW.md.
Duplicate observations use the same `issue`; a repeated candidate does not
become a material update without new consequential evidence.

Use the generated `report` for the round table and current findings. Use the
saved round response and progress to resume validation or delivery before
launching more discovery. Keep private evidence in the external ledger.
