# review-code

Review files, branches, repositories or pull requests without applying fixes.
Independent category reviewers discover issues; separate adjudicators assess
their evidence and reconcile the findings. Posting is optional: `--post-comments`
publishes the findings when the review finishes, and a PR review run without it
can publish them later on request.

The review starts only when you invoke `/ioncache-ai-tools:review-code`; the
model does not load it on its own. The review-and-fix loop and PR comment
skills still follow its instructions when you ask them for a review.

By default, PR reviews use pinned Git objects in private storage, without checking
out or switching branches in any existing worktree. Bounded recovery continues
the original reviewer instead of restarting discovery. Disabling `review-pr-source`
selects local-source review instead: an explicit comparison base is required and
the caller's local changes are included.

## Use

Enter these in the assistant's input, not a shell:

| Host | Invocation |
| --- | --- |
| Claude Code | `/ioncache-ai-tools:review-code` |
| GitHub Copilot CLI | `/ioncache-ai-tools:review-code` |
| Codex CLI | `$ioncache-ai-tools:review-code` |

With no target, review the active PR, or branch and local changes against the
default branch's merge-base when there is no PR. An explicit target, comparison
base or snapshot takes precedence.

```text
/ioncache-ai-tools:review-code branch
/ioncache-ai-tools:review-code https://github.com/OWNER/REPO/pull/123 --post-comments
/ioncache-ai-tools:review-code this PR --checks targeted --run-details
$ioncache-ai-tools:review-code --help
```

To review first and post afterwards, run the review without `--post-comments`,
read the report, then ask the assistant to post the comments. Name findings to
leave out, for example `post the comments except COR2`. The report shows the
exact `review_runner.py post` command. A post builds the comments from the
finished review, has a fresh agent inspect that exact payload for disclosure,
and publishes it once as a `COMMENT` review. It skips with a reason if the
checked-out commit is no longer the reviewed one, the repository's visibility
changed, posting was disabled or cancelled, or the review was already posted.
If the PR has moved on since the review, the comments stay on the reviewed
commit and the summary says the head has moved. This costs a little extra adjudicator work on every PR review, because
the anchors and suggestions are prepared up front.

