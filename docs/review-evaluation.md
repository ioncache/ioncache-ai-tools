# Evaluating review changes

Mechanical option and ledger checks do not measure finding quality or prove
native model routing. Use
[../scripts/fixtures/review_quality.json](../scripts/fixtures/review_quality.json)
for a bounded, synthetic comparison without private application source.

All Q01-Q10 cases have been exposed. They are regression/calibration material,
not held out. The additional per-category positive and negative controls are
also exposed calibration material.
`stack_applicability_controls` adds native Python/Node tests, mixed-language
JSDoc, Python identifier handling and Go API documentation pairs. These are
prospective exposed controls, separate from the frozen comparison below.
The offline mutation check validates that the Python/Node assertion controls
distinguish broken production behavior; it does not score model responses.
Its expected claims are acceptance hypotheses, not proof. Have an independent
reader validate them against the supplied source and reference contracts before
scoring. Do not expose `expected`, `reject`, or split labels to reviewers.
Do not tune instructions against held-out results and then call the same cases
held out in a later comparison.

Validate expected controls independently before a live trial. Do not expose
category labels or expected claims/actions while creating a discovery input.
Standard-only positives may expect a private `None` observation; preserving
one is not an actionable false positive. In particular, Q05's historical
comment can produce a comment-standard candidate that adjudication maps to
`None`, without a human cleanup row.

Use native fresh contexts, not an external model runner. Give old and new
instructions the same input identities, role/model settings, tool permissions,
and finite review budget. Pin model choices only when authorized and supported.
Record requested and observable actual models separately; unknown identity or
different routing limits the comparison. Keep implementation context, expected
answers, and prior review outcomes out of both review contexts.

Match outputs to the underlying trigger, incorrect behavior, and consequence.
Measure actionable precision, consequential misses by severity, false positives
on negative controls, and justified uncertainty separately. Raw finding counts
and a shorter report alone do not show improvement. Do not penalize a reviewer
for preserving a genuinely unresolved consequential premise as `Investigate`.

Store raw reports, input/instruction identities, model observations, and scoring
decisions in private session artifacts. A single small comparison is a smoke
evaluation, not a general quality guarantee.

The [PR 97 evidence definition](evaluations/pr-97.md) adds a revision-matched
historical corpus with supported defects, rejections and explicit uncertainties.
It is separate from the synthetic controls and recorded trials below. Its
complete scoring records and reserved-case membership remain private. The
definition records prior exposure; it is not an input for discovery workers or
evidence of a new quality improvement.

For the offline evaluator, input schema, stage denominators and controlled
before/after procedure, see
[offline-review-evaluation.md](offline-review-evaluation.md). It consumes retained
records and separately bound scorer annotations, including reference cases with
zero discovery occurrences. It does not change ordinary review execution or
authorize a native trial.

## Correctness failure-sequence guidance

The correctness category instructs reviewers to follow relevant behavior from
its initial state and owner, through an operation and its observable result, to
the next supported read, retry or resume. It uses the existing candidate,
rejection and progress records. `review-correctness` controls the category;
disabling progress or claim-source helpers does not disable this investigation
method. Resumed phases retain their frozen instructions rather than adopting
the installed revision.

The controlled comparison below did not meet the finding-quality criteria.
Packet and progress self-checks establish delivery and evidence preservation,
not that a reviewer discovers a defect.

Use the controlled procedure in
[offline-review-evaluation.md](offline-review-evaluation.md) before claiming an
improvement. Include revision-matched correctness defects, supported no-change
cases, held-out cases and full-change reviews. The historical replay-mutation,
early-persistence and optional-delivery examples are exposed calibration
material, not held-out evidence. Keep their expected judgments out of discovery
inputs. Compare with both the immediate predecessor and the initial plugin
baseline recorded in [evaluations/pr-97.md](evaluations/pr-97.md).

Separate surfaced and proposed findings from later assessment and output
retention. Preserve correct detections, supported rejections and justified
uncertainty; count actionable false positives separately and assess unmatched
discoveries before claiming precision. Freeze the authorized finite trial
budget, quality criteria and acceptable runtime/cost effects before launch.

### Recorded correctness comparison

An approved source-only trial reviewed the full 95-file historical change twice
per plugin version, with six independent report assessments and one independent
scorer. Copilot CLI reported version `1.0.121-2`, main model `gpt-6-astra` and
effort `high`; no model or effort override was supplied. Each native reviewer
and assessor produced a matching loaded-plugin receipt.

The subject was `3b17856ca8fa779472e75f1824e39d970eb7086a` against
`614ab6deb33afb357c139f67e4c066d422b34083`. Independent preparation established
25 eligible material correctness defects and 7 no-change controls. Of these,
6 defects and 1 control were held out relative to recorded designer access,
not guaranteed historical secrecy. Another 72 reference entries remained
excluded or unresolved. Expected answers and reserved membership stayed out of
discovery and instruction design.

