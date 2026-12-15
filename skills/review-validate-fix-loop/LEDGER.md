# Ledger protocol

Resolve `../../scripts/review_ledger.py` relative to the skill directory.
Invoke the helper by its absolute path, quoted in the shell, from any directory
within the consuming worktree. Ledger arguments can be absolute or relative to
the worktree root, never the invocation directory. All helper results are JSON
on stdout; errors use stderr and exit 2.

```bash
python3 "/installed plugin/scripts/review_ledger.py" init \
  --objective "Correct the branch's behavior" --scope "branch changes and callers" \
  --base "<resolved-commit>" --max-loops 3 --max-fix-cycles 3
python3 "/installed plugin/scripts/review_ledger.py" status \
  "/absolute/private/reviews/<worktree-identity>/<run-id>/REVIEW_LEDGER.json"
```

`init` returns the ledger path and revision 0. `apply` accepts one JSON event
on stdin. Supply the revision from the latest successful response. A stale
revision is rejected; inspect history before retrying rather than duplicating
an event whose response was lost.

## Storage and legacy migration

Standalone runs default to
`$XDG_STATE_HOME/ioncache-ai-tools/reviews/<worktree-identity>/<run-id>/`,
or `~/.local/state/ioncache-ai-tools/reviews/` with the same suffix when
`XDG_STATE_HOME` is unset. The worktree identity hashes its canonical root path;
it does not place files there. Create ledgers and their `objects/` directories
outside every repository and Git metadata directory. Select an external
`XDG_STATE_HOME` if the default is unsuitable.

An autonomous-development assignment instead supplies its pinned `review_storage`
inside the private development-run store. Pass `--storage "<review_storage>"` to
`init`. An explicit destination does not require the unused default store to be
eligible; unmigrated legacy records still require migration first.
Resume the same run using its absolute returned path, never a fresh run to reset
counters. Storage location and worktree ownership are separate: mutations
and `status` still require the owning live checkout.

Ownership and its lock live under
`~/.local/state/ioncache-ai-tools/review-ownership/<worktree-identity>/`,
independently of `--storage` and `XDG_STATE_HOME`. They retain the selected
storage path, recovery declarations and per-run freshness witnesses, not raw
ledger history or snapshot objects. Initialization and live
mutations share this lock; changing storage cannot authorize another active run.
An active run in the default store is discovered when adopting older records.
Keep this directory with the retained review evidence when moving private state.

If that ownership directory is inside a repository, stop its writers and move
only that worktree's complete `<worktree-identity>` directory to unused external
storage, retaining its name. Symlink its original path to the new location;
leave other worktrees' ownership directories alone. If its ownership record
is damaged or its old store unavailable, inspect the retained evidence and stop
the native workers before restoring the binding to an existing ledger:

```sh
python3 "/installed plugin/scripts/review_ledger.py" recover-ownership \
  "/absolute/private/reviews/<worktree-identity>/<run-id>/REVIEW_LEDGER.json" \
  --reason "Restore the ownership binding from retained evidence" \
  --shutdown-evidence "Actual native worker shutdown evidence"
```

This archives the prior ownership record and records the recovery declaration.
It preserves ledger history and limits, and cannot displace a readable active
run in another store. Read-only inspection and closure remain available when
the ownership record is damaged. Shutdown evidence is a caller declaration,
not independent native-process verification.

Live history must match its independent `HISTORY-<run-id>.json` witness. The
witness records the latest ledger digest, event digests, outcome and storage
identities before the corresponding ledger or closure write, under the same
ownership lock. A valid older copy or caller-supplied revision cannot restore
spent loops or fix attempts. A current complete copy can recover unchanged.
Releasing any registered location keeps that run unavailable through other copies.
Closing a released run through a surviving copy does not rebind ownership away
from its replacement store.