`--run-details` adds per-agent timings, a timeline and recorded waits to the
compact runtime summary. It does not launch additional review work.
Model and effort overrides are optional and host-specific. The complete
argument table is in [skill-arguments.md#review-code](skill-arguments.md#review-code).

## Depth

`--depth` sets how much of the roster runs. It is always your explicit choice:
nothing picks a depth from the size of the change.

| Depth | Runs | Effort |
| --- | --- | --- |
| `full` (default) | Every enabled category and project-specific category, each as an isolated specialist with its own report adjudicator, plus a merge adjudicator. | Host/model default |
| `core` | Correctness, integration, security and test-coverage, each isolated with its own report adjudicator, plus the merge adjudicator (about 9 agents instead of 23 for a standard roster). No project-specific categories. | `medium` |
| `solo` | One combined reviewer that checks correctness, security and integration of the change (changed files plus direct callers), one report adjudicator that independently assesses its candidates, and the merge adjudicator (3 agents). No project-specific categories. | `medium` |

`core` and `solo` keep the same pipeline, runner, report assembly and evidence
rules; they only run fewer categories. `solo` is the deliberate exception to
"one purpose per worker": a bounded combined pass that is not three merged
standards and never runs at another depth. It reads the changed files and one
level of callers, so it misses what only a deeper trace or a specialist's standard
would find. The report and its startup table name the depth and
the categories that were not reviewed, and a `core` review cannot establish
acceptance in `review-validate-fix-loop` (which rejects `--depth core` and `--depth solo`). Project
instructions that belong to a kept category still apply to it. Run a full review
before merging when project-specific rules matter.

`--effort LEVEL` sets reasoning effort for every role. Role-specific flags
(`--reviewer-effort` and the like) override it, and a depth default (`medium` for
`core` and `solo`) applies only when neither is given. A depth default is not an explicit
choice, so it keeps `--fallback configured`. Hosts name and validate effort
differently (Claude `--effort`, Copilot `--reasoning-effort`, Codex
`model_reasoning_effort`) and accept model-dependent values. A rejected default is
not retried automatically; pass a supported `--effort`.

## Check modes

| Mode | Behavior | Expected cost and time |
| --- | --- | --- |
| `source` (default) | Read source, requirements and documentation. Do not execute reviewed code, tests or probes. Read-only Git queries and plugin bookkeeping remain available. | Generally faster and lower cost because there is no executable-check setup, execution or result investigation. |
| `targeted` (explicit opt-in) | Also permit bounded checks for a specific claim in an isolated disposable copy, using suitable existing dependencies. Name the claim and the observation that would distinguish correct from incorrect behavior first. | Additional execution and interpretation can take more time and model usage; useful when a concrete uncertainty warrants it. |

Neither mode permits routine test-suite runs, automatic dependency installation,
writes to the reviewed tree, or unapproved external-system access. An optional
probe that was not run is not automatically a coverage gap. An expressly required
check that could not run remains a disclosed limitation.

Source mode keeps the same category coverage, evidence requirements and
independent assessment. It is not a shorter category list or permission to
claim that tests passed. Actual savings depend on the review; there is no fixed
speed or cost guarantee.

`review-targeted-checks` is an independent feature setting, enabled by
default. It permits the opt-in; it does not select it. Disabling that setting
forces source-only checks even when `--checks targeted` is requested.
The shared review options also apply to review/validation phases of
`review-validate-fix-loop`, not to validation required for implementing fixes.
Saved explicit check choices survive resume.

## Expected pipeline

The standalone runner owns this pipeline on Claude, Copilot and Codex:

```mermaid
flowchart TD
    Request["Resolve target, options and permissions"] --> Source["Pin source identity and comparison base"]
    Source --> Allocate["Allocate original single-purpose reviewer contexts once"]
    Allocate --> Review["Review within each original category assignment"]
    Review --> Coverage{"Required source work complete?"}
    Coverage -->|No| Recovery["Continue or resume that same reviewer"]
    Recovery --> Review
    Recovery -->|Not recoverable within allowed limits| Partial["Retain findings and explicit incomplete coverage"]
    Coverage -->|Yes| Assess["Independent assessment of each report"]
    Assess -->|Named missing source work| Recovery
    Assess -->|Settled evidence| Merge["Reconcile findings and assemble the report"]
    Merge --> Verify{"All required coverage and assessments complete?"}
    Verify -->|No| Partial
    Verify -->|Yes| Posting{"Posting requested and permitted?"}
    Posting -->|No| Deliver["Deliver report and final timing"]
    Posting -->|Yes| Publish["Deduplicate, inspect disclosure, publish and read back"]
    Publish -->|Confirmed| Deliver
    Publish -->|Unresolved failure| Pending["Retain completed review and publication diagnostics"]
    Pending --> Deliver
    Partial --> Deliver
```

For PR reviews, the source identity includes the repository, PR,
original head and base commits, and actual merge-base. Workers read an immutable
private view of that source. Preparation must not check out or switch a branch
in any worktree. Tree equality can verify a materialized source view, but does
not replace the original commit identity and comparison history.

Local-change reviews retain their own snapshot semantics, including the
requested uncommitted changes. With PR-source preparation enabled, a PR snapshot
must not silently become the caller's working copy or adopt a newer PR head while
resuming.

Initial reviewers and independent adjudicators are separate contexts with one
purpose each. Recovery must not rerun the category roster, broaden an assignment
or turn adjudication into another discovery pass.

## Recovery: continue, do not rediscover

"Finish missing work" means the original reviewer finishes its original
assignment. It does not mean launching a fresh reviewer to start over, or a
new supplemental reviewer whenever a report is partial.

The reviewer checkpoints source-read ranges, candidates, rejected hypotheses,
unresolved traces and its next work in private storage. It uses those records
through compaction and interruption. Already completed analysis is retained;
only missing work or a specifically reopened claim needs investigation.

```mermaid
sequenceDiagram
    participant Controller as Review controller
    participant Reviewer as Original category reviewer
    participant Progress as Private progress and reports
    participant Judge as Independent adjudicator
    Controller->>Reviewer: Original assignment and pinned source
    loop Bounded source batches within the same assignment
        Reviewer->>Progress: Save actual reads, candidates and remaining work
    end
    alt Native process interrupts the assignment
        Controller->>Controller: Confirm the old process is no longer running
        Controller->>Reviewer: Resume the recorded native session and assignment
        Reviewer->>Progress: Restore its own checkpoint
    else Reviewer returns with missing source work
        Controller->>Reviewer: Continue only the named unfinished work
    end
    Reviewer->>Progress: Preserve prior evidence and complete remaining work
    Reviewer-->>Controller: Completed report
    Controller->>Judge: Independently assess the report
    Judge-->>Controller: Decisions and any precise remaining gaps
```

Resuming may require a new CLI process, but it must retain the original native
session, assignment, category instructions and source identity. It is not a
new review agent. Never run two processes against the same resumed assignment.
Use each host's supported continuation mechanism, without weakening permissions
or silently changing the selected model.

Keep format repair, unfinished source work and native execution failure
distinct. Valid JSON or a successful process exit does not establish complete
review coverage. A partial report is useful retained evidence, not a reason to
discard completed discovery.

Automatic recovery is bounded and must make progress. Do not repeat an unchanged
failure indefinitely, fabricate read receipts, or mark missing work complete
because a retry limit was reached. If the original session or required evidence
cannot be recovered, retain the exact limitation and incomplete result rather
than silently substituting a fresh reviewer. Cancellation is not permission to
resume work automatically.

Before collecting a draft, the runner allows at most two correction/continuation
turns. Claude can continue through streaming input in the running process;
interrupted Claude processes, Copilot and Codex resume the observed native
session. If independent assessment later identifies bounded source gaps, one
same-reviewer continuation records only that missing work in a separate report,
followed by independent assessment. Both original reports remain unchanged.
Legacy controller-owned development supplements retain their existing protocol;
the standalone runner never substitutes a fresh category reviewer.

## Publication

The top-level caller or shipped runner owns posting, never a category worker.
The target is one `COMMENT` review, not approval, a request for changes, or
submission of somebody else's pending review.

```mermaid
flowchart TD
    Complete["Complete, independently assessed review"] --> Context["Resolve destination, visibility and prior threads"]
    Context --> Match["Match recurrences to existing unresolved threads"]
    Match --> Build["Build payload and fallback for the reviewed commit"]
    Build --> Inspect["Independent disclosure inspection of exact payload bytes"]
    Inspect -->|Approved| Existing{"Review with this run marker already posted?"}
    Inspect -->|Direct caller: correctable fields| Repair["Retain evidence, correct fields and rebuild"]
    Repair --> Build
    Inspect -->|Unresolved refusal or unavailable evidence| Retain["Retain local report and publication diagnostics"]
    Existing -->|Yes| Readback["Read back and compare the published review"]
    Existing -->|No| Post["Post the approved payload"]
    Post -->|Confirmed response| Readback
    Post -->|Delivery uncertain| Existing
    Readback -->|Matches| Posted["Record confirmed publication"]
    Readback -->|Mismatch| Retain
```

Correction and delivery recovery must remain bounded. An ambiguous network
response permits one retry, checking the run marker before another POST. Existing-thread
matching prevents repeating an already-raised issue; the run marker separately
prevents reposting the same run.

The public summary names the reviewed files, categories and check policy.
Complete coverage means that stated scope, not an implicit whole-PR review
or a claim that executable checks passed.

Preserve sensitive-finding policy, disclosure inspection and payload-identity
checks through every recovery. Changed public bytes require renewed inspection.
Never bypass the publisher with a hand-built API request. Publication recovery
must reuse the assessed report, not launch another code review.

The runner does not invent corrections after a disclosure refusal. It retains
the report and refusal for the direct correction protocol. Each publication
attempt preserves the approved bundle identity and rechecks the destination,
visibility, pending reviews and pinned source.

Keep review coverage and publication outcomes separate. When posting was
requested, a complete local review with skipped or failed publication is not
successful completion of the whole request.

Current posting contracts:
[../skills/review-code/POSTING.md](../skills/review-code/POSTING.md).

## Configuration and limits

The following settings are independently enabled by default:

| Setting | Behavior when disabled |
| --- | --- |
| `review-pr-source` | Use the existing local-source protocol; never switch branches to make a PR eligible. |
| `review-native-continuation` | Do not automatically resume a native process or continue partial category work. Claude's separately configured format repair remains available. |
| `review-native-report-correction` | Do not request automatic format repairs. Source-work and interrupted-session continuation remain independently available. |
| `review-coverage-recovery` | Retain missing source work as incomplete rather than continuing it automatically. |
| `review-publication-recovery` | Make only one publication attempt. Disclosure inspection, thread deduplication and run-marker read-back still apply. |

No runtime can promise successful completion after revoked access, cancellation,
unavailable source, or an unrecoverable native session. Such cases retain the
findings and exact gaps instead of falsely declaring completion. Submodules and
special files require the explicit source/coverage protocol rather than this
private blob materializer.

Live resume checks on Claude 2.1.334, Copilot 1.0.122-1 and Codex 0.172.0 retained
the same native identity and preceding conversation. Offline regressions exercise
partial reports, process interruption, continuation limits and publication
recovery. These checks do not guarantee every host interruption or permission
configuration will recover.

Private records retain original reports and observed native identities. They
do not by themselves prove that a host can resume an interrupted worker.
See [workflows.md#review-records](workflows.md#review-records) for retained runs
and [configuration.md](configuration.md) for independent feature settings.

## Platform references

These document the underlying Git, GitHub and native CLI capabilities:

- Git repositories without checkout: https://git-scm.com/docs/git-clone
- Commit and merge-base comparisons: https://git-scm.com/docs/git-diff
- PR lookup with an explicit repository: https://cli.github.com/manual/gh_pr_view
- GitHub review commit identity: https://docs.github.com/en/rest/pulls/reviews#create-a-review-for-a-pull-request
- Claude programmatic continuation: https://code.claude.com/docs/en/headless
- Codex non-interactive resume: https://developers.openai.com/codex/noninteractive

Copilot's installed CLI help documents `--session-id`, `--resume` and `--prompt`.
Check the installed host's capabilities rather than assuming identical flags or
lifecycle behavior across Claude, Copilot and Codex.
