# Preparing and checking category packets

The caller resolves `../../scripts/review_assignments.py` relative to this
installed skill. It reads JSON and writes JSON to stdout, never launches models
or creates a state store. Keep request, plan and result files in caller-owned
private storage outside the reviewed tree. Allocate that storage through
[RECORDS.md](RECORDS.md); this packet helper remains storeless.
New standalone Git invocations normally use [SETUP.md](SETUP.md) and
[DISPATCH.md](DISPATCH.md) to compose preparation and returned-report handling.
This file remains the direct interface for pinned callers,
exceptional scopes, returned-report processing and recovery.

Before preparing packets, complete the caller's
[pre-launch readiness](ORCHESTRATION.md#pre-launch-readiness) for authoritative
inputs and native lifecycle controls. Preserve applicable source roles and
limitations in the existing request fields below; do not add helper schema
fields or treat successful packet preparation as proof of readiness.

```sh
python3 -B "/absolute/plugin/scripts/review_assignments.py" prepare "/private/request.json"
python3 -B "/absolute/plugin/scripts/review_assignments.py" prepare "/private/revised-request.json" \
  --previous "/private/plan.json"
python3 -B "/absolute/plugin/scripts/review_assignments.py" packet "/private/plan.json" security \
  --assignment "security-startup-retry" --result-file "/private/security-startup-retry.json"
python3 -B "/absolute/plugin/scripts/review_assignments.py" check "/private/plan.json" "/private/handoff.json"
python3 -B "/absolute/plugin/scripts/review_assignments.py" check-report "/private/plan.json" "/private/attempt.json"
python3 -B "/absolute/plugin/scripts/review_assignments.py" check-result "/private/packet.json" "/private/result.json"
python3 -B "/absolute/plugin/scripts/review_assignments.py" launch-prompt \
  "/private/packet.json" --role category-reviewer
python3 -B "/absolute/plugin/scripts/review_assignments.py" assessment-packet "/private/plan.json" \
  --role report-adjudicator --assignment "assess-security" --result-file "/private/assess-security.json" \
  --attempt "/private/security-attempt.json" \
  --input "/private/security-packet.json" --input "/private/security-result.json"
```

For new category and assessment packets, `launch-prompt --compact` emits the same
isolation marker and points to their frozen `execution_instructions`. Category
packets carry continuation and precheck instructions plus helper paths.
Assessment packets instead require their own output contract; never run the
category result checker on an assessment. Older packets without
that field must use the full launch prompt; never retrofit dispatched packets.

Persist each returned object before using it. Do not use `packet` to create
extra allowances: it derives an immutable assignment, not permission to launch.
Exit 2 means malformed/unavailable inputs; repair them or return incomplete.
Check exits 1 for structurally incomplete coverage, 0 for structural success.
Neither result changes host permissions or establishes a completed review.

## Request and frozen plan

Prepare requires `objective`, `kind` (`full` or `focused`), `target`, `base`
(nonempty `not applicable` when appropriate), `snapshot` (the pinned identity),
`root` (absolute consuming worktree), `files` (complete candidate-file list),
`constraints` (explicit read/tool/check limits), `scratch_directory` (absolute),
and the normalized `review_options` from OPTIONS.md.
Include the record helper's `run_id` for new centrally stored phases.
It is copied into each packet and cannot change during a phase revision.
Older plans and opted-out or fallback runs may omit it.

Optional fields are:

- `project_categories`: additional descriptors with `id: project:<slug>`,
  `title`, `source`, `source_identity`, complete `content`, `applicability`,
  and `exceptions` (an explicit list). An objectively language-specific purpose
  may declare a lowercase `language` prerequisite; general purposes omit it.
- `project_sources`: same-purpose requirement records containing `category`,
  `source`, `source_identity`, complete scoped `content`, `applicability`,
  and `exceptions`. Keep original-source identity separate from excerpt identity.
- `exclusions`: only user instructions, with `category`, `authority: user`,
  original `instruction`, and its `source` provenance. Empty by default.
  Never ask for a category selection or generate exclusions from applicability.
- `language_inventory`: candidate paths mapped to `{languages, evidence}`.
  `languages` is a list of lowercase language names; use `javascript` for
  JavaScript/JSX and `typescript` for TypeScript/TSX. Include each actual embedded
  source language. `evidence` identifies the inspected source or language-tool
  result and what it establishes. Use an empty list only for verified non-source
  content, not an unfamiliar language. Omit unclassified files.
- `replacement_rounds`: a retained finite nonnegative ceiling; default 1.
  This never authorizes more than one immediate startup retry or any repeat of
  review work. RUN.md's invocation-wide policy also applies to legacy plans.
- `category_context`: category IDs mapped to `{history, settled_decisions}` lists.
  Supply only that category's relevant prior dispositions and settled requirements,
  never sibling discovery outcomes or the implementation conversation.
- `premises`: immutable third-party source records from CONTRACTS.md, or an
  empty list. The helper validates their identities, not truth. Later evidence
  stays separately retained; it does not rewrite dispatched packets.
- `correction`: required for a focused request, with `before` and `after` snapshot
  IDs and `delta` containing the complete records from the ledger's correction
  diff. `after` must equal the request snapshot. Full requests omit this field.

The helper combines the shipped catalog with project descriptors, applies
independent `configuration.review_features`, and freezes the effective registry,
request, technical-applicability decisions, replacement bound and one packet per
required category.
Writing-skill opt-outs cannot remove review coverage.
General categories remain required regardless of the language inventory.
For an explicit language prerequisite, one evidenced matching source establishes
`applicable`. Only classification of the entire candidate inventory without a
match establishes `not_applicable`. Otherwise the decision is `unknown`.
Neither `unknown` nor `not_applicable` launches a language-specific worker;
`unknown` remains unresolved coverage while other categories proceed.

Inspect actual source languages, including embedded scripts, rather than assuming
all files share the repository's main language or treating a file extension as
complete evidence for mixed-language content. A language prerequisite is met
only by that language, not a related one. A missing language/framework guide is not evidence of language absence.
The caller records source facts, not a predicted usefulness judgment.

The current phase-plan schema is 4; the catalog and ledger event schemas are
unchanged. Schema-1 plans lack the applicability contract; schema-2 plans lack
the complete policy snapshot and phase namespace; schema-3 plans lack the
structured read/check and incremental-assessment contract. None can be silently
upgraded. Preserve their original evidence and consumed work, then use the
existing counted reconciliation/new-phase path if authorized and within limits.
An unavailable new phase leaves coverage incomplete, not a fence on other work.
Fingerprints use SHA-256 over canonical sorted JSON, including full frozen
instruction strings, not a claim that source provenance has been independently
authenticated. Keep source contents, not just hashes and paths.

Each fresh `prepare` generates a `phase_id` and includes it in initial report
filenames, so even unchanged-snapshot phases can share a scratch directory
without overwriting reports. `phase_id` is plan metadata, not a request option.
Resume with the saved plan and `--previous`, retaining its namespace and packets;
do not prepare a fresh phase to reset consumed work.

The plan's `policy_resources` stores the shared engineering principles, protocol,
assessment contract, common assessment policy and
every assessment module referenced by the registry, including disabled or
language-unresolved categories. Category source contents remain in the registry.
Later packets use these stored resources, never newer installed policy text.
Do not retrofit a previously unrecorded resource onto already dispatched work
or use a policy change to rerun the roster.

Each packet carries `assignment`, `review_type`, target/base/snapshot/root,
objective/kind/constraints, `candidate_files`, `scope_files`, `result_file`,
`instruction_set`, `technical_applicability`, its category-only `context`, the focused `correction` when
applicable, and `identity`.
The packet also carries effective `checks` (`targeted` or `source`) and
the frozen `premises`, plus `research` with the private directory, root,
snapshot and run identity. These do not grant broader authority than caller limits.
Its instruction set includes source contents,
applicability, scoped project precedence and its own identity.
Send those contents as the instructions. Do not tell the worker to load the
writing wrapper, full catalog, composer or a preset general reviewer.
The full plan retains the original language evidence; a dispatched packet
records the matching and unclassified paths at its preparation time. Matching
language somewhere does not apply that language's rules to every candidate.

New packets set `boundary_traces_required` for integration. This is part of that
category's coverage contract, not an additional review purpose or an instruction
to run probes. Its existing category opt-out still removes the assignment.
False waives only this record shape, not supporting-caller reads needed by any
category. Record identified callers in `coverage.caller_files`; complete results
require whole-file receipts for all those paths.
The plan's `read_contract: 1` freezes this requirement, including for categories
enabled later in the phase. Saved schema-4 plans without this marker retain
contract 0; resume does not retrofit requirements onto their old instructions
or relabel historical coverage.
Persist each exact packet separately and give its worker the absolute packet
path and `check-result` argv before launch. Do not send the full plan merely
to let a specialist validate its own result.

### Durable work progress

New category packets name `progress_file`, derived from their unique result
path, or null under the independent `review-work-progress` opt-out. Frozen old
packets remain unchanged on resume. The coordinator supplies the generated
launch prompt and exact packet path; native development batches materialize
the individual packet beside its result as `<result_file>.packet.json`.
Do not improvise capacity instructions or share another worker's progress.

```sh
python3 -B "/absolute/plugin/scripts/review_work.py" status "/private/packet.json"
python3 -B "/absolute/plugin/scripts/review_work.py" checkpoint "/private/packet.json" --input -
python3 -B "/absolute/plugin/scripts/review_work.py" report "/private/packet.json" --input -
```

`checkpoint` accepts a JSON object on stdin with optional `reads`, `callers`,
`caller_exclusions`, `claim_sources`, `rejected_hypotheses`, `candidates` and
`notes`. For example:

```json
{
  "callers": ["src/native-caller.py"],
  "reads": [{"path": "src/example.py", "start": 1, "end": 80, "evidence": "Actual untruncated view of lines 1-80"}],
  "candidates": [{"key": "stable-draft-key", "evidence": "Retained claim and source references"}],
  "claim_sources": [
    {"key": "stable-draft-key", "paths": ["src/example.py", "src/native-caller.py"],
     "status": "open", "reason": "Trace the actual runtime wrapper before deciding the claim."}
  ],
  "notes": ["Next: trace the caller before deciding whether this candidate is valid."]
}
```

Use actual one-based inclusive returned ranges, not requested ranges; `0..0`
represents a verified empty file. Overlaps are unioned. Additional necessary
callers can use absolute paths when already allowed by the assignment.
Native read ranges without a read-time fingerprint remain self-reported: the
helper labels its hash as checkpoint-time, not proof of the bytes read earlier.
If the native read itself captured the whole-file hash and line count, include
`source: {"sha256": "<read-time hash>", "lines": 80}` in that receipt. The helper
rejects changed source before crediting those ranges. Do not supply a later hash
as read-time evidence. Batched receipts already bind their delivered source.
Register known caller paths before reading them. The durable worklist remains
pending through compaction until actual full-file receipts cover it.
To correct a typo or a caller proven irrelevant, supply
`caller_exclusions: [{"path": "old/path", "reason": "source-grounded explanation"}]`.
The helper removes that planned caller and retains the decision history in the
checkpoint and final coverage. This cannot waive owned files or declared
boundary endpoints. Re-add a caller if later evidence makes it necessary.
Candidate updates replace only that stable key; omitted candidates and notes
remain available. Complete each retained candidate's actual evidence and final
disposition rather than losing it during compaction.
Claim-source and rejected-hypothesis updates also merge by stable key and survive
compaction. Each rejected hypothesis has `key` and `reason`; unknown extension
fields are preserved. A source entry has `key`, `paths`, `status` and `reason`.
Supplying a saved key as a rejected hypothesis moves it out of candidates;
supplying it as a candidate reopens it and removes the old rejection. This
applies to checkpoint updates and final drafts without removing its source trace.
Supply only one classification for a key in each update. Omitted keys remain
retained; an ambiguous update leaves the previous checkpoint and report intact.
Open entries may have no known paths yet; complete entries need source paths.
Those paths join the pending read inventory even when not listed in `callers`.
An exclusion cannot waive a path still referenced by a claim; correct that
claim's boundary with source evidence if it was mistaken.
`status` returns remaining ranges, unavailable/changed sources, completed
read-log entries, open claims and this worker's retained drafts. It never reads siblings.
Unavailable sources remain incomplete while other work and the saved evidence
stay accessible. Restoring the original source permits the same work to continue.

`report` accepts the ordinary complete draft result, merges retained candidates
by key and derives `coverage.read_log` from receipts. It uses the existing
result checker before writing the exact result destination. Missing required
reads cannot produce a complete report. A genuinely partial report remains
partial and returns exit 1; malformed inputs return exit 2. A successful
record check proves structure, not comprehension or native completion.
New plans freeze `read_contract: 2` and `claim_sources_required`, enabled by
default through `review-claim-sources`. Disabling it removes structured claim
accounting, not necessary caller reads, checkpointing or independent assessment.
Changing it requires a new phase; do not reinterpret a submitted report.
With claim accounting enabled, every candidate and rejected hypothesis needs a
closed source entry and whole-file reads for its paths before completion. The original reviewer settles
these questions before returning; no new model or review stage is involved.
Resumed plans keep their older frozen contract rather than acquiring new fields.
Checkpoint and report writes print compact receipts by default, preserving the
full evidence on disk rather than repeatedly echoing drafts into context.
`status` restores the full state; `--details` requests full output after a write.
The original worker must finish its reads and native precheck before returning;
after native completion/collection, do not revise the archived result or launch
a replacement as supposed compaction recovery.

### Bounded source batches

New category packets freeze `source_batches_enabled`, controlled independently
by `review-source-batches` and requiring work progress. Saved packets without
the field keep native reads. Do not change the frozen contract during a phase.
The helper also honors a current opt-out without removing saved evidence.

Prefer `prepare-reads` with the same input shown below for long reads. It writes
four bounded source pages under this assignment's own
`<progress_file>.sources/` directory and returns their absolute paths and byte
sizes. Read those files with separate parallel native file-read calls. Never
concatenate them into one tool response: each page keeps the same output bound
as `read`, so parallelism does not require a larger host output limit.
Each page file uses `text_fragments` in place of `text`: concatenate these
ordered strings without separators to recover the exact source. Physical JSON
lines stay at most 1800 bytes, avoiding a single long escaped source string.
`--max-batches` accepts 1 through 8; reduce it for the host's available context.
Only native reads run in parallel. Serialize calls that update this worker's
checkpoint to avoid competing writes.

Preparation grants no read credit. Acknowledge only receipt IDs inside pages
actually received and inspected, not IDs recovered from checkpoint state.
The preparation's `next` cursor indexes its original input `files` list.
Ignore individual pages' cursors when continuing a prepared group.
Pages are helper-generated source-delivery artifacts, not shared worker notes;
never inspect another worker's pages. Private page writes are authorized only
through this helper. Existing `read` and native reads remain available when a
host cannot deliver separate file responses. This reduces serial source-delivery
handoffs, not required source coverage; real latency still needs native measurement.

```sh
python3 -B "/absolute/plugin/scripts/review_work.py" read "/private/packet.json" --input - <<'JSON'
{
  "files": ["src/example.py", {"path": "src/native-caller.py", "start": 1}],
  "acknowledgements": [],
  "update": {"callers": ["src/native-caller.py"], "notes": ["Trace the runtime boundary."]}
}
JSON
```

`files` accepts up to 64 paths or objects with `path` and optional inclusive
`start`/`end`. Paths resolve against the review root; absolute caller paths
still need assignment authorization. `update` accepts the ordinary checkpoint
fields except `reads`. This combines prior receipt acknowledgments, caller and
claim updates, and the next source read without a one-off script.

The JSON response contains `files`, `unavailable`, `next` and the packet identity.
Each returned file contains `path`, `start`, `end`, `lines` (total file lines),
`sha256` (the whole source), `text` and `receipt`. Empty files use `0..0`.
Output defaults to 12000 encoded bytes including metadata and the final newline.
`--max-bytes` accepts 1024 through 65536. The helper never cuts a source line
or silently truncates text. Choose a lower limit if the host truncates output.

`next: null` means the request was processed, not that coverage is complete.
Otherwise `next.index` is the zero-based entry in this call's `files` to resume;
`next.start` supplies its next line, or null to retry that entry unchanged.
Resubmit that entry with the returned start and its remaining successors,
preserving any requested end. Each `unavailable` entry identifies its request
index and error; `detail_truncated` applies only to the diagnostic. Errors do
not discard earlier returned text or prevent later paths from progressing.
For prepared pages, add the page descriptor's `input_offset` to an error's
local index to locate it in the preparation's original input list.

Only acknowledge complete, received and inspected receipts. Pass their IDs as
`acknowledgements` on the next `read`, or `source_acknowledgements` in the
ordinary draft sent to `report`. An acknowledgment-only read needs no `files`.
Newly returned text remains uncredited (`coverage_credited: false`) even when
that call acknowledges earlier receipts. Code verifies the unchanged source
before recording ranges. Duplicate acknowledgments do not add coverage.
These records preserve the reviewer's claims, not proof of understanding.

Receipts are saved before stdout delivery; interruption may leave unreceived
IDs in `status.unacknowledged`. Never acknowledge those IDs from status alone.
Reread the missing text, then acknowledge only what was actually inspected.
Changed sources remain incomplete; do not silently adopt a different snapshot.
Private reports and progress files are not source inputs. Batches do not relax
the assignment's read permissions.

Disabled batches return `enabled: false`. Unsupported encodings, oversized
lines, files above the helper's 8 MiB input limit and unavailable paths get
explicit errors. Continue permitted native reads with actual checkpoint
evidence. If the progress helper cannot represent that source, retain explicit
evidence in the assigned draft and use the ordinary record-only precheck.
Never waive full-file reads or use fallback to access prohibited paths.

Final coverage retains `source_batch_metrics`: calls, prepared output bytes,
issued receipts (including redeliveries), uniquely acknowledged receipts and
acknowledgment/checkpoint updates. Prepared output is not confirmed delivery.
COMPARISON.md retains these counters separately from native model turns,
tokens and elapsed time; script counters cannot establish a live speedup.

New plans freeze `execution_contract: 1`: after work begins, no new category
reviewer may replace it. Historical contract-0 records remain inspectable but
do not authorize legacy replacement behavior in a live run.
Use `assessment-packet` for report adjudicators, finding validators and merge
adjudicators. It freezes only common principles, IO.md and assessment policies, never
category discovery instructions. Supply only that role's required input paths.
New plans also freeze `assessment_contract: 1`. For a report adjudicator,
`--attempt` supplies the exact original attempt to check and bind. Include its
original report or exact attempt JSON among `--input` paths. `report_input`
pins the matching source, which `bind-assessment` rechecks. The helper
puts only its attempt ID and original packet/result identities in
`assessment_binding`; do not hand-build another binding record carrying the
reviewer's identity as the adjudicator's `worker`.
The helper rejects another worker's private progress as an assessment input;
use its finalized report and source evidence instead.
Persist its returned packet, then use `launch-prompt` with the matching role.
The generated marker must be the native prompt's first line. The marked launch
lets supported hooks bind the actual child to its exact packet and run cache;
it is not an observation of native identity or proof of tool restriction.
Do not pass a category packet as an adjudicator's instruction set.

Initial `scope_files` equals the whole candidate inventory. For a measured
capacity shard, derive a packet with repeated `--file` arguments; it retains
the full inventory and identical category instructions. Never use shards merely
to satisfy a concurrency limit. Queue independent categories instead.
The specialist still owns complete relevant traces across its shard boundary.

## Native attempt records and active map

The caller records every invocation chronologically, including failed launches:

```json
{
  "id": "security-attempt-1",
  "round": 0,
  "packet": {"...": "the complete exact submitted packet"},
  "worker": null,
  "observation": {"kind": "caller", "source": "original tool-call reference or caller record"},
  "result": null
}
```

`round: 0` is the initial attempt, shared by initial shards; `round: 1` is the
one eligible immediate startup retry, with the same scope and instructions.
Each physical invocation gets a new assignment, attempt ID and result path.
Caller-chosen replacement paths must also remain distinct from all prior reports.
Use an observed native worker identity when exposed, otherwise JSON `null`.
Set observation kind to `native` only for a referenced native tool/transcript
observation; a caller-authored description remains `caller`.
Retain terminal failure diagnostics even when no worker/result was created.
For an immediate startup failure, retain `failure_stage: startup` and
`review_started: false` in the native observation. Caller assertions or missing
results alone do not establish this condition. The run-log reservation checks
eligibility before launch; post-hoc packet checks do not authorize dispatch.

Read the complete original report and attach it as `result`, retaining its file.
If JSON parsing fails or yields a JSON string instead of an object, use the
report-only decoder before changing any fields:

```sh
python3 -B "/absolute/plugin/scripts/report_json.py" "/private/original-report.json" \
  --project "/absolute/consuming/worktree"
```

It tries strict JSON first, then removes at most one enclosing Markdown fence,
removes trailing commas outside strings, and decodes at most one extra JSON
string layer. These operations may be combined. It never extracts objects from
prose, merges reports, fills missing values or closes truncated JSON. Duplicate
keys and non-finite numbers remain invalid. Inputs are bounded to 16 MiB and
4096 trailing-comma removals per layer.

The decoder writes `{report, json_repairs}` to stdout without changing files.
Attach `report` as the attempt's `result`; retain `json_repairs` in its
`observation` and give it to the adjudicator with the untouched original file.
The repair record includes the original byte SHA-256, decoded-object identity
and ordered transformations. Comma offsets are zero-based character positions
in that step's input, after any preceding fence or string decoding.
`json_repairs: null` means no syntax recovery was needed. The
`review-report-json-recovery` setting disables these transformations, not strict parsing
or other report repairs. Successful decoding is not schema validation or review
acceptance; continue with `check`.

Diagnose format errors before treating any review work as failed. `check`
automatically reformats supported representations in a separate copy, validates
that copy, and returns `report_repairs` with each attempt, original and normalized
identities, field changes, and `normalized_result`. It never overwrites the
original report or changes the attempt count.
These identities hash parsed JSON with the helper's canonical `digest`, not raw
file bytes. Keep the original file as well. A repair record describes formatting,
not successful validation: inspect `errors` and `structurally_complete` too.

Supported repairs include singleton and structured entries in source-reference
and limitation lists, duplicate text entries, prose selection observations, and
an instruction object that exactly matches the frozen instruction set or its
identity-only wrapper. Structured entries become JSON strings retaining every
field, not just a guessed path. Prose selection remains verbatim evidence with
the actual model explicitly unknown. Identities, coverage, outcomes, findings,
and conflicting evidence are still checked; reformatting cannot make missing
work complete.

For other format errors, inspect the full original and produce an equivalent
JSON copy in caller-owned private storage. Preserve the original file and record
its identity, the corrected artifact, and every transformation in the attempt's
`observation`. Use the corrected copy as `result` only after comparing all
substantive content; do not invent missing observations or discard unfamiliar
fields. A wrapper or formatting mistake is not a reason to repeat discovery.
Do not message the worker for clarification. Preserve ambiguous output and
identify the exact unresolved field; do not invent its missing meaning.

Give the adjudicator the originals and any repair records, not just the
reformatted copies. Report successful recovery briefly. If safe repair remains
impossible, report the exact attempt and field or parse error, what recovery was
tried, and what evidence is unavailable. Never silently drop the report or
present a generic incomplete verdict without its cause. Missing, failed or
noncompliant work remains a coverage gap, not permission for fresh discovery.
The helper retains unresolved inactive results as diagnostics.

Development handoff `check-report`, `submit`, and `finish` use the same syntax
decoder for reports and candidates, but never for plans, settings or approvals.
`check-report` returns syntax repairs without writing state or spending attempts.
Submission archives the original bytes and stores `report_json_repairs` by job
and byte identity in the batch. Accepted category coverage includes those records.
Retained reports replay their recorded transformations even if new recovery is
later disabled.

Reviewer reports also use the same supported field-format repairs. They retain the original
parsed report, not the normalized copy. The handoff helper archives the
original bytes and final acceptance still requires the active result to match
that collected report. Keep that original in the final handoff; the shared
checker recomputes and persists `report_repairs` in accepted coverage. Do not
replace it with the normalized copy or reopen worker launches. No format repair
refunds previously consumed report corrections or review dispatches. The
development helper's separate bounded `recover-report` command remains required
when its report correction allowance was already exhausted.

Each report includes the PROTOCOL.md fields; `instruction_set` is the instruction identity
string and `packet_identity` is the submitted packet identity.
The report may use `worker: null` when the child cannot observe its own native
ID, even when the caller has observed that ID. Preserve both observations;
do not rewrite the original report to manufacture child-side visibility.
`coverage.files` records every owned candidate considered for applicability;
`coverage.read_log` records `{path, how, evidence}` for each owned file and any
additional whole files used. `path` exactly matches its candidate spelling.
`how` is `whole` or `unreadable`, not free-form prose. A complete result requires
whole reads even for files used only to establish non-applicability. An
inapplicable pass still supplies its reason. Extra discovered source evidence
does not expand authority.
Integration packets with `boundary_traces_required` also require their category's
`coverage.boundary_traces` and `boundary_coverage`. The checker compares each
declared producer, intermediate and consumer path with the read log, including
unchanged paths outside the candidate inventory, and requires every integration
candidate to appear in a trace. It does not discover endpoints or certify the
worker's source interpretation.

The worker runs `check-result` before returning its report. It verifies the
supplied packet identities and the same repaired result contract without
loading the plan, writing files or counting attempts. Its CLI emits a compact
status, result identity and any format repairs, not another full report copy.
It does not establish that this packet is the caller's authorized assignment or
that a self-reported native identity is correct; caller `check-report` retains
those checks. A missing read is work to finish before submission, not a JSON fix.

Use `check-report` on each attempt as it arrives, without waiting for other
reports or an adjudicator. It validates a repaired copy, returning the original
result identity, normalized result and changes without writing files. It
cannot certify comprehension, permissions or finding validity. Missing reads
are missing work, not formatting. The original worker must finish the omitted
reads during its initial assignment before submitting. Do not resume or message
it after completion, and never claim a previously partial read was whole.

Generated development batches do not support replacing an already submitted or
collected report with new substantive evidence under the same receipt. Their
worker must use the generated read-only precheck before `finish` or `submit`.
If missing reads are discovered after archival, retain the original report and
receipt and record the exact coverage gap. Independently assess existing
candidates where possible; do not launch another category reviewer.
An otherwise structurally complete report with a newly identified source
investigation can use the bounded coverage-completion contract below. That
supplement is separate evidence, not a restart or revised original report.
Do not rewrite an archive, mutate a collected result, treat new reads as a format
repair, or promise an unsupported free continuation. Exhausted capacity remains
incomplete while other authorized work continues.

## Incremental adjudication

With `configuration.incremental_adjudication_enabled`, keep a caller-owned
private `adjudication.json` with exactly `reports` (initially `[]`) and `merge`
(initially `null`). New plans freeze `decision_contract: 1` when
`review-assessment-decisions` is enabled. Report adjudicators then return
ASSESSMENT.md's explicit `decisions`, and the same `bind-assessment` command
expands them from original candidates. The packet supplies the exact fields.
Do not retrofit this format onto a saved phase.

For legacy or opted-out `assessment_binding` packets, the semantic result
uses full assessments without copying identity bookkeeping:

```json
{
  "coverage": "complete",
  "evidence": ["<actual compliance assessment and limitations>"],
  "assessments": [
    {"key": "<original candidate key>", "validation": "valid", "evidence": ["<support>"]}
  ]
}
```

Candidate assessments include the full CONTRACTS.md assessment fields; the
minimal shape above is not a replacement for them. Native development reports
also need their required `outcome` and `summary`. Assess every `result.candidates`
entry, not `coverage.rejected_hypotheses`. Empty findings still require an independently
assessed coverage record. Use `coverage: incomplete` for missing work and
`validation: pending` for required unfinished validation.

After native collection, bind the original output using the prepared packet
and original attempt:

```sh
python3 -B "/absolute/plugin/scripts/review_assignments.py" bind-assessment \
  "/private/assess-security-packet.json" "/private/security-attempt.json" \
  "/private/assess-security.json" --worker "<observed native adjudicator ID>" \
  > "/private/assess-security-bound.json"
```

Use `--unknown-worker` instead when the host exposes no native identity.
Code supplies `attempt`, `packet_identity`, `result_identity` and `worker`,
then checks all original candidate keys. Decision-only packets also assemble
unchanged candidate data and explicit judgments. It retains original evidence
and adds `source_assessment` with the assessment-packet identity, original
parsed-output identity and the child's reported worker value. The native
producer observation owns `worker`, even if the child copied the source
reviewer's ID. Never invent that observation. Conflicting original-report
bindings still fail instead of rebinding evidence to a different report.
The helper writes JSON only to stdout; preserve the original file and native
archive, and select the bound copy in `adjudication.json`. This is record
assembly, not another agent or semantic correction.
Older packets without `assessment_binding` keep their original result format:
`attempt`, `worker`, `packet_identity` and `result_identity` remain in the leaf
record. In that format, `worker` means the adjudicator's own observed identity
or null, never the source reviewer.

Retain observed native identities as `adjudicator` entries in `other_workers`
too, once per worker, including the final merge worker. Unknown identities
stay null. One report adjudicator cannot assess another report or become the
merge worker. Originals and superseded assessments remain private evidence;
the `reports` list selects only the current assessment for each active attempt.
When report bytes or evidence change, replace that selected assessment only
after independent reassessment of the changed portion. The merge receipt binds
the complete selected assessment records, so changing their evidence also
requires a new merge receipt.

```sh
python3 -B "/absolute/plugin/scripts/review_progress.py" \
  "/private/plan.json" "/private/handoff.json" "/private/adjudication.json"
```

`ready` lists returned active reports without a current assessment. Dispatch
them now, even if other categories are missing or running. Track in-flight
assessment handles in the caller's existing assignment map so repeated
readiness checks do not launch duplicate work. `merge_ready` requires all
structurally usable original reports and settled independent candidate assessments.
Before final merge, finish any reserved coverage supplements and their independent
assessments. The dispatcher waits for those reservations even before native
registration. Direct callers must retain that same pending-work distinction.
With partial consolidation enabled, remaining assessed coverage gaps do not block merging;
`coverage_complete` remains false. Otherwise coverage must also be complete.
Only then launch final merge. `consolidated` records a checked assembly even when
coverage gaps keep `complete` false. Deliver that incomplete report without
rerunning discovery, posting it or treating it as development acceptance.
The helper writes nothing and launches no agents. An unfinished result is
progress, not a new permission fence or grounds to discard completed work.

### Bounded coverage completion

`review-coverage-recovery` enables `coverage_contract: 1` in new incremental
assembly phases with partial consolidation. Older phases retain their contract.
An independent assessor can identify `coverage_gaps`, each with `id`,
`description` and nonempty `files`. This list must enumerate all remaining
bounded source investigations. Missing reports, invalid original discovery,
contamination and vague limitations are not supplement opportunities. Actual
contamination has only the explicit open-development exception below.

The standalone dispatcher prepares at most one continuation per valid complete
or partial original report. It resumes the original native reviewer with the
same frozen category instructions and distinct result/progress files. It binds
the original attempt, packet, report and assessment identities. It completes only
the named work and reads each gap file and necessary caller in full. Direct and
controller-owned development callers use the same helper; the latter retain
their existing supplement contract without `--continue-reviewer`:

```sh
python3 -B "/absolute/plugin/scripts/review_assignments.py" coverage-packet \
  "/private/plan.json" "/private/original-attempt.json" "/private/bound-assessment.json" \
  --assignment "security-coverage" --result-file "/private/security-coverage.json" --continue-reviewer
```

#### Contaminated-category replacement in an open development assignment

`review-contaminated-category-recovery` independently enables this exception in
new phases that also support coverage recovery. It does not alter older frozen
packets or the standalone dispatcher's startup-retry policy. The development
ledger must still be `reviewing` or `reviewing_fixes`, with the same snapshot.
Completed or closed coverage cannot be reopened by this command.

An independent report adjudicator must retain `coverage: "incomplete"` and add
`contamination_confirmed: {sources: [references], evidence: [reasons]}`. The
original report must record actual `context_conflicts`, not just ambient
instructions. Settle every original candidate and collect both original files
before requesting replacement. A stopped worker's valid file can still be
finished on its original reconciled batch.

Use the command above with `--replace-contaminated`, a fresh assignment name and
a distinct result file. Save the returned packet unchanged. Its
`coverage_recovery.kind` is `category-replacement`; it binds the original packet,
report and assessment, and owns the entire category's frozen candidate scope.
The generated job supplies fresh PRIVATE SCRATCH without modifying that packet.
Do not send the replacement an old findings checklist or sibling purposes.

Keep the original and replacement in the category's active provenance. Set the
replacement attempt's `round` to its parent's round plus one. All earlier
dispatches and rounds remain consumed. Each category gets at most one such
replacement per phase; neither a supplement nor a replacement can be its parent.
Independent assessment and merge capacity must fit the existing dispatch limit.
Missing, invalid, contaminated or unassessed replacement work remains incomplete.
Both reports' independently assessed findings survive assembly. Unaffected
categories stay valid; the contaminated original never becomes a successful pass.
Disabling this feature leaves the original findings and incomplete coverage
available without weakening isolation, reporting or other recovery checks.

#### Supplement accounting

Save this packet unchanged. With `coverage_recovery.kind: same-reviewer`, resume
the original category worker only after its previous process has ended. Its
observed native identity must match the original. Unavailable identity or resume
support leaves the gap incomplete, not permission for a fresh reviewer.
When finishing an original claim or boundary trace, return its completion evidence
in `coverage.parent_completion`, using `claim_sources`, `boundary_traces` and
`boundary_coverage` in their usual shapes with the original claim keys. Keep new
findings in this continuation's own `candidates`; do not repeat original findings.
The combined check retains both reports, unions read evidence and checks completed
parent requirements against the original packet. Missing evidence remains incomplete.
Other controller-owned packets keep their existing dispatch contract. Add the attempt
with the parent's `round`, keep the original active, and append the supplement
to that category's active list. Its parent-bound round neither advances nor
resets category replacement accounting, even after a sibling's startup retry.
Preserve failed attempts; a failed supplement
without a report, or one whose independent assessor failed, is not active
assessed evidence. Retain its raw candidates and explicit gap rather than
discarding the original findings or claiming acceptance.
The report's `coverage.resolved_gaps`
names completed gap IDs; `complete` requires all of them and their full reads.
Batched reads may deliver private baseline/link source inputs named by a gap
only when they are also frozen candidate files. A gap does not authorize reading
another worker's private report. The exclusion covers the complete frozen phase
scratch directory, even when result files live in nested directories. Its boundary
comes from the frozen research directory's parent, not the result file's parent.
If that metadata is unavailable, use native source reads and checkpoint evidence.
Delivery still requires receipt acknowledgment.
Use the ordinary assessment-packet/bind-assessment path for a fresh Report
adjudicator. Include that assessment alongside the original, not instead of it.
All candidates enter final reconciliation with their discovering category.

Progress reports `coverage_resolutions` only for matching original identities
and complete independently assessed supplements. Originals remain unchanged.
Do not recursively supplement a supplement, reopen completed discovery, refund
replacement rounds or increase an approved dispatch allowance. Disabled recovery,
insufficient capacity, failed or partial work, and unresolved assessment keep
coverage incomplete. Settle available candidates and deliver the remaining gaps
without posting or accepting development work.

When the frozen `configuration.report_assembly_enabled` is true, use
[ASSEMBLY.md](ASSEMBLY.md) after `merge_ready`. Code prepares the input identity.
The merge worker returns only its judgment and explicit field changes; code
constructs final assessments and the receipt, including its `assembly` record.
Do not ask the worker to copy report identities or emit a full replacement
assessment for each finding.

With assembly disabled or absent in an older phase, the merge worker returns
the final CONTRACTS.md assessments and this receipt:

```json
{
  "worker": null,
  "snapshot": "<reviewed snapshot>",
  "plan_identity": "<frozen phase plan identity>",
  "report_identities": ["<digest of every selected report assessment>"],
  "evidence": ["<cross-report reconciliation and remaining limitations>"],
  "outcome": "complete"
}
```

Set `merge` to that receipt; use `incomplete` until required validation is done.
Keep full assessments alongside the receipt, not in place of it. Final checking:

```sh
python3 -B "/absolute/plugin/scripts/review_assignments.py" check \
  "/private/plan.json" "/private/handoff.json" --adjudication "/private/adjudication.json"
```

This checks current report identities, independent observed contexts and merge
inputs in addition to category coverage. Assembly-enabled phases also replay
the decisions and compare the code-generated assessments; a missing or edited
receipt needs reconstruction from preserved inputs, not repeated discovery.
It cannot prove native scheduling,
semantic judgment or live speedup. The opt-out keeps aggregate adjudication
and does not need this additional file; read logs remain required.

Check takes a caller-owned handoff object with exactly these fields:

- `history_complete`: whether every phase attempt is accounted for.
- `attempts`: all chronological records, including failed and superseded attempts.
- `active`: required category IDs mapped to lists of selected attempt IDs.
- `other_workers`: observed `{role, worker}` records for coordinator,
  adjudicator and validators, so known cross-role reuse can be detected.
  Use `worker: null` when the native identity is not exposed, including
  synchronous handbacks. A caller-chosen assignment/profile label is not a
  native identity. Preserve host-returned task handles in the observation;
  do not promote them to opaque worker IDs without host evidence.
  An adjudicator may additionally supply `isolation_assessments` as described
  below; no other role can supply that correction.

The final handoff includes the separately completed adjudicator. A check before
adjudication may diagnose category records, but remains structurally incomplete
until that role is recorded. This does not require repeating completed categories.
After all required adjudication/validation returns, write a final caller-owned
handoff and run the check again. If an earlier handoff cannot be edited, create
a new final handoff file with the original reports unchanged. A denied write or
missing final check remains an incomplete handback, not a completed review.

Only the caller selects active attempts; reports cannot select themselves.
Preserve all unaffected work. Only an eligible immediate startup failure can
receive one same-scope retry. Re-sharding after work began, renaming, a new phase,
or reinitializing the log cannot authorize rediscovery. Owned initial subsets
must not overlap; necessary evidence reads may overlap and cross them.
Return precise incomplete coverage when work cannot be recovered without
rediscovery, and continue unrelated authorized work.

Check verifies record identities, required categories, file union, known context
reuse, results, technical-applicability decisions and replacement bounds.
`unresolved_applicability` lists enabled, non-excluded language-specific purposes
whose language presence is unknown. Resolve those source facts and revise the
plan before claiming completeness; no completed categories need replay.
Check cannot prove the truth of language classifications, semantic trace coverage,
truthful launch observations, model compliance or independent adjudication.
Its `structurally_complete` result is not the overall review verdict.
Ambient project instructions are disclosed in coverage and limitations but
ignored for the review; only the explicit ruleset applies. Their presence is
not a second purpose or a reason to stop. The checker rejects declared conflicts hidden
behind `uncontaminated`/`unknown` and ambient-only contamination claims; it does
not infer the truth of those declarations. Preserve inconsistent original
reports, and reconcile their policy rather than editing them to pass or blindly
dispatching a replacement against the same frozen instructions. Ambient
presence alone never warrants replacement. Necessary project reference reads
are evidence, not instructions, even when the source belongs to another category.
Actual contamination invalidates coverage. Hidden-context uncertainty is a
reported visibility limitation, not proof of contamination or pristine context.

### Correcting a source-read-only classification

The report adjudicator assesses isolation claims without replacing reviewers. If an
original `complete` or `partial` report marked `contaminated` is otherwise
complete and the only breach was reading standards as evidence, preserve that
report and return an entry under the adjudicator's `isolation_assessments`:

```json
{
  "attempt": "<original attempt id>",
  "packet_identity": "<original packet.identity>",
  "result_identity": "<review_assignments.digest(original parsed result)>",
  "kind": "evidence-read-only",
  "sources": [".github/instructions/swr.instructions.md"],
  "assigned_ruleset_only": true,
  "otherwise_complete": true,
  "evidence": ["<original coverage and evidence supporting this classification>"]
}
```

Use the helper's `digest` on the original parsed JSON object, not a raw-file
hash. The owner copies the assessment unchanged from the adjudicator's retained
report, attaching it to that worker's record. This is assessment of supplied
coverage, not a new discovery purpose or a caller judgment. The original packet,
report, candidates, file and attempt history remain unchanged. All earlier
attempts and consumed replacements remain spent; a correction needs no new
category attempt, including when its replacement allowance is already exhausted.
The adjudicator call still consumes the caller's existing dispatch allowance.

`otherwise_complete` requires actual completion under the frozen rules,
including required checks and explicit read/tool constraints. Do not attest it
if the worker stopped early, adopted another ruleset, or omitted required work.
Failed or missing work, unresolved report errors, wrong identities or snapshots,
reused workers and incomplete file coverage cannot be corrected this way.
Apply format-only recovery first; it does not change the original identity
to which this separate assessment is bound. Neither zero
findings nor exhausted limits justify a correction. Contradictory or inadequate
evidence remains unresolved.

Check validates the assessment's binding and record invariants, preserving a
limitation that identifies the corrected classification; the adjudicator owns
the semantic judgment. This does not permit changed frozen instructions or
claim that the checker verifies the truth of a worker's observations.

## Interruption and phase changes

For loop callers, persist the complete frozen plan before launching:
`start_review.reason` for a full phase. For a focused phase, `fix_done` first saves
the after snapshot; prepare from its actual saved correction delta, then persist
the plan through an internal `stop` (`interrupted`)/`resume` checkpoint before
launching focused workers.
The latest orderly interruption or plan revision belongs in `stop.reason`
with the complete plan, all attempt records, active map, evidence and consumed
allowances. Resume without refunding any counts.
Recover the latest full plan, not only the initial phase record.

For an open-phase addition, disable or newly classified source, use
`prepare --previous` with the complete
revised request. It retains existing frozen packets (including archived disabled
ones), adds only newly required packets, and records current `required` categories.
Keep the separate chronological attempt history unchanged. Record the complete revised plan before
dispatch. An existing category's corrected instruction content is not ordinary
capacity sharding: known invalid isolation requires the loop's reconciliation
path. A setting that disables a category removes only its outstanding obligation;
retain its prior attempts as diagnostics outside active coverage.
Archived coverage supplements retain their structural history but impose no
active assessment obligation. Re-enabling the category restores its original
assessment and supplement bindings; archived history does not waive them.
Do not rebuild existing packets merely because installed source bytes changed.
New language records may fill gaps in the same phase, preserving all existing
records and packets. They may resolve an unknown language prerequisite and add
its first packet without refunding another category's attempts. Existing
classifications cannot be deleted or rewritten: contrary evidence requires a
counted new phase. Recompute language evidence for each new full/focused scope
and snapshot; do not reuse a prior scope's absence conclusion as a shortcut.
If the retired plan was in `reviewing_fixes`, do not fabricate `fixes_reviewed`.
Retain the applied outcomes and checks, reconcile within the outer limit, and
use the fresh full review for first verification under
[../review-validate-fix-loop/LEDGER.md](../review-validate-fix-loop/LEDGER.md)'s
unchanged-snapshot and retained-outcome prerequisites. Completed focused
outcomes still follow the pre-reconciliation settlement path.

Unknown spending or missing history cannot become a fresh allowance.
Recover native evidence or use a counted reconciliation within remaining loop
limits; otherwise report incomplete. Standalone review has private invocation
artifacts only and does not advertise cross-session resume.