An interruption before the witness write leaves the previous history usable.
If the witness advances but the ledger write does not finish, do not roll the
witness back or continue from older counters. Restore the exact latest history
if it survives; otherwise use `abandon`, or `release-ownership` for an absent
store, then a separately authorized counted retry. Missing or damaged witnesses,
including runs created before freshness tracking, cannot establish live
authority from a valid ledger alone. Use `inspect` for surviving evidence and
the same unavailable-spending recovery. Do not initialize a replacement for an
outstanding development assignment without retiring it and counting the retry.

If the entire recorded store is absent and no usable copy survives, stop all
native workers that could still use it. A missing or unmounted directory is not
shutdown evidence. Release its ownership to a different unused external store:

```sh
python3 "/installed plugin/scripts/review_ledger.py" release-ownership \
  --storage "/lost/reviews/<worktree-identity>" \
  --replacement-storage "/new/private/reviews/<worktree-identity>" \
  --reason "Inspected available backups; no usable history survives" \
  --shutdown-evidence "Actual native worker shutdown evidence"
```

Use the exact recorded storage path and actual evidence. The command refuses
a store that still exists, a different owner's storage, or a replacement with
existing contents. It does not inspect a missing ledger or create the lost
directory. It records the previous ownership, loss reason and shutdown evidence
in `RELEASE-*.json`, with failed outcome and unavailable allowance, before binding
ownership to the empty replacement. It does not reconstruct history, refund
spending or mark a review complete. Retry the same command after interruption
or a lost response.

Separately authorized new work can use `init --storage` with the returned
`replacement_storage`. The released path is no longer available for new
initialization, live continuation or acceptance, even if it reappears. Preserve
any returning history for `inspect`, `diff` or closure; its allowance remains
unavailable after the replacement finishes too. Audits mark returning evidence
as failed with unavailable allowance. If a complete retained copy exists,
use `recover-ownership` before releasing the store, preserving its counters.
For a development assignment, retain its controller accounting, retire the
unrecoverable assignment after shutdown, and reserve a counted retry. Do not
report the replacement ledger as completion of the old assignment.

`inspect` and `diff` read saved evidence without requiring that checkout:

```sh
python3 "/installed plugin/scripts/review_ledger.py" inspect "/absolute/private/reviews/<worktree-identity>/<run-id>/REVIEW_LEDGER.json"
python3 "/installed plugin/scripts/review_ledger.py" diff "/absolute/private/reviews/<worktree-identity>/<run-id>/REVIEW_LEDGER.json" \
  --from "<saved-snapshot>"
```

Use the actual returned path. `inspect` reports unknown live drift (`null`), not a
clean checkout, and cannot authorize acceptance. Keep the full run directory:
the ledger alone cannot reproduce its saved snapshots.
If a repository is later created around retained storage, these offline reads
remain available. Live `status` and mutations still reject that location.
Offline reads retain path, symlink, ownership and snapshot-integrity checks.

For a standalone active run whose storage becomes ineligible, stop its writers
and copy its complete run directory to an unused external destination, retaining
the `<worktree-identity>/<run-id>/` suffix. Include every file and `objects/`.
Use the copied ledger's absolute path with `status`, then continue with `apply`
at its retained revision. Do not initialize a new run or abandon readable history
just to relocate it. Keep the original evidence; writes there remain rejected.
For a development-controller assignment, use `recover-review-storage` from
`skills/autonomous-development/CONTRACT.md` instead: its storage pin must also
be updated before the copied evidence can be accepted.

Older `.review-loop/<run-id>/` directories are read-only to current mutation
commands. Before removing their worktree, stop the native workers and migrate:

```sh
python3 "/installed plugin/scripts/review_ledger.py" migrate \
  ".review-loop/<run-id>/REVIEW_LEDGER.json" \
  --shutdown-evidence "Actual evidence that the old workers and processes exited"
```

