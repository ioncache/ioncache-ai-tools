# Configuration

Installation and basic usage: [../README.md](../README.md).

[../config/defaults.json](../config/defaults.json) is the complete catalog of
active guards, services, and skills. Entries ship as `true` except
`response-validation` and `autonomous-development-model-selection`, which ship
as `false` to avoid unsolicited model usage or worker upgrades.

## Native Claude settings pane

In Claude Code with mods enabled, `/ioncache-ai-tools:ioncache-ai-tools-settings` opens an
interactive pane when available, or prints the grouped listing otherwise.
It groups the complete catalog under the same headings and typed names
as the CLI. Select Project or Global, then select a setting to enable or disable
it. Each toggle saves immediately across all three hosts, using the existing
settings helper and its readback verification. Opening, switching scopes, and
refreshing do not write settings.

The pane keeps its plugin heading, scope controls, status and navigation inside
the pane while only the settings list scrolls. The selected scope is highlighted
and bracketed. The footer shows the visible setting range and total, and reports
reads, successful saves and errors. A scrollbar marks the list's position.
Names, checkboxes and enabled/disabled states use shared columns. States are
green or red and retain `[x]` or `[ ]` and text labels without relying on colour.
Long names wrap within the name column rather than pushing their state below it.

The pane requests 24 rows above the prompt, or a sidebar wide enough for the
longest setting and its state, with a minimum requested width of 64 columns.
Claude decides placement and available space. Its terminal sidebar is capped at
45% of the terminal width, and a previously user-resized pane takes precedence.
Within those limits, the layout adapts to the actual space. Taller panes show a
shortened project path; use `--list` to see it in full. Panes smaller than 30
columns or five rows show Close and guidance to enlarge them or use `--list`.

Tab moves between visible controls, Enter activates one, Page Up/Down and the
mouse wheel scroll, and Home/End reach the first or last settings. Prev/Next
provide clickable page controls. Esc closes the pane.
Global mode shows the effective project value wherever an
override differs. Refresh reloads external changes. During an operation,
setting controls are unavailable. A failed save clears stale controls and shows
the error; Refresh inspects any partial update before another toggle.

`/ioncache-ai-tools:ioncache-ai-tools-settings --list` always prints the grouped listing.
Arguments such as
`/ioncache-ai-tools:ioncache-ai-tools-settings --global --hook:docs-cache=disabled` run the existing CLI
operation without opening the pane. Arguments are parsed as data, never
executed by a shell. Native commands and controls do not call a model.
This pane is separate from Claude's built-in `/config`; there is no second
settings store to reconcile.
The mod handles the existing namespaced skill command rather than registering
another command. Without mods, the same invocation runs the skill's text
interface. No unnamespaced alias is registered.

`hook:plugin-settings-ui` (JSON key `plugin-settings-ui`) controls the pane
independently of `skill:ioncache-ai-tools-settings`. Disable either without disabling the
other. A disabled pane can be re-enabled with:

```text
/ioncache-ai-tools:ioncache-ai-tools-settings --hook:plugin-settings-ui=enabled
```

When the pane is disabled or cannot be displayed, the command automatically
prints the listing. If the backend also fails, it reports the error and the
explicit `--list` recovery command without blocking the session.
The standalone helper remains usable with both UI and skill disabled.

Copilot and Codex use the settings skill below. This plugin does not yet ship
a native pane for either host. The shared helper's `--json` output
provides the complete grouped view, scope, effective states, and verified saved
paths for native callers without duplicating the catalog or persistence rules.

## Settings command

