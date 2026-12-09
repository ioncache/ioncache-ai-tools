# Owned publication

Use the pinned operation only for the active `draft`, `publish`, `draft-status`
or `ready` assignment. It does not write prose, review disclosures, select
checks, or authorize any action. Use the explicit decisions and approved
constraints for this run.

Write a private JSON file with exactly `commit`, `create`, and `edit`.
`commit` is the assigned `before.head`, except for `draft-status`, which uses
`progress.published.commit`. For an initial draft, `create` is the reviewed
`{"title":"...","body":"..."}` and `edit` is null. If a matching draft already
exists, the creation content is not used to rewrite it. For an existing PR,
set `create` to null. Use `edit: null` for no description change.

To request a scoped edit, take a fresh observation with the pinned
`scripts/pr_description.py observe <exact PR URL>` command. Supply
`edit: {"observed":..., "edits":[{"before":"...","after":"..."}], "title":null,
"owned_known":null}`. Supply only reviewed exact regions, not a replacement
body. The `ready` and `draft-status` roles cannot change the title. To change
the publisher-owned known-issue section after applying the disclosure guidance
in [FOLLOW_UPS.md](FOLLOW_UPS.md), set `owned_known` to
`{"before":[...],"after":[...]}`. Each list contains the exact complete
section bytes (including its heading and trailing newlines), or is empty if
the section is absent. Also include the actual scoped replacement in `edits`.
This never allows editing audit markers or checklists.

The operation verifies the approved remote and base, reuses the same PR,
observes the git and GitHub head, and checks published-head evidence, current
required GitHub check contexts, and any applicable wiki audit before
readiness. Required contexts must be present and pass on the current test
merge commit when it reports checks, or on the head otherwise. Missing or
unavailable policy or status evidence leaves the PR a draft. It never merges, enables auto-merge,
forces, or pushes from `draft-status` or `ready`. Follow-up issue decisions
and reporting remain separate.

Copy `data` from the successful result into the development report. On
interruption, inspect the private receipt and reuse the exact request on the
same active assignment. If the retained observation no longer matches, stop
that effect, report the observed branch/PR and what changed, and use the
existing assignment reconciliation flow for new evidence. A lost response is
not authorization to create a replacement or retry with fresh content.
GitHub does not make the pre-read and the description or readiness write
atomic. The helper checks the returned state and reports discrepancies instead
of blindly repeating a mutation.