Migration locks both stores, copies and verifies every file into external
storage, publishes it before removing the source, and returns the new path.
It preserves schema-1 bytes, IDs, snapshots, events, objects, closure records
and consumed allowances. Corrupt evidence remains corrupt and unavailable.
Stop using older helper versions for that run. Worktree cleanup is safe only
after successful migration; already deleted history cannot be reconstructed.

Retrying an interrupted migration never overwrites the destination. An unchanged
copy or a verified continuation of its original history permits source cleanup;
conflicting destination evidence is preserved and reported. Empty legacy storage
is removed after the move. Old references resolve to the default external
destination after migration; use the returned absolute path in new reports.
Without the checkout, supply the absolute legacy path to `inspect` or `diff`.
Keep the same external state location when resolving old references.
Ledger migration does not rewrite original development reports or their approval.
Before source deletion, a private cleanup checkpoint pins the verified copy's
file inventory and original ledger bytes outside the run directory. An interrupted
deletion can resume after checking that checkpoint, the destination and remaining
source files, even when the source no longer replays. Changed evidence is retained,
not overwritten. Successful cleanup removes the checkpoint without changing the
ledger or its objects.

Initialization publishes the run directory only after its baseline is complete.
An interruption before publication may leave `.initializing-*` directories in
the external store. They contain no published run and do not prevent retrying `init`.
The helper preserves these abandoned artifacts; no manual cleanup is required
to continue. If publication succeeded but the response was lost, `init` reports
the existing run instead. Inspect that run with `status` and continue it rather
than replacing its history or limits. Missing or corrupt published ledgers
remain errors, not permission to start over.

If exact history cannot be restored, inspect the surviving evidence and stop
the run's native workers before closing it:

```bash
python3 "/installed plugin/scripts/review_ledger.py" abandon \
  "/absolute/private/reviews/<worktree-identity>/<run-id>/REVIEW_LEDGER.json" \
  --reason "Complete history cannot be recovered" \
  --evidence "Inspected retained reports and objects; no complete ledger copy exists" \
  --shutdown-evidence "Native host confirms this run's workers and processes exited"
```

Supply actual observations, not these example claims. `abandon` records a
terminal failed outcome in `ABANDONED.json`, without rewriting surviving history,
snapshots, or project files. Unknown spending stays unknown; the abandoned run's
remaining allowance is unavailable. It cannot resume or satisfy a completed
review. Readable, current ledgers use the ordinary `stop` event instead.
`status` and repeated `abandon` calls return the saved closure. A damaged closure
record is archived before replacement when history is unreadable or freshness
cannot be established. The independent witness preserves terminal unavailability
even if closure publication is interrupted or another copy survives.
An unusable symlink at the ledger entry can be abandoned without following,
removing or replacing it. Its target does not supply trusted history.
The run directory must still be real, owned storage. Closure status and audit
export retain this run as failed with unavailable allowance.

If the closure record is damaged but the ledger is readable, use:

```bash
python3 "/installed plugin/scripts/review_ledger.py" recover-closure \
  "/absolute/private/reviews/<worktree-identity>/<run-id>/REVIEW_LEDGER.json" \
  --reason "The closure record cannot be restored" \
  --evidence "Inspected the damaged marker and validated the surviving history" \
  --shutdown-evidence "Native host confirms this run's workers and processes exited"
```

Use actual evidence and stop the workers first. Recovery records a terminal
failed `stop` before archiving the damaged marker, unless the history is already
failed, stalled or limit-exhausted. Those terminal failures remain unchanged.
It retains findings, decisions, snapshots and consumed counters, without making
remaining allowance reusable.
If freshness is unavailable or the independent witness already records
abandonment, recovery repairs the unavailable-spending closure instead, without
rewriting surviving ledger bytes.
Even previously completed history becomes failed: a damaged closure is not
evidence that the run may resume or satisfy a review. Ordinary `stop` may also
downgrade a completed outcome to failed, but cannot reopen it.
Recovery refuses a valid abandonment record. If recovery is interrupted, retry
the command; neither an interrupted repair nor a lost response reopens the run.

