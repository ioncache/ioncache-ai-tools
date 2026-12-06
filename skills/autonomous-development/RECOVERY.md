# Execution and recovery

The launching agent runs the deterministic helpers and invokes native batches.
Python owns reservations, dispatch accounting, file validation and transitions.
Workers own only their assigned work and reports. Native workflow output is an
activity observation, never the authoritative state or completion receipt.
Claude-specific script accessibility and restart rules below do not apply to
Copilot. Use [COPILOT.md](COPILOT.md) for its durable native owner and resume rules.

Use the returned pinned `development_handoff.py` for handoffs and its sibling
`development_run.py` for status and lifecycle commands. Keep the same run,
approved inputs, executor pin, assignment history and consumed allowances.
Do not edit `RUN.json`, refund counters, or repair an executor by changing the
tree under review.

## Select recovery from evidence

| Condition | Agent-executable recovery |
| --- | --- |
| Model file contains a restricted or unrequested override | Remove that value or omit the file and run `prepare` using configured defaults. The rejected preparation reserves no worker and spends no assignment. Keep approved manifest overrides intact; correct invalid proposals before approval rather than editing run state. |
| Replacement proposal carries the previous run's model requests | Remove the expired requests and overrides from the new proposal and use configured defaults. Fresh overrides require fresh user-typed requests. Preserve old run evidence and cumulative accounting. |
| `prepare` reply lost | Repeat `prepare`. The same unclaimed batch and generated script are returned without another reservation. |
| `claim` reply lost | Read `status`, inspect native activity and existing files. A claim is a reservation for launch, not proof of a native start or of no start. Never blindly launch again. |
| `collect` reply lost | Repeat `collect` for that batch. Its saved receipt prevents duplicate advancement. |
| JSON malformed or required field missing | Read the validator's exact error. Correct only the report from existing evidence within its remaining allowance, then resubmit. |
| Task ledger submitted for a later PR review | Preserve the completed task ledger. Initialize this distinct PR assignment's own ledger/full phase and return dispatch requests within its remaining allowance. Enabled review prechecking returns this error before the owner exits; never relabel old reports or restart completed task passes. |
| Completed review ledger has missing or misnamed acceptance checks | Preserve the ledger and collected categories. Supply `data.acceptance_checks` with the completed review's full snapshot digest and every approved check's exact name, command, cwd, passed result and execution evidence. Run missing verification when authorized, then resubmit the report and collect. Failed checks and changed snapshots remain incomplete. |
| Report allowance exhausted, preserved candidate is correctable | Stop the original worker, inspect its effects, run `check-report`, then use the job's one `recover-report` submission with evidence and shutdown evidence. Run `collect` afterward; no worker or external effect is repeated. |
| Required capability or evidence absent | Record a capability only a later step can establish as `deferred`, naming that step. Report `blocked` only for an observed absence (`missing`). Do not upgrade an unexercised capability to `verified` to satisfy validation. After the environment is fixed, `resume` and let `prepare` reserve a counted preflight retry. |
| Workflow tool refuses the store's `scriptPath` | The tool rejected the call before starting a run. For an unclaimed batch, `claim` with `--launch-dir` set to a private directory the host can read. For an already claimed batch, confirm the refusal returned no run ID and `status` shows no start receipt, then run `prepare --launch-dir DIR` to get the same batch's verified copy and launch it once. Never paste the script inline. |
| Workflow tool refuses a claimed script for another reason | For example, the script exceeds the tool's size limit. Confirm the refusal returned no run ID and `status` shows no start receipt, then run `release STORE --batch B --evidence TEXT` with how the host refused it. The batch becomes `released`, its reviewer reservations return to the queue, and the next `prepare` issues a new batch without another assignment. A stale launch of the released script fails its `start` check. A batch with any start receipt cannot be released; collect or reconcile it. |
| Owner request too large to launch alone | `finish` or `submit` rejects the owner's dispatch report as a correctable error naming the request. Shorten its prompt within the remaining correction allowance; a frozen reviewer packet that cannot fit leaves the review blocked. A request queued by an older executor makes `prepare` refuse without creating a batch: run `interrupt`, then `resume-review` with native shutdown evidence, then `prepare`, so the owner replans it. |
| Worker restarted by the host | Claude restarts a stalled agent from the same prompt, at most five times, and a relaunched run starts unfinished agents over. For roles whose effects stay in the private store or the reviewed worktree, a repeated `start` reports the restart: the replacement reconciles the earlier attempt's effects and does only the remaining work, or returns at once if a validated report exists. The helper cannot tell a restart from an accidental second launch, so `commit`, `draft`, `ready`, `evidence` and audit roles still refuse a repeated `start`; inspect their remote effects, then collect, or retire with shutdown evidence for a counted retry. After five restarts, `start` refuses; handle the job as for a missing report. |
| Claimed job has no validated report | Inspect native activity. Collect a finished file using `finish`; let an active worker finish. No report does not mean no work occurred. |
| Reviewer file survived shutdown but its receipt did not | After reconciliation, run `finish STORE --batch ORIGINAL_BATCH --job ORIGINAL_JOB` for the started reviewer, even if its batch is now reconciled. Use the validated original result without relaunching it. Missing or invalid results remain incomplete. |
| Adjudicator confirms an actually contaminated category | While the original ledger is still `reviewing` or `reviewing_fixes`, use `coverage-packet --replace-contaminated` under review-code/PACKETS.md. Replace only that full category from the unchanged frozen phase/snapshot in a fresh generated job and private scratch. Retain the original report, findings and independent confirmation. Charge a replacement round and all dispatches; independently assess the replacement before merge. |
| User explicitly ends review to fix, commit locally and split | Stop owned native workers, retain submitted and unsubmitted reports, then use `finish-review` under [FINISH_AND_REPLAN.md](FINISH_AND_REPLAN.md). One adjudication and fix/check pass leads to an explicitly not-re-reviewed local commit; no push or readiness. |
| Approved scope or PR boundaries change | Export pinned carry-over evidence, approve a replacement manifest and use `replan` under [FINISH_AND_REPLAN.md](FINISH_AND_REPLAN.md). Keep source branches, findings and cumulative spending; review each new scope independently. |
| Targeted replacement is unavailable, fails or exhausts capacity | Preserve incomplete coverage and all consumed work. Do not recursively replace, supplement the replacement, refund allowances or silently reopen a completed ledger. Other authorized work remains available. Closed coverage needs an explicitly counted new review, not this recovery path. |
| Native failure or worker gone | Reconcile local and remote effects and establish shutdown. Retain readable reviews with `resume-review`; otherwise collect or retire the assignment before a counted retry. |
| Prepared, never-claimed batch interrupted | After repairing the cause, use `resume-prepared`. The script requires a durable unclaimed batch, not a textual assertion that it never launched. |
| Generated script or private packet changed before claim | Run `repair-script`. It archives changed files and regenerates them from the pinned batch, without another assignment or reservation. Claimed batches cannot be repaired for relaunch this way. |
| Pinned executor changed | Stop native work and interrupt scheduling. Run `restore-executor` from an intact helper with a source matching the entire recorded pin. Corrupted resources remain archived. |
| Accepted branch rebased onto its target with the same patch | At an assignment boundary, use `rebase-review` with the new target-base commit. It verifies the saved snapshot patch, records the base transition and preserves the original review and allowances. |
| Reviewed patch changed | Preserve edits and stale reports; reconcile the review against the actual delta within its remaining allowance. Never relabel stale reports as current coverage. |
| Run stopped before an audit assignment, or completed without a usable publication | Use `development_audit.py archive STORE --pr ID --public FILE`, inspect both files, then `publish-archive STORE --pr ID --approved IDENTITY`. No reservation or run-state change is required. If the PR URL was not recorded, supply `--pull-request URL`. Existing authorization, opt-outs, ownership and exact accepted-commit checks still apply; see `AUDIT.md`. |
| Archive's accepted commit differs from the PR head | Retain the archive. Use counted review reconciliation, or `rebase-review` for a supported unchanged target rebase, then export and inspect new evidence. If no authorized recovery remains, report publication incomplete. Do not force-push, relabel coverage or rewrite history. |
| Archive publication response or receipt lost | Repeat the same `publish-archive`. A validated receipt acknowledges the historical publication without remote writes, even after run history advances. With no receipt, inspect existing effects: matching navigation can be recovered, but changed run evidence requires a fresh archive and inspection. |
| Archive retry reports partial or superseded publication | Preserve the newer audit pointers and retain the archive. Inspect the wiki and PR to establish which effects completed. Use `--republish` only when intentionally restoring this archive, not as an automatic retry fallback. It retains fresh-evidence and exact-head checks; otherwise keep the newer audit or export and inspect new evidence. |
| Lock, settings, storage or checker unavailable | Preserve the error. Status and necessary investigation remain available. Retry a contended helper after the writer finishes; do not grant permission or invent success. |
| Allowance exhausted | Preserve the incomplete result and explain what remains. Do not restart the run, combine review purposes, or raise limits implicitly. Continue unrelated authorized work where possible. |
| Lifecycle-2 worker returns blocked with retry capacity | Preserve the report and reconcile native shutdown and effects. Use the configured model fallback only when permitted, then `resume` for a counted retry when the required checkout is still valid. No attempts are refunded. Abandoned pre-review effects follow the next row instead of being replayed. |
| Retired or blocked task commit changed its checkout, or refresh retained an operation journal | After shutdown and `resume`, continue `prepare`/`collect`. The controller records durable incomplete status rather than reserving a stale retry. It preserves local work, the original refresh journal, backup, lease and spent attempts. Published drafts receive bounded reporting; independent PRs remain eligible. A task commit with no checkout change can still receive a counted retry. |
| Lifecycle-2 work exhausts its retry or assignment allowance | Continue `prepare`/`collect` for the reserved `draft-status` and optional `audit-incomplete` jobs. Preserve the published draft, attempted local fixes and findings; continue other eligible PRs. Reporting failures advance to remaining reporting without repeating review. Reporting never establishes acceptance. |
| Parent correction changes a published child's base | Use the controller's `refresh` assignment only with approved owned-branch restacking and the feature enabled. Preserve the old head, use its exact expected-head lease, and review the refreshed increment afterward. Otherwise report incomplete without changing that branch. |
| Exact-head lease rejects a concurrent update | Preserve local and remote versions and the original lease. Report the refresh incomplete; do not retry with a newer lease or unrestricted force. Other eligible work and bounded draft reporting remain available. |
| Scripted refresh interrupted while its original assignment remains active | Repeat `development_operations.py refresh STORE --assignment ID` after reconciling worker shutdown. The private journal retains the backup, check receipts and original lease. Resolve an owned rebase conflict and continue that rebase first. A completed push is observed, not repeated. Never overwrite the journal or adopt a newer remote head. Retired or blocked assignments follow the incomplete-reporting path above. |
| Approved checks fail or time out | Retain the private execution receipt, fix the authorized source or environment, and run `checks` again. Assess expected results separately; a failure or changed snapshot cannot become a pass by editing its report. |
| Publication observation fails | Inspect the existing owned PR and approved remote. Correct the PR target/state or collect matching evidence; do not create another PR to work around an API failure. No ownership or readiness transition is recorded until the observation matches. |
| Final published-head checks fail or remain pending | Keep the PR draft and report the limitation. An earlier implementation/review check or initial/incomplete audit cannot authorize readiness. |

