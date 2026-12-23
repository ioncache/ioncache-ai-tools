---
name: review-code
description: Use for an unassigned review request, not an already assigned category, adjudication or validation pass. Runs a read-only review of files, branches, pull requests or repositories with independent category workers. Reports findings without applying fixes.
disable-model-invocation: true
user-invocable: true
metadata:
  author: Mark Jubenville
  tags: "code-review, read-only, pull-requests"
argument-hint: "[target] [--help] [--depth full|core|solo] [--checks targeted|source] [--strategy auto|sweep-first|specialists] [--run-details] [--post-comments] [--post-sensitive none|private|all] [--model-selection auto|configured] [--fallback configured|fail] [--model MODEL] [--lead-model MODEL] [--reviewer-model MODEL] [--validator-model MODEL] [--effort LEVEL] [--lead-effort LEVEL] [--reviewer-effort LEVEL] [--validator-effort LEVEL]"
---

# Read-only code review

Do not edit code, apply fixes, commit, push, or post review comments. Return
findings to the caller. A coordinating review-and-fix workflow may act on
them separately; this skill remains read-only toward the reviewed tree.
The review coordinator may write private request, option, instruction, lifecycle, timing, and
lossless report-repair records; leaf workers may write assigned result and private progress files and
disposable artifacts of permitted isolated checks.
Allocate them through [RECORDS.md](RECORDS.md) in shared private storage outside
every repository, with explicit opt-out and storage-failure recovery.
They never authorize code or ledger edits.
Use the canonical roles in ORCHESTRATION.md. Every worker writes its exact
assigned record and finishes; native completion is the notification. No agent
messages, sibling broadcasts or shared chat files. The run cache shares
retrieved source evidence only, never another reviewer's findings.

The one exception to not posting is publishing findings. With `--post-comments`
the top-level caller does so right after the review completes. Without it, a
review of a PR stages posting and publishes nothing; when the user later asks to
post that review's comments, optionally leaving out finding IDs, the caller posts
them by following [POSTING.md](POSTING.md). Review workers never post.

Reviewing defaults to `--checks source`: inspect source and documentation without
executing tests or probes. This generally takes less time and model usage.
`--checks targeted` is an explicit opt-in to bounded, claim-directed checks in
isolated disposable copies with suitable existing dependencies, not routine
suites. Never install dependencies automatically or write the reviewed tree,
including ignored files. Explicit caller constraints and native permissions
still apply.

## Assigned roles

If already assigned a bounded review or validation pass, perform only that
assignment using its supplied instruction set and return its evidence.
Do not normalize another invocation, discover a new target, load the complete
review catalog, start another review, or spawn agents. An assigned coordinator
follows its role in [ORCHESTRATION.md](ORCHESTRATION.md), not this entry point.
The remaining sections are for an unassigned invocation.

## Invocation

Use [SETUP.md](SETUP.md)'s `review_entry.py` for every new standalone Git review.
Run its returned `next_command_line` character for character: no variables,
`cd`, chaining or redirects, because the progress display reads the literal
command text. On Claude Code, do not poll or write your own progress updates;
other hosts follow [RUNNER.md](RUNNER.md)'s inspection fallback. Do not choose
between the runner and native task dispatch yourself. Code checks installed CLI capabilities, selects the route,
reuses the same frozen inputs for matching requests, and owns execution and reporting.
An unverified prerequisite is not an observed failure. Do not invent a separate
diagnostic-model approval requirement or skip the entry because no probe was run.
Use [DISPATCH.md](DISPATCH.md) only for the entry's explicit `mode: direct`
fallback, a native denial of the entry command, or the setup opt-out.
Never generate a controller or inspect helper implementations to discover interfaces.
Read detailed contracts only for the current stage or an exceptional case.
Pinned loop/development requests retain their owning controller's setup.
Bare invocation runs with defaults; `--help` uses OPTIONS.md without a review.
Explicit role model
and effort flags override defaults within host restrictions. Automatic model
selection is the default for unspecified roles, with configured-model recovery
and an independent `review-auto-model-selection` opt-out.
No mandatory form or `--non-interactive` flag is needed.

## Scope