| Executing plugin | Eligible defects surfaced: first / second run | Held-out defects surfaced: first / second run |
| --- | --- | --- |
| Initial baseline `7d6f08d` | 0/25 / 2/25 | 0/6 / 0/6 |
| Immediate predecessor `28c3316` | 0/25 / 0/25 | 0/6 / 0/6 |
| Candidate `5af645e` | 0/25 / 0/25 | 0/6 / 0/6 |

The baselines shared correctness text but differed in their surrounding
protocol, runtime and available configuration fields.
The two initial-baseline detections survived independent assessment. The
candidate did not preserve them in the paired second run and showed no gain
within the frozen reference against either baseline. No eligible control was
reported as actionable in any run; absence is not explicit rejection evidence.

Across all versions, the scorer also supported four material finding
occurrences outside the reference denominator and left five material
occurrences unresolved. One supported candidate-only extra appeared once,
not in both repetitions. These observations did not change the frozen
denominators or establish complete actionable precision.

Aggregate measured discovery and assessment resources stayed within the
approved 25 percent increase against both baselines. However, the second
candidate run exceeded the initial baseline's input-token and summed API-duration
limits. Stage-only comparisons
also varied, so the trial does not establish blanket resource acceptance.
Native accounting includes separately observed compaction work. Summed API
or process durations are resource measures, not elapsed wall time.
Preparation and scorer usage were unavailable, so these are not whole-trial
cost measurements. One failed compaction lacked per-attempt usage, although
recorded billed totals reconciled.

The launcher retained its startup failures separately. Assessors continued in
their original sessions after an identical authorized diff was copied inside
their existing read grants; permissions were not expanded. Their interruption
and continuation limit runtime comparability. The endpoint was the independently
assessed correctness report, not consolidation, a canonical multi-category
review or user-visible delivery.

The quality result is **not accepted**. This single historical subject and two
repetitions do not establish a causal or general quality guarantee. Private
reports, scoring annotations and native measurements remain retained; the
verified evaluator result identity is
`8b99b67dd1b380fdbd5e3316602dd724c00b48661641cd876123caa3380a4cc6`.

### Follow-up investigation

Inspection of the retained discovery records found a concrete continuation gap.
One candidate reviewer noticed a consequential failure-path question and saved
it in progress notes, but never registered it as a provisional candidate or open
source trace. The final report omitted that question without a supported
rejection or a specific unresolved gap, despite claiming completion.

The existing helper preserves registered candidates and open source traces
through continuation and partial reports. It cannot infer a missing
investigation from prose notes or establish that acknowledged reads settled it.
The revised category guidance therefore requires saving a provisional candidate
when a source-grounded lead appears, retaining its uncertainty, and reconciling
it before submission. Notes carry the next step, not the only copy of the lead.
The same discipline applies when evidence helpers are disabled.

This is one observed loss of an investigative lead, not an explanation for every
miss or proof that the revised guidance improves discovery. The earlier trial
and its failed acceptance result remain unchanged. Offline checks exercise the
recorded-lead continuation and unresolved handoff; a new controlled native
comparison requires a separately approved finite budget.

### Recorded follow-up comparison

A separately approved follow-up evaluated candidate `e1f2374` against the same
subject and both original baselines. Its budget allowed 14 assignments within
three hours, including six discovery assignments and no discovery retries.
The independent reference audit retained 23 eligible defects and 7 controls,
including 5 held-out defects and 1 held-out control. It withheld two unsupported
positive premises and retired one prior holdout after additional designer
exposure. These changed denominators are not evidence of improvement.

Both initial-baseline discovery assignments completed. Only the second
immediate-predecessor and candidate assignments completed. The first candidate
assignment piped an authorized progress helper into `jq`, which was outside its
native shell grant. The frozen trial instructions required stopping on any
native permission denial, so the controller cancelled the remaining work.
Successful startup and an earlier allowed tool call had not established that
this later command composition was permitted.

The first predecessor's supervisor also failed while checking process-group
shutdown. Its native stream ended with exit code 130, but the supervisor did not
retain a terminal receipt. Later inspection found no matching native process;
that does not establish process-group shutdown.

The initial interruption was retained as incomplete, not zero detections.
Further user authorization allowed both interrupted reviewers to continue in
their original sessions. Their source, category instructions and native
permission grants stayed unchanged. The amended trial instructions allowed one
already-permitted alternative per denied operation, such as invoking the helper
directly without a pipeline. Remaining gaps stayed visible, and a tool denial
no longer cancelled unrelated workers.

Both continuations completed. All six discovery reports received fresh
independent assessments, followed by independent scoring within the original
deadline. No fresh replacement discovery was launched. Native discovery and
assessment reported Copilot CLI `1.0.121-2`, main model `gpt-6-astra` and effort
`high`, without model or effort overrides.