For a never-claimed batch:

```sh
python3 "/private/run/executor/scripts/development_handoff.py" repair-script "/private/run" \
  --batch B000001
python3 "/private/run/executor/scripts/development_handoff.py" resume-prepared "/private/run" \
  --batch B000001 --reason "Exact inputs and executor restored"
```

For an approved owned-child refresh, prepare without publishing:

```sh
python3 "/private/run/executor/scripts/development_operations.py" refresh "/private/run" \
  --assignment A0012
```

Inspect the returned check evidence against the approved expectations. Then
repeat with `--publish --assessment "Your evidence-backed assessment"`.
Return its `data` unchanged in the development report. Preparation preserves the
original child head under its backup ref, checks the pinned parent heads, rebases
only the owned child and runs checks. Publication requires a clean checkout and
the exact original remote-head lease. A concurrent update or moved prerequisite
leaves the draft incomplete rather than broadening the lease. With the check
runner disabled, the existing manual approved-refresh protocol remains available.

Restore a damaged pin only after native shutdown. The source must match every
recorded resource; a newer release is not an equivalent recovery source:

```sh
python3 "/intact/plugin/scripts/development_handoff.py" restore-executor "/private/run" \
  --source "/matching/plugin" --shutdown-evidence "Native worker and owned processes exited"
```

