# Review runtime reporting

The caller records lifecycle events through [RUN.md](RUN.md); code replays and
renders them. Do not launch a timing/report-generator agent or give reviewers
another assignment. Record observations during the review regardless of
`run_details`; that option changes only the final display. Timing is diagnostic
evidence, never a permission or semantic-acceptance gate.

New timing comes only from a finalized run log: all registered agents are
terminal, required results processed, final code assembly/checks and optional
posting finished. Native terminal notification plus coordinator-verified
finalized output establishes file completion, not file existence. Close the
review-work interval before rendering. Import existing native lifecycle records
after terminal cleanup and before closure; never estimate earlier timestamps.

Every final review response includes the compact summary. Example values:

```text
Total elapsed: 9m 00s
Setup: 1m | Longest reviewer: 5m | Adjudication: 1m 30s | Final merge: 1m | Posting: 30s
```

The renderer separates the second line's items with middle dots. Do not add
the agent table, timeline or wait breakdown unless normalized `run_details`
is true. Missing measurements say `unavailable`; an explicitly skipped stage
says `not run`. Never substitute estimates or silently omit total elapsed time.

## What the compact numbers mean

- **Total elapsed:** wall-clock time from the accepted review invocation to
  the closed review-work interval, after optional posting and report preparation
  but before code-only timing rendering. Include setup, queueing, pauses and
  other gaps, not just agent execution. A later start is an explicit partial window.
- **Setup:** accepted start to the first native category-reviewer start when all
  reviewer intervals are available; otherwise sourced preparation observations,
  or the first recorded reviewer registration when all reviewer intervals are observed.
- **Longest reviewer:** the maximum individual discovery-agent duration,
  including the integration category and failed or eligible startup-retry attempts.
  Do not sum concurrent agents or call this the discovery phase's wall time.
  If any reviewer duration is missing, the maximum is unavailable.
- **Adjudication:** union of native Report adjudicator and Finding validator
  execution intervals, including overlap with discovery, when all endpoints
  are available. Without native intervals or explicit stage observations, use
  complete registration-to-terminal observations, labelled `observed`.
  It is not a serial tail added to the longest reviewer.
- **Final merge:** union of native Merge adjudicator execution intervals when
  available, with the same labelled observation fallback as adjudication.
  Coordinator preparation, deterministic assembly and presentation
  remain in total elapsed, not the model-execution figure.
  In aggregate mode, mark this `skipped` because it is not a separate pass.
- **Posting:** the attempted publication interval, including any permitted
  recovery. Mark it `skipped` when posting was not requested or attempted.

Record separate stage intervals for repeated phases. The helper measures their
union, not their sum, so overlapping observations do not count twice. These
numbers need not add up to total elapsed: individual maxima, overlapping work,
queueing and gaps are different measurements.
Without complete native endpoints, retain the caller's sourced stage
observations, labelled by their evidence. When no explicit stage exists, complete
worker observations supply the interval; missing endpoints still mean
`unavailable`. Compact timings involving observation timestamps say `observed`,
not native execution time. An explicitly unrequested and skipped posting event
supplies `not run` without needing a separate timed stage.
Legacy reports used caller-defined
setup, remaining-adjudication and preparation-inclusive merge intervals; do not
compare those values as if they used these native-derived definitions.

## Capture once, reuse native evidence

After valid option normalization and before target discovery, retain the
invocation timestamp when exposed, or a current caller-clock observation.
Close the log before rendering the final timing report. Do not create
timing artifacts for help or an unstarted invalid invocation.
If the first available observation is later than invocation, state that the
measured window excludes earlier setup in the compact report's limitations.
Do not describe that partial window as the full invocation duration.

Maintain the run log as part of the existing caller lifecycle:

| Boundary | Record |
| --- | --- |
| Accepted invocation | Retain the sourced start; initialize the private log from the frozen plan. Keep its path as `timing_file`. |
| Dispatch and result delivery | Reserve/register each attempt, retain native terminal evidence, then verify/process its output. |
| Adjudication and merge | Preserve each adjudicator/validator's native identity and terminal evidence; code derives active interval unions. Do not substitute the caller's collection time. |
| All workers terminal and required results processed | Import available native lifecycle records once, before closing the log. No live scan or timing rendering while a worker, validator or judge remains active. |
| Optional posting | Record the attempted interval and posting outcome, or explicit skips. |
| Final local report | Verify final assembly/checks after terminal cleanup, record optional posting completion, close the log, render it and append timing to findings. |

Use the code-owned append interface, not concurrent model edits to a sidecar.
Keep the log and immutable output/native-evidence references across compaction
or resume. Replay the assignment map without launching duplicate agents. A
nested coordinator returns retained observations for registration in this same
run; it does not reset the initial roster or retry allowance.

Prefer timestamped native launch/completion records and the caller's existing
assignment map. Observe each physical agent attempt separately, including
coordinators, discovery workers, report adjudicators, merge adjudicators,
validators and failed launches. Keep the actual native worker identity when
exposed, otherwise null. Assignment IDs are not native worker IDs.

For each attempt, distinguish:

- `queued`: the assignment was eligible for dispatch.
- `started`: native work-start time when exposed, otherwise a labelled caller
  registration observation, not a claim about native execution start.
- `finished`: native terminal time when exposed, otherwise the labelled caller
  terminal-notification observation.
- `collected`: the caller received the complete report or terminal outcome.

Late collection is not late execution. Do not turn a duration-only notice into
invented start/finish timestamps. Legacy sidecars retain reported `duration`. Failed
launches may have no execution interval. Unconfirmed cancellation leaves the
finish unknown. Corrected reports and retries retain their original observations;
do not reset the review clock or overwrite earlier attempts.

