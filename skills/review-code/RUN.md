# Private review run log

`review_run.py` records lifecycle evidence, not permission or semantic acceptance.
It never launches models, assembles findings, publishes, or changes host settings.
Keep one log for the entire invocation and reuse it after resume. A new phase
or attempt name must not reset retry policy inside that run.

## Commands

SETUP.md initializes the log and reserves the initial roster. Reuse that log and
record actual native registrations and outcomes here; do not reserve a second
roster. Its start time is the observed helper entry, not earlier target resolution.
DISPATCH.md records native events and composes routine standalone result
collection and verification. Use this direct interface for exceptional recovery,
posting records, terminal cleanup and closure; do not duplicate its collected events.

Use the installed plugin's absolute script path. `LOG`, `PLAN`, event files and
retained evidence below are absolute paths. Create private storage outside the
target repository before initialization. The log and all referenced files must
remain inside the frozen plan's `request.scratch_directory`.

```sh
python3 -B "/absolute/plugin/scripts/review_run.py" init "/private/run.jsonl" \
  --plan "/private/plan.json" --run "review-identity"
python3 -B "/absolute/plugin/scripts/review_run.py" record "/private/run.jsonl" "/private/event.json"
python3 -B "/absolute/plugin/scripts/review_run.py" inspect "/private/run.jsonl"
python3 -B "/absolute/plugin/scripts/review_run.py" recover "/private/run.jsonl"
python3 -B "/absolute/plugin/scripts/review_native.py" "/private/run.jsonl" \
  --copilot-events "/absolute/native/session/events.jsonl"
python3 -B "/absolute/plugin/scripts/review_run.py" close "/private/run.jsonl" \
  --event-id "review-work-closed" --outcome complete
python3 -B "/absolute/plugin/scripts/review_run.py" finalized "/private/run.jsonl" \
  --plan-identity "FROZEN_PLAN_IDENTITY"
python3 -B "/absolute/plugin/scripts/review_timing.py" report "/private/run.jsonl"
```

Pass `--posting-requested` to `init` when applicable. Pass
`--started '{"at":"2026-11-28T12:00:00Z","source":"accepted invocation observation","kind":"observation"}'`
only with that actual observation. Without it, initialization is the measured
start and the compact report explicitly excludes earlier invocation/setup.
Use `kind: native` only for an actual native timestamp.
The native import command is optional when history is unavailable and runs only
after every dispatched worker is terminal and required results are processed.
It checks this before reading history. Copilot already records lifecycle events
during execution; import them once before close, not through repeated live
transcript scans. It is not a timing renderer.

For measured pre-launch capacity shards, pass
`--initial-packets "/private/initial-packets.json"` to `init`, or
`initial_packets=[...]` to its Python API. The file is a JSON list of full
packets, each verified against the frozen plan. Include exactly the required
categories. Within each category, scopes must be disjoint and their union must
cover the whole candidate inventory. Assignment IDs and output paths must be
distinct. Without this option, initialization uses one whole-scope packet per
required category.

The initial roster freezes once, before dispatch. Resume may omit
`--initial-packets` to reuse the saved roster; supplying a different list cannot
add workers, change shards or reset startup-retry history. A retry inherits its
original initial shard's exact scope. `reserve` has no scope-override field;
its projected `scope_files` and `packet_identity` identify the packet to dispatch.

`init` returns the pinned initial assignment IDs, scopes and destinations.
It is idempotent for the same run, plan, roster and boundaries. `inspect` replays retained
evidence and returns assignments, native identities and finalized references,
not another launch roster. `record` returns a small current-head receipt.
Python callers use `init(log, plan, run, ...)`, `record(log, event)`, `load(log)`
and `finalize(log, event_id, outcome)` with the same contracts.
After a torn append, `recover` verifies the committed prefix under the writer
lock, archives the incomplete suffix beside the log, and restores the committed
boundary. Retry the same event afterward. Writers also perform this recovery
before appending. Invalid complete records or changed evidence remain errors;
recovery never removes them. Read-only inspection does not repair files.
If the first `init` append tore before any complete record, repeat `init` with
the original frozen plan and inputs at the same path. It validates those inputs
under the writer lock, archives the torn bytes and initializes the log.
`recover` alone cannot reconstruct missing initialization inputs.
Final coverage consumers call `finalized_evidence(log, *, plan_identity=None)`
or the `finalized` command. It replays the log, verifies original file digests,
requires closure and optionally binds the exact frozen plan. Its result includes
`complete`, `outcome`, `head`, assignment outcomes, and assembly/check references.
It does not trust a model-written timing sidecar. Run ordinary assembly/coverage
checks before close, then this finalization check afterward; do not make the
pre-close checks require their own future completion receipt.