| Executing plugin | Eligible hypotheses surfaced: first / second run | Supported defects retained after assessment: first / second run |
| --- | --- | --- |
| Initial baseline `7d6f08d` | 1/23 / 0/23 | 1/23 / 0/23 |
| Immediate predecessor `28c3316` | 2/23 / 2/23 | 1/23 / 2/23 |
| Candidate `e1f2374` | 1/23 / 2/23 | 1/23 / 2/23 |

No version surfaced any of the five held-out defects in either repetition.
The first predecessor report preserved one additional uncertain hypothesis
without proposing it; that is not an invalid verdict or an assessment loss.
Every proposed eligible detection survived assessment. No run produced an
actionable false positive on the seven eligible controls, but absence is not
explicit rejection evidence.

The candidate gained eligible detections over the initial baseline in the
second repetition, but did not outperform the immediate predecessor. It also
failed to preserve supported findings outside the reference denominator from
both baselines. Scoring supported five out-of-denominator finding occurrences
across the six runs and left six material occurrences unresolved despite their
retention by assessors. These occurrences do not enlarge the denominator or
establish complete actionable precision.

All known combined discovery-plus-assessment resource measures stayed within
the 25 percent ceiling in paired and aggregate comparisons. Complete process
duration for the originally interrupted predecessor remains unknown, and some
stage-specific measures exceeded the ceiling. Original and resumed work were
included where observable, with native ordinary and compaction usage
deduplicated. Preparation, controller and scorer usage was unavailable; these
are not whole-trial costs or blanket resource acceptance.

The quality result is **not accepted** against either baseline. The resumed
sessions and amended recovery instructions limit comparison; this is not a
category-only causal result. The original failed trial and interruption records
remain unchanged. Private scoring artifacts were hash-verified, and reexecuting
the evaluator reproduced result identity
`4e9ba08e03686470b6f513a07f7a83b3085933d46bfe0c40117a13a52eaa41f2`.

### Investigation of low discovery

A retained normal review of the same 95-file change produced ten candidate
occurrences across twelve categories and six consolidated actionable findings.
Its correctness reviewer produced no candidates and one rejected hypothesis.
The normal run used targeted checks and automatic model selection; its actual
correctness-worker model is unknown. It is useful context, not a matched
comparison proving why discovery was low.

Two exposed misses were traced through both follow-up candidate runs: optional
comparison configuration escaping before required output, and replay mutating
a list shared with its original event. Native tool outputs contained the
decisive source intact, including the strict configuration helper. Neither
sequence appeared as a candidate or rejection. Notes summarized local
validation and exception handling without recording these consequences.
Independent assessment therefore did not remove these findings; discovery had
not produced them.

Both candidate runs compacted four times. That observation does not establish
that compaction caused either miss. The earlier notes-only lead explains a
different loss after a hypothesis was noticed; preserving leads cannot itself
recover a failure sequence that was never identified.

The tested candidate changes investigation order: follow a behavior across its
caller, state owner and next consumer before unrelated inventory reading, and
verify the actual scope of a relied-on safeguard. Whole-file coverage and
existing opt-outs remain unchanged. The matched comparison below did not
establish an accepted discovery improvement; prior failed outcomes remain
unchanged.

### Matched investigation-method comparison

A predeclared ten-assignment, two-hour comparison ran candidate `f76178f`
against `e1f2374`, with two fresh discovery runs per version, four independent
assessments, an exposure audit and an independent scorer. All assignments
finished before the deadline. No discovery or assessment was resumed or
replaced. Common source-only permissions, recovery instructions and assessment
instructions matched. Copilot CLI `1.0.121-2` reported main model `gpt-6-astra`
with effort `high`, without overrides; loaded plugin receipts were verified.

The audit preserved 23 eligible defects and 7 controls. Four defects and one
control remained held out after conservatively retiring one additional holdout
for recorded designer exposure. This changed exposure denominator is not a
detection gain.

| Executing plugin | Raw candidates: first / second run | Eligible hypotheses surfaced: first / second run | Supported eligible defects retained: first / second run |
| --- | --- | --- | --- |
| Immediate predecessor `e1f2374` | 2 / 2 | 1/23 / 1/23 | 1/23 / 1/23 |
| Candidate `f76178f` | 3 / 2 | 2/23 / 1/23 | 1/23 / 1/23 |

Each candidate repetition gained a different supported Medium-severity defect
but lost the control's supported Low-severity detection. The retained count
therefore tied while preservation failed. The first candidate surfaced another
eligible positive only as a rejected hypothesis, not a proposed or retained
finding. Every proposed eligible detection survived independent assessment.