Honor an explicit scope, local snapshot, and comparison base supplied by
the caller. Otherwise inspect the active PR and review its change; without
a PR, review branch changes plus local staged/unstaged changes against the
default branch's merge-base. State the baseline and relevant untracked files.
Do not treat a failed lookup as an empty review.

For a local review loop, inspect the current working tree and pinned base,
not a remote PR diff that omits fixes. For focused review-fixes, inspect the
supplied correction delta and affected callers, then reconcile all outstanding
findings. Reading callers does not grant permission to expand the fix scope.

Repository/file reviews can include pre-existing issues within the requested
scope. In change reviews, prioritize introduced or worsened issues. Flag
discovered pre-existing security risks separately without attributing them
to the change. Out-of-scope does not mean invalid.

## Before dispatch

SETUP.md initializes storage, fingerprints the source, freezes purpose-specific
packets and reserves the initial roster. Reuse its manifest after compaction.
Do not repeat those operations manually. RECORDS.md describes archive collection
and recovery; preserve every role's complete report, not only displayed findings.

After valid option normalization, begin caller-owned timing capture under
[RUN.md](RUN.md) and [TIMING.md](TIMING.md). Reserve attempts before dispatch.
Never rerun the category roster. Only an immediate startup failure before work,
with another successful initial reviewer, permits one same-scope retry.
All-initial failure is systemic: stop reviewer dispatch and retain diagnostics.
Always end the review with the compact elapsed-time
summary. `--run-details` adds the per-agent breakdown, timeline and recorded
waits; it does not control whether measurements are retained or launch more work.
Unavailable timing never prevents returning the review's findings.
Render timing only after every worker, validation, assembly, check and optional
publication finishes and the run log is closed. No timing agent.
Import available native lifecycle evidence once after terminal cleanup, before
closing the log; do not scan transcripts or render timing while workers run.
Compaction continues the same assignment. Category reviewers persist their own
read ranges, candidates and next steps through PACKETS.md's progress helper,
then finish remaining work. Never append coordinator-invented capacity limits
or instructions to return early to a generated launch prompt.

Complete SETUP.md's readiness and selection fields
before dependent dispatch or launching a coordinator. Identify and
read the authoritative requirements and design, resolve essential reference
access, and establish the actual collection and cancellation mechanisms.
An inaccessible supporting copy does not displace an accessible authoritative
source. Missing essential evidence defers affected assignments, not unrelated
authorized work.