Closure does not authorize another review. Further work needs a separately
authorized attempt within the caller's retained limits. A development controller
must retire or record the old assignment as blocked, then reserve a counted
retry before another ledger is initialized. Do not reuse exhausted or unknown
caller allowance. Other authorized work remains available.

```bash
python3 "/installed plugin/scripts/review_ledger.py" apply \
  "/absolute/private/reviews/<worktree-identity>/<run-id>/REVIEW_LEDGER.json" --revision 0 <<'JSON'
{"type":"start_review","actor":"coordinator","reason":"Begin all applicable standards and correctness passes"}
JSON
```

Every event requires `type`, `actor`, and a non-empty `reason`. Only the
fields below are accepted in addition to those common fields. The helper
adds `snapshot`, `sequence`, and `time`; do not supply them.

| Event | Additional fields | Use |
| --- | --- | --- |
| `start_review` | None | Begin a full review and consume one outer loop. |
| `finding` | `key`, `summary`, `locations`, `severity`, `evidence` | Add a candidate or append a duplicate observation. |
| `review_done` | `passes`, `checks` | Finish a full review and enter validation. |
| `decision` | `id`, `validation`, `disposition`, `severity`, `evidence` | Record a reasoned judgment, risk acceptance, reopening, or verified fix outcome. |
| `start_fix` | `findings`, `files` | Declare finding IDs and known worktree-relative file hints; consume an inner cycle. |
| `fix_done` | `results`, `checks` | Record results for every attempted finding and enter review-fixes. |
| `fixes_reviewed` | `passes` | Finish focused review and enter inner validation. |
| `advance` | None | Finish validation, enforce limits, or finish the run. |
| `stop` | `outcome` | Stop as `blocked`, `interrupted`, `failed`, or `stalled`. A blocked/interrupted run may be abandoned as `failed` or `stalled`. |
| `resume` | None | Reopen a blocked/interrupted run without changing allowances. |
| `reconcile` | `evidence` | Invalidate evidence after drift or required coverage changes outside fixing; settle completed focused outcomes first, or retain interrupted focused outcomes for fresh full verification. |

`locations`, `evidence`, and `findings` are non-empty string arrays.
`files` is a string array of normalized path hints, not globs or an edit allowlist;
it may be empty. Necessary discovered files are saved and reviewed in the actual
correction delta without changing finding IDs or allowances. `severity` is `High`, `Medium`,
or `Low`. A finding key describes the underlying cause and affected behavior,
not a changing line number. Reuse it only for the same issue.

Validation values are `valid`, `invalid`, and `uncertain`; newly discovered
findings start `pending`. Disposition decisions accept `open`, `ignored`,
`out_of_scope`, `fixed`, and `fix_failed`. `fix_done` sets `fix_applied`
automatically. Preserve truth separately from disposition; explain accepted
uncertainty and residual risk in the reason/evidence.

Ordinary `fixed` verification requires an applied correction in the current
cycle, passing checks, and completed review-fixes.
In full-review `validating`, it may instead reconfirm an invalidated pending/open
finding whose latest prior decision was `valid/fixed`, after fresh full coverage
and passing current checks. The caller supplies new independent resolution
evidence; ledger bookkeeping cannot establish its truth.

When a focused plan must be retired before `fixes_reviewed`, a fresh full
review may provide first verification instead. The finding must still be
pending/open after reconciliation. Its latest retained fix cycle must be in
an invalidated loop with no completed focused review, an `applied` result,
passing fix checks, and an after snapshot equal to the current snapshot.
No decision newer than that fix result may supersede it. Current full coverage
and checks must pass, and new independent outcome evidence must establish the
resolution. The ledger checks these recorded prerequisites, not their truth.