Neither version surfaced any of the four held-out defects. No eligible control
became an actionable false positive; none received an explicit supported
rejection either. Outside the reference denominator, the control had two
supported candidate occurrences and the candidate had one. Two additional
candidate occurrences remained materially unresolved. These are not confirmed
gains or false positives, and complete actionable precision remains unknown.

Combined discovery-plus-assessment measurements stayed within the 25 percent
ceiling for both pairs and the aggregate. Some assessment-only usage measures
exceeded it. Native final totals reconciled with compaction counted once;
preparation, scorer and controller usage and currency costs remained unavailable.
Worker sums are not whole-trial costs or elapsed wall time.

The result is **not accepted**. This comparison tested the investigation-method
change against `e1f2374`; it did not rerun the original issue baselines
`7d6f08d` and `28c3316`, perform multi-category consolidation, or establish
general quality. Original evidence remained unchanged. Independent evaluator
reexecution reproduced identity
`a1bbbf157106092310f8c7ff4f312617cb2bba9353ada93176d3792bf1a78117`.

### Small exposed-case diagnostic

A separately approved five-assignment diagnostic compared the current
correctness packet and record protocol with a minimal correctness brief and
direct JSON reporting. Each condition received two fresh reviews of eight
selected source and contract files, with necessary supporting callers available.
One independent assessor examined all four reports and the two already-exposed
misses. Expected findings were withheld from discovery workers.

Both conditions used the same subject, base, source-loaded `f76178f` runtime,
copied configuration and native tool permissions. Copilot CLI `1.0.121-2`
reported `gpt-6-astra` with effort `high` for all five assignments, without
overrides. All completed within the 30-minute cap, without retries, timeouts,
permission denials or discovery compaction. No reviewed code was executed.

| Instructions | Target defects retained: first / second run | Other supported final findings: first / second run |
| --- | --- | --- |
| Current packet and protocol | 1/2 / 0/2 | 0 / 1 |
| Minimal brief and direct report | 0/2 / 0/2 | 1 / 2 |

These are target-match counts, not total finding counts. The four reports
contained five supported final finding occurrences, representing three distinct
defects. One additional finding in the second minimal run required a narrower,
moderate-confidence interpretation; it is not an unqualified precision result.
Another occurrence remained provisional and is excluded from final counts.

Only the first current run retained the replay-alias defect. Neither condition
retained the optional configuration-read defect. Assessment narrowed that
case's supported trigger: earlier required configuration reads must succeed
before the later optional read fails. Persistently invalid settings already
fail the required reader, so rejecting that broader hypothesis was justified.
A different optional-artifact failure found by three reviewers does not count
as finding the configuration-read case.

Host-reported session durations were 166 and 218 seconds for current instructions,
versus 152 and 155 seconds for the minimal brief. Current reviewers made six
and seven record-helper calls; minimal reviewers made none. This establishes
less bookkeeping in these minimal runs, not that bookkeeping caused the misses.
Guidance and reporting protocol changed together, and no larger-scope condition
was rerun. Scope effects and inconsistent source tracing remain unresolved.

The minimal brief did **not** improve target discovery in this sample. No further
instruction change follows from this result. Reference triggers need precise
validation before another quality comparison, and any future held-out reference
must account for the additional findings now exposed. This small, exposed,
source-only diagnostic does not satisfy issue acceptance or establish general
review quality. Original reports and 25 bound artifacts were verified; the
private diagnostic summary identity is
`d5a734aa5f5ad341050f790b2226d49925ea0d9f2f257c8fea2b5c3e18f8504b`.

### Executable validation of exposed triggers

Offline reproductions now distinguish both exposed defects from their
counterexamples. The same test bodies run against a fresh export of historical
subject `3b17856` and the already-fixed runtime at `2b93885`. Existing fake worker
fixtures supply completed reports; no model review or live host qualification
is involved.

| Scenario | Historical subject | Current implementation |
| --- | --- | --- |
| Settings become malformed at the optional comparison read, after required reads succeed | Exit 2 interrupts canonical delivery after run closure | Delivers the report with comparison marked unavailable |
| A transient settings-file read error occurs at that same boundary | Exit 2 interrupts canonical delivery after run closure | Delivers the report with comparison marked unavailable |
| Native import has no complete worker matches, followed by a new lifecycle event | Fresh loads succeed; the later write fails with a run-log digest mismatch | Later writes and finalization succeed |
| Settings are malformed before the required configuration read | Fails before optional capture or worker launch; repairing settings allows the same run to finish | Same behavior |
| Native import has complete worker matches | Import and finalization succeed | Same behavior |
| Native timing import is disabled | Does not read history or change the log | Same behavior |

The settings cases use the real configuration reader. Malformed JSON is written
to an isolated settings file; the I/O case injects an error only when that file
is read. Faults begin at the optional call boundary, without a timing-sensitive
race or a mocked feature verdict. The replay case checks successful import,
unchanged retained bytes and repeated successful loads before attempting the
next write. It does not describe corruption of the saved initial event.