When normalized `request.review_options.configuration.run_log_enabled` is
false, `init` returns `enabled: false` and `seconds: null` without creating or
modifying a log. The CLI exits successfully with that disabled result.
Disabled logging never relaxes the no-rerun, startup-only retry or final
terminal-cleanup rules. New final timing is unavailable, not a new model-written
sidecar. Retain native work/results through the caller's existing mechanisms;
do not re-enable discovery or fabricate finalization evidence to replace the log.

## Events

Each event file is one JSON object with exactly `id`, `type`, and `data`.
Use a stable delivery ID. Repeating the identical event does not append another
record, including after close. Reusing an ID with changed content is an error.
The helper supplies receipt times, sequence numbers, hash-chain identities and
file digests. Do not reconstruct those fields or rewrite the JSONL.

Reserve before native dispatch, then register the returned native identity.
The reservation is not evidence that dispatch happened. After interruption,
resolve an existing reservation against native evidence rather than launching
another worker on a guess.

```json
{
  "id": "reserve-security-initial",
  "type": "reserve",
  "data": {
    "assignment": "security-initial",
    "role": "category-reviewer",
    "category": "security",
    "retry_of": null,
    "result_file": "/private/security-FROZEN_PHASE-initial.json",
    "required": true
  }
}
```

Use the exact initial `result_file` from the pinned roster, not the example placeholder.
Canonical roles are `coordinator`, `category-reviewer`, `report-adjudicator`,
`finding-validator`, `merge-adjudicator`, and `publication-inspector`. Assembly and timing are code,
never agent roles. Non-review assignments may use a category or null, but must
have `retry_of: null` and distinct assignment/output identities.
Frozen initial output destinations remain reserved for their owning reviewers,
even before those reviewers' `reserve` events arrive.
Register dispatched child workers, including nested coordinators. The root
caller owns the run interval; it does not await its own future terminal notice.

The following table lists each event's exact `data` fields. Every listed field
is required unless marked optional, including nullable ones. `assignment` names
the reserved attempt; `source` describes the retained evidence or caller observation.

| Type | Data |
| --- | --- |
| `reserve` | `assignment`, `role`, `category`, `retry_of`, `result_file`, `required`; optional `coverage_recovery` for a bound same-category supplement |
| `register` | `assignment`, `worker`, `source`; `worker` is an observed native ID, or null for failed allocation; optional `reconstructed: true` for registration recovered at collection rather than observed at launch |
| `work-started` | `assignment`, `source`, `native_at`, `evidence_file` |
| `terminal` | `assignment`, `status`, `source`, `native_at`, `evidence_file`, `failure_kind`, `work_started`; optional `model: {name, source}` for an observed native model |
| `result` | `assignment`, `outcome`, `output_file`, `finalized`, `source` |
| `usage` | `assignment`, `source`, `metrics`; metrics map native metric names to finite nonnegative numbers |
| `native-lifecycle` | Helper-generated `assignments` and immutable `evidence_file`; enriches timestamps without changing outcomes or collection receipts |
| `abandon` | `assignment`, `reason`; only for a never-dispatched reservation |
| `stage` | `id`, `name`, `action`, `source`; names: `setup`, `adjudication`, `final_merge`, `posting`; actions: `start`, `finish`, `skip` |
| `verification` | `outcome`, `assembly_file`, `checks_file`, `source` |
| `posting` | `outcome`, `receipt_file`, `source` |
| `close` | `outcome`; equivalent to the `close` command |

`native_at` is null when hidden, otherwise `{at, source, kind: "native"}` with
an ISO timestamp and explicit timezone. `terminal.status` is `completed`,
`failed`, or `cancelled`. `failure_kind` is `startup`, `runtime`, or null;
only failed outcomes have a failure kind. `work_started` is native true, false,
or unknown (null). A startup failure means an immediate native initialization
failure before any review work, not a missing, malformed or partial report.
Retain the original native notification as `evidence_file`. These captures must
be immutable files, not live transcripts that continue changing.

The runner carries the receipt's observed model and its native transcript source
into the terminal event. This supplies runtime model labels even when native
timestamps are unavailable; caller-observation timing stays labelled as such.
When both native start and finish are known, finish cannot precede start,
regardless of delivery order. A timestamp-free completion remains valid.
Reconstructed registration does not establish execution start. Without separate
start evidence its execution duration remains unavailable.
Omit model evidence when unavailable, never substitute a requested model.
Existing finalized reports remain unchanged on resume.