Before each launch batch, disclose the actual model-selection mode, proposed
models or configured defaults, and any fallback reason and stopping limitation.
Use [the selection record](ORCHESTRATION.md#selection-record-and-disclosure);
`auto` in normalized options is not evidence that automatic selection occurred.
This preparation adds no approval prompt, permission state or review purpose.

## Review method

Every review task requires a fresh subagent with one review purpose and only
that purpose's review instructions. There is no inline or small-check exception.
Do not combine standards, reuse a worker for another purpose, or treat separate
pass records as separate contexts. This applies to full and focused reviews.

The helper freezes the category inventory and purpose-specific policy
into packets; the coordinator need not read the full catalog
to reproduce them. Load [PACKETS.md](PACKETS.md) for exceptional scopes, direct
handoffs and recovery, not to hand-build routine setup or collection.
The assessment workers receive frozen assessment policy; use
[ASSESSMENT.md](ASSESSMENT.md) for human-report questions. Establish the standards inventory
before allocating passes. Apply the actionability policy to recommendations
as well as presentation.

Every enabled general category and additional project purpose runs by default.
`--depth core` and `--depth solo` are the only reduced rosters and only when the user
typed them. `solo` is the one scoped exception to "one purpose per worker": a single
bounded combined reviewer, deliberately not three merged standards. See
[OPTIONS.md](OPTIONS.md#depth-and-effort). Never choose it, or suggest it as an
exclusion, from change size.
Resolve explicit language prerequisites from source evidence before dispatch.
Missing dedicated language/framework guidance does not remove general coverage.
No automatic exclusions, suggested exclusions or category-selection question.
Same-purpose project requirements enter the owning category's packet rather
than a second competing pass. Standalone setup records supported language
facts from the pinned source; the caller supplies missing or corrected
evidence, and workers establish remaining file-level and semantic applicability.
Writing-skill activation settings do not switch off review categories.

The caller owns scope, permissions, and the nested-versus-flat mode decision.
The caller may be an invoking agent or an explicitly approved scripted
controller, following [ORCHESTRATION.md](ORCHESTRATION.md). The caller and
coordinator schedule and collect work; neither performs review passes.
Reviewers must also be separate from implementation.

Use nested mode when a dedicated coordinator can launch and collect every
required worker, including a separate adjudicator. Otherwise the caller
launches and collects the same assignments in flat mode. Integration review
has its own specialist; it is not extra work for the coordinator or adjudicator.
Keep continuous call-chain investigations together within a single purpose.
Missing delegation leaves the review incomplete, not permission to review
inline or create an external runner.

Use the normalized `effective_strategy`: `auto` resolves to `specialists`,
without a size or risk heuristic. `sweep-first` changes order only: correctness
runs first, then the remaining preallocated review types still run separately.
Neither strategy can omit, merge, or absorb a required task. Follow
ORCHESTRATION.md's allocation rules independently of nested or flat topology.

The caller selects the lead and any caller validator before launch.
The coordinator selects workers using the same normalized options and
runtime-selection policy. Invocation permits bounded automatic selection where
the host allows it, not a bypass of host restrictions. Honor explicit choices
without second-guessing their suitability. For unspecified roles, attempt
evidence-backed selection, otherwise preserve configured defaults and explain
the evidenced limitation before launch. An omitted model flag alone does not
justify fallback. Never ship or invent a model ranking.

Reuse the caller's snapshot. SETUP.md already captures the standalone identity;
do not fingerprint it again during initial preparation. For other Git reviews, resolve
`../../scripts/review_ledger.py` relative to this installed skill and run:

```sh
python3 -B "/absolute/plugin/scripts/review_ledger.py" fingerprint
```

Run from the consuming worktree, including a subdirectory. Pass the returned
root and snapshot identity to every reviewer. Repeat after adjudication;
different identities mean incomplete review, not permission to adopt a new
target. Assign each specialist an absolute result path in private storage
outside the reviewed tree, using the run's shared scratch directory. Specialists write the complete pass record there
and return the path; the adjudicator reads the files rather than a retyped
summary. This command creates neither a ledger nor a snapshot store.

Fingerprints cover the whole worktree, so unrelated drift also invalidates
them. They exclude ignored inputs, store symlink target
text rather than target content, and reject submodules and special files.
Non-Git or required excluded inputs need an explicit alternative identity
and coverage limitation; never present them as protected by this fingerprint.

DISPATCH.md calls `check-report` for each returned report immediately. In the default
incremental mode, launch its independent adjudicator while other category
workers continue; only cross-report merging waits. The helper composes PACKETS.md's
incremental record and final-check protocol; direct callers use it unchanged.
Do not add a full validator pass
after successful independent adjudication.
With the default report-assembly setting, follow [ASSEMBLY.md](ASSEMBLY.md):
the merge adjudicator returns decisions and necessary corrections; the helper copies
unchanged records, applies those decisions, and renders the findings. Do not
have a model regenerate complete assessments or rewrite the rendered report.
When an adjudicator identifies bounded missing source work in a valid complete
or partial report, continue the original reviewer before merge using PACKETS.md.
That same native session completes only the named gaps; an independent worker
assesses the continuation. Preserve both originals and all new candidates.
This is not a replacement review or permission to repeat completed discovery.
Disabled, unavailable or exhausted recovery leaves explicit incomplete coverage.
With partial consolidation enabled, merge settled findings with those remaining
gaps; that result cannot be posted or establish development acceptance.
Diagnose and repair formatting errors through
PACKETS.md without discarding completed analysis, rerunning discovery or spending
a replacement round. Preserve originals and report any unrecoverable failure's
exact cause and attempted recovery.

Run the packet helper's structural check, then check the returned handback
against the request, required assignments, worker
identities, instruction-set identities, and final snapshot. Schedule fresh
validation for adjudicator-originated findings or disputed claim evidence.
Record missing original coverage without treating validation as replacement discovery.
Preserve rejected candidates for a calling loop. Mechanical checks are not
semantic validation. Do not repeat completed specialist investigations merely
because their adjudicated results returned to the caller.
