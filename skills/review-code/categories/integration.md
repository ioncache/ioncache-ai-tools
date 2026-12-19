# Integration contracts

Trace actual producer and consumer together across the requested scope.
Parameter, return, error and side-effect contracts must match actual callers.
Check moved/shared code and all affected consumers rather than signatures or
directories in isolation.

Inspect event/webhook ordering, background work, polling, queues and readiness.
A readiness signal must establish the prerequisites its consumer needs, not
merely occur last among the events inspected.

Trace record and configuration producers through their readers, including
normalization, persistence, delivery and resumed consumption. Preserve evidence
and authority at handoffs. Do not assume metadata causes behavior without an
actual consumer implementing it.

Where the coupling exists, also find consumers that reference a changed name or
shape without importing the symbol, because a symbol search misses them:

- serialized field names and API responses read by other services or languages
- database columns and data persisted by older versions
- environment variables and feature flags
- string-keyed or reflective lookups

When such a consumer is outside the readable scope, say so instead of assuming
there is none.

Record the boundaries traced and any missing endpoint or prerequisite evidence.
Source/file union alone does not prove end-to-end semantic coverage.

Build that trace inventory before running a claim probe. Work back from a
validator or stored record to the code that actually constructs and delivers it,
then forward to its final reader. Include unchanged launchers, adapters and
workflow templates when they add an envelope, defaults or instructions.
A minimal documentation object passed directly to a validator does not establish
what the normal runtime sends. Check that path before calling a mismatch a bug.

When `packet.boundary_traces_required` is true, add each relevant trace to
`coverage.boundary_traces`:

```json
{
  "boundary": "<contract traced>",
  "producer": "<actual originating source path>",
  "consumer": "<actual consuming source path>",
  "via": ["<intermediate wrapper or transport source paths, or an empty list>"],
  "candidate_keys": ["<candidate keys supported or rejected by this trace, or an empty list>"],
  "evidence": "<symbols, source references and why these are the actual endpoints>"
}
```

Paths match `coverage.read_log` exactly, including unchanged files outside
`scope_files`. Every declared path needs a whole-file read. Link every candidate,
including rejected ones, and record relevant traces that yielded no candidate.
`coverage.boundary_coverage` explains how these traces cover the assigned changes;
an empty trace list requires source-supported non-applicability and no candidates.
For external endpoints, record inspected boundary-adapter paths and applicable
external-contract evidence, not invented reads of unavailable vendor internals.
Unknown endpoints and unreadable required sources remain omissions and a partial
outcome.

Before returning, close this worklist and run the supplied report precheck.
It catches declared paths lacking reads; you still own discovering the correct
endpoints and explaining trace coverage.