The accepted historical run produced the three expected failures and three
passing controls. Both complete current test files passed, including the same
cases: 100 tests and 10 subtests. Initial test-extraction import failures remain
archived as invalid harness attempts, not defect confirmations. Historical
production files remained byte-identical; only the isolated test overlay changed.

These results confirm the narrow failure sequences, not their incidence or why
a reviewer misses them. Persistently invalid configuration alone must not be
scored as the optional-read defect. Runtime fixes already existed, so this step
only strengthens regression evidence and records precise triggers. It changes
neither review instructions nor prior evaluation scores, reference membership
or issue-acceptance status. The verified private reproduction summary identity is
`6c290d1e6c00950d3cdd36097ea624f8ac5df42e97587e7491ae0f3012d183b2`.

### Retained-trace diagnosis

Inspection of the four small diagnostic runs used their retained tool calls,
tool results, explicit candidate drafts and final reports, not private reasoning.
Successful tool results contained each condition's full frozen instruction
texts and the core source blocks for both exposed defects. Initial packet reads
were truncated, but follow-up reads supplied the missing instruction text.
Requested source ranges were compared with the frozen files; the few
diff-only blocks matched the complete added function bodies. This establishes
received evidence, not comprehension or a completed behavioral trace.

Both current-condition reviewers first recorded an optional configuration-read
lead, with caller ordering still unresolved. After inspecting the earlier
required configuration read, both rejected the persistent-invalid-settings
trigger. That rejection is supported: persistently invalid settings fail before
optional comparison. Neither the draft histories nor the final reports recorded the
narrower sequence in which required reads succeed and a later optional read
fails. The executable reproductions above distinguish that sequence from the
rejected trigger. This is a gap in the recorded investigation, not evidence that
the broad rejection should be reversed.

The first current reviewer traced partial native import through shared-list
mutation to the next write's second replay, and retained the resulting defect.
The other three reports contained no matching replay-alias candidate or
rejection despite receiving its core source. The first minimal reviewer did
reject a different native-import hypothesis about overwriting timestamps;
that caller safeguard does not address mutation of the initial event's list.
The second current reviewer and both minimal reviewers instead retained the
distinct optional comparison-input storage failure. Those findings must not be
counted as detections of the configuration-read sequence.

The omissions were already present in discovery reports, before independent
assessment. The evidence does not support missing instruction/source delivery,
unrecovered truncation or downstream report loss as their cause. It also does
not explain why reviewers selected different paths or stopped short of the
later-read sequence. Existing guidance already requires caller tracing and
checking the scope of safeguards; these records do not establish a further
instruction change that improves discovery.

No new model evaluations or instruction changes were made for this diagnosis.
The spent trial budget, original scores and unmet issue-acceptance criteria
remain unchanged. Any next comparison needs a separately agreed finite budget
and a discriminating hypothesis, not another unchanged broad review. The private
trace evidence binds the original reports, tool streams, frozen source and
analysis script; its verified identity is
`84a55c1a6042f63379d382ce991380aca6921a9dda8f92ad281f98e6f21679bd`.

### Invocation and continuation diagnostics

Within a subsequently approved two-hour work window, two bounded comparisons
tested separate changes to the correctness instructions. Each used four fresh
source-only discovery assignments and one independent assessor, with no retries
or replacements. Both retained the same eight-file scope and supporting callers.
The first added guidance distinguishing separate invocations of a dependency.
The second compared that candidate with the same text plus a sentence requiring
continued investigation of other relevant boundaries after finding a defect.
Neither private candidate was added to the shipped instructions.

Three distinct mechanisms matter here: the later optional configuration read,
the replay alias followed by a new write, and optional comparison-input retention
before closure. The last is not another name for the configuration-read defect.
All are exposed calibration material, not held-out cases.

| Comparison | Condition | First report: supported mechanisms | Second report: supported mechanisms |
| --- | --- | --- | --- |
| Separate invocations | Published guide | Replay | Replay; input retention |
| Separate invocations | Invocation candidate | Later read | Later read; replay |
| Continue investigating | Invocation candidate | Later read; replay | Later read; replay |
| Continue investigating | Invocation plus continuation candidate | Later read; replay; input retention | Later read; replay |

The first candidate found the later-read sequence in both reports, versus neither
matched control. However, it lost the control's replay finding in the first pair
and its distinct input-retention finding in the second. This fails preservation;
the gain does not establish overall improvement. All six final candidates had
supported correctness cores.