Resolve every `fix_applied` before `advance`. Settle completed focused outcomes
before coverage-change reconciliation; do not invent focused completion to
retire an invalid open plan.
Call `advance` before starting a further fix cycle. A failed attempt remains
actionable unless separately disposed of with justification. `status` reports
`failed_attempts`, a per-finding count of fix cycles that did not resolve the
finding: each `failed` fix result, and each applied fix that a later decision
leaves `open` or marks `fix_failed`. A cycle counts once per finding. The next fixer receives the earlier attempts, and two failures on one
finding return it to validation, as WORKFLOW.md describes. A `failed` result
for a claim the fixer could not reproduce before editing returns the finding to
validation after that one attempt.

## Evidence shapes

Pass entries require complete coverage, not merely a worker's exit status:

```json
{"name":"correctness","worker":"reviewer-1","result":"complete","evidence":"Traced changed call paths and boundary conditions in src/parser.py"}
```

`passes` is a non-empty array of those entries. Failed/partial passes cannot
advance the workflow. Record an incomplete `stop` instead.

Check entries have this shape:

```json
{"name":"python3 -m unittest tests.test_parser","result":"passed","evidence":"Collected and ran 8 tests in tests/test_parser.py; all 8 passed against the recorded snapshot"}
```

`checks` is a non-empty array. Results are `passed`, `failed`, `unavailable`,
or `not_applicable`. The last requires an actual reason, for example a
documentation-only change with no documentation test runner. Never relabel
failed or unavailable verification as not applicable.

`passed` evidence states how much relevant work ran, such as tests collected
and executed or files linted. A check that ran nothing relevant to the change is
`unavailable`, not `passed`, even with a zero exit status. Examples: a test
filter that matched zero tests, or a lint run over an empty file set:

```json
{"name":"python3 -m unittest tests.test_parser -k parse_empty","result":"unavailable","evidence":"Filter matched 0 tests; exit status 0 but no test ran"}
```

Rerun with a corrected filter or file set so relevant work runs, then record the
new result. Prefer commands where running nothing fails the command itself,
without `--passWithNoTests` or a trailing `|| true`. Manifest `expected` checks in the autonomous-development
[CONTRACT](../autonomous-development/CONTRACT.md) follow the same rule when
their results are recorded.

`results` maps every attempted finding ID to its applied/failed result:

```json
{"F001":{"result":"applied","evidence":"Preserved empty input while rejecting malformed delimiters"}}
```

For a correctness `Act` finding whose `done_when` names a cheap local check,
the evidence prose also holds the check's failing-before and passing-after
output. If the check did not fail for the stated reason, record `failed` with
that output and no edit; the finding returns to validation. This adds no field:

```json
{"F002":{"result":"applied","evidence":"Before: test_parse_empty failed with IndexError on input ''. After: it passed; 9 of 9 tests in tests/test_parser.py passed"},
 "F003":{"result":"failed","evidence":"Not reproduced: test_parse_trailing passed before any edit (exit 0, 1 test ran), so no change was made"}}
```

Required failed checks prevent verified resolution or successful completion.
Record pre-existing failures and their relevance honestly. Add newly
introduced regressions as findings in the focused review.

## Review handback mapping

The [shared handback](../review-code/CONTRACTS.md) is not a ledger event.
Keep schema 1 and its exact event fields. The outer loop translates it:

| Handback | Event |
| --- | --- |
| Candidate, including rejected, grouped, below-threshold, or duplicate observations | `finding`; keep origin, assignment, basis, trigger, consequence, requirement, uncertainty, and recurrence references in its evidence string array. Preserve observed/inferred supporting-claim distinctions. Reuse the underlying-issue key only for the same cause. |
| Completed pass | Exactly `name`, `worker`, `result: complete`, and `evidence`. Put the assignment ID, single `review_type`, `instruction_set` identity, reviewed snapshot, effective strategy, selection record, whole-file coverage, report path, and non-blocking limitations in the evidence string. Structured data may be JSON-encoded inside that string, never added as pass fields. |
| Assessment | `decision` after `review_done` or `fixes_reviewed`; retain validator identity, reachability, confidence, priority and its `priority_level`, `introduced`, `done_when`, `report_action`, and reasoning in the reason/evidence fields. Resolve pending caller validation first. Do not add these as event fields. |
| Incomplete required work | Preserve received candidates, then `stop`; put assignment outcomes, coverage gaps, selection provenance, and diagnostics in its reason. Do not emit `review_done` or `fixes_reviewed` for partial passes. |

