# Native role models

Every worker uses the host's configured subagent default unless the user has
typed a model request for that role in this run. Omit native `model` and `effort`
arguments by default. Do not copy the parent model, select from a catalog, or
reuse another run's choices. This applies to implementation, review, fixing and
delivery on every host, not just Claude. It takes precedence over automatic
selection guidance in the shared review instructions.

## Role requirements

Python performs bookkeeping without a `development-control` model. That name
remains readable in historical observations, but is never dispatched.
Do not use a top-tier model as a development worker. At most, propose a separate
advisory consultation for a specific unresolved need, with the user's explicit
authorization. Advisory advice is not implementation, review acceptance or
permission to use that model for other workers. A disallowed model is not an
advisory exception. The plugin does not maintain a model ranking.

Never choose effort because a role seems difficult. A request for a model does
not request high effort. Set effort only when the user explicitly asks for that
effort; otherwise leave the host's native resolution intact.

Usually no model question is needed. If one is necessary, first read supported
host evidence for the configured subagent default and name it as the first,
recommended choice. Claude can resolve it through subagent definitions and
`CLAUDE_CODE_SUBAGENT_MODEL`; Copilot has `/subagents` and `subagents.agents`.
Use current host documentation and the relevant agent type, not another host's
settings. If the effective name is unavailable, retain configured defaults and
disclose the uncertainty rather than guessing or presenting an upgrade menu.
Ask about models separately from permissions. Do not preselect effort, repeat
tool-description quality claims, or assert cost differences without documented
evidence. A generated package label selected from a menu is not a user-typed
request naming a model for a role.

There is no token or cost gate. Tokens are not comparable costs across hosts
and models; unavailable usage stays unavailable.

## Overrides and launch map

The optional `configuration.execution.models` is a sparse map keyed by the role
names above (including `audit-initial` and `audit-final`). Each entry has exactly:

```json
{"model": "NATIVE_MODEL_ID", "effort": null, "fallback": "fail"}
```

`model: null` and `effort: null` explicitly request the corresponding configured
native default. No role map is required for an ordinary run.
Model IDs are host-specific strings. Verify native support;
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
{"reviewer_model": "REVIEW_MODEL_ID", "fallback": "fail"}
```

These are normalized by the shared parser. Lead maps to `review-owner` and
`adjudicator`; reviewer and validator map to their matching roles. Preserve
normalized choices and provenance when the owner prepares/resumes review packets.
Explicit review model/effort values override the manifest's role entry, which
overrides an explicitly requested launch choice. An explicit review model with no
effort uses that model's native effort default, not an unrelated model's tuning.
`model_selection: configured` keeps unspecified review roles configured.

Every non-null override also requires `configuration.execution.model_requests`:

```json
{
  "store": "/private/development-run",
  "roles": {
    "implement": {
      "model": "NATIVE_MODEL_ID",
      "effort": null,
      "instruction": "Use NATIVE_MODEL_ID for implement in this run."
    }
  }
}
```

Retain the actual user instruction, not a generated justification. The request
must match each selected value exactly and name its intended role. `store` binds
it to the intended absolute run directory, which must be known before approval.
Python checks structure, matching values and run scope; the supplied instruction
is not authenticated native provenance. Do not invent it. Lead review overrides
need requests for both `review-owner` and `adjudicator`.

`validate --root PROJECT --store STORE` checks restrictions and request scope.
`init`, `next`, `replan` and `prepare` also check before reserving work.
Requests cannot move to a replacement run. Propose that run with no overrides,
or obtain a fresh typed request; never merely rewrite the old request's store.
When a run is stopped or abandoned, later direct agents use configured defaults.
Run approval never authorizes outside agents or advisory calls.

For explicitly requested launch choices, an optional private JSON map can be
passed to `development_handoff.py prepare --models-file FILE`. It needs entries
of the shape above for every active role:
`preflight`, `prepare`, `implement`, `review-owner`,
`reviewer`, `adjudicator`, `validator`, `fixer`, `commit`, `draft`,
`audit-initial`, `audit-final`, `evidence`, `ready`, `publish`, `verify`,
`refresh`, `draft-status`, `audit-incomplete`.
Populate it only from approved typed requests, leaving other values null.
A null legacy `development-control` entry is accepted but unused.
`publish` reconciles accepted corrections with the existing draft, `verify`
executes exact-head task/PR checks, `refresh` performs narrowly authorized child
restacking, and the two incomplete-reporting roles preserve unaccepted outcomes.
Reporting never grants acceptance authority.
The Python helper reads this file directly and embeds native choices in generated
jobs. Incomplete supplied maps are rejected before reservation. With no file,
preparation uses configured defaults without a question or a required flag.
`--configured-models` remains an optional explicit spelling of this default;
it does not erase an approved manifest override.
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

`autonomous-development-model-selection` now ships disabled. Enabling that
legacy switch does not authorize unrequested overrides under the independent
`autonomous-development-model-policy` safeguard. Development review roles do not
automatically select models, regardless of standalone review settings.
Never rewrite host settings to force a default.

Plugin settings have a separate `development_models` object, outside the
boolean `features` map:

```json
{"development_models": {"disallowed": ["fable"], "advisory_only": []}}
```

Use model IDs or family names. Matching is case-insensitive at identifier
boundaries: `fable` includes `claude-fable-5-2`, not `fablet`. No wildcards are
accepted. `advisory_only` identifies models that must not be development workers;
it is not a permission to consult them. Lists follow global, embedded project
and project-file precedence, then union restrictions across hosts.
The shipped disallowed family is `fable`. Names hidden behind native aliases or
an unexposed configured default cannot be classified mechanically; inspect
supported host settings before launch and retain native observations.

With the safeguard enabled, Python rejects restricted or unrequested values in
the manifest, normalized review options and any supplied model file before
reservation, even when another layer would override the bad value.
Correct a rejected launch map or omit it and prepare again; this spends no
assignment. Correct a rejected proposal before approval. Existing approved
inputs stay immutable. Disabling this safeguard removes these policy checks,
not native capability validation or unrelated rules.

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

`status` and plain-language progress include selected model and effort for
every worker role. A null selection means host configured defaults, not a
known model name. Separately listed observed models name what native evidence
has exposed during this run, not the resolution of a future worker.
Keep these details with Done / In progress / Still to do, without relaying
monitor events or posting a separate message for each model observation.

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