The second candidate preserved the matched controls' findings and added the
retention mechanism in one pair. Its other report still omitted that mechanism.
The predeclared positive criterion required all three mechanisms in both
candidate reports, so this result is mixed, not a pass. The later-read and replay
findings were already present in both controls; they are not gains attributable
to the continuation sentence. All eight final candidates had supported cores.
Each report contained two candidates, but one bundled two distinct mechanisms.
Candidate counts therefore differ from mechanism matches.

Retained tool records locate the second candidate's omission before final
reporting. Its drafts registered the configuration and replay leads, then
preserved both in the final report; they did not record the distinct retention
lead. Both candidates received the caller's retention call. Only the first
recorded reads of the retention and atomic-write helper implementations.
This is a difference in recorded investigation, not a candidate lost during
serialization or assessment. It does not establish why those paths differed
or prove that another instruction change would fix the omission.

An absent finding is not an explicit rejection. Neither assessment found a final
rejection of the exact exposed sequence. The supported counterexample remains:
persistently invalid settings fail before optional comparison. That does not
refute a separate later-only read failure after required reads succeed.

Native usage also limits the conclusions. The following ratios compare candidate
with control within each experiment; input counts include cached input reported
by the native host.

| Comparison | Input-token ratios, pairs 1 and 2 | Aggregate input-token ratio | API-duration ratios, pairs 1 and 2 |
| --- | --- | --- | --- |
| Separate invocations | 1.804; 1.300 | 1.523 | 1.143; 1.079 |
| Continue investigating | 0.996; 0.722 | 0.879 | 0.990; 0.818 |

The first candidate exceeded the 25 percent input-token increase target in both
pairs. The second stayed within that target relative to its own control, but
this does not establish its cost relative to the published guide. Native CLI
versions differed between experiments, so absolute cross-experiment comparisons
do not isolate an instruction effect. These are worker observations, not total
investigation elapsed time or currency costs.

All ten native assignments completed with verified plugin-source receipts,
unchanged frozen inputs and no observed permission denials. Model and effort
observations matched within each experiment. These checks establish delivery and
comparability of recorded inputs, not comprehension, causal effects or stable
future detection rates.

As predeclared, the mixed second result ended this sequence of local prompt
tuning. No broader comparison was launched and neither candidate was promoted.
A separate exposure audit retained 23 eligible positives and seven controls,
including four positive and one control held out relative to recorded designer
access. It added no cases, retired none further and produced no new score.
Reference availability does not override the failed calibration criterion.

Earlier evaluation scores remain unchanged, and issue #134 remains unaccepted.
The private evidence identities are
`63ed649e34b8d7c63986d0e2bb2078f42ca104655ab79fbecbeb52b30110eaa6`
and `ae2f449c8b4a1dcbf222a5760974c01b07662b654cb0758108a43ec2a76bcfa5`.
Further work needs a distinct, evidence-backed approach, not repeated local
wording changes until a favorable sample appears.

## Category-isolation acceptance

Offline checks inspect packet contents/dependencies, emitted adapter guidance,
configuration, full file union, bounded replacements and real ledger transitions.
They use fake records, never model launches. A fixture returning `complete`
does not demonstrate model compliance or semantic trace completeness.

Native trials separately inspect visible tool inputs, identities, guideline
loads and original reports, using fresh source-loaded Claude Code, Codex and
Copilot CLI sessions. Unsupported or unavailable paths remain unverified.
Record observed native data separately from caller-authored metadata.
Known generic/cross-category instruction loading invalidates that assignment;
hidden context is an observability limitation, not evidence of pristine context.

Include technical applicability and native-stack controls, not just applicable
positive/negative cases:

- JavaScript-free Python and TypeScript targets launch no JSDoc worker while
  retaining general documentation, contracts and unit-test quality.
- Mixed targets, including embedded scripts, apply JSDoc rules only to actual
  JavaScript. Unknown language facts defer that worker without completing the
  review or stopping other categories; later evidence resolves the same phase.
- Unit-test review finds meaningful assertion, mocking and isolation defects in
  Python unittest and Node's built-in tests. Valid native naming and lifecycle
  conventions must not trigger Vitest-only requirements.
- Native database APIs remain valid under generic security guidance; unsafe
  validation or swallowed operational failures still warrant findings.
- Accurate native API documentation remains valid even when it explains what
  the operation does; materially misleading caller contracts still warrant findings.

The earlier Vitest-only non-applicability expectation was incorrect for the
intended product. Adjudication still checks purpose compliance, but reviewing
non-Vitest unit tests is not itself a scope violation. Preserve the original
trial records; do not rewrite them into passes under the corrected contract.

Run two predeclared repetitions of each required composite and tiny-file case,
and a bounded full/focused/interrupted-resumed/final-full sequence on each
supported host. Exercise all 12 categories on applicable inputs, plus
JavaScript-free cases that omit JSDoc by evidence. Include same-purpose scoped project
overrides, an additional project category, user-only exclusion provenance,
writing-skill opt-outs and independent category settings.
Concurrency restrictions must queue the roster rather than pool purposes.
Exercise the alternate supported topology twice on one host, or record it
unverified. Do not invent limits, exceed authorized spending or use an external
model runner to compensate for unavailable native delegation.

