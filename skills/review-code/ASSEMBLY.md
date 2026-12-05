# Judge decisions and code assembly

With incremental adjudication and `configuration.report_assembly_enabled`,
the merge adjudicator verifies evidence, selects canonical findings, resolves
duplicates and contradictions, and owns final severity, priority and action.
Code constructs the report. Do not ask the merge adjudicator to reproduce complete
assessment records, evidence arrays, coverage summaries or report identities.

This changes neither discovery nor independent report assessment. Read every
prepared assessment, then consult original reports and source for a specific
cross-report conflict, missing support or necessary correction. Do not repeat
each report adjudicator's coverage audit or adequate premise research. Original
reports remain available by reference, not a mandatory second bulk-read pass.
Do not replace verification with agreement, shorten evidence, change category
coverage, or add another model pass. Posting-specific fields still belong to
the merge adjudicator, not category reviewers or earlier report adjudicators.

## Prepare the merge adjudicator's inputs

After `merge_ready`, the caller runs the installed helper:

```sh
python3 -B "/absolute/plugin/scripts/review_assembly.py" prepare \
  "/private/plan.json" "/private/handoff.json" "/private/adjudication.json" \
  > "/private/merge-input.json"
```

Save stdout to a private `merge-input.json`. If posting is eligible and requested,
add `--posting "/private/context.json"` using POSTING.md's existing context.
Otherwise omit it; do not prepare posting wording for a non-posting review.
The helper reads records and emits JSON; it does not write files, launch
workers, decide validity or publish.

Give the merge adjudicator this input, the original report/assessment paths and
assessment policy, and the phase's frozen copy of this contract.
Each input record has `ref: {attempt, key}` and its unchanged `assessment`.
The pair identifies an original candidate unambiguously even when different
workers chose the same issue key. These references are not public finding IDs.
The input identity covers the selected records, phase, snapshot and posting
context. Keep this file unchanged throughout judgment.

With the default `review-partial-consolidation` setting, `merge_ready` means all
original reports passed structural checks and every candidate has a settled
independent assessment, not that all assessed category coverage is complete.
The prepared `coverage` record retains incomplete attempts and their original
coverage evidence. Consolidate these findings without rerunning reviewers or
having validators fill missing discovery. Completed coverage supplements add
their candidates and independent assessments without replacing originals.
`coverage.resolutions` binds each resolved original attempt to its supplement
and assessment; unresolved gaps still force an incomplete result.
For the open-development contaminated-category exception, a resolution has
`kind: "category-replacement"`. It retains the original assessed candidates and
adds the full-category replacement's independently assessed candidates. It does
not relabel the contaminated original as complete or erase consumed rounds.
Pending candidate validation, missing
reports, invalid bindings and incomplete attempt history still prevent merging.

An incomplete coverage record forces the assembled review outcome to
`incomplete`, even when the merge judgment is complete. Render and deliver that
report with its gaps; it cannot establish development acceptance or be posted.
Do not prepare posting-only fields for this known-incomplete report, even when
the original posting context is retained in the input.
Do not launch another merge merely because the final completeness check exits 1.

## Judge output

Write one decision for every input record, including rejected and duplicate
observations. A clean review has `decisions: []`, with its coverage judgment
in `summary` and `evidence`. The required shape is:

```json
{
  "schema": 1,
  "input_identity": "<merge-input.identity>",
  "worker": null,
  "outcome": "complete",
  "summary": "<cross-report judgment and remaining limitations>",
  "evidence": ["<support for that judgment>"],
  "decisions": [
    {
      "record": {"attempt": "<original attempt>", "key": "<original candidate key>"},
      "reason": "<why this assessment stands>"
    }
  ]
}
```

Use `worker: null` only for unexposed native identity. The caller retains its
own observed identity under the existing worker contract. The merge adjudicator must be
independent of every supplied discovery, assessment and supplemental validator.
`outcome` describes whether this judgment is finished. Code retains any original
coverage gaps independently; a finished judgment cannot turn them into complete
review coverage. Keep the summary explicit about those limitations.

Omitted `changes` means keep the assessment fields unchanged. To reject,
reprioritize or correct an assessment, add `changes` containing only the
affected CONTRACTS.md fields. Changes to validation, disposition, severity,
priority level, action or materiality must include the revised assessment
`reason`. If the assessment has a `reason_code`, explicitly reconsider that code
too; do not carry a supporting code into a changed rejection by omission.
Keep dependent wording consistent, but do not rephrase sound text
for style. Unknown original extension fields remain untouched. If a changed
assessment had a `public` presentation, explicitly renew it or set it to null;
earlier disclosure clearance does not cover changed content.

Use `validation: invalid` and `report_action: None` for a refuted claim.
Keep credible unresolved material issues visible with their appropriate
judged action; an ignored disposition alone does not hide them. `pending`
findings require `outcome: incomplete`, never invented completion.

