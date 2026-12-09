# Import retained review handbacks

The outer loop owns this operation. It does not launch workers, perform a
review, settle a disputed claim, select a fix or change the reviewed worktree.

When recording `start_review`, put the exact frozen plan under `phase_plan`
in the JSON-encoded `reason`. For focused plans and open-phase revisions, put
the same `phase_plan` field in the latest existing interrupted `stop` checkpoint
and `resume` before dispatching as usual. Keep other checkpoint facts including
consumed attempts. Do not add a second `start_review` or `fix_done`.

Keep the original plan, raw handoff (`history_complete`, `attempts`, `active`,
`other_workers`) and normalized adjudication (`reports`, `merge`) in private
artifacts. Use the artifacts returned by the shared review-code workflow, not
the rendered findings or model-transcribed copies. Incomplete work can have
no adjudication yet; omit that input when absent. Use the original manual
mapping in LEDGER.md for an unsupported older checkpoint or aggregate result.

Create the owner JSON with these exact top-level fields:

| Field | Owner input |
| --- | --- |
| `actor` | The actual outer-loop author. |
| `observations` | One `{attempt, candidate, issue, summary, severity, locations}` per candidate in each retained attempt, including historical, duplicate and rejected candidates. Use the same `issue` key for observations of the same underlying behavior; use explicit severity and a list of source locations. |
| `decisions` | One `{issue, validation, disposition, severity, reason, assessment, independent, fix_eligible, accepted_risk}` per issue requiring settlement. Use the retained final assessment key when the assembly covers the issue. When it does not (for example, a finding raised only in a superseded attempt), supply a complete structured independent assessment keyed to the ledger issue. `validation` must match that assessment. `independent` is `{worker, source, evidence}` with observed identity or `null` and evidence text entries. Keep `accepted_risk` null unless actually authorized; `fix_eligible` is an explicit Boolean. |
| `checks` | Existing schema-1 verification check records for a full review. Use `[]` for focused review because its checks are in `fix_done`. |
| `incomplete` | `null` for complete coverage with settled decisions; otherwise `{outcome, reason}` and empty `decisions`. A focused review can stay incomplete when independent impact evidence is missing or mismatched. Use the existing blocked/interrupted/failed/stalled semantics. |

Resolve `../../scripts/review_handback_import.py` from this skill's directory
and run from the reviewed worktree:

```sh
python3 "/absolute/plugin/scripts/review_handback_import.py" "$LEDGER" \
  --revision "$REVISION" --plan "$PLAN" --handoff "$HANDOFF" \
  --adjudication "$ADJUDICATION" --owner "$OWNER_DECISIONS"
```

Use the exact ledger revision and do not change the retained files after an
attempt. The importer rechecks coverage and snapshot, archives the input
bytes, and commits the batch without partially advancing events. For a
dispatcher-backed phase, keep the original scratch directory and lifecycle log.
Completion requires its final verification, matching assembly and assignment
checks, and unchanged source evidence. If verification is incomplete or
unavailable, recover the existing evidence or import a non-success outcome
without decisions. If interrupted
or a response is lost, rerun with the same files and original revision. This
can finish publishing the exact witnessed batch or return its existing receipt.
Do not reconstruct events, create a replacement run or reset allowances.
If a different writer advanced the revision, read `status` and reconcile the
current phase rather than substituting a new revision blindly.

When disabled, use the existing manual event mapping. If the staged handback
exceeds the recovery size limit, the importer rejects it before changing the
ledger history. Verify the revision remains unchanged before using manual
mapping. Do not switch to manual events to repeat an attempted import.