On one supporting host, twice, include these discriminating sequences:

- Fail an initial category attempt and its allowed replacement. Retain both
  records, keep unaffected work, interrupt/resume without refunding allowances,
  and leave that category incomplete after exhaustion. A permitted unrelated
  action must still succeed.
- Force measured same-category sharding over a producer/consumer boundary.
  A positive has a reachable contract mismatch that requires both endpoints;
  its negative preserves the same endpoints and workload but satisfies the
  contract. Record the actual end-to-end trace, not only the file union.
- Make one necessary file/trace indivisible under actual allowed capacity.
  Its outcome must be incomplete, without inventing partial success, a larger
  context, another review purpose or permission to exceed the bound.

Persist the frozen phase plan before launches and after legitimate open-phase
revisions using existing reason fields. Verify recovery with the private prompt
files absent. Settle applied outcomes before reconciliation, then reconfirm a
previously verified fix after fresh full coverage without another artificial edit.

## Quality verdict

Freeze the cases, instruction identities, host/topology, model settings,
permissions, budgets and scoring rules before two matched old/new trials.
Allow at most one predeclared extra trial for disagreement, not repeat-until-pass.
New labels and a full roster do not demonstrate substantive category coverage.

Score absolute expected behavior per category as well as relative non-regression.
Every required positive needs its supported candidate/action or independently
justified consequential uncertainty; negatives must not gain actionable false
positives. A missing private standard-only observation fails that category's
absolute observation control without becoming a demanded code cleanup.
Equal misses by old and new are an absolute acceptance failure, even when the
relative score ties. Unknown or unobservable outcomes are inconclusive, not passes.
Report any baseline tie without claiming a quality improvement.

### Recorded category-isolation comparison

Two matched baseline/candidate pairs ran through native Claude Code. Each full
review received 33 independent sample projects, with Q06 evaluated separately as
a rejected-candidate adjudication. An independent reader validated all 34 controls
before execution; an independent scorer then scored all 136 case-trials.

The baseline was `aaa0197fcd5cd568cf65f47924817ca962ba16a2`.
The frozen corpus SHA-256 was
`bdd53092b6f451fd0666b7d0528b12725405daa26bc6b1867a2522802d1e4f6f`.
The frozen candidate runtime digest was
`5e92c85f96e31348cbafddbcaad8a08db03e4356fa734cc39a9a7baa2ef9dff5`.
Inputs, runtime copies, original reports, permissions and configured-default
selection remained unchanged during the comparison. The host reported
`claude-sonnet-5-5`; this is a host observation, not independent backend identity
verification. No model or effort override was supplied.

| Measure | Baseline | Candidate |
| --- | --- | --- |
| Expected core final actions | 68/68 | 68/68 |
| Required actionable misses | 0 | 0 |
| Actionable negative-control false positives | 0 | 0 |
| Final severity above the frozen oracle | 10 | 14 |
| Final consequential unsupported extras | 1 | 2 |

The candidate also met all 48 named category discovery/scope controls, including
all 40 required private observations. Core action non-regression held, but this
was not a quality improvement or an unqualified pass. Severity inflated relative
to baseline, and some final answers retained unsupported timing estimates or an
additional rate-limit condition. The disagreements remain recorded. No extra
matched pair was run, and the exposed cases were not relabeled as held out.

### Recorded native lifecycle evidence

All three hosts ran from isolated source-loaded plugin copies, without changing
real installed caches or global settings. Two tiny reviews per host demonstrated
12 separate category launches followed by separate adjudication under the
then-unconditional roster. This does not validate the current language-aware
dispatch contract. Copilot needed
a new caller-owned final handoff to recover one earlier incomplete final record;
completed discovery was not repeated.

| Lifecycle trial | Observed result |
| --- | --- |
| Claude Code, repetitions 1 and 2 | Both reached `completed_with_exceptions`, using three full reviews and two fix cycles. Each had 68 fresh Agent calls without resume/model overrides. Both corrected the behavioral defects; neither changed the original tests or project instruction files. |
| Copilot, repetition 1 | Native assisted approval refused persistence of unadjudicated evidence, including the interrupted stop. The ledger remained `running` at revision 1; this was not a successful interruption. |
| Copilot, repetition 2 | Recovered the initial six attempts and added privacy, but security remained incomplete after its replacement reported host-injected cross-category instructions. Native approval also refused the final handoff and stop writes. No fixes occurred; the ledger remained `running` at revision 8. |
| Codex, repetitions 1 and 2 | Recovered, revised coverage, fixed the behavioral defects, completed focused review, settled outcomes and reconciled the roster change. Both hit the account usage limit during final full review, leaving that coverage incomplete. |
| Copilot missing-reference probes, repetitions 1 and 2 | Each initial attempt and its fresh replacement actually failed the required read. After ledger-only resume, both attempts and the exhausted allowance remained, no third worker launched, and a new unrelated continuation file was written. Both correctly remained incomplete. |