For duplicates, add `duplicate_of: {attempt, key}` pointing directly to the
selected canonical record. Decision entries allow only `record`, `reason`,
`changes`, `duplicate_of` and `related`. Do not add assessment fields such as
`reason_code` beside `record`; `duplicate_of` already records the relationship.
The target must remain a valid or uncertain material
finding. No self-reference, chains or cycles. The helper unions the group's
discovery references, retains every original assessment, and gives the duplicate
entry a private unique key. It does not concatenate evidence or decide that
similar strings describe the same issue. Choose the best existing canonical
record; explicitly amend only fields needed to represent the reconciled issue.
If distinct canonical issues have colliding keys, explicitly change one `key`.

For shared corrections, supply `related: [{attempt, key}, ...]` using other
canonical records. Explicitly select existing nonempty relationships too;
the helper must not guess how they survive deduplication. Public numbering
and relationship formatting remain code-owned.

When `posting` is present and coverage is not incomplete, provide missing or
corrected `anchor`, `suggestion`, `prior_thread`, `effort` and `fix_steps` in `changes` for reportable canonical
records. Explicit nulls remain valid where CONTRACTS.md allows them. The
helper must not invent an anchor, suggestion, sensitivity or correction.
Do not copy unchanged titles, summaries or evidence into the decision.

## Assemble and display

Save the merge adjudicator's original output as `judgment.json`. Run the same inputs:

```sh
python3 -B "/absolute/plugin/scripts/review_assembly.py" assemble \
  "/private/plan.json" "/private/handoff.json" "/private/adjudication.json" \
  "/private/judgment.json" > "/private/consolidated-handback.json"
```

Repeat the same `--posting` argument when used during preparation. Redirect
helper stdout to the private output file rather than returning its full JSON
to the model for transcription.
Save stdout as the private consolidated handback. The output contains
the original request, `attempts`, canonical and non-reportable `assessments`,
the `ids` map and the code-generated `merge` receipt with the original decisions.
It also retains the complete `adjudication` state, including unchanged source
assessments. Extract it mechanically for PACKETS.md's final check:

```sh
python3 -B "/absolute/plugin/scripts/review_assembly.py" adjudication \
  "/private/consolidated-handback.json" > "/private/adjudication-final.json"
```

Pass that generated file to `review_assignments.py check --adjudication`.
Do not manually transcribe the receipt or original reports.
The checker recomputes assembly against current selected assessment records.
Changed inputs need renewed judgment of affected records, not repeated discovery.
Repair a malformed decision or missing field through the existing same-purpose
worker; never silently fall back to unvalidated content or discard originals.

For standalone SETUP.md runs with `review-canonical-output` enabled, close the
run log under RUN.md and render the complete local response:

```sh
python3 -B "/absolute/plugin/scripts/review_report.py" report "/private/launches.json"
```

Deliver that output unchanged. It includes scope, findings, selection and
limitations, publication status, runtime and full artifact paths. Do not append,
summarize or reformat those sections. `--format json` exposes the same sealed
document for a code-owned display. Rendering does not prove that a host's later
model-written chat answer is identical; retain the generated artifact as the
authoritative report when direct display is unavailable.

For direct/legacy callers or the independent canonical-output opt-out, render
the local findings without a model rewriting them:

```sh
python3 -B "/absolute/plugin/scripts/review_assembly.py" report \
  "/private/consolidated-handback.json"
```

Pass the caller's display floor with `--min-severity High|Medium|Low`.
Append caller-owned scope, execution/selection limitations, the private handback
path, and TIMING.md's output. These metadata do not authorize changing findings.
Keep request identity, assignment-map and coverage references, final snapshot
comparison, `adjudication_file` and `timing_file` in the handback metadata.
The independent known-issues setting still controls its named section.

For requested posting, generate the existing posting-helper input:

```sh
python3 -B "/absolute/plugin/scripts/review_assembly.py" post-input \
  "/private/consolidated-handback.json" "/private/context.json" \
  > "/private/post-input.json"
```

Use that output for POSTING.md's existing build, inspection and publication
steps. No new publication authorization or change to disclosure policy.

## New discoveries, old phases and opt-out

A genuinely new merge discovery needs the existing independent category
validation before it can enter a complete report. Retain the original discovery
and return incomplete while that validation is pending. After validation, pass
`--validated "/private/validated.json"` to both preparation and assembly.
This file is a list of `{attempt, assessment}` pairs: a separate frozen category
validation attempt with its original specialist record and the validator's
identity-bound full assessment. Record the observed worker as a `validator`
in `other_workers`, not another active category-coverage attempt. Preserve
existing review work and dispatch limits. A new input identity requires a
fresh judgment over the updated inputs, not a fresh discovery roster.

`review-report-assembly` is independently enabled by default. Its setting is
frozen for the phase. Disabled assembly or aggregate adjudication retains the
existing full-assessment merge contract. Older phases without the setting
remain on that contract; do not relabel their receipts or reset consumed work.
`review-partial-consolidation` is separately enabled by default and frozen for
new phases. Disabled or absent in a saved phase, it preserves the requirement
for complete assessed coverage before assembly. It has no effect without
incremental report assembly.
Assembly failures leave original evidence and other authorized work available.
Successful structural checks prove neither semantic truth nor a live speedup.