The supplied shutdown evidence is a caller declaration, not independent host
verification. Record the actual observed native IDs/status where available.
Do not infer shutdown from a stopped shell or absent monitor output. Use
`CONTRACT.md` for `interrupt`, `resume-review`, `retire`, `resume` and ledger
recovery commands; use actual current revisions.

## Report generation and correction

Workers run their generated `start` command before work. A duplicate start
requires inspection, not another execution of side effects. They then write a
candidate or full report and invoke their supplied `submit` or `finish` command.

For development candidates, the script supplies assignment and approved artifact
identities. The model supplies only outcome, summary, evidence and role-specific
data, with optional worker/model observations. Review leaves retain their
purpose-specific analysis contract. With
`autonomous-development-review-report-envelope` enabled, reviewer candidates
can omit routing metadata. The helper supplies the frozen packet's assignment,
category, snapshot, instruction/packet/run identities, unknown worker identity
and specialist origin when absent. It never supplies outcomes, coverage,
selection observations, limitations or findings.

A supported `outcome`/`data` wrapper is flattened; its summary/evidence remain
in `report_envelope`. Conflicting outcomes, unexpected wrapper fields and
cross-packet identities remain errors. A development assignment ID is corrected
only when the supplied packet, snapshot, category and instruction identities
match. Raw candidates and normalization digests remain private. Accepted
normalized reports retain their usual byte binding. Disabling normalization
leaves full purpose-specific and previously accepted reports usable.

