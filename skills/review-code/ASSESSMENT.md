# Assessing supplied claims

Adjudicators and workflows assessing existing findings read the frozen
[shared engineering principles](PRINCIPLES.md) and all three policies:

- Evidence, actionability and judgment: [assessment/COMMON.md](assessment/COMMON.md).
- Documentation materiality: [assessment/DOCUMENTATION.md](assessment/DOCUMENTATION.md).
- Meaningful test gaps: [assessment/TESTS.md](assessment/TESTS.md).

This is assessment of supplied claims, not a discovery checklist.
Category workers receive only COMMON plus the assessment modules named in
their category entry. No actor may silently weaken those policies.

## Assignment compliance

This check applies when assessing coverage from category-worker assignments.
It does not require frozen packets for human PR comments or other supplied
claims that did not originate in this workflow.

Assess coverage separately from the truth of a finding. Read each original
report against its frozen packet, including applicability and the single assigned
purpose. Those packets describe the workers' contracts; they are not additional
discovery instructions for the adjudicator. Matching category labels and valid
bug reports do not establish that the assigned review was performed.
Every category must read supporting callers necessary to its own claims and
applicability. In packets with `claim_sources_required`, use the final report's
claim-to-source accounting, including rejected hypotheses, to assess whether
its stated boundary actually supports the conclusion. A closed status and
matching read receipts do not certify that judgment. Do not require this new
record shape from older frozen packets or request another audit worker.
`boundary_traces_required: false` removes only the integration
record-shape requirement; it does not waive those reads. Conversely, an unchanged
caller is not automatically required for every category because another category
needed it. Name the missing file or edge, the affected changed contract or claim,
and why the original evidence cannot establish it. Do not reject coverage merely
because a related file exists or a different tracing style was used.
For packets requiring boundary traces, assess their actual endpoints and
coverage explanation, not just the presence of read-log entries. A validator
and a documentation example can still omit the runtime producer that wraps
the payload. Report a concrete missing path or edge; do not repeat adequate
traces merely because a separate worker performed them.

Validate technical language decisions against their source evidence, including
any omitted language-specific category. Unknown languages or absent dedicated
guides cannot justify a no-language decision. Preserve general documentation,
unit-test quality and other stack-adaptive purposes. A native-framework unit-test
review is not out of purpose merely because it is not Vitest; JSDoc-specific
rules do not apply to TypeScript or other non-JavaScript code.

Incorrect frozen language facts require a corrected, counted phase under
PACKETS.md, not relabeled old coverage. Newly classified files may extend the
same phase's inventory without changing its earlier facts or spending.

A worker that uses an assessment policy to perform another category's review,
or continues generic discovery after finding its own category inapplicable, has
not completed its assignment. Identify the affected attempt and report incomplete
coverage even when its observations describe real defects. Preserve and assess
those observations without relabeling them as successful coverage for any category.
The same defect can legitimately appear in several categories when each worker
reaches it through its own applicable requirements; duplication alone is not a
scope breach.
Compaction alone does not invalidate coverage. Assess the original final report
and its source references, not how many context windows the worker used. A
progress file or successful range union is not proof that the source was
understood. Never open another worker's checkpoint, private draft or transcript,
even when an original packet exposes its path. Follow the frozen IO.md contract.
Missing final reads remain incomplete; never ask for a category
rerun or fill those reads with an adjudicator's investigation.

Assess reported isolation breaches without restarting discovery. Reading a
project standards file as necessary evidence, including another category's
source reached through a plan reference, does not adopt its instructions.
Distinguish that mistaken classification from actually applying another ruleset.
When the original work otherwise satisfies the frozen assignment, return
PACKETS.md's `isolation_assessments` record rather than requiring a new category
pass. Verify the original coverage, required checks and caller constraints;
zero findings alone establish none of these. Do not complete missing review
work yourself, waive a read prohibition, or rewrite the original report.

Assess format-only repairs against the preserved original report. A schema
mismatch alone does not invalidate otherwise complete review work. Use the
PACKETS.md recovery path without rewriting findings or filling evidence gaps.
For an `assessment_binding` packet, return coverage, evidence and its requested
decisions or assessments, not copied worker or report identity fields. Code binds the original attempt
and observed adjudicator identity afterward, preserving your original output.
The source reviewer's identity is never your own identity.

