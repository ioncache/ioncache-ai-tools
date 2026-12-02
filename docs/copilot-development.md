# Copilot development provider

Usage and recovery:
[../skills/autonomous-development/COPILOT.md](../skills/autonomous-development/COPILOT.md).
This provider remains experimental. The publication path has native evidence,
including recovery; broader host and review-quality qualification is incomplete.
It does not replace Claude as the default.

## Boundary

Python owns approved inputs, logical limits, reservations, report validation,
review state and acceptance. `development_execution.py` maps provider options
and freezes worker prompts. `development_handoff.py` prepares, claims and collects
both providers. Claude renders its existing bounded Workflow script; Copilot
renders JSON and loads it through a plugin extension. The two payload limits
and restart policies remain separate.

Executor pins include `.mjs` workflow/extension files and Copilot's plugin
manifest. Copilot launch metadata lives beside handoff state, outside schema-1
approval content. Existing absent provider metadata defaults to Claude.
Historical manifests are not normalized into new fields.

Offline checks use the real Python handoff with fake native agents. They cover
provider compatibility, option rejection before persisted reservations,
same-owner replay, different-owner refusal, lost replies, partial readers,
counted recovery, native observations, opt-out and Claude compatibility.
They do not establish host permissions or real publication.

Dependent-PR regressions exercise three unmerged layers through both providers'
handoffs with isolated Git remotes and simulated PR receipts. Each layer has
its own review base and diff; the default branch stays unchanged. They also
exercise correction of wrong PR bases, stack-tool receipts and stale tracking
refs without merging or resetting attempts. Live `gh stack link` publication
for this multi-PR path remains unqualified.

## Native evidence

The inspected runtime and bundled SDK were Copilot CLI 1.0.118-2. Its bundled
`copilot-sdk/docs/workflows.md` had SHA-256
`e01c7ce65b242c131e201de54bd79d38d0f50ffcf63e7d25ccb90368be9ca524`.
The SDK's `workflow.d.ts` had SHA-256
`f0b70b851c91ea6fd3839a1b65d9d25229c4e3659197be1d92ae72da0c77a25f`.
Use the installed host's workflow/extension guide for current APIs.
The session model RPC returns `{list: [...]}`, not `{models: [...]}`.

Private native qualification established:

- A zero-agent workflow paused/resumed with one journaled effect.
- Two independently labelled readers overlapped. After a cold runtime restart,
  the same durable run retained both identities and ran one writer after their
  barrier. Its isolated custom-tool effect happened once.
- Three observed native worker models resolved to `claude-sonnet-5.5`.
  This is evidence from that trial, not a default or model ranking.
- A live-checkout plugin registered its extension once and admitted the intended
  workflow. An invalid store failed before worker dispatch.
- The noninteractive `copilot workflow run` entry admitted that workflow with
  `--plugin-dir` and after isolated local-marketplace installation. Both
  invalid-store runs stopped before workers. That CLI reports local-marketplace
  installs as live sources, not cached copies; remote-cache loading is unverified.
- A real plugin workflow prepared and claimed one private preflight, launched
  a native worker, recorded its start/model identity, validated its report and
  collected it through Python. The deliberately unavailable remote was reported
  as blocked, not success. The workflow itself completed, demonstrating why
  native completion is not development acceptance.
- A real noninteractive publication trial completed implementation, eleven
  task-category reviews, eleven fresh PR-category reviews, commit/push, draft PR,
  initial/final wiki audits and ready status. The PR remains open and unmerged:
  https://github.com/ioncache/copilot-development-e2e-20261128/pull/1.
  Readback confirmed matching commits, audit JSON digest, PR-body links, one
  index row and preserved wiki Home content.
- That corrected trial used eleven assignments and 38 distinct native workers
  across eighteen batches. One reviewer report required preserved-report
  recovery. A PR owner reused stale pre-commit task evidence; acceptance rejected
  it, and a counted continuation completed the separate PR review without
  resetting limits. This was not an intervention-free run. The earlier failed
  trial and its ledger remain unchanged.
- The original missing-check failure was accepted by corrected code using
  genuine, snapshot-bound supplemental verification, without rewriting its
  completed ledger. The corrected native PR report also supplied the new receipt.
  Wiki preflight verified an authenticated dry-run before publication.

The observed reviewer-envelope and late owner-rejection cases now have offline
regressions for deterministic normalization and same-worker acceptance previews.
Those changes were not substituted into the completed trial's pinned executor;
their live-host behavior still needs a new authorized trial.

The draft-first lifecycle and its command runner, publication observation,
focused evidence chain and journaled child refresh have offline regression
coverage, including generated Claude and Copilot job boundaries. They have not
completed a new native qualification run. The earlier publication trial used the
previous lifecycle and does not establish intervention-free draft-first delivery.

The tested APIs were `defineWorkflow`, `joinSession`, `ctx.agent`, `ctx.step`,
`ctx.pause`, and the session's start/wait/detail/pause/resume/cancel operations.
Steps are best-effort at-least-once; agent identity is memoized from canonical
prompt/options, including label. Wait cancellation is not worker cancellation.
Account/extension permissions were scoped to the disposable test.

Qualification is not full issue acceptance. Remote-cache loading, interactive
entry, hook/question interleaving, fix/validation cycles and follow-up issue
publication still require native evidence. Several PR reviewers did not read
the approved input snapshots; the PR owner omitted a separate adjudicator
because no candidates were reported. Structural acceptance does not establish
review completeness or instruction compliance. The trial published a PR and
wiki audits, but no issue, and does not qualify an intervention-free lifecycle.
Native credit settlement beyond a workflow boundary is not an aggregate budget.