An owner can submit `outcome`, empty `requests`,
and a `report` development candidate to generate its final report and pointer.
Dispatch requests must carry the real frozen packets and distinct private paths.

Generated development prompts include each role's required `data` fields, types
and meanings from the same definitions the validator uses. The outcome is exactly
`complete`, `blocked` or `waiting`, not `completed`. Top-level `evidence` is a
nonempty list of strings; draft/ready `data.evidence` is one nonempty string
describing the observed publication state. `autonomous-development-report-contract`
disables only the added contract text, never validation.

Use the supplied `check-report` command before submitting. It checks candidate
shape and role requirements without writing files, accepting work or spending
corrections. A relative candidate path is resolved against the private run store,
not the worker's working directory. Escapes and symlinks remain rejected.

With `autonomous-development-review-precheck` enabled, owner completion also
runs the existing review acceptance checks at `check-report`, `submit` and
`finish`, before the owner exits. The preview changes no acceptance, ledger or
assignment state. Its errors return to that same worker: correct the report or
return permitted dispatch requests within the existing bounds. Submission
failures share the usual correction allowance; missing evidence spends none.
Collection still repeats acceptance, including freshness and archived evidence.
Disabling the preview leaves final acceptance mandatory. Later drift or a worker
that exits despite rejection still requires the existing reconciliation path.