In every decision's `evidence` array, retain the complete latest assessment
as a JSON-encoded `{"assessment": {...}}` string, including `key`, `title`,
`summary`, `locations`, `evidence`, `material`, `sensitive`, `introduced`,
`report_action`, `reason`, and any `duplicate_of`. These remain evidence, not
new schema-1 event fields. The event's validation, disposition and severity
remain authoritative for replay. Copy the reporting fields when recording
later decisions, including fix outcomes. The reporting helper uses this
record without trying to infer materiality from free-form prose.

Keep an unobserved `report.worker` as JSON `null` in the original report.
For the ledger pass's required text `worker`, use the caller-observed native
identity when available and retain its observation source in `evidence`.
If neither side observes the identity, use `unobserved (non-identity marker)`
in that ledger field only. Preserve the original report, assignment, null caller
observation and visibility limitation in `evidence`, and identify the marker as
non-identity text. Never use the marker or assignment name as a native identity
in packets, attempt records or context-reuse checks. This mapping does not prove
independence or remove identity-visibility limitations.

Record `start_review` before the coordinator or full-review workers launch.
Prepare first and retain the complete phase plan, normalized options, frozen
source content, effective registry and replacement bounds in that event's reason.
For focused review, record `fix_done` after edits/checks to save the correction's
after snapshot and enter its review phase. Only then can `diff` return the actual
before/after delta. Prepare the complete focused plan from that delta and persist
it in `stop.reason` with outcome `interrupted`, then immediately `resume` before
launching workers. This is an internal checkpoint, not a request for human input.
It preserves the phase and allowances. Do not record another `start_review` or
defer plan persistence until `fixes_reviewed`. Checks keep their existing
`passed`, `failed`, `unavailable`, and `not_applicable` semantics.
Every required category and the separate adjudicator belong to that same
counted phase. Sweep-first changes order, not their purposes. Before recording
completion, check that each assignment used a distinct worker context and
its own purpose-specific instructions. The ledger preserves this evidence;
it does not prove isolation from different pass names alone.
Read result files and map their complete evidence, not only file paths or
grouped human-report rows. Workers never write ledger events.
Resolve any shared request references and retain the standards inventory,
source identities, and applicable selection evidence in existing evidence fields.
Retain the normalized `review_options` and explicit-choice provenance in the
first `start_review` reason and subsequent pass evidence. A resumed override
belongs in the `resume` or next phase event's reason/evidence. Requested,
selected, and observable actual models remain separate, including fallback
attempts. Configuration observations must be refreshed on resume, not treated
as lasting host authority.
Do not make replay depend on an unavailable external request file.
An orderly interruption or open-phase plan revision uses the existing
`stop.reason` for the complete latest plan, chronological attempts, active map,
available evidence and consumed allowances, then `resume`.
Restore the latest such plan, not only the initial phase record.
Unknown lost spending is not refunded. Cosmetic plugin byte changes alone do
not invalidate frozen instructions.

