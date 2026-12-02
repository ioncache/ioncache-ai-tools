# Native role models

Resolve choices from the current host's supported models and authoritative
capability evidence before launching, following review-code
`ORCHESTRATION.md#runtime-model-selection`. Reuse one bounded capability lookup;
do not probe models by spawning agents. The plugin ships no model ranking or
version-pinned fallback chain. A public catalog does not prove account access.

## Role requirements

Python performs bookkeeping without a `development-control` model. That role name
remains readable in historical maps and observations, but is never dispatched.
For `implement`, `adjudicator` and `fixer`, choose the most capable
supported model for the actual task, with supported high reasoning effort.
Review options affect adjudication, not the fixing model.

Choose `reviewer` and `validator` for evidence tracing and independent assessment,
not merely low price. Choose `review-owner` for reliable ledger transitions and
complete evidence handoff. Security, integration and documentation can all need
deep reasoning. Use high effort where the current model supports it and the
work justifies it; do not automatically assign every category a cheap model.

`preflight` and `prepare` need reliable capability, repository and dependency
checks. `commit`, `draft`, `publish`, `draft-status` and `ready` need precise
state/receipt reconciliation. `verify` needs reliable check execution and
freshness assessment; `refresh` needs safe Git restacking and race handling.
The audit roles need privacy-aware publication review; `evidence` needs the
project's browser and verification tools. Choose the least expensive model
demonstrated to satisfy each role, and a supported effort adequate to those
decisions. Explain these choices and their cost trade-offs at handover.

Use native configured defaults only when explicitly selected, automatic selection
is disabled/restricted, or bounded evidence cannot establish a suitable choice.
Disclose that limitation; never hide an all-configured choice in manifest prose.
Existing approved constraints still apply, including an explicit configured-only
constraint. Do not silently change an active run's approved choices.

## Overrides and launch map

The optional `configuration.execution.models` is a sparse map keyed by the role
names above (including `audit-initial` and `audit-final`). Each entry has exactly:

```json
{"model": "NATIVE_MODEL_ID", "effort": "high", "fallback": "fail"}
```

`model: null` and `effort: null` explicitly request the corresponding configured
native default. Model IDs are host-specific strings. Verify native support;
do not translate a model name into another provider's name.
Claude's native workflow accepts `low`, `medium`, `high`, `xhigh` and `max` effort
strings, but each selected model may support only a subset. Manifest
validation rejects any other effort in `models`, and `prepare` rejects any other
resolved effort, including review options, before reserving work, because the
native call would otherwise fail only after its batch is claimed.
Copilot checks the current session's native model catalog before reservation
and again before claim. Explicit models must be available there; explicit effort
must appear in that model's `supportedReasoningEfforts`. An effort override
requires an explicit model. The adapter maps `effort` to `reasoningEffort`;
it does not translate identifiers or probe aliases with model calls.

The optional `configuration.execution.review_options` uses the existing
`review_options.py` field names, for example:

```json
{"reviewer_model": "REVIEW_MODEL_ID", "reviewer_effort": "high", "fallback": "fail"}
```

These are normalized by the shared parser. Lead maps to `review-owner` and
`adjudicator`; reviewer and validator map to their matching roles. Preserve
normalized choices and provenance when the owner prepares/resumes review packets.
Explicit review model/effort values override the manifest's role entry, which
overrides the launch-time researched default. An explicit review model with no
effort uses that model's native effort default, not an unrelated model's tuning.
`model_selection: configured` keeps unspecified review roles configured.

Supply a private JSON model-map file to `development_handoff.py prepare
--models-file FILE`, with an entry of the shape above for every active role:
`preflight`, `prepare`, `implement`, `review-owner`,
`reviewer`, `adjudicator`, `validator`, `fixer`, `commit`, `draft`,
`audit-initial`, `audit-final`, `evidence`, `ready`, `publish`, `verify`,
`refresh`, `draft-status`, `audit-incomplete`.
Resolve it from the approved overrides, normalized review options and current
host evidence. A legacy `development-control` entry is accepted but unused.
`publish` reconciles accepted corrections with the existing draft, `verify`
executes exact-head task/PR checks, `refresh` performs narrowly authorized child
restacking, and the two incomplete-reporting roles preserve unaccepted outcomes.
Choose each for that purpose; reporting never grants acceptance authority.
The Python helper reads this file directly and embeds native choices in generated
jobs. Missing choices are rejected before reservation. `--configured-models` is
the explicit alternative when native defaults have been selected.
For Copilot, pass the same private path as the workflow's `models_file` argument,
or `configured_models: true`. The workflow obtains capability evidence and invokes
preparation itself; do not synthesize its `--native-capabilities` stdin.