Validation checks structure, identities, available referenced files and reserved
roles. Acceptance still checks real worktree/ledger/publication evidence through
the existing controller. Valid JSON is not proof that work happened.
Owner envelopes and referenced development reports must agree on their outcome.
Both files are bound to their submitted bytes, and collection consumes that same
verified snapshot. Generated owner paths are separate from leaf report paths.
Final category acceptance uses the archived reviewer bytes, not just matching
packet identities. An altered handoff result must be restored from that archive.
Restoring unreadable ledger or archive evidence does not spend report corrections.

If collection rejects report content, correct it with `submit` or `finish` within
the same allowance. Rejected reports remain archived; successful collection is
immutable. Retrying collection of the same rejected receipt does not spend another
correction, and restored underlying evidence can be checked again without changing
the report. Missing files and storage failures do not spend report corrections.
An older owner receipt without a referenced-report digest requires `finish` to
validate and bind the current reference before collection. This does not establish
what that reference contained before binding.

The default permits an initial validation and two corrections in the same worker.
`autonomous-development-report-correction: false` permits the initial validation
only; it does not disable validation. Failed candidates and counters persist
across native relaunches. No extra model workers are launched for correction.
Consumed assignments and review dispatches bound fresh replacement work across
the run. Host-internal retries and token/cost usage are not measured by those
counters; disclose native resource-control gaps.

Never repeat a commit, push, publication, implementation or reservation to fix
its JSON acknowledgment. Regenerate the report from recorded and observed state.
Successful submissions are digest-bound; changed reports need reconciliation,
not silent replacement. Retain partial evidence even when a later batch fails.

### Exhausted report recovery

After the original worker has exited, the launcher can correct a preserved
candidate from existing evidence and run:

```sh
python3 "/private/run/executor/scripts/development_handoff.py" check-report "/private/run" \
  --batch B000022 --job 1 --candidate "reports/A0008.json.candidate.json"
python3 "/private/run/executor/scripts/development_handoff.py" recover-report "/private/run" \
  --batch B000022 --job 1 --candidate "reports/A0008.json.candidate.json" \
  --evidence "Inspected the existing PR and corrected only its report" \
  --shutdown-evidence "Original native worker exited; no worker can still write the report"
python3 "/private/run/executor/scripts/development_handoff.py" collect "/private/run" --batch B000022
```

Use actual IDs and observed evidence. Shutdown evidence is a caller declaration,
not independent host verification. The enabled-by-default
`autonomous-development-report-recovery` feature permits one recovery attempt
per started job after its normal allowance is exhausted. It is recorded before
validation, so a crash or invalid candidate does not grant another attempt.
Precheck first. Recovery uses the same report validators and collection still
performs the same acceptance checks. It grants no native permission, changes no
assignment/dispatch allowance and repeats no external operation.
The candidate digest, recovery evidence and result remain in the batch record;
ordinary correction counters are not reset. A successful receipt can be reread
before collection, and collection remains idempotent. An invalid recovery stays
incomplete; preserve its evidence and use existing retirement or other authorized
work rather than inventing another recovery allowance.

## Accepted-review rebase

After an authorized rebase, with no outstanding assignment, run:

```sh
python3 "/private/run/executor/scripts/development_run.py" rebase-review "/private/run" \
  --revision 17 --pr "planned-pr-id" --new-base "<full target-base commit ID>" \
  --reason "Branch rebased onto its target without changing its reviewed patch"
```

This verifies an existing rebase; it does not perform one or push a branch.
It grants no force-push authority. The later `publish` assignment still uses an
ordinary push: its remote must permit a fast-forward or already contain the
rebased head through separately authorized publication. The owned-child restack
permission does not authorize an ad hoc rewrite during this recovery.
If publication cannot proceed, preserve the rebased work and report blocked;
bounded incomplete reporting and other eligible work remain available.
The base must descend from the approved and previously accepted bases, be
reachable from the PR's target ref, and be an ancestor of the branch HEAD.
The helper prefers the approved remote's target-tracking ref, using the local
target branch only when that ref is absent. Fetch a stale or missing target
through the already authorized Git workflow, then retry.