`result` records coordinator processing only after native terminal notification.
Its outcome is `complete`, `incomplete`, `failed`, `cancelled`, or `unavailable`.
For a Report adjudicator, a structurally valid completed judgment is a complete
processing result even when its coverage verdict is incomplete. Final acceptance
still checks the retained coverage, unresolved claims and independent supplements.
A complete process or judgment must never substitute for those checks.
Coverage supplements use `category-reviewer`, `retry_of: null` and the packet's
exact `coverage_recovery` descriptor. They require a completed original report
and are limited to one per original assignment. They neither replace the initial
roster nor consume or reset its startup retry.
Use `output_file: null, finalized: false` for a failure with no report. Retain a
partial report's file with `finalized: false`. A complete result needs native
completion and the coordinator's verified finalized output. File existence
alone never means completion. Keep original outputs unchanged; use separate
claim-validation work for corrections rather than rediscovering the category.

The Copilot importer matches recorded `subagent.started` and
`subagent.completed` by the registered native `agentId` and matching
`data.toolCallId`. It retains only lifecycle metadata, not prompts or tool
contents, in a private immutable evidence file. Native event timestamps
remain separate from the coordinator's receipt/collection times.
`firstDispatchedModel`, when present on completion, supplies the observed
model; requested defaults are not a substitute. Conflicting prior native
timestamps are reported, not overwritten. Missing matches retain explicitly
labelled observations and a limitation. Claude/Codex history import is not
implemented; use their exposed native timestamps or honest observations.
If a later import supplies missing intervals, replay updates generated missing-
lifecycle limitations without changing caller limitations or the frozen initialization.
No import is attempted when the frozen timing option is disabled.

## Retry and finalization

A reviewer retry must use a new assignment/output and `retry_of` naming its
original initial assignment. All these conditions must hold:

- Original native failure is immediate startup failure with explicit
  `work_started: false`, no recorded work, and its original notification retained.
- Coordinator processed that failure with no output. No original output file
  exists, including a partial report not yet processed.
- A different initial reviewer already completed successfully, including its
  verified finalized result. This prevents retries racing all-initial failure.
- No prior retry reservation exists for that original initial shard in this run.

Never retry every initial category. An all-failed initial cohort is systemic:
no second reviewer roster. Keep failures, usage and unaffected results; perform
terminal cleanup and finalize systemic/incomplete findings. Unknown startup
evidence does not authorize a retry. Non-review finding validation is not a
reviewer retry.

Before `verification`, all initial assignments must be accounted for, every
registered worker must be native-terminal, and every required result must be
processed. Reserve and `abandon` initial work deliberately never dispatched.
Complete verification needs successful results for every original initial shard
or its one eligible retry; a successful sibling shard cannot hide missing coverage.
Retain code assembly and final-check outputs even for an incomplete review;
`verification.outcome` is `complete` or `incomplete`. New assignments or results
invalidate earlier final verification without deleting its history.
For reverification, retain new versioned assembly/check files instead of
overwriting files referenced by earlier events.

Record `posting.outcome` as `complete`, `failed`, or `skipped`; a completed post
needs its immutable `receipt_file`. Use null for no receipt. Recording skipped
does not mean publication succeeded. Finish running stage intervals, then close
with `complete`, `incomplete`, or `systemic`. A systemic cohort requires
`systemic`. The close time ends review work, before code-only timing rendering.
Do not spawn a report generator or timing agent while work remains.

## Retention and recovery

The helper uses a bounded two-second exclusive file lock for writers, appends
and fsyncs whole records, and validates their sequence, digests and lifecycle by
replay. Reads also reverify retained file content. Log/evidence size is bounded
at 64 MiB each. Paths are checked lexically and after symlink resolution;
symlink files, hardlinks and target-repository/Git-metadata paths are rejected.

On lock contention, retry the same event after the writer finishes. On malformed,
truncated, moved or changed evidence, preserve the original files and recover
the original evidence. Never discard recorded events or rerun completed/partial workers.
New events after close are rejected; exact duplicate deliveries remain safe.
Keep genuinely late additional evidence separately without silently changing
the closed interval. Unavailable bookkeeping does not block other authorized
work or confer host permission.
The native importer streams a bounded snapshot of an existing regular history
file (at most 512 MiB, at most 16 MiB per line). It ignores an unfinished final
line and fails visibly on unsupported/corrupt evidence. It does not poll or read
more history after the recorded snapshot boundary.

The log verifies record consistency and immutable references, not the truth
of a caller's host attribution, semantic findings, or native worker isolation.
Its hash chain detects changed retained records, not a privileged actor rewriting
the whole chain. Native host adapters and the coordinator own honest attribution.
Keep this evidence private; posting findings does not authorize publishing it.
