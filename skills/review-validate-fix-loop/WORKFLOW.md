# Coordinator workflow

## Scope and starting

Normalize invocation with [../review-code/OPTIONS.md](../review-code/OPTIONS.md).
Help performs no review or ledger initialization. Preserve the normalized
request and explicit-choice provenance; this is not permission to change the
fixing model or host settings.

Interpret the target as `repository`, `branch`, a PR reference, or specific
files/directories. With no target, use the active PR if present; otherwise
use the branch change against the local default branch. Resolve its
merge-base once. If no default-branch reference is available, use `HEAD`
for local changes and explicitly record that narrower scope. A read error
is not evidence that there is no PR or default branch.

For repository or path reviews, pre-existing issues within the target are
in scope. For branch/PR changes, focus corrections on introduced or worsened
issues and report discovered out-of-scope risks under Known issues not fixed here.
Pin the base
commit in the ledger. Include local staged, unstaged, and relevant untracked
files. Do not repeatedly review a remote diff that excludes local fixes.
Do not check out a different branch or overwrite existing work to review a PR.
If the PR is not represented by the current worktree, report the mismatch.

Initialize the helper with the resolved `--objective`, `--scope` description,
`--base` commit, and limits. Defaults are three outer loops and three inner
cycles per outer loop. Store effective choices in the ledger before reviewing.
Prepare the complete category plan under
[../review-code/PACKETS.md](../review-code/PACKETS.md) before `start_review`.
Include `review_options`, the effective registry, language inventory/evidence,
technical-applicability decisions, full frozen instructions,
exclusion provenance and replacement bound as JSON in its existing reason.
Retain complete pass evidence too; replay and resume must not depend on private
prompt files. Do not add fields to ledger events.
The helper allows only one running or resumable run per worktree. Independent
runs need isolated worktrees or a terminal prior run.

## Review and validate

Start with `start_review`, which increments the outer count before launching
the review coordinator or any worker. Use `review-code` with the recorded
base and current ledger snapshot; do not create a second run or snapshot.
Follow the [shared orchestration instructions](../review-code/ORCHESTRATION.md):
the dedicated review coordinator owns specialist launches in nested mode;
the loop owns launches and collection in flat mode. By default it dispatches
independent adjudication on each returned report, then a separate final merge.
When the frozen phase enables report assembly, use review-code/ASSEMBLY.md:
the final judge supplies decisions, and code constructs the handback and
human findings. Use the [handback importer](IMPORT.md) to record retained
observations, pass evidence and explicit owner decisions together. Keep the
receipt and original judgments private without adding event fields.
Keep PACKETS.md's incremental evidence with the retained handback and pass it
to the final structural check. Aggregate mode remains available through its
independent opt-out. Every review task uses a fresh single-purpose worker, regardless
of change size. Keep integration separate from coordination and adjudication.
Retain the shared review run log and its referenced evidence without adding
ledger event fields. Close the log only after terminal cleanup and posting or
its explicit skip. Timing sidecars are for legacy inspection only; new final
timing requires that finalized log.
Use [../review-code/TIMING.md](../review-code/TIMING.md) for each review's compact
summary and forward `run_details` unchanged for expanded output. Do not fold
fixer execution into review-agent durations or reset clocks to hide pauses.
Neither the loop owner nor review coordinator may perform review passes inline.
Retain every enabled general category across the whole requested scope,
including functional correctness. Use the plan's evidenced language prerequisites
for language-specific dispatch; unresolved language facts leave coverage incomplete
while other work continues. Do not restore a pooled correctness checklist.
The outer loop
remains the sole ledger writer and owns limits and fixes.
Pass the helper's `effective_strategy` separately from topology. `auto` resolves
to `specialists`; `sweep-first` changes order without changing the roster or
combining review types. Count the sweep
and its follow-ups inside the same review.
Forward `review_options` unchanged to full reviews, focused review-fixes, and
caller validators. Apply each role's fallback without resetting loop allowances.
Do not use it to skip standards, independent validation, or whole-file reads.
Assign reports in private scratch outside the reviewed tree and forward their
paths for direct adjudicator reads. These reports are separate from the loop's
ledger artifacts; only the outer loop translates their evidence into events.