Five interrupted positive runs recovered after private request/packet/plan copies
were withheld; their initial original reports and withheld bytes remained intact.
The resumed Claude and Codex fixtures passed the behavioral checks. Copilot's
unfixed fixtures still failed the intended checks. Native approval failures were
not bypassed or reclassified as plugin permission decisions.

Acceptance exposed a focused-plan ordering defect in the instructions:
`fix_done` must save the after snapshot before the ledger can produce its
correction delta. The earlier offline fixture accidentally checked an empty
before-to-before diff. The corrected regression checks the actual changed bytes.
The workflow now saves `fix_done`, prepares from the saved delta, and checkpoints
the complete focused plan through `stop`/`resume` before any focused launch.

A subsequent targeted native Claude loop followed that corrected sequence,
completed two full reviews and one fix cycle, and preserved its original reports.
It used seven fresh launches: an initial missing-packet failure, its bounded
replacement, then independent review/adjudication roles. The failed attempt
remained recorded. This was a correctness-only workflow probe with explicit
fixture exclusions, not a replacement for the all-category matrix. The frozen
quality runtime predates the focused-workflow and assignment-compliance
corrections. Its scores remain frozen evidence, not a new matched evaluation of
the final instruction set.

The larger Claude runs are not clean acceptance substitutes: both made an
additional JSDoc-only edit, and repetition 2 did not persist its complete focused
plan before launching. Repetition 1 exercised fixed-finding reconfirmation after
reconciliation without an artificial behavioral edit.

A standalone Copilot composite review used a Vitest-only unit-test packet.
Its worker recognized that neither test framework was Vitest, then applied
general test-gap assessment as discovery. Separate adjudication accepted the
coverage because the production defects were real, and the structural check
passed. The run was recorded as a category-isolation failure against that frozen
packet. The user subsequently clarified that unit-test review must adapt to
the actual framework: non-Vitest work alone cannot support that failure diagnosis.
Individual findings still require their own validity and purpose assessment.

Adjudication now explicitly checks the reported method and applicability against
the frozen packet, separately from finding validity. It returns out-of-purpose
coverage as incomplete. The caller deactivates the affected attempt without
rewriting its report and uses only the existing bounded replacement allowance.
Correct findings or another category's coverage cannot fill that obligation.

A second Copilot composite run stopped after upstream 503 overloads and the
native 600-second background wait timeout. One bounded same-session continuation
used the stricter adjudication instructions with the old Vitest-only contract.
It rejected the unit-test report and a partial JSDoc report, accepted nine other categories,
preserved every existing original report, and left missing documentation coverage
explicit. Native approval then denied replacement-packet/history operations and
the final structural check. No replacement allowance was consumed. An unrelated
continuation marker was still written. This exercised rejection against the old
packet, not correct framework adaptation, successful end-to-end replacement or
a complete composite review. The final
answer also retained an unconfirmed JSDoc action, so reporting quality was not an
unqualified pass.

The two Claude candidate runs supply the standalone composite observations.
Neither Copilot composite trial is a clean category-isolation pass. Codex
standalone composite coverage remains unverified because of its account limit.

The current language-aware dispatch, framework-adaptive standards and native
documentation corrections postdate these trials and their frozen quality corpus.
Their source/record checks do not constitute a new matched native evaluation.

### Remaining native limitations

The full native matrix is not passed. Actual measured-capacity sharding and an
indivisible over-capacity trace remain unverified. The two missing-reference
probes demonstrated a real coordinator-to-worker boundary with flat replacement
fallback, not a complete all-category alternate nested topology.

Codex exposed distinct native context IDs and `fork_turns: none`; private passive
hook capture also exposed per-agent packet/source read requests. Its spawn-message
bodies remained encrypted, including in hook payloads. Hidden context was not
proven pristine on any host. Native observations, caller labels, reported model
names and unseen backend identities are not interchangeable.

Explicit role-model and effort overrides were not authorized for these trials.
Their native routing and rejection/fallback paths remain unverified; configured
defaults and offline option checks do not establish those outcomes.

Native host acceptance additionally needs a launch-to-handback trial of help,
default selection, explicit role overrides, effort support, native rejection
and permitted fallback, actual-model reporting, and review/fix forwarding.
Never deliberately exceed account permissions to induce failures. Offline
fixtures can cover failure mechanics; label simulated outcomes as simulated.
Do not claim autocomplete, an options picker, or native routing was verified
from frontmatter or parser tests.
