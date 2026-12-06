# Script-owned report handoffs

After SETUP.md, use `review_dispatch.py` for routine standalone collection.
It composes the existing record checks, independent-assessment packets, identity
binding and assembly. It never launches, messages or stops workers, chooses
findings or posts comments. Native tools remain authoritative.

## Deliver native events

Resolve `../../scripts/review_dispatch.py` relative to this installed skill:

```sh
python3 -B "/absolute/plugin/scripts/review_dispatch.py" \
  "/absolute/private/launches.json" --event "/absolute/private/native-event.json"
```

`--event -` reads JSON from stdin. Each event has exactly `id`, `type` and
`data`, using RUN.md's schema. Preserve a stable delivery ID across retries.
Do not fabricate terminal events from report-file existence.

```json
{
  "id": "native-register-security-initial",
  "type": "register",
  "data": {
    "assignment": "security-initial",
    "worker": "ACTUAL_NATIVE_WORKER_ID",
    "source": "Actual native launch tool return"
  }
}
```

Use the assignment from the launch action, not an invented retry name.
On native completion, retain the original notification in an immutable private
file and submit:

```json
{
  "id": "native-terminal-security-initial",
  "type": "terminal",
  "data": {
    "assignment": "security-initial",
    "status": "completed",
    "source": "Actual native terminal notification",
    "native_at": null,
    "evidence_file": "/absolute/private/security-native-terminal.json",
    "failure_kind": null,
    "work_started": null
  }
}
```

Keep unknown timestamps and work-start evidence null. A failed native outcome
uses `status: failed` and observed `failure_kind: startup` or `runtime`;
cancelled work uses `status: cancelled`. See RUN.md for sourced timestamps,
`work-started`, `usage`, and `abandon` events. Those five event types are accepted;
allocation, verification, posting and closure are not native inputs to this helper.
`--provenance FILE` optionally supplies RECORDS.md's observed `observation`
(`model`, `effort`) and `harness` (`name`, `version`) objects. Requested settings
are not observations.

## Consume the next-action manifest

The JSON response names the retained `handoff`, `adjudication`, `progress`,
`waiting` assignments, failures and next `actions`. Code checks each completed
report immediately, retains the original, and reserves its independent report
adjudicator without waiting for other category workers.
For decision-only packets, binding also expands explicit judgments from the
original candidate data. The caller does not reconstruct full assessments.
Named actionable coverage gaps prepare one bounded same-reviewer continuation
and then its independent report assessment under PACKETS.md. A `launch-native`
action with `continue_from` resumes the observed worker of that original
assignment, never a fresh context. Confirm its previous process is terminal
before resuming. Unknown or unavailable session identity leaves the gap open.
The helper does not merge while a reserved supplement is still pending.
Disabling coverage recovery after reservation does not establish nonlaunch.
Reconcile that reservation before abandoning it or collecting its existing worker.

| Action | Caller responsibility |
| --- | --- |
| `launch-native` | Resume the original worker when `continue_from` is present; otherwise dispatch the exact `prompt` in a fresh native context. Use the returned `selection` and `selection_role`; disclose actual choices. Deliver native registration and terminal events through this helper. |
| `reconcile-native` | This reservation already existed. Resolve it against native history and your dispatch queue. Register an already-launched worker; dispatch only if positively established never launched. Never blindly replay a launch. |
| `reconcile-disabled-recovery` | Coverage recovery was disabled after reservation. Record `abandon` only with positive nonlaunch evidence. Otherwise register and collect the existing native worker. Never replace it. |
| `posting-context` | Apply POSTING.md's eligibility check. Supply `--posting FILE` with `base`, `reviewed_commit`, `merge_base`, and `prior_threads`, or `{"skip": "actual ineligibility or skip reason"}`. This does not publish. |
| `claim-validation` | Use PACKETS.md's existing bounded validation and assembly path for the named pending claims. Retain the helper's projections as inputs; do not overwrite originals or rerun discovery. |
| `recover-report` / `recover-merge-input` | Read the exact error. Use PACKETS.md's direct recovery path for representations and retained evidence. Missing evidence remains incomplete, not permission to invent it. |
| `merge-direct` | Report assembly is disabled. Use the existing full-assessment merge protocol, retaining independent workers and exact source references. |
| `finalize` | Use this action's checked `handback`, `adjudication`, `checks` and `outcome`. Finish permitted posting or record its skip, terminal cleanup and optional native import under RUN.md, then close the log and render timing. Do not launch another audit or repeat the helper's final source check. |

With no new actions, wait only through the host's supported notification
mechanism for the listed running workers. Do not poll this command. If no work
can continue, use RUN.md to retain processed failures and close an honest
incomplete/systemic result. Do not wait forever for missing evidence or make
another roster.

When all required reports have independent, settled assessments, the helper
prepares one merge packet under ASSEMBLY.md. On its native completion it binds
the observed merge identity, applies explicit decisions, checks final assignments
and source identity, and records verification. Rejected candidates and unknown
evidence fields remain retained. Coverage gaps and source drift cannot become
complete outcomes. An eligible successful startup retry can satisfy its original
assignment while the failed attempt remains in history; completion checks active
category coverage, not success of every superseded discovery attempt.
The caller still owns exceptional claim validation and
supplemental findings; use the direct protocols for those paths.

## Resume and recovery

After closing the log, execute a final action's `comparison_command` when present.
It retains the private comparison snapshot under [COMPARISON.md](COMPARISON.md).
This is code-only evidence capture, not another agent or acceptance gate.
If capture is unavailable, retain the original reports and deliver the review.

Run the same command without `--event` to resume from saved native evidence.
Do not call SETUP.md to obtain another phase or reallocate outputs. Registration,
report collection, assessment binding and merge preparation are idempotent.
Returned files are immutable projections; their paths can change as new evidence
arrives. Use the newest response, especially the final action's checked files.
Never edit an earlier projection or an archived original in place.

Syntax recovery obeys `review-report-json-recovery` and retains original-byte
identities. It cannot supply missing reads, candidate judgments or native
completion. An archive warning does not prevent independent assessment; retain
the original and retry archive import. On lock contention or interrupted writes,
retry the same event after the writer finishes. No helper error grants permission
or requires another discovery run.

A completed supplement that fails only completion-evidence checks, with no
retained assignment progress to recover, is retained as rejected/incomplete.
Its unchanged report stays in attempt history but cannot satisfy active coverage.
The helper merges settled original findings with the original gap still visible;
it does not launch a replacement reviewer. Identity/format failures and outputs
with retained progress remain on the existing report-repair path.

`review-dispatch` independently disables this convenience path. Disabled
lifecycle logging, aggregate adjudication, controller-pinned requests without a
setup manifest, and unsupported cases use PACKETS.md, RUN.md and RECORDS.md
directly. `enabled: false` explains that fallback, not an invitation to re-enable
a setting. An unavailable helper leaves native work and originals intact.
Opt-outs do not relax isolation, no-rerun, coverage or finalization requirements.