Before reconciliation in `validating_fixes`, settle any still-applied outcomes
with valid independent evidence and the same snapshot, authority and check
prerequisites. If those prerequisites cannot support verification, stop incomplete.
The CLI rejects new no-drift reconciliation requests until these outcomes are
settled. Actual snapshot drift still permits reconciliation without certifying
old corrections; settlement cannot bypass snapshot checks. This request guard
does not invalidate previously accepted ledger history during replay.
Do not invent a prior fixed decision or perform an artificial edit to escape.
Reconciliation keeps decision history, permitting the narrow full-review
reconfirmation above without another fix cycle. For a plan retired while still
`reviewing_fixes`, preserve the applied-cycle record and use the guarded first
verification route after a fresh counted full review. Old partial passes remain
partial; the new review does not retroactively certify them.
Event shapes remain schema 1;
older helpers cannot replay this newly allowed transition.
An assessment awaiting independent caller validation does not make its
completed pass partial. Record the completed passes, then resolve and record
that assessment; never use the handback's overall outcome alone to decide
whether coverage finished.

For a separately scheduled caller validator, retain its assignment, report
identity, snapshot, coverage, and assessments in decision evidence, or in the
stop reason when incomplete. Do not emit a second `review_done` or
`fixes_reviewed` for validation. Record any newly discovered candidates through
`finding`; they still require independent assessment.

Map non-reportable underlying issues to `ignored` with a reason, without falsely
marking a valid style observation invalid. Duplicate observations use the
canonical finding's key; duplication alone does not warrant an ignored decision.
Supported, in-scope `Act` findings remain `open` until corrected or explicitly
accepted. Unresolved `Decide` and
`Investigate` assessments also remain `open`, but are not eligible for a fix
until evidence and authority support a valid `Act` assessment. Preserve any
accepted uncertainty and residual risk. These are semantic coordinator
decisions; the helper does not infer them from severity or `report_action`
text in evidence.

An ignored valid style observation can produce `completed_with_exceptions`.
Preserve that bookkeeping outcome without presenting a style-only exception
as an unresolved material risk or adding it to the human findings list.

Keep a recoverable worker/capability failure resumable with `blocked`.
Use `interrupted` for interruption, `failed` for unrecoverable errors, and
`stalled` when progress is abandoned. Only blocked/interrupted runs resume.
Record available evidence without inventing successful assignments or dropping
diagnostics to shorten the human report.

The separate adjudicator validates specialist findings. The loop
checks completeness and contradictions, then records the disposition.
Adjudicator-originated findings require a fresh independent validator.
A scripted owner schedules the shared caller-validation role and records the
actual validator's identity, assessments, and evidence. Mechanical replay
validates structure and ordering, not those judgments.

## Snapshots and reports

```bash
python3 "/installed plugin/scripts/review_ledger.py" diff \
  "/absolute/private/reviews/<worktree-identity>/<run-id>/REVIEW_LEDGER.json" \
  --from "<cycle-before-snapshot>" --to "<cycle-after-snapshot>"
```

`diff` emits file names, modes, object references, and text deltas. Binary
content is retained in snapshot objects; lossy display is not binary review.
Inspect such files with suitable tools or report missing coverage.

The canonical schema version 1 ledger contains run metadata, limits, the
pinned comparison commit, initial snapshot, snapshot manifests, and an
ordered event history. Current state is derived by replay, not separately
hand-edited. Snapshots reference content-addressed files in the run's
`objects/` directory. They capture file modes, symlink text, HEAD, and index
metadata. No command restores them over the working tree.

`status` returns current findings with observations and decision history,
loops and cycles, per-finding `failed_attempts`, outcome, history, and drift information. Use it for
intermediate/final reporting. Usage is explicitly `not_collected`.
Its `known_issues` projection supports **Known issues not fixed here** under
[../review-code/KNOWN_ISSUES.md](../review-code/KNOWN_ISSUES.md).
It does not change dispositions, fix eligibility or completion.

Updates use a per-worktree lock and expected revision, followed by atomic
replacement. Only one running/resumable run is allowed in a worktree.
Another run may start after the previous one is terminal; concurrent code
changes need separate worktrees. These guards prevent common accidental
conflicts, not deliberate tampering or arbitrary external writers.