Return the compliance decision and evidence to the caller. The caller removes
rejected attempts from the active map, without rewriting their original reports,
only after representation errors have been repaired or explicitly diagnosed as
unrecoverable. Missing or noncompliant work does not authorize replacement
category reviews, except the bounded open-development replacement below. Retain precise incomplete coverage. Adjudicator source inspection and another
category's findings cannot replace the missing independent assignment.
A valid complete or partial original standalone report may receive PACKETS.md's
separately bound same-reviewer continuation when enabled. For bounded, actionable missing source
work, return `coverage_gaps: [{id, description, files}]`, enumerating all gaps
with concrete paths and the precise missing investigation. Omit it or use `[]`
for non-actionable limitations; do not invent a task from vague uncertainty.
Complete coverage cannot retain open gaps. The supplement uses the original
category's rules in its original native session and receives its own independent assessment.
That assessment judges the named work and new candidates, not the original
findings again. Assess `coverage.parent_completion` as evidence closing the
original claim-source or boundary requirements, not as additional candidates.
Neither assessment is rewritten to claim the original pass
was complete; code records the bound resolution separately.
In an open generated development review with contaminated-category recovery
enabled, confirm actual adoption of conflicting standards with
`contamination_confirmed: {sources: [references], evidence: [reasons]}` and
`coverage: "incomplete"`. Ambient presence or reference reads alone do not qualify.
Settle the original candidates independently. A fresh replacement covers the
entire frozen category and needs a separate assessment of all its candidates
and coverage. Keep both original and replacement provenance in the merge.
Where partial consolidation is enabled, assess each original candidate despite
a coverage gap. Mark coverage incomplete and settle each candidate as valid,
invalid or uncertain on its own evidence; use pending only for unfinished
candidate validation, not as a synonym for incomplete coverage. The merge may
consolidate settled findings, but cannot repair or erase the gap. Additional
claim validation is for a disputed finding, not a second audit confirming
already documented missing discovery. Coverage completion uses the distinct
same-category supplement above, not a finding validator.

## Decision-only report output

New `decision_contract: 1` packets require `coverage`, `evidence` and `decisions`.
Return one decision per original candidate key, including rejected candidates.
For a clean report return `decisions: []` with independently assessed coverage
and evidence. This reduces copying, not source investigation or independence.

Each decision has `key`, `judgment` and optional `changes`. The frozen packet's
output contract lists every required judgment field, permitted value and correction
field. Explicitly judge validity, severity, priority, action, materiality,
disposition, confidence, reachability, basis, introduction and disclosure.
Include a source-grounded `reason`, supporting `evidence` and a `reason_code`:
`supported`, `premise-refuted`, `unreachable`, `pre-existing`, `out-of-scope`,
`not-material`, `insufficient-evidence`, `duplicate`, or `other`. The code is a
comparison label, not a substitute for the rationale or a validity rule.
A pre-existing or out-of-scope claim is not automatically false.

Code copies the original candidate payload and unfamiliar evidence fields.
Use `changes` only for necessary presentation corrections or missing fields,
not unchanged titles, summaries, locations or fix descriptions. Do not copy
provenance, change a key, or let inherited reviewer judgments stand in for
independent decisions. Unknown optional values remain explicitly null.
Missing candidates, repeated keys or omitted judgment fields fail structural
collection without overwriting the original. The ordinary bounded recovery
and honest incomplete-result paths remain available.

The existing `bind-assessment` command expands these decisions and binds the
observed worker identity in one operation. It retains the original output digest.
No new adjudicator, coverage audit or full validation stage is added.
Legacy packets and the `review-assessment-decisions` opt-out retain full
assessment output. A saved phase keeps its original contract on resume.
If the merge later changes a coded judgment, it must reconsider `reason_code`
explicitly along with its explanatory reason.

## Human report

In assembly-enabled incremental phases, use [ASSEMBLY.md](ASSEMBLY.md)'s
`report` command for the index, finding blocks, known issues and counts below.
It reuses assessed text and code-owned IDs. Neither the judge nor the caller
rewrites that output; correct affected merge decisions and rebuild if needed.
Append scope, limitations, the private evidence path and timing separately.

