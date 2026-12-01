# Script-owned standalone setup

Read this entry for a new standalone Git review. Use the shipped helper, not a
per-run Python/controller script, implementation inspection or workflow API
research. It composes option normalization, source inventory, private storage,
packet preparation and lifecycle reservations. It does not choose scope or
models, launch agents, fetch refs, create worktrees, install dependencies or post.

The caller still resolves the user's target and exact comparison base, checks
native delegation and understands governing requirements. These are decisions,
not work delegated to another setup agent. Reuse supplied evidence. A review
loop or development controller with a pinned request keeps its existing path.

## Start

For help, run `review_options.py review-code --help` and stop before setup.
Otherwise resolve the source root and base under SKILL.md's scope rules.
For a PR, obtain its metadata once through native GitHub access. If its head is
not available in the requested worktree, use the configured worktree launcher
and authorized fetch, then continue; never review a different checkout by
accident. A failed PR lookup is not evidence that no PR exists.
For ordinary branch changes, resolve the default branch's merge-base. An
explicit comparison base is used exactly, not replaced with a guessed branch.

Resolve `../../scripts/review_setup.py` relative to the installed skill:

```sh
python3 -B "/absolute/plugin/scripts/review_setup.py" start \
  --root "/absolute/consuming/worktree" --base "RESOLVED_BASE" --target "pr:123" \
  --head "OBSERVED_PR_HEAD_OID" -- "original target" --checks source
```

`--root` defaults to the current project directory, including a package below
the Git root. That project controls configuration. Use `--target pr:123`,
`branch:exact-branch`, `repository`, or a stable explicit-scope description.
`--head` is optional and verifies checkout identity, not remote currency.
The helper reads the local snapshot, including staged, unstaged and relevant
non-ignored untracked changes; it never replaces local fixes with a remote diff.
Pass the original review arguments after `--`, separately shell-quoted.
The shared normalizer validates them before the helper inspects Git or writes.

Default scope is the net change against `--base`. Use `--all-files` for a whole
repository or file/directory review, with repeated `--file` filters relative to
`--root`. Without `--all-files`, filters select only changed files. An empty
change set is retained as empty, not expanded to the whole repository.
Ignored inputs, non-Git targets, submodules and special files need the existing
explicit identity/coverage protocol in PACKETS.md; do not pretend this helper
fingerprints them. Deleted source and symlink text become readable private
inputs with original-path mappings; a symlink target is not implicitly reviewed.

The result names `setup_file`, `decisions_file`, pinned `scope`, normalized
`review_options` and limitations. Keep those references across compaction.
The helper allocates the RECORDS.md store, or private temporary scratch when
archiving is disabled/unavailable. `--scratch-parent` selects an existing
permitted external parent for that fallback. No reviewed-tree writes occur.
`--context FILE` accepts RECORDS.md's observed `harness` and `lead` objects.
`--option-context FILE` accepts OPTIONS.md's conversational choice context.
Unobservable identities remain unknown; requested models are not observations.

## Fill only judgment inputs

Edit the generated `decisions.json`, not a request, plan, roster or script:

| Field | Caller decision |
| --- | --- |
| `objective` | The actual review objective. |
| `constraints` | User limits and verified execution boundaries. Include relevant governing-reference roles and limitations; no invented token/time limits. |
| `language_groups` | Source-backed `{files, languages, evidence}` groups. Initial suffix grouping is a convenience, not classification. Use lowercase names including `javascript` or `typescript`; include embedded languages. Empty languages means verified non-source. Omit genuinely unclassified files rather than guessing; affected language-specific coverage remains unresolved. |
| `project_sources` | Governing same-purpose requirements: `{category, path, applicability, exceptions}`. `path` is an absolute authoritative file; code copies content and computes identity. Use optional `ranges: [{start, end}]` for scoped line excerpts when a document contains multiple purposes. The caller must read essential sources and scope applicability. Leave empty when none exists, not when one is unread. |
| `project_categories` | Additional purposes: `{id, title, path, applicability, exceptions}` and optional `language` or `ranges`. IDs use `project:<slug>`; do not duplicate a shipped purpose. |
| `exclusions` | Only original user-authorized exclusions in PACKETS.md's schema; empty by default. |
| `readiness` | `mode` (`flat` or `nested`) plus evidence strings for `delegation`, `collection`, `cancellation`, `worker_storage`, and `requirements`. |
| `selection` | Actual `mode` (`auto`, `configured`, `explicit`, `mixed`), `evidence`, pre-launch `disclosure`, and `roles` mapping `lead`, `reviewer`, `validator` to `{model, effort}`. Null means configured default, not an observed model. |

Use nested mode only with verified fresh-worker delegation, independent
adjudication and terminal collection; otherwise use flat mode when supported.
Record the actual native cancellation mechanism, or its absence and consequence.
If the user's required stopping guarantee is unavailable, do not launch the
affected workers. Missing independent delegation is not permission for inline
review or an improvised runner. The shipped RUNNER.md path uses fresh native CLI
sessions only when their actual access and lifecycle capabilities are established.
Check worker access to assigned private paths.

Honor explicit model/effort choices. With effective automatic selection, make
one bounded evidence-backed choice under host restrictions; defaults require an
evidenced limitation, not convenience. Record and disclose fallback reasons.
Never infer observed model identity from selection. See ORCHESTRATION.md's
model-selection section only when the decision requires more detail.

Read essential governing documents fully before dependent dispatch; do not
invent a design prerequisite. Record unavailable references and affected passes.
Defer only dependent launches, retaining reservations for honest final coverage.
These records describe caller observations; schema validation cannot establish
permissions, source understanding or actual native capability.

## Freeze and dispatch

```sh
python3 -B "/absolute/plugin/scripts/review_setup.py" finish \
  "/absolute/private/setup.json" --decisions "/absolute/private/decisions.json"
```

This writes the frozen plan, individual purpose-only packets, run log,
reservations and `launches.json`. Each launch record has the exact marker-bound
prompt, assignment, role, category, packet and result paths. The selected role
settings are in `selection.roles`; translate them to the host's supported native
parameters without inventing overrides. Respect each record's `after` dependencies
for `sweep-first`; otherwise submit independent assignments concurrently within
actual host limits. A nested coordinator owns the same manifest, not another
roster. Do not also launch its workers from the parent.

With `review-runner` enabled and native prerequisites established, continue with
[RUNNER.md](RUNNER.md). It displays startup, executes the manifest and prints the
canonical final report; do not also launch workers or duplicate its startup text.
The remaining instructions describe direct native dispatch.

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
Reservations are not evidence of dispatch. No helper call launches a model.
Only final reconciliation waits for all independently assessed reports.
Read PACKETS.md or ASSEMBLY.md for exceptional handoffs and recovery, POSTING.md
for requested publication, and RUN.md for terminal cleanup and log closure.
Do not bulk-read the complete coordinator catalog before initial dispatch.
The dispatch helper runs the final source check during assembly. On the direct
fallback path, execute the manifest's `final_source_check` argv instead of a
separate fingerprint command. It verifies both the worktree and retained
deletion/link inputs. Changed or unavailable inputs leave coverage incomplete.

## Resume and failure

For explicitly authorized comparable executions, freeze a completed setup once:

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
For interrupted preparation, repeat `finish` with the same decisions. It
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
