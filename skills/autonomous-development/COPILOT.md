# Copilot execution

Select `configuration.execution.provider: "copilot-workflows"` before approval.
Do not translate an existing approved Claude run, switch executors on resume,
or invoke Claude when Copilot is unavailable.

## Prerequisites

The plugin supplies the extension and registered workflow
`ioncache-ai-tools-autonomous-development-run`. It requires a Copilot CLI build
with native dynamic workflows, eligible account access, experimental mode,
enabled extensions, plugin activation and native extension/tool permissions.
Authentication alone does not establish workflow eligibility. Do not change
personal settings or bypass enterprise restrictions to satisfy these requirements.
The independent `autonomous-development-copilot` setting defaults to enabled;
it does not enable host features or choose this provider.

The authoring contract was checked against CLI/SDK 1.0.118-2. The surface is
experimental. Registration or missing methods can fail on other builds; preserve
the diagnostic and use status/inspection rather than substituting an executor.
Current qualification and remaining gaps are in
[../../docs/copilot-development.md](../../docs/copilot-development.md).

## Dispatch and collect

After approval and initialization under SKILL.md, invoke the registered native
workflow with this argument object:

```json
{"store": "/private/development-run"}
```

Configured subagent defaults apply without a model question; `configured_models:
true` is optional. Add `models_file` only for user-requested, run-scoped
overrides under MODELS.md. The native workflow tool accepts the
registered name and arguments; inspect its registered schema rather than
authoring another workflow. This is not a skill slash-command alias.
The documented noninteractive entry is:

```sh
copilot workflow run ioncache-ai-tools-autonomous-development-run \
  --args @/private/copilot-batch-args.json --silent --output-format json \
  --result-file /private/copilot-native-result.json
```

The CLI must already have the plugin and required host features enabled.
Use `--plugin-dir /absolute/plugin` for a live checkout. Do not silently add
`--experimental`: that flag persists a personal preference.

The extension locates the run's pinned executor. Its workflow checks native
observation/cancellation APIs and account model choices, then calls Python
`prepare` and `claim`. Python freezes the run, assignment, batch, executor,
jobs, prompts, result paths and model choices. JSON is script-generated; never
paste or regenerate job JSON in workflow arguments. A `batch` argument can select
an existing prepared batch, but cannot authorize relaunch of another native owner.

Each workflow executes one batch: independent readers, or one exclusive fixer.
Jobs have distinct labels even when their prompts match. Each worker uses the
common start/model-report/check/submit/finish protocol. Native returned text or
JSON is advisory only. Drain already-started siblings before handling a failure.
After native settlement, use the returned pinned helper:

```sh
python3 "/private/development-run/executor/scripts/development_handoff.py" collect \
  "/private/development-run" --batch B000001
```

Inspect reports even after a failed native result; a lost reply can leave a
valid submission. Successful collection is idempotent. Start the next native
batch only after collection, while durable status says work remains. Never
advance from native `completed` alone. Python alone accepts reports and applies
logical limits. A stopped status is not permission to start another batch.

New runs use the shared draft-first lifecycle: deliver eligible verified drafts,
then review each PR and its corrections, publish accepted corrections, verify the
published head, publish final evidence and mark ready. Collect incomplete outcomes
and continue bounded reporting and other eligible PRs while status remains
`running`; a final `incomplete` outcome is not success or a request to relaunch.
Never reinterpret an older run's stages or resume it with a different executor.

## Native ownership and recovery

The claim records the native session and run ID before worker dispatch. Native
agent records retain job labels, IDs, lifecycle and observed model resolution.
Use native run detail/progress for live activity and Python `watch STORE --quiet`
for durable assignment/review stages. Use `summary STORE` for Done, In progress,
Still to do and Budget updates. Native events and monitor rearming are internal;
never relay them individually. Update the human for meaningful stage changes,
blockers or terminal state, or no more often than every 15 minutes during
otherwise unchanged long work. Keep private diagnostics separate.
Missing observation is not missing work, and a monitor threshold is not
completion or cancellation evidence.
Persisted observations are snapshots taken before the workflow returns, not a
live terminal-status feed. Inspect native run detail for its current status.

Resume the same native run in its owning session using the native workflow
resume operation, without resending arguments. It retains journal, agent
identities and accounting. A second native run receives reconciliation guidance
instead of launching a claimed batch. `ctx.step` is only best-effort at-least-once;
Python preparation/claim remain idempotent independently of its journal.

Copilot does not use Claude's five-restart allowance. A repeated worker `start`
refuses repeated effects. Inspect retained reports, use finish/collect, or
interrupt scheduling and establish native shutdown before existing retirement
or review reconciliation and a counted retry. Do not release a claimed Copilot
batch merely because no start receipt exists.

Use the owning session's native pause/cancel controls for its recorded run,
then inspect the resulting status and owned processes. Aborting `waitForRun`
only stops waiting, not workers. Interrupting Python scheduling does not stop
native workers. Neither cancellation nor shutdown rolls back edits or remote
effects. Retain partial files and consumed allowances.

Disabling `autonomous-development-copilot` prevents preparation, claim and new
worker starts. It does not cancel running workers or disable native inspection,
report correction, finish/collect, reconciliation, or Claude execution.

## Limits

Apply explicitly approved native limits through the host's workflow invocation
controls. The adapter declares no guessed limits and changes no host defaults.
Copilot's concurrent-agent limit queues readers; its total-agent, active-time
and AI-credit limits belong to one native workflow, including its resumes.
AI credits are soft and post-paid, not a hard spending cap.

Each new batch is a new native run. Do not repeatedly apply a run-wide allowance
as though it were a fresh batch budget. Agree on per-batch limits or reconcile
remaining approved allowances before another invocation. The plugin's assignment,
attempt and review counters span batches but do not measure tokens, credits or
elapsed time. This adapter provides no aggregate native spending-cap service.
