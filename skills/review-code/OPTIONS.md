# Review options

Normal invocation starts with defaults, without a configuration question.
There is no `--non-interactive` flag. `--help` displays options, defaults, and
examples without inspecting a target or launching a review.

Use `/ioncache-ai-tools:review-code` in Claude Code or Copilot CLI, and
`$ioncache-ai-tools:review-code` in Codex. The same review options work with
`review-validate-fix-loop`; they affect reviewing and validation, not fixing.
The posting options are review-code only; the loop rejects them.

| Option | Default and meaning |
| --- | --- |
| `[target ...]` | Active PR, otherwise branch and local changes under SKILL.md's baseline rules. Explicit scope takes precedence. |
| `--model-selection auto\|configured` | `auto`: attempt suitable role selection when the host permits it. `configured` leaves unspecified roles on host defaults. Neither setting replaces explicit role choices. |
| `--model MODEL` | Model for every role. A role-specific model flag overrides it. Omitted: selection policy. Explicit values default `--fallback` to `fail`, like role flags. |
| `--lead-model MODEL` | Coordinator and separately launched adjudicator. Omitted: `--model`, then selection policy. |
| `--reviewer-model MODEL` | Default for correctness, each standards pass, and the separate integration specialist. Omitted: `--model`, then selection policy. |
| `--validator-model MODEL` | Independent caller validation. Omitted: `--model`, then selection policy. |
| `--effort LEVEL` | Effort for every role. Omitted: host/model default at `full` depth, `medium` at `core`. A role-specific effort flag overrides it. Explicit values must be supported by the native host and selected model. |
| `--lead-effort LEVEL`, `--reviewer-effort LEVEL`, `--validator-effort LEVEL` | Role-specific effort; overrides `--effort`. Omitted: `--effort`, then the depth default, then the host/model default. |
| `--depth full\|core\|solo` | `full` (default) runs every enabled category and project category. `core` runs only correctness, integration, security and test-coverage, each as its own isolated specialist with its own report adjudicator, plus the merge adjudicator. `solo` runs one combined `solo` reviewer (correctness, security and integration lenses, reading changed files and direct callers) with one report adjudicator and the merge adjudicator. `core` and `solo` skip project-specific (`project:*`) categories, default effort to `medium`, and are review-code only: `review-validate-fix-loop` rejects them. |
| `--fallback configured\|fail` | Launch-failure recovery only. Omitted: `fail` for a role with an explicit model or effort, `configured` otherwise. `configured` authorizes one retry with that role's configured model and effort. It does not choose the initial model. |
| `--strategy auto\|sweep-first\|specialists` | `auto`: deterministically use `specialists`. `sweep-first` runs correctness first without changing the remaining required single-purpose assignments. |
| `--checks source\|targeted` | Default `source`: source and documentation inspection, no tests/probes; generally faster and lower cost. Explicit `targeted`: bounded claim-directed checks in isolated copies with suitable existing dependencies, never routine suites or automatic installs. Neither grants external access or overrides narrower caller limits. |
| `--run-details` | Off. Add per-agent durations, a timeline and recorded waits to the final report. The compact runtime summary is always shown; observations are retained in either display mode. |
| `--post-comments` | Review-code only. Off by default. After the review, publish reportable findings as one `COMMENT` review on the reviewed PR under [POSTING.md](POSTING.md). Without it, a review of a PR target still stages what posting needs (`stage_posting: true`) and publishes nothing; the user can post later. |
| `--post-sensitive none\|private\|all` | Review-code only, with posting. Applies to findings the adjudicator marks sensitive (exploitable weaknesses or personal-data exposure). Default `private`: post them on private or internal repositories; on public ones, post only those the change introduces and withhold pre-existing ones. `none` never posts them; `all` always does. |
| `--help` | Show help only. |

Model and effort values are opaque native identifiers, not a plugin-maintained
catalog. There is no `--main-model`: the lead is a review agent, not the existing
host conversation. Changing the conversation model uses the host's own controls.
Do not rewrite host settings, agent definitions, or plugin configuration for a run.

### Initial selection versus launch recovery

