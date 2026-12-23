# Script-owned standalone setup

Read this entry for a new standalone Git review. Use the shipped helper, not a
per-run Python/controller script, implementation inspection or workflow API
research. The `start` command prepares scope and judgment inputs without launching
models. The returned `run` command freezes inputs, chooses execution from observed
capabilities, and runs the native supervisor or returns an explicit direct fallback.
PR preparation fetches objects into private storage. Neither command checks out
or switches branches, creates worktrees, or installs dependencies.

The caller still resolves the user's target and exact comparison base and understands
governing requirements. These are decisions,
not work delegated to another setup agent. Reuse supplied evidence. A review
loop or development controller with a pinned request keeps its existing path.

## Start

For help, run `review_options.py review-code --help` and stop before setup.
Otherwise resolve the source root and base under SKILL.md's scope rules.
For a PR, pass its explicit URL, or `pr:NUMBER` with `--repo OWNER/REPO` when the
project has no usable remote. The helper resolves and pins the PR commits and
materializes their exact tracked bytes outside the project. Never check out or
switch a branch, even in another worktree, to prepare a review. A failed PR lookup
is not evidence that no PR exists.
For ordinary branch changes, resolve the default branch's merge-base. An
explicit comparison base is used exactly, not replaced with a guessed branch.

Resolve `../../scripts/review_entry.py` relative to the installed skill:

```sh
python3 -B "/absolute/plugin/scripts/review_entry.py" start \
  --root "/absolute/consuming/project" --target "https://github.com/OWNER/REPO/pull/123" \
  --host copilot --intent "pr 123 --checks source" \
  -- "original target" --checks source
```

`--root` defaults to the current project directory, including a package below
the Git root. That project controls configuration. Use `--target pr:123`,
`branch:exact-branch`, `repository`, or a stable explicit-scope description.
`--head` optionally requires an exact PR head or local snapshot head. A PR's
default base is its pinned merge-base; `--base` explicitly overrides comparison.
Explicit named bases resolve in the caller's repository before their commit
objects are made available privately. Local reviews require `--base` and retain
staged, unstaged and relevant non-ignored untracked changes.
With `review-pr-source` enabled (the default), PR reviews never incorporate the
caller's local changes. Disabling it selects the local-source protocol even for
a PR target: supply `--base`, and the caller's local changes are included.
The original project still controls configuration.
Pass the original review arguments after `--`, separately shell-quoted.
The shared normalizer validates them before the helper inspects Git or writes.
Use the current authorized host (`claude`, `copilot` or `codex`), not a newly
chosen provider. `--intent` contains the original user request verbatim, including
explicit conversational limits. Do not paraphrase it or omit constraints: it
separates input cohorts for different requests.

Default scope is the net change against `--base`. Use `--all-files` for a whole
repository or file/directory review, with repeated `--file` filters relative to
`--root` for local reviews. For a PR matching the caller's GitHub origin,
caller-relative and contained absolute paths map to the pinned repository.
For unrelated repositories or an unidentified origin, use paths relative to the
PR repository root; caller-absolute paths are not accepted.
Without `--all-files`, filters select only changed files. An empty
change set is retained as empty, not expanded to the whole repository.
Equivalent path spellings, filter order and duplicate filters are normalized
before input identity is computed.
Older frozen bundles keep their original filter spelling and identity; reuse
checks the resolved scope without rewriting the bundle.
Ignored inputs, non-Git targets, submodules and special files need the existing
explicit identity/coverage protocol in PACKETS.md; do not pretend this helper
fingerprints them. Deleted source and symlink text become readable private
inputs with original-path mappings; a symlink target is not implicitly reviewed.

The result names `setup_file`, `decisions_file`, `next_command`, `next_command_line`, pinned `scope`, normalized
`review_options` and limitations. Keep those references across compaction.
The helper allocates the RECORDS.md store, or private temporary scratch when
archiving is disabled/unavailable. `--scratch-parent` selects an existing
permitted external parent for that fallback. No reviewed-tree writes occur.
`--context FILE` accepts RECORDS.md's observed `harness` and `lead` objects.
`--option-context FILE` accepts OPTIONS.md's conversational choice context.
Unobservable identities remain unknown; requested models are not observations.

With `review-input-reuse` and durable records enabled, matching source, project,
target, normalized options, intent, host and plugin content share one immutable
input definition. `status: inputs-reused` means the decisions are already supplied;
do not independently choose new excerpts, applicability text, languages or models.
Concurrent first preparations adopt the first successfully validated and frozen
definition before either writes a run plan. Interrupted preparation cannot leave
a plan bound to inputs that another preparer replaces. Each execution still gets fresh
workers, run identities, result paths and logs. No findings or prior judgments
are fed back into discovery.

## Fill only judgment inputs

Edit the generated `decisions.json`, not a request, plan, roster or script:

