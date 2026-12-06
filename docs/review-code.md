# review-code

Review files, branches, repositories or pull requests without applying fixes.
Independent category reviewers discover issues; separate adjudicators assess
their evidence and reconcile the findings. Posting is optional and requires
`--post-comments`.

This guide separates current usage from the expected recovery and publication
pipeline. Checkout-free PR preparation and automatic same-reviewer recovery
across all three hosts are not fully implemented. See
[current limitations](#current-limitations) before relying on those paths.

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

`--run-details` adds per-agent timings, a timeline and recorded waits to the
compact runtime summary. It does not launch additional review work.
Model and effort overrides are optional and host-specific. The complete
argument table is in [skill-arguments.md#review-code](skill-arguments.md#review-code).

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

The diagram describes the intended end-to-end behavior. The gaps in
[current limitations](#current-limitations) are not completed features.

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

For PR reviews, the intended source identity includes the repository, PR,
original head and base commits, and actual merge-base. Workers read an immutable
private view of that source. Preparation must not check out or switch a branch
in any worktree. Tree equality can verify a materialized source view, but does
not replace the original commit identity and comparison history.

Local-change reviews retain their own snapshot semantics, including the
requested uncommitted changes. A PR snapshot must not silently become the
caller's working copy or adopt a newer PR head while resuming.

Initial reviewers and independent adjudicators are separate contexts with one
purpose each. Recovery must not rerun the category roster, broaden an assignment
or turn adjudication into another discovery pass.

## Expected recovery: continue, do not rediscover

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

## Expected publication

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
    Inspect -->|Correctable fields| Repair["Retain evidence, correct fields and rebuild"]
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
response requires checking the run marker before another POST. Existing-thread
matching prevents repeating an already-raised issue; the run marker separately
prevents reposting the same run.

Preserve sensitive-finding policy, disclosure inspection and payload-identity
checks through every recovery. Changed public bytes require renewed inspection.
Never bypass the publisher with a hand-built API request. Publication recovery
must reuse the assessed report, not launch another code review.

Keep review coverage and publication outcomes separate. When posting was
requested, a complete local review with skipped or failed publication is not
successful completion of the whole request.

Current posting contracts:
[../skills/review-code/POSTING.md](../skills/review-code/POSTING.md).

## Current limitations

The expected pipeline above records the intended fixes, not a cross-host
completion guarantee. The current runtime still has these gaps:

| Area | Current behavior |
| --- | --- |
| PR source preparation | Setup fingerprints a worktree and requires a supplied head to be checked out. Posting also depends on local HEAD and base objects. Explicit PR URLs avoid one remote-lookup dependency, not the checkout requirement. Do not switch branches to satisfy it. |
| Native continuation | Claude can correct invalid report representations within the same process. A structurally valid partial report does not trigger that correction. Equivalent runner-controlled continuation is not implemented for Copilot and Codex. |
| Coverage supplements | The existing recovery path launches a fresh same-category supplement for bounded gaps in otherwise complete discovery. It excludes self-reported partial discovery. This is not the same-reviewer recovery described above. |
| Publication recovery | Incomplete coverage cannot be posted. The runner retains publication skips/failures instead of completing the full automatic recovery path shown above. |

Private records retain original reports and observed native identities. They
do not by themselves prove that a host can resume an interrupted worker.
See [workflows.md#review-records](workflows.md#review-records) for retained runs
and [configuration.md](configuration.md) for independent feature settings.

## Platform references

These document underlying capabilities, not completed plugin integration:

- Git repositories without checkout: https://git-scm.com/docs/git-clone
- Commit and merge-base comparisons: https://git-scm.com/docs/git-diff
- PR lookup with an explicit repository: https://cli.github.com/manual/gh_pr_view
- GitHub review commit identity: https://docs.github.com/en/rest/pulls/reviews#create-a-review-for-a-pull-request
- Claude programmatic continuation: https://code.claude.com/docs/en/headless
- Codex non-interactive resume: https://developers.openai.com/codex/noninteractive

Copilot's installed CLI help documents `--session-id`, `--resume` and `--prompt`.
Check the installed host's capabilities rather than assuming identical flags or
lifecycle behavior across Claude, Copilot and Codex.