Use existing lifecycle timestamps before adding tool calls. Batch caller-clock
capture into existing launch/collection operations when possible; never poll
workers, add serial model turns just for timestamps, or fetch a new native
transcript for every event. If needed, this read-only helper emits a sourced
current observation:

```sh
python3 -B "/absolute/plugin/scripts/review_timing.py" stamp
```

`stamp` is the time of that observation, not evidence of an earlier event.
Sources must establish the timestamp's meaning and use comparable clocks.
Clock uncertainty remains a limitation. File modification times and guessed
durations are not substitutes for lifecycle evidence.

Legacy sidecars may retain waits only when an observation identifies what was waiting and why.
For example, the caller may record that merge was waiting for named assessments,
or an explicit native capacity limit prevented dispatch. A queue/collection
gap alone does not identify its cause. Include external permission or service
waits only when actually observed; do not infer them from slowness.
Waiting for dependencies can overlap useful work and is not automatically
avoidable delay. Do not call the longest agent the critical path without the
necessary dependency evidence.

## Legacy sidecar inspection

Existing schema-1 timing sidecars remain readable and are explicitly labelled
`Legacy/unverified timing`. They do not establish finalized execution, even
if they claim a finalization identity. Do not create new model-authored sidecars
instead of the run log. The following retained shape remains compatible:

```json
{
  "schema": 1,
  "review": "<review or run identity>",
  "started": {"at": "2026-11-28T12:00:00Z", "source": "<invocation observation>"},
  "finished": {"at": "2026-11-28T12:09:00Z", "source": "<reporting cutoff observation>"},
  "agents": [
    {
      "id": "security-initial",
      "role": "reviewer",
      "category": "security",
      "worker": null,
      "status": "complete",
      "queued": null,
      "started": null,
      "finished": null,
      "collected": null,
      "duration": {"seconds": 240, "source": "<native duration-only notice>"}
    }
  ],
  "stages": [
    {
      "id": "setup-1",
      "name": "setup",
      "status": "complete",
      "started": {"at": "2026-11-28T12:00:00Z", "source": "<setup start>"},
      "finished": {"at": "2026-11-28T12:01:00Z", "source": "<first dispatch>"}
    },
    {"id": "posting-1", "name": "posting", "status": "skipped"}
  ],
  "waits": [],
  "limitations": ["Example only; other agent and stage observations are omitted."]
}
```

In a legacy sidecar, every timestamp is an object
with `at` (ISO 8601 with explicit timezone) and `source`, or null.
`duration` is optional; never derive timeline positions from it. When both
endpoints exist, their difference supplies the displayed interval duration;
the separately reported duration remains in the JSON output.
`role: reviewer` identifies discovery workers for the maximum; other roles
retain their actual purpose. Status records the observed outcome, not acceptance.

Stages have unique `id` values and a `name` of `setup`, `adjudication`,
`final_merge`, or `posting`. Waits have unique `id`, `waiting` (assignment or
stage), `blocked_by` (identifier list), `reason`, `started` and `finished`.
Retain an unknown blocker as an empty list and explain what is actually known.
Use unique agent IDs for every physical attempt; do not merge retries.

## Final display and recovery

Standalone canonical reports use `review_report.py report` under ASSEMBLY.md.
That renderer selects compact or expanded timing from the frozen `run_details`
option and includes the result directly. Do not append another timing section.
The commands below remain available for independent timing inspection and
direct/legacy callers.

Resolve the helper relative to this installed skill. From the consuming
project, render the compact summary:

```sh
python3 -B "/absolute/plugin/scripts/review_timing.py" report "/private/run.jsonl"
```

Append `--run-details` only when the normalized request enables it. The expanded
output includes every recorded agent, relative starts/finishes, durations,
queue and collection gaps, an ASCII timeline and the observed waits.
The agent table includes an observed model when native completion metadata
exposes one; otherwise it says unknown.
Add `--format json` to retain all computed fields; JSON retains the same detail
whether or not the display flag is set. Retain the original log and referenced
files. The detailed agent table labels native versus caller-observed times;
JSON preserves their full sources. Pass an existing sidecar path instead of
the log only for legacy inspection, never as finalization proof.

The helper never writes files, starts agents, changes settings or publishes.
Legacy malformed observations remain limitations while usable records are reported.
New logs require valid replay and unchanged finalized references.
An unreadable or malformed document exits 2 with an unavailable total, not a
failed-review verdict. Recover from retained evidence without re-running
agents; if recovery is unavailable, deliver findings with unavailable timing.

The independent `review-timing` setting is enabled by default. Disabling it
stops optional timing collection and detailed reporting; still show
`Total elapsed: unavailable (timing reporting disabled)`.
Keep required lifecycle/retry/result bookkeeping independent of that display
setting. Do not change adjudication topology, check permissions or category coverage.
The separate `review-run-log` opt-out prevents run-log writes. Without a new
finalized log, final timing is unavailable. Do not replace disabled logging with
a model-written sidecar or relax no-rerun, startup-only retry or terminal-cleanup
rules. Existing sidecars remain available only as explicit legacy inspection.

Show timing in the final local response, including incomplete reviews when
available after terminal cleanup. Finalized incomplete/systemic logs are
labelled as such, never as completed reviews. Explicit cancellation still prioritizes stopping owned work; it
does not authorize completing the review to obtain timing. Keep raw observations,
native identities and the timeline private. `--post-comments` does not authorize
uploading timing evidence or adding it to PR comments.