| Field | Caller decision |
| --- | --- |
| `objective` | The actual review objective. |
| `constraints` | User limits and verified execution boundaries. Include relevant governing-reference roles and limitations; no invented token/time limits. |
| `language_groups` | Leave empty when automatic evidence is sufficient. Add source-backed `{files, languages, evidence}` groups only for inspected unknown files or to correct a captured record. Use lowercase names including `javascript` or `typescript`; include embedded languages. Empty languages means verified non-source. |
| `project_sources` | Governing same-purpose requirements: `{category, path, applicability, exceptions}`. `path` is an absolute authoritative file; code copies content and computes identity. Use optional `ranges: [{start, end}]` for scoped line excerpts when a document contains multiple purposes. The caller must read essential sources and scope applicability. Leave empty when none exists, not when one is unread. |
| `project_categories` | Additional purposes: `{id, title, path, applicability, exceptions}` and optional `language` or `ranges`. IDs use `project:<slug>`; do not duplicate a shipped purpose. |
| `exclusions` | Only original user-authorized exclusions in PACKETS.md's schema; empty by default. |
| `readiness` | Fill only `requirements` with governing-reference availability. Entry code supplies execution fields; they are not caller-selected routing or permission verdicts. |
| `selection` | Actual `mode` (`auto`, `configured`, `explicit`, `mixed`), `evidence`, pre-launch `disclosure`, and `roles` mapping `lead`, `reviewer`, `validator` to `{model, effort}`. Null means configured default, not an observed model. |

`scope.language_detection` contains the sealed automatic records and
unclassified paths. Detection recognizes bounded UTF-8 source with ordinary
JS/JSX and TS/TSX syntax in their filename modes, Python syntax, parsed JSON,
and recognized interpreter declarations. It also recognizes complete script
blocks with supported JavaScript, TypeScript or JSON modes in HTML, Vue and
Svelte; files with `<style>` blocks or inline `style` source require manual
language evidence. It does not parse arbitrary template dialects. A supported root
`.gitattributes` `linguist-language` declaration (literal path or `*.extension`)
can corroborate or contradict evidence, not establish a language by itself.
Deleted files use the pinned base for both source bytes and that configuration.
Unsupported, malformed or conflicting inputs remain unclassified rather
than being guessed; this can defer a language-specific category, not general
coverage. Disabling `review-source-languages` restores the manual groups.

Before freezing, supply at most one correction per inspected file via
`language_groups`, citing the source or governing mode that supports it.
After freezing, use the existing corrected-phase protocol in PACKETS.md;
do not overwrite retained evidence or rerun completed categories.

Do not put speculative runner limitations or direct-dispatch instructions into
constraints or selection disclosure. The entry checks the executable, version and
required flags without a model probe. Actual source access, private writes and
terminal behavior are evidenced by the real assignments, not inferred from help.
Native permissions remain in force. Any caller-required stopping guarantee must
still be honored; ordinary cancellation requests are not immediate-stop guarantees.

Honor explicit model/effort choices. With effective automatic selection, make
one bounded evidence-backed choice under host restrictions; defaults require an
evidenced limitation, not convenience. Record and disclose fallback reasons.
Never infer observed model identity from selection. See ORCHESTRATION.md's
model-selection section only when the decision requires more detail.

For Claude runner workers, a null role model uses `CLAUDE_CODE_SUBAGENT_MODEL`
when nonempty. This applies to lead, reviewer and validator workers. The runner
captures that setting in its native configuration and passes it through
`--model`; it does not turn the role's null choice into an explicit override.
Resuming an older configuration without that setting retains one captured value
alongside the original configuration. New launches reuse that value and preserve
its presence or absence in the worker environment; existing job records stay unchanged.
An explicit role model takes precedence. With the variable unset or empty,
Claude chooses its native session default. Provider model names and aliases
are passed unchanged; Claude handles unsupported values through its native
launch behavior. See https://code.claude.com/docs/en/sub-agents#choose-a-model
and https://code.claude.com/docs/en/model-config#setting-your-model.

Generated startup and final reports disclose the execution route and known launch
model when retained evidence establishes it. Direct startup reports leave
unspecified launch models unknown rather than reading the reporting process's
environment. Final reports name each worker's observed model even without
`--run-details`. Unknown native model identities stay unknown, not inferred
from an alias or the main session. Direct dispatch still omits unspecified
model arguments and uses native subagent settings.

Read essential governing documents fully before dependent dispatch; do not
invent a design prerequisite. Record unavailable references and affected passes.
Defer only dependent launches, retaining reservations for honest final coverage.
These records describe caller observations; schema validation cannot establish
permissions, source understanding or actual native capability.

## Freeze and dispatch

```sh
python3 -B "/absolute/plugin/scripts/review_entry.py" run \
  "/absolute/private/setup.json" --decisions "/absolute/private/decisions.json"
```