Every supported skill argument, its default, and its effect:
[skill-arguments.md#ioncache-ai-tools-settings](skill-arguments.md#ioncache-ai-tools-settings).

Invoke `/ioncache-ai-tools:ioncache-ai-tools-settings` in Claude or Copilot, or
`$ioncache-ai-tools:ioncache-ai-tools-settings` in Codex. With no arguments it opens the
Claude pane where available; otherwise it lists every shipped setting and its
effective `enabled` or `disabled` state in separate groups. `--list` requests
the listing on every host. Opening or listing does not write settings or lock
files.

The command description advertises flags alongside the interactive mode.
Claude's autocomplete also shows an argument hint for `--list`, `--help`,
`--global`, `--project PATH`, and `--<setting>=enabled|disabled`.

```text
/ioncache-ai-tools:ioncache-ai-tools-settings --hook:answer-questions=disabled
/ioncache-ai-tools:ioncache-ai-tools-settings --hook:answer-questions=enabled
/ioncache-ai-tools:ioncache-ai-tools-settings --skill:review-code=disabled --hook:docs-cache=disabled
/ioncache-ai-tools:ioncache-ai-tools-settings --instruction:documentation-first=enabled
/ioncache-ai-tools:ioncache-ai-tools-settings --autonomous-development:audit=disabled
/ioncache-ai-tools:ioncache-ai-tools-settings --global --review:comments=enabled
```

| Group | CLI names | Controls |
| --- | --- | --- |
| Hooks | `hook:<name>` | Automatic checks and services, including guards and documentation caching |
| Instructions | `instruction:<name>` | Guidance only, without a tool denial |
| Autonomous development | `autonomous-development:<setting>` | Execution and related workflow features |
| Reviews | `review:<setting>` | Review categories and related workflow features |
| Skills | `skill:<name>` | Whether a skill can be invoked or applied |

Use exact names from the listing, including their prefixes.
Values are `enabled` or `disabled`, not JSON booleans. Multiple setting flags
are accepted; if repeated, the last value wins. Unknown IDs or values fail
before settings writes. `--help` lists the accepted options.

CLI names map to the existing JSON feature IDs documented below. For example,
`hook:answer-questions` updates `answer-questions`, `instruction:documentation-first`
updates `documentation-first`, and `autonomous-development:audit` updates
`autonomous-development-audit`. Skill IDs already have their `skill:` prefix.
The CLI does not accept unprefixed storage IDs.

`autonomous-development:execution` maps to `autonomous-development`; it controls
execution rather than skill availability. The separate invocation guard belongs
in Hooks as `hook:autonomous-development:explicit-only`, because it enforces a
tool denial rather than merely instructing the assistant.

The current directory is the default project. `--project /absolute/project`
selects another existing directory. Changes update all three hosts' project
files; they stay sparse and leave global files untouched.
If any project destination resolves to a global settings file, the command
refuses the update before writing. Choose a distinct `--project` directory,
or use `--global` if you intend to change global settings. Read-only listing
remains available.
`--global` instead updates all three global files, preserving both embedded
and file-based project overrides. Its listing shows global and effective
project states separately. A project override can still win after a global
change; the command reports that difference rather than removing the override.
Global changes do not affect existing project overrides in other projects.

The helper uses the shared configuration resolver and locked, atomic file
writes. It re-reads each target under its lock, preserving unrelated settings
and intentional symlinks. It validates existing settings before updates and
checks each target's requested stored values afterward. The three files are
not one transaction. Verification and both displayed state columns use the
same readback observations. A failed write, failed readback, or mismatched stored
value makes the command exit nonzero and report that the update may be partial.
Inspect the listing and correct the reported problem before retrying. Malformed
preferences are never replaced with defaults.

`skill:ioncache-ai-tools-settings` controls the skill itself. The standalone helper remains
available for explicitly requested settings management when the skill is off:

```sh
python3 "/absolute/plugin root/hooks/scripts/plugin_settings.py" --skill:ioncache-ai-tools-settings=enabled
```

Resolve that path from the installed plugin, and run it from the target project
or supply `--project`. No reinstall is needed for settings changes.

Existing `skill:plugin-settings` preferences migrate to
`skill:ioncache-ai-tools-settings` during configuration synchronization, including
global, embedded project, and project-file overrides. If both keys exist in the
same layer, the new key takes precedence. Read-only listing resolves the old key
without rewriting files. The old skill command is not retained as an alias.

## Settings files and precedence

| Host | Global settings | Project settings |
| --- | --- | --- |
| Claude Code | `~/.claude/ioncache-ai-tools.local.json` | `.claude/ioncache-ai-tools.local.json` |
| Copilot CLI | `~/.copilot/ioncache-ai-tools.local.json` | `.github/copilot/ioncache-ai-tools.local.json` |
| Codex | `~/.codex/ioncache-ai-tools.local.json` | `.codex/ioncache-ai-tools.local.json` |

`COPILOT_HOME` and `CODEX_HOME` override their respective global directories.
Global files contain the full catalog. Project files stay sparse so they
inherit global changes.

Within each host, precedence is shipped defaults, global values, embedded
project values in the global file's `projects` map, then the project file.
A feature disabled by any host's effective settings is disabled across all
three hosts.

Embedded project paths are matched by their resolved absolute paths, including
symlinks and `..` segments. Hooks, the settings commands and planning lookups
use the same matching rule without rewriting stored path spellings. If multiple
entries resolve to the same project, `false` wins for conflicting embedded
values. The project file still takes precedence over those embedded values.
An embedded entry whose path cannot be resolved is reported and skipped without
disabling other projects' settings or guards. Failure to resolve the current
project, or to read or validate configuration, still follows the configuration
error handling described below.

For example, disable the broad-process-termination guard globally:

```json
{ "features": { "no_broad_process_kill": false } }
```

Re-enable that guard for one project by setting the same key to `true` in its
project settings. While enabled, use an exact positive PID for an owned or
explicitly assigned process instead of a name or process-group target.

Ignore project-local settings and their generated
`.ioncache-ai-tools.local.json.lock` files in consuming repositories. Lock files
remain after synchronization finishes.

## Feature IDs

| ID | Controls |
| --- | --- |
| `answer-questions` | Question guidance and the answer-only guard for verified root-user prompts, including Copilot's native message-evidence check |
| `answer-questions-research` | Allow fresh local Claude research delegation during question turns and block recognized mutations within those launch-bound assignments; requires `answer-questions` |
| `answer-questions-warning-deduplication` | Suppress repeated Copilot question-check warnings until a conclusive root check; disabling this shows every failure without disabling the guard |
| `autonomous-development-explicit-only` | Reject assistant skill-tool calls to autonomous development; direct human invocation and ordinary work remain available |
| `autonomous-development-follow-ups` | Automatic follow-up issue creation by authorized development PR publishers; separate from run approval, audit publication and reporting |
| `autonomous-development-incremental-planning` | Incremental delivery planning guidance in autonomous-development Prepare; when disabled, Prepare keeps its baseline planning step |
| `autonomous-development-native-stacks` | Guarded native GitHub REST stack registration by authorized PR publishers; disabled preserves the ordinary dependent-PR chain without removing existing membership |
| `block_raw_worktree_add` | Worktree creation outside the setup helper |
| `context-handoff` | Claude-only task-focused native compaction; preserves native continuation without tool denials |
| `context-handoff-evidence` | Renders selected handoff evidence; disabling it leaves manual handoff and native compaction unchanged |
| `prompt-output-renderer` | Render one prompt Markdown envelope; use native Claude transcript delivery when supported and preserve the manual fallback |
| `docs-cache` | Documentation cache, distillation, and diagnostics |
| `documentation-first` | Documentation-first startup guidance |
| `engineering-judgment` | Startup engineering policy and skill guidance |
| `fix_emdash` | Em-dashes in edits and shell input |
| `no_broad_process_kill` | Name-based and process-group termination commands |
| `no-manual-lockfile-edit` | Lockfile edits through file tools |
| `no_manual_lockfile_edit_bash` | Lockfile edits through shell commands |
| `plugin-settings-ui` | Native Claude settings pane; the CLI helper and settings skill remain independent |
| `response-validation` | Opt-in Claude-only pre-delivery response validation and rewriting, including supported agent-message payloads; adds small-model usage and latency |
| `review-auto-model-selection` | Automatic model choice for unspecified review roles; explicit choices still obey host restrictions |
| `review-incremental-adjudication` | Assess reports as they arrive, then merge; disabling it retains aggregate adjudication without reducing coverage |
| `review-report-assembly` | Assemble incremental review reports from explicit judge decisions; disabling retains full-assessment merge output without changing review coverage |
| `review-canonical-output` | Render complete standalone startup and final reports from frozen records and display retained final reports directly in Claude Code 2.1.334+; independent of live progress, disabling retains direct reporting without changing findings, timing collection or review coverage |
| `review-partial-consolidation` | Consolidate settled findings despite assessed coverage gaps, retaining an incomplete, non-postable outcome; disabling requires complete assessed coverage before assembly |
| `review-targeted-checks` | Permit explicit `--checks targeted` for bounded claim-directed checks in isolated copies; reviews still default to `source`. Disabling it selects source-only review even when targeted checks are requested |
| `review-timing` | Collect review timing evidence and render runtime statistics; disabling it leaves an explicit unavailable total without affecting the review |
| `review-run-log` | Keep code-owned private lifecycle records and finalized timing evidence; disabling optional logging does not permit rediscovery or premature timing |
| `review-setup` | Compose standalone source inventory, private storage, packet preparation and reservations in code; disabling it retains the direct helper protocols without adding a setup agent |
| `review-source-languages` | Derive supported source-language facts during standalone review setup; disabling retains source-backed caller decisions and the same category policy |
| `review-handback-import` | Import retained review/fix handoffs and explicit owner judgments into the ledger; disabling retains the documented manual event mapping |
| `review-pr-source` | Prepare pinned PR objects and tracked source in private storage without checkout, branch switches or caller-worktree changes |
| `review-input-reuse` | Reuse immutable inputs for matching ordinary review invocations when durable records are enabled; disabling prepares separate input definitions without changing review coverage or execution routing |
| `review-dispatch` | Compose native-event collection, report checks, independent-assessment packets, binding and assembly in code; disabling it retains direct handoffs and never changes native dispatch authority |
| `review-runner` | Execute a frozen standalone manifest through fresh native CLI sessions with code-owned scheduling, terminal collection and reporting; disabling retains direct native dispatch |
| `review-live-progress` | Show start time, total elapsed time, per-role completion and each running worker's time in a live band above Claude's prompt, including background runs, and leave a final summary row when the review ends; stderr retains the same details as plain multi-line text on changes and 30-second heartbeats on every host; disabling retains read-only inspection, execution and canonical reporting |
| `review-claude-auto-permissions` | Use Claude's native auto-mode classifier for new runner jobs instead of predicting shell commands; scoped record-helper approvals remain available after Manual fallback, disabling selects `dontAsk`, and retained jobs keep their stored mode |
| `review-native-report-correction` | Repair invalid drafts within the original native session, using Claude streaming input or enabled native continuation on Copilot/Codex; format repair shares a two-turn bound with continuation and never waives collection checks |
| `review-native-continuation` | Continue unfinished work or resume interrupted Claude, Copilot and Codex processes in the observed original session, never a replacement reviewer; cancellation and unconfirmed shutdown do not resume |
| `review-coverage-recovery` | Finish bounded source gaps in the original standalone reviewer session and independently assess the continuation; controller-owned development supplements retain their existing contract |
| `review-contaminated-category-recovery` | In an open generated development review, allow one adjudicator-confirmed full-category replacement from the unchanged frozen phase; requires coverage recovery and independent replacement assessment, preserving original findings and consumed allowances |
| `review-comparison` | Retain private discovery and classification snapshots and compare explicitly matched issues without changing review decisions or launching models |
| `review-assessment-decisions` | Let report adjudicators supply explicit judgments and corrections while code carries unchanged candidate data; disabling retains full assessment output, not weaker assessment |
| `review-work-progress` | Persist each category reviewer's private read ranges, candidates and continuation notes across compaction; disabling it retains the same coverage and no-rerun requirements |
| `review-source-batches` | Batch bounded source reads and checkpoint updates, including private pages for separate parallel native reads; requires work progress. Disabling retains native reads and the same coverage requirements, not automatic read credit |
| `review-claim-sources` | Require source accounting for candidates and rejected hypotheses before reviewer completion; disabling it removes the structured accounting requirement, not necessary supporting reads or independent assessment |
| `review-worker-isolation` | Deny agent messaging/control tools for workers bound to an explicit native review launch; binding errors report unavailability without restricting unrelated agents |
| `review-research-cache` | Reuse exact native documentation-fetch results within a private review run and coordinate concurrent misses, independently of the global docs cache |
| `review-post-comments` | Publishing review-code findings to the PR, with `--post-comments` or later on request, and the posting preparation of PR reviews; when disabled the review still runs and reports that posting was off |
| `review-pr-feedback` | Collect complete PR feedback and render assessments for `verify-unresolved-pr-comments`; disabling retains read-only GraphQL triage and never enables posting |
| `review-scoped-comment-operations` | Preview, apply and verify explicitly authorized human-driven PR comment operations; disabling retains the skill's documented GitHub procedures without enabling submission |
| `review-publication-recovery` | Retry uncertain or transient publication once, checking the run marker before posting again and preserving disclosure approval, prior-thread matching and pinned source |
| `review-known-issues` | Named unresolved-finding sections in review reports, development final reports and PR drafts; disabling display retains the inventory and does not disable separately authorized tickets |
| `review-records` | Shared durable review reports and observed harness/model metadata; disabling it retains private scratch handoff and does not disable reviews, ledgers or posting |
| `review-triage-ledger` | Durable discovery rounds and generated stopping decisions for new review-triage-loop runs; disabling it keeps the legacy Markdown protocol available and does not strand existing JSON runs |
| `pr-description-preservation` | Template discovery and scoped PR description edits with freshness and read-back checks; disabling it keeps the manual writing workflow available |
| `npm-review-inventory` | Pinned npm resolution inventory and package checkpoints for dependency review; disabling it leaves the manual dependency-review workflow available |
| `npm-review-artifacts` | Verified inert npm artifact copies and supported release evidence; disabling it leaves manual inspection and release-source research available |
| `npm-review-paired-checks` | Authorized isolated npm comparison checks and completeness reporting; disabling it leaves the manual check/report workflow available |
| `review-<category>` | Independent coverage for a shipped review category; all enabled by default |
| `scope-exactly-what-asked` | Scope guidance, without stored permission or request-freshness checks |
| `skill:<name>` | A shipped skill, such as `skill:review-code` |
| `writer-quality-guidance` | Shared writing standards, context reconciliation and diff self-check guidance for autonomous implementers and both workflows' fixers |

Scope settings control instructions, not permission gates. Disabling
`answer-questions` removes the question contract and releases question-turn
and delegated-research denials at the next tool call. Disabling only
`answer-questions-research` restores the root's worker-launch denial and
stops checking existing research assignments. Neither opt-out disables
independent action checks. The plugin stores no task approvals or shared
root/child authorization state.

Skill opt-outs block explicit skill-tool loads and instruct the assistant not
to apply the skill automatically or through slash commands. They do not remove
skills from the host's discovery menu. Instruction-based activation remains
subject to host behavior.
When a skill is disabled, continue with other available tools. The worktree
guard supplies its setup helper's path, so recovery does not depend on loading
the `create-worktree` skill.

`skill:review` controls the Copilot-only explicit alternate code-review entry.
Disabling `skill:review-code` also disables that entry without changing its
stored preference. Disabling only `skill:review` leaves `review-code` enabled.
Native host skill-disable settings address the two names independently.

Autonomous development is separately user-invoked only. Its native metadata
sets `disable-model-invocation: true` and `user-invocable: true` for Claude and
Copilot, plus `policy.allow_implicit_invocation: false` in `agents/openai.yaml`
for Codex. The tool-call guard closes Copilot's by-name loading route; disabling
that guard does not change the native discovery metadata. No prompt-classifier
state or conversation-wide fence is involved.

Disabling `skill:engineering-judgment` also suppresses the reminder to load
that skill. Apart from these dependencies, guard and skill settings are
independent.

`review-code` and review/fix options read these settings without rewriting them.
Disabling `review-auto-model-selection` selects configured defaults for
unspecified roles without disabling reviews, explicit role choices, or other
safeguards. See [../skills/review-code/OPTIONS.md](../skills/review-code/OPTIONS.md).

The review categories are `security`, `code-complexity`, `comments`,
`unit-tests` (framework-adaptive), `documentation`, `design-coherence`, `correctness`,
`integration`, `privacy`, `performance`, and `test-coverage` (framework-neutral).
For example, `review-comments: false` removes that category's review obligation.
Disabling `skill:comments` only disables its writing/explicit skill activation;
it does not silently remove comment review. Disabling `skill:review-code` still
disables that workflow.

Review enablement is separate from technical language applicability. A category
with a language prerequisite launches only for evidenced source in that language,
and none is launched for a verified target without it; no shipped category
currently has one. General categories still adapt to the target's languages and
frameworks. This is not a config exclusion,
and missing language evidence does not silently count as absence.

Additional project categories live in a request-local `project:<slug>` registry,
not plugin settings. General purposes run by default; an explicitly declared
language prerequisite uses the same evidence rules. User exclusions retain their
provenance. The skill does not suggest exclusions or ask a category-selection question.
Same-purpose project instructions modify the owning category's scoped standard.

Startup engineering guidance excludes already assigned reviewers and validators
from generic composing skills. That reminder remains stateless and advisory;
native instruction delivery and model compliance require separate verification.

Writing guidance uses the review registry's enabled categories and applicability
rules. Fixers use the saved phase's frozen sources and scoped project standards;
implementers start with shipped sources and add inspected project requirements.
Disabling a corresponding writing skill omits that writing guidance, not its
independent review obligation. `writer-quality-guidance: false` removes the added
bundle and fixer plan-reference requirement without disabling implementation,
fixing, checks or reviews. Settings are read without writes when generating a
new writer prompt; already prepared batches retain their original instructions.
An unreadable setting reports unavailable guidance rather than a permission
decision or a completed standards check.

## Synchronization and recovery

Autonomous development has independent progress and model-policy controls.
Disabling `autonomous-development-progress` removes
worker checkpoint writes, not the read-only `watch` command or assignment state.
`autonomous-development-quiet-monitoring` independently enables stage-only
output when launching agents use `watch --quiet`. Disabling it restores detailed
watch output, not per-event user messages. Detailed `watch` remains the command
default. Both modes preserve inactivity observations. `summary` is an explicit
read-only diagnostic command, not an execution feature: it remains available
with execution disabled or settings unreadable and never persists configuration.
Ordinary workers inherit host subagent defaults with model and effort omitted.
`autonomous-development-model-selection` ships off; its old opt-in does not
waive the new `autonomous-development-model-policy` checks. The latter rejects
disallowed/advisory-only worker models and requires matching user-typed,
run-scoped requests for explicit model or effort overrides. Its opt-out does not
enable automatic selection. Standalone `review-auto-model-selection` does not
override development's configured-default policy. None of these switches disables acceptance
checks, refunds attempts, or changes native permissions.

Model restrictions live outside the boolean feature catalog:

```json
{
  "features": {"autonomous-development-model-policy": true},
  "development_models": {
    "disallowed": ["fable"],
    "advisory_only": []
  }
}
```

Edit these lists in the existing plugin-owned global or project JSON files.
The checkbox UI manages the boolean safeguard, not these lists. Synchronization
preserves them, adds missing global defaults and keeps project overrides sparse.
Within each host, precedence is defaults, global, embedded project, project file.
Matching embedded aliases union restrictions; effective host restrictions are
also unioned, so another host cannot silently lift a prohibition.
Use family names or full IDs without wildcards. Matching is case-insensitive
at identifier boundaries. An advisory-only entry prohibits development workers;
it does not authorize advisory calls. See
[../skills/autonomous-development/MODELS.md](../skills/autonomous-development/MODELS.md)
for requests, native-default visibility and recovery. No token or cost cap is imposed.

`autonomous-development-copilot` enables the experimental Copilot execution
adapter by default. It neither selects that provider nor enables experimental
mode, extensions or permissions in the host. Disabling it stops new Copilot
dispatch, not retained-report collection, native inspection or reconciliation.
Claude remains independent. See
[copilot-development.md](copilot-development.md).

`autonomous-development-report-correction` enables two report corrections after
the initial validation fails, in the same assigned worker. Disabling it keeps
validation mandatory but removes automatic correction attempts. Failed candidates
and counters stay in the private run store. This is not an allowance to repeat
implementation or publication, and it never launches extra correction models.

`autonomous-development-report-contract` adds the validator-generated per-role
JSON contract to worker prompts. Disabling it does not relax validation.
`autonomous-development-report-recovery` permits one recorded recovery submission
per exhausted started job, using existing evidence after native shutdown.
It does not repeat the worker, reset counters or bypass acceptance.
The read-only `check-report` precheck remains available without spending attempts.
See [../skills/autonomous-development/RECOVERY.md](../skills/autonomous-development/RECOVERY.md).

`autonomous-development-review-report-envelope` supplies missing reviewer
routing metadata from the frozen packet and normalizes supported wrappers.
It preserves analysis and original bytes; conflicting identities remain errors.
`autonomous-development-review-precheck` previews review acceptance before the
owner's submission returns, allowing same-worker recovery within existing limits.
Disabling either leaves final validation mandatory and other recovery independent.

`autonomous-development-review-materialization` generates checked handoffs and
ledger pass payloads from collected original reports. Owners still select active
coverage and obtain independent semantic assessments. Disabling it retains the
manual handoff protocol, original archives and the same acceptance requirements.

`autonomous-development-check-runner` executes approved checks with bounded time
and output, retaining private snapshot-bound receipts. Workers separately assess
the approved expected results. It also supplies the journaled owned-child
refresh helper. Disabling it allows the existing manual checks and refresh
receipts without changing permissions, ownership or final verification.

`autonomous-development-preflight-evidence` collects the pinned inputs, approved
repository access, configured command inventory, and conditional wiki and stack
observations for new preflight jobs. It does not launch workers, run acceptance
commands, publish probes, or replace the preflight report. Disabling it selects
the existing manual procedure without changing capability requirements.

`autonomous-development-publication-observation` reads the approved repository's
PR before recording publication or readiness. Repository, branch, head, base and
draft state must match. API failures preserve the prior state and remain
recoverable by inspecting the existing PR and collecting again. Disabling this
observation does not disable local snapshot, permission or ownership checks.

`autonomous-development-owned-publication` gives new draft-first runs a pinned
operation for publishing only the assigned branch and PR. It uses normal
fast-forward pushes, scoped description edits, and recorded read-back before
retry. Disabling it restores the existing worker procedure; it does not disable
publication observation, native stack support, or owned-child refresh.
See [publication operations](../skills/autonomous-development/PUBLICATION.md).

`triage-error-diagnostics` enables bounded capture and normalized diagnostic
comparison for `triage-errors`. Disabling it leaves manual triage and read-only
comparison of retained receipts available under the same scope and retry rules.

`autonomous-development-owned-commit` gives the draft-first commit worker a
pinned scope check, native commit and exact replay receipt. Disabling it leaves
the existing manual role and its verification, ownership and permission
requirements unchanged.

`autonomous-development-follow-up-receipts` gives publisher roles pinned
search, tracking-marker reconciliation and issue receipt operations.
Disabling it leaves manual follow-up publication and reporting under the
existing independent approval and setting.

`review-report-json-recovery` enables dependency-free syntax recovery in the
standalone report decoder and development handoff:
one enclosing Markdown fence, trailing commas outside strings, and one extra JSON
string layer. It preserves original files and records every transformation.
It never repairs truncated or ambiguous input, changes control JSON, relaxes
report validation or refunds attempts. Disabling it leaves strict parsing and
report correction available; previously recorded repairs remain replayable.
See [../skills/review-code/PACKETS.md](../skills/review-code/PACKETS.md).

`autonomous-development-rebase-review` enables verified clean-rebase recovery for
an accepted review. It preserves the original review and all consumed allowances;
changed patches still require a counted review. Disabling it does not change
normal acceptance, review or read-only inspection.

`autonomous-development-focused-acceptance` enables new development reviews to
complete from one comprehensive baseline plus validated correction evidence.
Disabling it selects full-confirmation review at reservation; it does not restore
task-level reviews before draft publication or reinterpret an existing ledger.

`autonomous-development-stack-refresh` enables dependency-refresh assignments
for already-published children. It still requires explicit
`restack_owned_branches` permission and exact expected-head leases for owned
branches. Disabling it preserves affected drafts as incomplete while independent
work and reporting remain available. Neither setting authorizes merges.

`autonomous-development-worker-scratch` supplies every newly generated worker
with a job-owned directory inside the external run store. Native restarts get
distinct attempt directories. The exact path is in the job instructions and
start receipt; immutable review packets and assigned report paths do not change.
Generic intermediate filenames belong only there, not in shared host scratch,
the repository or another worker's directory. Disabling it restores original
output paths without disabling worker isolation or review safeguards. Already
prepared jobs keep their frozen scratch binding.

`autonomous-development-default-intake` is enabled by default. It adds guided
preparation when a human invokes the skill without arguments: use one clear
unfinished conversational task, or ask for the outcome or task selection.
The skill resolves it read-only across all hosts. Disabling it restores baseline
Prepare without disabling explicit inputs, the skill, direct-user-only
activation, incremental planning or execution safeguards. A failed lookup
reports unavailability and retains baseline Prepare; it creates no permission
state. Change it with `--autonomous-development:default-intake=disabled`.
See [../skills/autonomous-development/INTAKE.md](../skills/autonomous-development/INTAKE.md).

`autonomous-development-incremental-planning` controls only the Prepare guidance
for PR slicing, feature-flag decisions, optional child issues, boundary
contracts, prerequisite evidence and conditional candidates. Prepare reads its
effective value with a read-only lookup, so a disable on any host applies and
no settings file is written. Disabling it keeps the baseline planning step
without disabling the skill, execution, reviews, audits or compatibility
obligations. Existing manifests and runs are unchanged. An unreadable setting
is reported as unavailable guidance, not as enabled; Prepare continues with the
baseline. See
[../skills/autonomous-development/SKILL.md](../skills/autonomous-development/SKILL.md).

Settings writers preserve unknown feature IDs and their boolean values in
global, embedded-project and project settings. Preserved IDs are inactive and
absent from the settings listing until the running copy's catalog includes them.
Explicitly retired IDs are still removed.

Cached copies from before this preservation fix can still erase any newer
setting, not just review controls. A later copy then restores the feature's
default, losing an intended opt-out. Refresh all active host copies together
and recheck effective settings; this fix cannot change an already installed
older writer or recover choices it has already erased.

Hooks reconcile settings on each invocation. To synchronize explicitly after
installing or updating, run this from the installed plugin directory:

```sh
python3 hooks/scripts/plugin_config.py copilot --project /absolute/path/to/project
```

Replace `copilot` with `claude` or `codex` as needed. Installation itself does
not run this command.

Synchronization preserves known and unknown values, adds new global defaults,
and removes explicitly retired keys. Writes are locked and atomic, preserve
intentional symlinks, and skip unchanged files. Settings are reused within
one hook invocation and are not cached across invocations.

Runtime persistence failures warn but retain valid effective settings.
Writer-lock waits are bounded. A busy lock follows the same persistence-failure
path rather than indefinitely stalling the hook.
Explicit synchronization exits nonzero on read, validation, or persistence
failure. Malformed or unreadable preferences remain untouched and pause plugin
features until repaired; the host's own permissions still apply.

Compatibility imports accept `disabledRules` / `enabledRules` JSON lists and
Codex plugin tables in `config.toml`. TOML is read only when the companion
plugin JSON is absent and is never rewritten. Remove obsolete custom TOML
tables before using Codex `--strict-config`.

Settings edits need no reinstall. Start a new session to refresh instructions
already delivered to the conversation.

Claude's response mod reads the current effective `response-validation` setting
before each response. It is off by default. Enabling it requires `true` in all
three hosts' effective settings because cross-host disables include inherited
defaults. Existing saved values remain unchanged during synchronization.
Its configuration reader uses
`plugin_config.py claude --project /absolute/project --feature response-validation`;
the JSON output contains an `enabled` boolean. This query resolves settings
without writing, so a readable opt-out still works when reconciliation cannot
persist. Malformed or unreadable settings produce a warning on stderr and return
`enabled: false`, pausing validation without replacing outgoing drafts. Settings
remain untouched and the next response retries the lookup. Without `--feature`,
synchronization remains strict: failures exit nonzero, and success prints the
global settings path.
See [response-validation.md](response-validation.md).