When the importer is disabled or the original aggregate handback needs manual
handling, use LEDGER.md's mapping. In either path, account for every candidate,
including low-confidence candidates
that require validation. Use an underlying-behavior key consistently within
the run. Repeated keys append observations instead of creating new findings.
Provide changed locations, severity, and concrete evidence, not only a verdict.
Keep every candidate even when non-reportable or below the human report's
severity floor. Apply the shared actionability policy before selecting fixes;
the severity display floor alone does not change fix policy or completion.

Collect each pass's worker and coverage evidence alongside verification checks.
The importer records `review_done` and supplied decisions together, or records
`stop` if coverage or verification is incomplete. In the manual path, emit the
same events directly; do not repeat events from a successful import. Do not
fabricate a successful pass or label an unavailable check unnecessary.

The separately assigned adjudicator supplies independent validation of
specialist findings. Check the handback for evidence completeness, matching
assignments, instruction sets, distinct worker contexts, and snapshots.
Schedule investigation of unresolved contradictions and gaps, not every
completed investigation again. Schedule fresh validation for findings
originating from the adjudicator. Follow the shared
[caller-validation role](../review-code/ORCHESTRATION.md#independent-caller-validation)
for both agent and scripted owners, never an inline fallback.
Mechanical checks cannot replace those assessments.

Supply a decision for every pending finding, following the
[handback mapping](LEDGER.md#review-handback-mapping). In the manual path,
record it after `review_done`. A reachable failure,
caller contract, documented standard, or unmet usage-documentation requirement
can validate an issue. Model agreement alone cannot. Distinguish truth from
scope, actionability, and risk acceptance. Apply
[../review-code/ASSESSMENT.md](../review-code/ASSESSMENT.md) and its policy modules, not a
blanket rule that valid observations on new code require edits. Inaccurate
documentation needs a concrete mistaken action, consequential misunderstanding,
or maintenance risk. Missing coverage needs a meaningful regression it would
detect; a reachable production failure is a defect, not merely a test gap.
Harmless wording and accurate documentation in a nonpreferred style are not
fix targets. Preserve `report_action`,
reachability, confidence, priority and its level, `introduced`, `done_when`,
and the rationale in decision evidence.
New evidence can reopen an ignored or resolved entry; repeat wording alone
should not re-report it as new.

Record non-reportable underlying issues as ignored with their reasons, even
when valid against a style convention. Do not feed them into a fix batch.
Attach duplicate observations to the canonical issue without overwriting its
assessment merely because another reviewer found it.
`Decide` and `Investigate` require a decision or evidence, not an automatic
code change. Keep consequential unresolved issues open until resolved or
explicitly accepted with evidence and residual risk.

The agent can decide to ignore a valid or uncertain issue with a specific
reason, evidence, and residual risk. It must not ask the user to adjudicate
review findings. Unaccepted uncertain findings remain open; investigate,
make a recorded decision, or stop as blocked/stalled.

## Nested correction cycles

Only in-scope, valid `Act` findings are eligible for `start_fix`. Use their IDs
and any known file hints, including likely tests/docs; use an empty list when
the affected files are not yet known. These are not an edit allowlist.
Eligibility comes from the semantic assessment, not visibility in the report
or a ledger disposition alone. This records intent and consumes one inner cycle.
Use one writer and do not stage or commit changes. Preserve pre-existing edits
in those files.

Before correction, use the shared writing-guidance helper with the saved phase
that supplied the validated findings. Resolve its path relative to this installed
skill, and use the phase's unchanged `identity`:

```sh
python3 -B "/absolute/plugin/scripts/writing_guidance.py" \
  --root "/absolute/worktree" --plan "/absolute/private/phase.json" \
  --identity "<saved phase identity>"
```

Give the writer the returned contract and standards, plus only the validated
fix batch, constraints and checks. For a finding whose `failed_attempts` count in
`status` is above zero, also give the writer each earlier attempt's `results`
entry, its evidence and its cycle `diff`. For an attempt judged unresolved after it
was `applied`, also give the later focused-review decision's reason and evidence.
The writer states the assumption the
earlier attempt relied on and checks it before editing. The writer reconciles surrounding context
and duplicate statements, resolves language applicability from inspected source,
and self-checks its actual diff before reporting the standards and check evidence.
The helper's context-refresh command retains the frozen phase's standards.
Do not pass this writing bundle to reviewers, adjudicators or validators.
It is guidance for the corrections, not another review or authority to adjudicate.
The independent `writer-quality-guidance` setting can disable the bundle;
writing-skill opt-outs do not disable their review categories. A helper failure
reports unavailable guidance: repair its input and retry without resetting
allowances, or disclose the gap while continuing other authorized work.

For a correctness `Act` finding whose `done_when` names a cheap local check,
the writer runs or writes that check and confirms it fails for the stated
reason. It does this for every such finding in the batch before the first edit,
so one finding's edit cannot change another's check, which would leave a defect
that a sibling edit fixed recorded as `failed`. A finding fixed by a sibling's
edit is recorded `applied`, with evidence naming that edit. The writer records
the failing-before and passing-after output in each finding's `results`
evidence. A check written only after the fix may never have been seen failing.
If the check passes, or fails for a different reason, the claim is not
reproduced: the writer makes no edit for that finding and removes or restores
any check it wrote for it, or runs the probe outside the worktree, so the probe
does not enter the `fix_done` snapshot and focused diff. It records `failed`
with the observed output, and the finding returns to fresh validation at once
instead of waiting for a second failed attempt. Validation uses that output to
confirm, correct or reject the finding. Documentation and standards
findings, and fixes where a check is impractical, are exempt; the writer notes
why in the evidence and relies on the finding's own evidence.

When an earlier attempt is `fix_failed`, or focused review traces a regression
to it, the next fixer first removes that finding's own edits from the failed
cycle, so new fixes do not stack on disproven ones. This removal comes before
the reproduction check above, which then runs against the state without the
failed attempt, so a passing check cannot leave those edits in place. The fixer
identifies the edits with `diff` between that cycle's `before` and `after`
snapshots. The diff covers every finding in the cycle, so it removes only the
failed finding's edits and keeps those of sibling findings that focused review
accepted. Give the fixer those siblings' `results` entries and review decisions
to tell them apart. It also keeps any part that evidence shows is needed, and
records what it kept and why in the finding's `results` evidence. The removal
is part of the next saved delta and gets focused review like any other edit.
Touch only that cycle's delta, so user edits and pre-existing changes survive.
Undo changes by hand rather than restoring whole files or using `git checkout`
or `git stash`, which would discard those other edits. Delete a file the cycle
added, recreate a file it deleted from the `before` snapshot's object, reset a
changed mode to the `before` mode, and take binary content from the `before`
object, each only while the file is unchanged since the `after` snapshot. A
change that a later edit has built on stays, and the evidence names it. The
helper still never reverts code. If re-validation leaves no fixable finding to
start another cycle, the edits stay in the worktree: report them with their
cycle `diff` under failed attempts instead of reverting them.

Run the smallest relevant checks, then record `fix_done` with a per-finding
applied/failed result and check evidence. This saves the after snapshot needed by
`diff`. Prepare the complete focused plan from the actual saved correction delta.
Persist that plan and options in an internal `stop` (`interrupted`)/`resume`
checkpoint before launching workers, without consuming another review or fix cycle.
An attempted fix is not yet a verified
resolution. Necessary discovered files enter the saved delta and its review.
The helper rejects changed HEAD/index metadata. It never reverts code to resolve
such conflicts. The approved corrections and explicit constraints still bound work.

Use `diff` with the cycle's `before` and `after` snapshots for focused review.
Use the same review boundary with a `focused` request. Include each attempted
correction, affected callers, regression risk, weakened checks, and unrelated
changes. All outstanding inner-cycle findings remain relevant, not only the
latest changed lines. Do not silently expand this into a full review. Use
the [handback importer](IMPORT.md) with the saved correction plan and the
separate validator's impact evidence, or use the existing manual event mapping.
Validate new candidates in this same cycle with separate adjudication.

For each applied fix, record `fixed` only with passing relevant verification
and completed review-fixes, or record `fix_failed` when it is not resolved.
An uncertain correction is not verified. Record `advance` after decisions:

- Remaining eligible `Act` findings with capacity: start another fix cycle.
- Remaining eligible `Act` findings at the inner limit: the whole run stops.
- Unresolved consequential decisions or investigations: resolve them in
  validation, explicitly accept the risk with evidence, or stop as blocked/stalled.
  Do not start a fix cycle solely for them or advance past an open issue.
- No open issues or pending validation: the next outer review may start if
  capacity remains.
- No remaining outer capacity after fixes: final full-scope confirmation is
  incomplete, even when the focused review passed.

A full review with no actionable findings and no pending validation can
`advance` directly to completion. Fix phases are unnecessary and consume no
inner cycles. Accepted valid or uncertain issues yield completion with
exceptions, not a clean result.

## Resumption, drift, and failures

`status` reads the ledger, replays its events, verifies snapshot objects, and
compares the current worktree to the last evidence snapshot. It is also the
report source; it does not mutate the run.

A running run can continue its recorded phase after interruption. If it was
explicitly stopped as interrupted/blocked, send `resume` with a reason after
checking the actual files. Retain counts, original scope, and finding history.
Recover saved review options and pass them, with any resolved conversational
choices, to the options helper's context input under OPTIONS.md. Use its merged
output, including recomputed fallback and effective selection. Recheck host
authority before launch.
Recover the latest complete phase plan, including any `stop.reason` revision,
with its frozen instructions, attempts, active map and consumed replacement
allowances. Recheck current authority and review-category controls. A writing
skill toggle does not remove review coverage. A category disable cancels only
its remaining obligations, retaining prior attempts as diagnostics.
Do not reinterpret cosmetic source updates or rephrased inventory as new
requirements; reuse the frozen plan until the next full phase unless the owner
requires changed coverage.
Recheck saved assignment and instruction-set identities too. Do not adopt
bundled-worker or inline-review coverage from an older plan as independent;
report the remaining coverage gap without rediscovery. Never relabel the old
worker as several reviewers or use reconciliation to repeat the same roster.
For a current phase's otherwise-complete single-category report, follow
review-code/PACKETS.md's bounded coverage completion when enabled and within
remaining dispatch capacity. Keep the original and supplement history. This
does not repair bundled-worker or inline-review coverage, refund a round, or
permit another full discovery pass. Unresolved gaps still require an incomplete
outcome rather than a `review_done` or `fixes_reviewed` event.
For an open generated development assignment, PACKETS.md also permits one
adjudicator-confirmed contaminated-category replacement when enabled. It covers
the full affected category from the unchanged frozen phase in a fresh job,
consumes a replacement round and dispatches, and retains the original findings.
Unaffected categories remain valid. Independently assess the replacement before
acceptance; never recurse or reopen completed coverage under this exception.
Put the merged request in the `resume` reason, or the next phase event's
reason/evidence when continuing a running run. Never replace saved role choices
with the parser's omitted-option defaults.
Inspect partially applied edits before doing more work in an interrupted fix.

For an open phase, record added required categories or another legitimate plan
revision through `stop` with the complete plan, attempts, active map, reason and
consumed allowances, then `resume` before dispatch. Never refund attempts.
An abrupt interruption with unrecoverable attempt history leaves spending
unknown: recover native evidence, use a counted reconciliation within remaining
limits, or report incomplete. It cannot become another automatic replacement.

Closed coverage or known invalid isolation requires counted reconciliation.
Before reconciling in `validating_fixes`, independently settle every legitimately
applied outcome using valid focused evidence or fresh outcome evidence with the
same snapshot, authority and passing-check prerequisites. These decisions do
not certify invalid category coverage. If prerequisites cannot support an
outcome, remain incomplete rather than manufacture a fixed history or extra edit.
New no-drift reconciliation requests are rejected until settlement. If actual
source drift prevents a supported outcome decision, reconciliation remains
available, but cannot turn old applied evidence into a verified correction.

After reconciliation, a fresh completed full review can reconfirm a previously
verified `valid/fixed` finding while its current state is pending/open and
current checks pass. Supply new independent evidence that resolution still holds.

If a language contradiction or retired plan prevents `reviewing_fixes` from
closing, preserve the incomplete focused records and reconcile within the
remaining outer limit instead of fabricating `fixes_reviewed`. Fresh full
coverage may then supply the first independent verification of a retained
applied correction. Its latest fix cycle must have been invalidated before
focused completion, its after snapshot must still match, its fix checks and
the current full-review checks must pass, and no later decision may supersede
that applied outcome. Record the new outcome assessment as evidence for `fixed`.
Application alone, a failed fix, changed snapshot, failed checks, exhausted
capacity or a reopened finding does not satisfy those prerequisites. No extra
edit, refunded cycle or new ledger event is needed.

Read-only-phase drift requires `reconcile` with evidence. This invalidates
old judgments and consumes another outer loop when full review restarts;
it never refunds completed or interrupted work. During fixing, only declared
file edits with unchanged HEAD/index can be recovered through `fix_done`.
Unexpected edits require stopping with an explanation, not a silent reset.
If a blocked/interrupted run cannot resume safely, send `stop` with outcome
`failed` or `stalled`. This terminates the run without reverting files or
changing its evidence snapshot, finding history, or consumed allowances.
Do not delete the ledger or reconstruct an earlier worktree just to abandon it.

Stop for unrecoverable errors, missing capabilities, or oscillating fixes.
Fixes oscillate when a finding reaches two `failed_attempts` in `status`, or when
a `fixed` finding is reopened by focused review. Return that finding to fresh
validation instead of starting another fix on the same assumption; stop as
`stalled` only if re-validation does not resolve it. Re-validation uses
validator calls within the existing limits, and the inner cycle limit still ends
the run. A claim the writer could not reproduce before editing returns to
validation after one `failed` attempt, as described under correction cycles.
Use `blocked` for recoverable worker/capability failures and `interrupted`
for interruptions. Use terminal `failed` for unrecoverable errors or
`stalled` when further progress is abandoned. Do not copy a worker's `failed`
outcome into the run outcome without deciding whether the run can resume.
Use review-code/RUN.md's one immediate startup retry only, including model
fallback. Never retry partial/completed work or the entire initial cohort.
A legitimate changed-code review phase is not recovery for a failed unchanged
roster. Preserve failed attempts and select active reports
only in the caller's map. Exhaustion is incomplete coverage, not a tool fence.
Do not repeatedly relaunch a failing worker within a phase to evade counts.
The coordinator's ledger reasons record the failure and its consequences.
Malformed storage, missing evidence, or helper errors must be surfaced.

## Reporting and limitations

Report run ID, outcome, loop/cycle usage, reportable findings by severity and
action, verified resolutions, consequential accepted risks, failed attempts,
and incomplete coverage. Use the shared human-report policy; count non-reportable
observations without dumping their details or presenting them as residual risks.
Include **Known issues not fixed here** using
[../review-code/KNOWN_ISSUES.md](../review-code/KNOWN_ISSUES.md), even when a
material finding has `report_action: None` or an `ignored` disposition.
Reports between iterations distinguish new findings from repeated observations.
Do not claim token or cost limits; Phase 1 does not collect usage.

Saved snapshots cover tracked and non-ignored untracked files across the
worktree. Ignored inputs and external systems are
not snapshotted. Submodules and special files are currently unsupported and
cause explicit errors. Symlinks are saved as target text, never dereferenced;
the helper rejects symlink paths in fix declarations.

Artifacts are local, private-by-default files in external storage described in
`LEDGER.md`. Worktree cleanup does not remove their ledger or source objects.
They may contain project source. Do not stage, commit, or upload them. They
are retained until explicitly removed; do not auto-delete evidence. The
helper does not modify a consuming project's ignore files.

Every new run has a separate ledger, even within one conversation. A resumed
run uses its existing ledger even in a new session. Iterations share one
history so ignored findings stay suppressed while their rationale holds.