With effective `auto`, an unspecified role model requests evidence-backed
selection, not configured defaults. Initial use of defaults requires an evidenced
host restriction or a bounded lookup that cannot justify a suitable choice,
under [ORCHESTRATION.md#runtime-model-selection](ORCHESTRATION.md#runtime-model-selection).
Explicit `configured` mode or the selection opt-out is a separate choice.
Do not treat missing model flags, convenience or an unperformed lookup as
evidence that automatic selection is unavailable.

`--fallback` applies to a rejected or unsupported native launch choice, not
that initial selection decision. Preserve the initial selection and rejection
when recording a retry. Disclose the actual execution mode and its reason
before the affected launch under
[ORCHESTRATION.md#selection-record-and-disclosure](ORCHESTRATION.md#selection-record-and-disclosure).
Neither using defaults initially nor retrying with them counts as successful
automatic model selection.

Examples use placeholders, not recommendations or verified available models:

```text
/ioncache-ai-tools:review-code
/ioncache-ai-tools:review-code --help
/ioncache-ai-tools:review-code this PR --model-selection configured
/ioncache-ai-tools:review-code this PR --post-comments
/ioncache-ai-tools:review-code this PR --checks targeted
/ioncache-ai-tools:review-code this PR --model MODEL_ID
/ioncache-ai-tools:review-code this PR --model MODEL_ID --lead-model LEAD_ID
/ioncache-ai-tools:review-code this PR --lead-model LEAD_ID --reviewer-model REVIEW_ID
/ioncache-ai-tools:review-code src --reviewer-model REVIEW_ID --reviewer-effort LEVEL --fallback configured
$ioncache-ai-tools:review-code --help
```

Claude Code's `argument-hint` advertises arguments in autocomplete; it does not
implement parsing or a settings form. Other hosts may ignore it. Do not promise
a portable option picker. Help is the portable discovery path.

## Depth and effort

`--depth core` and `--depth solo` are explicit user choices, never selected by
change size or any other heuristic. Code turns it into user-provenance exclusions for every shipped
category outside the profile in [categories.json](categories.json) and for
`project:*` categories, so the frozen plan, packets and report all show what did
not run. Project instructions that map onto a kept shipped category still join
that category's packet. Keep per-report adjudication, assembly and the native
runner: depth changes the roster, not the topology. `solo` is the one deliberate
exception to single-purpose workers: its `solo` category (a catalog entry tied to
that depth, [categories/solo.md](categories/solo.md)) is a bounded combined pass,
not three merged standards, and it never runs at another depth. A `core` or
`solo` result is not complete coverage and cannot establish acceptance in a
review/fix loop.

Model resolves per role as role flag, then `--model`, then the selection policy;
both flags are explicit choices (default `--fallback fail`). The helper records
each role's source in `model_sources` (`role`, `model` or `null`); saved options
keep the `--model` value and role-flag models separately, so a resumed run
re-applies `--model` to roles without their own flag.

Effort resolves per role as role flag, then `--effort`, then the depth default,
then the host/model default. Only the first two are explicit choices (default
`--fallback fail`); a depth default keeps `--fallback configured`. The helper
records each role's source in `effort_sources` (`role`, `effort`, `depth-default` or
`null`); saved options keep explicit values only, so resuming never turns a
depth default into an explicit choice. Hosts take effort differently (Claude
`--effort`, Copilot `--reasoning-effort`, Codex `-c model_reasoning_effort`) and
accept model-dependent values; the runner passes the value through and the host
validates it. A rejected depth-default effort is not retried automatically; set
`--effort` or a role flag to a supported level.

## Normalize once, forward without reinterpretation

SETUP.md's normal standalone entry calls this normalizer before source
inspection or writes; pass original arguments to that entry without running a
second normalization step. For help, pinned callers, resolved conversational
choices or direct packet preparation, resolve
[../../scripts/review_options.py](../../scripts/review_options.py)
relative to the installed skill and run it from the consuming project:

```sh
python3 -B "/absolute/plugin/scripts/review_options.py" review-code --help
python3 -B "/absolute/plugin/scripts/review_options.py" review-code "this PR" --model-selection auto
```

Pass the actual invocation arguments as separate, safely quoted arguments,
not shell code. Never `eval` invocation text. For a loop use
`review-validate-fix-loop` as the helper's skill argument. The helper owns flag
definitions, defaults, validation, and normalized output; do not maintain a
second parser in prompts. It rejects unknown, abbreviated, duplicate, empty,
and conflicting arguments. On an argument error, show the diagnostic and help;
correct the invocation when intent is unambiguous, otherwise leave the review
unstarted. Errors do not fence other authorized work.

For `--help`, show the helper output and relevant examples above, then stop.
Do not prepare context, inspect Git, create a ledger, or research or launch models. For ordinary
invocation, preserve the JSON output as `review_options` in the request. Forward
its `roles`, requested and effective selection policy, fallback, strategy, and
`specified` and `option_sources` fields intact. Do not turn a configured default
into an explicit user model selection.
Use `effective_strategy` for scheduling while retaining `strategy` as requested.
The helper resolves `auto` to `specialists`; the orchestrator does not decide
whether a review is small enough to run inline or combine purposes.

If there are conversational role choices or saved options, the caller first
writes a private context JSON file outside the reviewed tree. Resolve conflicts
between explicit current user instructions before creating it. Its `choices`
map uses option names with underscores and a value/source pair:

```json
{
  "choices": {
    "reviewer_model": {
      "value": "MODEL_ID",
      "source": "Explicit user role choice in the current request"
    }
  }
}
```

Pass it as a helper control before the skill name, not as a user-facing skill
flag. The same invocation arguments still follow the skill name:

```sh
python3 -B "/absolute/plugin/scripts/review_options.py" \
  --context "/absolute/private/review-context.json" review-code "this PR"
```

For resume, include `saved` containing the prior normalized `review_options`
recovered from the checked ledger, or explicit `null` when an older run has no
recorded choices. Do not copy a selection record's automatically chosen model
into requested options. The helper merges saved choices, resolved conversational
choices, then explicit invocation flags, in that order. It validates them with
the same flag definitions and recomputes all role fallbacks and effective
selection against fresh configuration. Do not merge these fields in prose.
Explicit conversational models and efforts default to `fail`, just like flags.
Flags take precedence over general role preferences, not unresolved contradictory
current instructions.

The helper reads effective plugin settings without synchronizing or writing
them. Run it from the same project `cwd` the host supplies to hooks, not an
inferred Git root. A package launched as the project inside a monorepo can have
its own overrides. `review-auto-model-selection: false` changes unspecified roles to
configured defaults while retaining explicit choices. A disabled skill remains
disabled independently. `configuration.review_features` contains the current
independent `review-<category>` controls used by packet preparation. Writing
`skill:*` controls do not disable those categories.
`configuration.post_comments_enabled` reflects the separate `review-post-comments`
setting. When it is false, requested posting is recorded as a limitation,
`effective_post_comments` and `stage_posting` are false, and the review still runs.
`stage_posting` is true when posting is enabled and either `--post-comments` was
given or the target is a PR. It only prepares posting context; `effective_post_comments`
alone decides whether the review publishes after it finishes.
`configuration.incremental_adjudication_enabled` reflects
`review-incremental-adjudication` (default enabled). Disabling it retains one
aggregate adjudicator after discovery, not weaker evidence or coverage.
`review-targeted-checks` (default enabled) permits explicitly requested executable
review checks; enabling it does not change the `source` default.
When disabled, `effective_checks` is `source` even if `--checks targeted` was
requested. These are not category switches. Freeze topology and effective
checks for the phase; changed policy needs a new phase without refunded work.
An expressly required but unavailable check remains a verification gap.
Source mode does not reduce category coverage or waive source evidence. It avoids
the extra execution and interpretation work of targeted probes; savings vary by
review. Saved explicit check choices survive resume; missing choices use `source`.
`configuration.timing_enabled` reflects the independent `review-timing`
setting. It is not a category switch. Disabled or unavailable timing still
produces an explicit unavailable total, never a review-completion gate.
Follow [TIMING.md](TIMING.md); `run_details` changes presentation, not launches
or scope, and does not require new review passes. Older saved options default it to false.
Posting fields are a caller action, not review choices: they are not forwarded
to review phases. Context `choices` may record an explicit conversational request
as `post_comments` (JSON boolean) or `post_sensitive`, with its source. There is no category-selection
prompt or automatic exclusion option.
Configuration failure reports unavailability; continue
authorized work without applying this skill, rather than inventing permission.
If the helper is unavailable, report that limitation. Help can be read here;
do not silently ignore supplied flags or claim they were validated.

The helper's output establishes option and configuration state only. It does
not establish model access, suitability, or host permission. Apply
[ORCHESTRATION.md#runtime-model-selection](ORCHESTRATION.md#runtime-model-selection)
before native launches. Automatic selection is best effort, not a reason to ask
for a setup decision or block when configured defaults can satisfy the role.
That recovery still requires an evidenced reason and pre-launch disclosure;
do not silently reinterpret effective `auto` as `configured`.

An explicit role model or effort requires execution of that role rather than
silently treating it as an unused hint. Execute the complete single-purpose
assignment roster regardless of change size or strategy. A requested
validator may check the final handback even when there are no candidates.
Do not change the parent model to emulate an inline override. If the host
cannot honor an explicit choice, follow its role's fallback and report the
limitation; do not quietly run inline instead.

## Review/fix forwarding and resume

The loop also accepts `--max-loops N` and `--max-fix-cycles N`, both positive
integers defaulting to 3, or `--resume LEDGER`. Resume reuses the saved target
and limits and rejects new target or limit arguments.

Retain normalized options in the initial review request and in existing ledger
reason/evidence fields, not new event fields. Forward the same review choices
to full reviews, focused review-fixes, and independent caller validation.
Model options do not authorize changing the fixing agent or increasing limits.

On resume, recover saved review options from the ledger and pass them in the
helper context above. The helper overlays only explicit choices and invocation
fields, not default-valued omissions. Preserve its recomputed request in the
next event's reason/evidence. Resume output leaves limits unset; use the ledger's
original limits, never new parser defaults.
For older runs without recorded options, use current defaults and disclose
that prior choices could not be recovered; do not invent them.
Re-read plugin settings and host authority and discard stale availability
observations. Saved choices are request evidence, not permission to override
current host restrictions. This changes neither scope nor consumed allowances.
The helper recomputes `effective_strategy` on resume, including for older saved
requests. Do not resume a bundled worker or an inline-review plan: rebuild
those assignments with fresh single-purpose contexts under the same run limits.