Run the returned `next_command_line` exactly as given, not a reconstructed
equivalent: the progress display reads the literal command text.
It writes the plan, purpose-only packets, run log, reservations and `launches.json`,
then invokes [RUNNER.md](RUNNER.md). Code handles scheduling, assessment, collection
and canonical output. Do not also launch workers, duplicate startup, rewrite the
report, or treat a long-running shell as a reason to take over dispatch.
Keep the same command running and display its generated report unchanged when
it finishes.
Claude's native progress display supplies updates for the runner, including
background shell commands. On Claude Code, do not poll or write your own
progress updates, even when that display is unavailable. If another host hides
shell output, follow RUNNER.md's read-only inspection fallback and relay updates
about every 30 seconds. Never launch a replacement controller to obtain progress.
Claude Code 2.1.334+ displays the retained final report directly. Do not replace
the full report or requested run details with a summary and a file pointer;
use RUNNER.md's complete-text fallback if native delivery is unavailable.

A disabled prerequisite or observed executable/flag failure returns `mode: direct`,
the concrete reason and retained manifest. Only then use the following fallback.
A native host denial of the entry command is also actual failure evidence; retain
it and use the permitted direct protocol, not an unrestricted shell workaround.
An entry storage/input error instead requires correcting and retrying the same
setup; it is not permission to create a competing dispatcher.

## Direct fallback only

With `review-canonical-output` enabled, display the generated startup text:

```sh
python3 -B "/absolute/plugin/scripts/review_report.py" startup "/private/launches.json"
```

It includes `selection.disclosure`; do not replace it with a custom introduction.
With that setting disabled, show `selection.disclosure` directly.
Then pass each generated prompt unchanged to a
fresh native worker, using the internal `review-worker` profile when supported.
The short prompt points to frozen execution instructions in its packet; it does
not remove continuation, isolation, source accounting or the final record check.
No category catalog, implementation transcript or other purpose's rules are sent.
Continue through [DISPATCH.md](DISPATCH.md) for native registration, completion,
report checking, independent-assessment packets and merge assembly. The helper
returns next actions; the caller dispatches them through native tools.
Reservations are not evidence of dispatch. The direct dispatch helper does not launch a model.
Only final reconciliation waits for all independently assessed reports.
Read PACKETS.md or ASSEMBLY.md for exceptional handoffs and recovery, POSTING.md
for requested publication, and RUN.md for terminal cleanup and log closure.
Do not bulk-read the complete coordinator catalog before initial dispatch.
The dispatch helper runs the final source check during assembly. On the direct
fallback path, execute the manifest's `final_source_check` argv instead of a
separate fingerprint command. It verifies both the worktree and retained
deletion/link inputs. Changed or unavailable inputs leave coverage incomplete.

## Resume and failure

Normal standalone invocations already reuse matching inputs. Each new invocation
authorizes only its own execution, not another comparison run. `--fresh-inputs`
creates a distinct input cohort when changing a governing definition; do not use
it to bypass drift checks or restart consumed work and call that comparable.
External governing-source drift requires repairing the source or deliberately
preparing such a distinct definition. The entry preserves original proposed
decisions and the selected bundle identity.

Explicit bundle transfer remains available for controller-owned comparisons:

```sh
python3 -B "/absolute/plugin/scripts/review_inputs.py" freeze "/private/setup.json" --output "/private/cohort.json"
python3 -B "/absolute/plugin/scripts/review_inputs.py" reuse "/private/cohort.json"
```

`reuse` prepares a fresh manifest from the same source scope, normalized options,
governing documents, category policy, language decisions and requested role choices.
It rejects drift rather than silently updating the cohort. New run/phase identities,
private source material, result paths and lifecycle logs are allocated; no workers,
reports, findings or consumed work are copied. The bundle stays immutable outside
repositories. It neither launches workers nor authorizes another review. Verify
native readiness still holds before using the fresh manifest, and pin the same
runner host, source and permissions separately. Missing native observations remain
unknown. `review-setup` controls these input-preparation commands too.

```sh
python3 -B "/absolute/plugin/scripts/review_setup.py" inspect "/absolute/private/setup.json"
```

`inspect` is read-only and reports the retained plan and native lifecycle records.
For interrupted standalone preparation or execution, repeat the entry's returned
`run` command with the same decisions. Lower-level controller preparation repeats
`review_setup.py finish`. It
preserves the phase, packet identities, output paths and reservation event IDs.
A previously delivered manifest returns `resume-reconcile-native-state`, not
permission to dispatch again. Resolve uncertain reservations against native
history before launch, including a crash before registration. Never rerun the
category roster because a setup command or final response was interrupted.

Malformed input can be corrected before freezing. After freezing, do not
rewrite decisions, standards, packets or consumed work. A different target or
snapshot requires an explicitly distinct authorized review, not a silent
restart. Recover unchanged artifacts after storage failure; run logs remain
the lifecycle authority. If bookkeeping cannot be restored, retain native
work and original reports through the existing protocols and disclose the gap.
No failed setup check is a permission verdict.

`review-setup` independently disables this convenience entry. Use OPTIONS.md,
RECORDS.md and PACKETS.md directly for that opt-out or unsupported explicit
scope, without generating a controller. Other safeguards remain independent.
`review-records` controls archiving; `review-run-log` controls lifecycle logging.
Neither disables setup or permits repeat discovery.

Timing starts at the helper's actual entry, excluding earlier target resolution.
Keep that limitation when reporting durations. Setup adds no new agent or audit.