The handoff helper supplies the complete map to the controller's reservation
function. It freezes launch choices and selection policy with that assignment,
separately from the approved manifest. Dispatch and durable fallback consult that
saved selection; a later invocation cannot silently replace a failed attempt's
`fallback: fail`. Older assignments lacking a saved choice do not imply permission
for configured fallback. Retry the original selection within remaining limits or
use an explicitly chosen, supported selection for a fresh counted attempt.

`autonomous-development-model-selection: false` keeps unspecified roles on
configured defaults. `review-auto-model-selection: false` does the same for
review roles only. Explicit approved choices remain explicit. Read these
settings before building launch arguments; the controller also supplies their
current values for subsequent calls. Never rewrite host configuration.

On rejection, honor `fallback`: `fail` leaves the role incomplete;
`configured` permits one counted configured retry after the failed call's
effects and native shutdown are reconciled. The script does not blindly retry
a mutating call or infer that a thrown native error means no work happened.
Keep review category replacement limits and top-level attempt limits intact.
Do not relaunch a worker merely because its actual model is unobservable.

After collecting a blocked report or retiring the failed worker, schedule the
allowed fallback before resuming:

```sh
python3 "/absolute/plugin/scripts/development_run.py" model-fallback "/private/run" \
  --revision 8 --key "first:implement:change" --role implement \
  --reason "Native model selection rejected; effects reconciled" \
  --shutdown-evidence "Native worker and its processes exited"
```

Use the actual assignment key and current revision, then `resume` and launch a
fresh counted attempt. The controller permits one configured fallback per
assignment key/role, only under its declared policy, and consumes it on the next
reservation. A new invocation does not restore that allowance. The fallback
omits both model and effort overrides without rewriting the approved manifest.
Review fallbacks use a counted review retry and retain the original ledger and
completed category evidence. A pre-reservation control failure leaves ordinary
status and bookkeeping available to the launcher; do not invent a completed
assignment or a native model observation for a worker that never started.

## Observed identities

Each worker receives a separately quoted `model-report` helper command with its
invocation, call, role, assignment and selected native options. Run it before
work and before returning. Add `--actual-model` and `--actual-effort` only from
the worker's own native context or transcript, naming `--source native-context`
or `native-transcript`. Otherwise omit actual values and retain `unavailable`.
Never copy a requested alias, parent model or another worker's observation into
an actual identity field.

The helper writes under the private store's `models/`, without changing the run
revision or acceptance. Include its `model_report` path in the development
report; review leaves retain the path in their shared `selection` object.
There are no model observations for Python bookkeeping.
Private report failures are visible limitations, not permission fences.
Old reports stay valid and their absent identities stay unknown.
Copilot also retains observed workflow agent IDs and model resolution using
`source: native-workflow`. Requested effort alone is not resolved effort;
missing resolved fields remain null. These observations do not accept reports.

The audit includes selected and observed identities with their source, not raw
model report files. These are supplied observations, not authenticated telemetry.
Each audit export freezes its model observations. Later worker-return and control
observations remain private evidence for future exports without invalidating the
already reviewed bundle or its publication receipt. Code, input, history and
exported-byte checks still apply.
Host policy may substitute another model, and an effort cap can change the
effective effort. Record only what is actually exposed. Publication review
must consider whether provider-specific model/deployment names are private.

Native references:
https://code.claude.com/docs/en/workflows
https://code.claude.com/docs/en/model-config
https://code.claude.com/docs/en/sub-agents

The `agent(prompt, opts)` names `model` and `effort` were also checked against
Claude Code 2.1.325's bundled `/workflow-authoring` reference. This verifies the
API, not model entitlement or successful live execution of this adapter.