The helper reconstructs the original reviewed and current snapshot trees in a
temporary private Git repository. This includes binary content, modes,
symlink targets and non-ignored untracked files. It uses `git merge-tree --write-tree`
to replay the reviewed snapshot onto the new base and requires the result tree
to match the current snapshot exactly. Matching patch IDs alone cannot prove
equivalence: the same edit in a different repeated section must not pass.
Source-repository reads keep Git's existing trust checks; replay uses a separate
repository without the source's local, global or system configuration.
Missing Git support or objects reports unavailability; restore them and retry.
Conflicts, a different result tree, an invalidated/abandoned ledger or a missing
retained snapshot cannot use this path. Changed patches need a counted review.

Successful recovery appends old/new bases, heads, snapshot and patch identities,
the observed target ref and the reason to `review_rebases`. It refreshes the
accepted checkout and future comparison base, not the original review ledger,
snapshot, category coverage or review history. The original ledger can still
report checkout drift; the separate rebase evidence explains that transition.
No review or assignment is launched, and no allowance is reset.
Completed UI evidence and final audits for an older commit are scheduled again
before readiness, with UI evidence first when both need refreshing. Old reports
remain historical evidence, not receipts for the new commit. Recovery checks
that the remaining assignment and per-role attempts can cover this PR's delivery
steps before changing acceptance; insufficient capacity leaves the state intact.
Readiness reservation and handback require UI evidence and any enabled final
audit to identify the accepted commit.

`reconcile` checks review and assignment capacity before dropping acceptance.
If review attempts are exhausted, it leaves the state intact for a provable
clean-rebase recovery. It does not grant a review to changed code when no
allowance remains. `autonomous-development-rebase-review: false` disables this
specialized recovery without disabling ordinary review or inspection.

Git contracts used here:
https://git-scm.com/docs/git-merge-tree
https://git-scm.com/docs/git-diff
https://git-scm.com/docs/git-hash-object
https://git-scm.com/docs/git-update-index
https://git-scm.com/docs/git#_environment_variables

## Visibility and coverage limits

Use `watch STORE --quiet` for internal observation and `summary STORE` for human
updates. Never relay monitor events, batch transitions or rearming. Native
notifications do not each require a response. Report meaningful stage changes,
blockers and terminal state; otherwise update no more often than every
15 minutes during long work. Use Done, In progress, Still to do and Budget.
Describe goals and category names, not internal assignment or batch IDs.
Keep detailed diagnostics private and unknown findings or spending unknown.

Separate native activity, script checkpoints, report validation, semantic
acceptance, monitor failure and intentional cancellation. Suppressed quiet
observations still refresh inactivity detection. Watch inactivity alone never
proves completion or authorizes cancellation or a replacement worker.
Detailed `watch` and read-only `summary` remain available when execution or
progress recording is disabled.

Offline checks establish only the exercised local contracts. Execution
establishes host capabilities as [WORKERS.md](WORKERS.md) preflight defines;
report any capability still deferred as deferred, not established. An approved
run needs no separate trial first. A separately requested capability experiment
is its own bounded, approved scenario, not a restart of an incident run. Do not
claim complete native delivery or publication based on schema checks, mocks,
dry runs or permission availability.

Some host limits are observed or unknown rather than documented. The Workflow
tool's 524,288-byte script limit appears in its tool schema and refusal message,
not in the workflow documentation. What happens when a token budget such as
`+500k` runs out is undocumented; treat a thrown `agent()` call as a native
failure for the job. Native transcripts record a `pickedEffortModel` that can
differ from the agent's model; its meaning is undocumented, so do not record it
as the observed model or effort.

Claude documents no direct filesystem, shell or module access inside a Workflow
script. Therefore Python generates the complete batch script beforehand, and the
launching agent invokes its `scriptPath`, or the verified `--launch-dir` copy,
without transporting control JSON through a model. Native agents can still fail or misreport; the collector reads their
actual files and never accepts the workflow's prose as state:
https://code.claude.com/docs/en/workflows#behavior-and-limits
