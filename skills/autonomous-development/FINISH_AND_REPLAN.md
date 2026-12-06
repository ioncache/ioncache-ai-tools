# Stop review, finish locally and replan

Use this path only when the user explicitly changes the run's direction. It is
not an automatic way around exhausted review, missing acceptance or failed
checks. Normal development still requires its approved review and delivery
stages.

## Finish without another review

First stop the run's review owner and outstanding reviewers using their native
IDs. Wait for actual shutdown; an interrupt record does not cancel a worker.
Preserve every original report, including files written without submission and
unbound candidates. Do not launch replacement reviewers.

Record the user's direction and the observed native shutdown:

```sh
python3 "<executor>/scripts/development_run.py" finish-review "<store>" \
  --revision "<current-revision>" --pr "<planned-pr-id>" \
  --authorization "<the user's explicit finish-without-re-review instruction>" \
  --reason "<why review is ending>" \
  --shutdown-evidence "<observed owner and worker shutdown>"
```

The controller retires only that review assignment and reconciles its batches.
It retains their spending and archives surviving evidence. A file without a
validated submission stays labelled unvalidated. A missing or unreadable file
stays unavailable, not a clean review.
Evidence comes from assigned result paths, frozen dispatch reservations,
submitted archives and retained ledger references. Private checkpoints,
prepared source pages, packets and scratch artifacts are not finding reports;
the controller does not search worker directories for extra JSON files.
Native ledger events are replayed to identify candidates by their original
finding ID and stable behavior key. This interprets retained history without
reopening the ledger or establishing acceptance. Invalid history remains
archived with an explicit limitation that the adjudicator must acknowledge.

Continue with the normal generated-batch adapter. It now dispatches only:

1. An independent adjudicator to assess retained candidates against source.
   Every archived or unavailable source needs an explicit assessment. Questions
   remain `needs-input`; they are not permission to choose a design.
2. One fixer to address confirmed findings and run all approved task and PR
   checks, including required lint and formatting. Deferred and unresolved
   findings remain recorded. The fixer cannot commit or publish.
3. A committer for the exact checked snapshot. This is a local commit explicitly
   marked as not re-reviewed. It creates no acceptance or readiness.

There is no new review, automatic second fix pass, push or merge. Keep the
existing PR draft. If the fix pass cannot finish, preserve its work and evidence
as incomplete; never invent a pass because the allowance ran out. A surviving
report can be validated and collected for its original assignment without
relaunching that worker.

Independent decisions update the PR's retained finding inventory, including
new deferred and `needs-input` candidates. A fix is recorded as fixed only after
the fixer reports its outcome and verification passes for the current source.
Failed or stale checks can be repaired and rerun within that same fix assignment;
they do not advance to commit. Rejected candidates remain in private evidence,
and unresolved fixes remain visible in successor carry-over. These dispositions
do not establish review acceptance or publication of a private correction.
Renewed assessments do not inherit earlier materiality, duplicate suppression
or disclosure clearance. Current explicitly nonmaterial findings remain
count-only. Verified fixes carry the exact checked private snapshot into the
successor inventory; an older publication receipt is preserved and does not
make that correction public.

The private run history and recovery archive retain the user's decision,
shutdown evidence, partial reports, adjudication, checks and commit. Audit
exports identify controlled finish and its lack of re-review separately from
accepted review. Publishing an audit still needs the existing publication
permissions; this path does not silently publish a local correction or a wiki
update under a no-push instruction.

For a local historical audit, prepare the disclosure-filtered narrative under
AUDIT.md, then run:

```sh
python3 "<executor>/scripts/development_audit.py" archive "<store>" \
  --pr "<planned-pr-id>" --public "<private-narrative.json>"
```

The archive records the actual local commit and the incomplete review; it does
not claim an accepted code commit.

`autonomous-development-controlled-finish` independently disables this option.
Inspection, interruption and ordinary review recovery remain available.

## Approve the replacement PR plan

Choose the new PR boundaries before implementing them. Keep the old manifest,
executor, branches, commits, reports and review ledgers intact. A new approved
manifest describes the replacement stack; it does not splice new tasks into
the old run.

After native workers have stopped and intended source work is committed, write
a private JSON mapping from new PR IDs to original PR IDs:

```json
{
  "operations-tooling": ["original-feature"],
  "read-contract": ["original-feature"],
  "write-behavior": ["original-feature"]
}
```

Map every old PR, including its unfinished work. Use distinct new IDs and
branches. The human-readable plan assigns each actual source change to a
replacement increment and explains any intentionally dropped requirement.
This mapping alone is not a file-level split plan.

```sh
python3 "<executor>/scripts/development_run.py" replan-export "<store>" \
  --mapping "<private-mapping.json>" --output "<private-bundle>/carry-over.json"
```

Include that exact file as an artifact with `role: "plan"` in the proposed
manifest. Its digest pins the original run, commit snapshots, finding inventory,
partial finish records, consumed assignments and earlier review allowances.
The replacement design must explain how the new scopes use that evidence.
Never label old coverage as acceptance of newly split PRs.

The new `limits.assignments` is cumulative across predecessor runs. Show already
spent assignments and the remaining or newly requested allowance at approval.
Review-loop, fix-cycle and dispatch limits remain limits of distinct review
assignments; their old consumption is retained, not refunded or relabelled.
Changing scopes creates new counted assignments, not retries of old ones.
Do not use a renamed plan to reset exhausted work without an explicit approved
change of scope and budget.

After the new manifest is approved:

```sh
python3 "<executor>/scripts/development_run.py" replan "<store>" \
  --revision "<current-revision>" --manifest "<private-bundle>/manifest.json" \
  --approved "<exact-manifest-identity>" --successor "<new-private-run-store>" \
  --reason "<approved change of scope and PR boundaries>"
```

The command freezes the original run before initializing the successor. New
workers read the pinned carry-over artifact and replay only their assigned
slice from the recorded commits into new branches. They must not move or
rewrite the original branches. No worktree, model, PR or push is launched by
this bookkeeping command.

If a reply is lost, inspect both stores and repeat the same successor request
using the current source revision. It reuses a matching initialized successor.
If initialization failed before creating the successor store, `replan-cancel`
with the current revision and a reason releases only that uncreated reservation.
It retains the failed proposal so a corrected one can be exported and approved.
An existing successor cannot be cancelled or replaced this way.

`autonomous-development-replanning` independently disables successor creation.
Export and read-only inspection remain available. Old executor pins are not
upgraded in place; these commands apply only to runs whose pinned executor
contains them.