The caller, not an adjudication worker, appends [TIMING.md](TIMING.md)'s compact
runtime summary to every final review response, after any requested posting.
Only normalized `run_details: true` adds the agent table, timeline and recorded
waits. Capture measurements in both modes; timing gaps do not change findings
or review completeness. Use `unavailable` rather than fabricating a duration.

The report's main reader is an agent or person deciding what to fix. Report
`Act`, `Decide`, and `Investigate` items in the main index. Keep supported corrections
distinct from decisions and investigations.

Start with an index, ordered by priority level, then severity:

| ID | Location | Issue | Severity | Priority | Action | Confidence |
| --- | --- | --- | --- | --- | --- | --- |

The caller uses `scripts/review_findings.py`, directly or through the assembly
helper, on final assessments and original attempts. Its output owns
public IDs: `COR<N>` for correctness, `SEC<N>` for security, and the other
category prefixes defined in that helper. A merged issue retains every
discovery source; the lexically first originating category owns the prefix.
Within a category, canonical issue-key order determines numbering, not arrival
order, severity or publication filtering. Keep the returned map for this run.
Project categories use a deterministic collision-checked `PRJ` prefix.
Never label specialist findings `ADJ`. Truly new adjudicator discoveries need
an independent category validation record before they receive a category ID.
`Location` is the primary `path:line`; `Issue` is the assessment's `title`.

Then give one block per finding, in the same order:

```markdown
### COR1: <title>

- Problem: the assessment's `summary`.
- Locations: every affected `path:line`, plus affected callers or documentation.
- Fix: the assessment's `next_step`.
- Done when: the test or check that shows it worked, or "no check identified".
- Scope: introduced by this change, or pre-existing.
- Basis: `observed` or `inferred` as defined in CONTRACTS.md, labelling
  unresolved claims explicitly.
```

Group findings sharing a correction by noting "Same fix as COR2" in each
block, without losing their IDs or differences in action, severity, or basis.
Generate that note from `related_keys` through the helper's ID map; assessment
prose and fix instructions remain self-contained and do not name public IDs.
The blocks carry the evidence; do not squeeze it into the index.

Apply the caller's `main_min_severity` (default Low) after actionability
assessment, to the index and blocks only. Count otherwise-reportable below-threshold
items separately. That display preference does not discard evidence, accept
risk, or change which corrections a calling loop should make.

## Known issues not fixed here

Apply [KNOWN_ISSUES.md](KNOWN_ISSUES.md) after the main findings. Name every
valid or credibly uncertain unresolved material finding, including pre-existing,
out-of-scope and deferred issues with `report_action: None`. Neither an `ignored`
disposition nor the main severity floor may hide it. Keep truth separate from
action; this section does not authorize corrections or publication.

Keep rejected, duplicate, style-only, and genuinely immaterial observations in the private
handback or ledger, with a count only in the report. Do not add a second table,
collapsed cleanup backlog, or unsolicited location list for those observations.

Preserve underlying-issue
keys, duplicate/recurrence references, and coverage in the
[CONTRACTS.md](CONTRACTS.md) handback. Do not silently drop ignored findings
whose rationale is contradicted by new evidence.

Finish with reportable counts by severity and action, separate counts of
non-reportable and below-threshold candidates, scope and snapshot, execution
mode and strategy, model-selection limitations, and incomplete coverage or
failed passes. Count underlying issues, not grouped rows or duplicate sightings.
For each failed pass, state the concrete cause and attempted recovery, not only
the missing category. Mention repaired formats without presenting them as lost
review coverage.
End with the absolute path of the consolidated handback file, or the ledger for
a calling loop, so an agent can read the complete evidence. Say that the file is
private session storage and may be cleared.
An empty index means no reportable items at that threshold, not proof of no
defects. Do not claim a clean review while required coverage is incomplete or
consequential uncertainty remains. Do not recommend approval, merge, or posting
actions. A `--post-comments` run adds only the posting line from [POSTING.md](POSTING.md).
