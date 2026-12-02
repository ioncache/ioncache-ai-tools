# Offline review comparison

`review_compare.py` retains discoveries and judgments separately. It never
reviews source, decides which claims are true, launches workers or changes a
review's outcome. Keep snapshots, matching annotations and comparison output
in private storage outside repositories. Do not feed previous findings to
independent discovery workers.

Ordinary SETUP.md entry calls automatically share one frozen input definition when
source, project, options, original request, host and plugin content match. The
canonical startup and report identify that definition. Different input identities
or execution observations are not a controlled cohort, even with the same PR.
Reusing inputs does not make model judgments deterministic or authorize another run.

The native runner captures `runner/comparison.json` automatically after log closure
and links it from the canonical report. It also retains the execution profile,
native observed models, session-declared effort when attributable, and available
native usage/turn measurements. Unknown observations remain unknown, not requested
defaults. Missing model or effort observations leave execution comparability
unverified, not different. Compare only mutually observed facts. Workers are
grouped by role and category, never paired by list position; missing observations
cannot establish a conflict. Compatible occurrences must match one-to-one, preserving
repeated observations; missing worker occurrences leave comparability unverified.
Retain observed model, effort and execution-profile differences. A capture failure
is reported locally and never changes review acceptance, restarts workers or
prevents delivery. If saved comparison status is
unreadable, preserve it and capture the original inputs at a writable private path.

Direct callers execute DISPATCH.md's optional `comparison_command` after closure. This
captures original handoff and assessment records, source-file hashes, the frozen
scope/configuration, report-stage decisions, canonical merge decisions and the
existing finalized timing/lifecycle measurements. The original duplicate records
remain in the retained adjudication. Missing metrics stay unavailable; requested
model choices are not observed identities. With `--run-log`, the run identity and
discovery/adjudication inputs must match its retained finalized assembly or
incomplete-run diagnostics.
`source_batches` retains each attempt's reported batch counters when available.
Prepared output bytes and issued receipts do not prove delivery or comprehension;
acknowledged receipts remain reviewer claims. Missing historical counters stay
unavailable. Compare these separately from native turns, tokens and wall time.

For retained runs or direct callers:

```sh
python3 -B "/absolute/plugin/scripts/review_compare.py" --project "/absolute/project" capture \
  --run "retained-run-id" --plan "/private/plan.json" \
  --handoff "/private/handoff.json" --adjudication "/private/adjudication-final.json" \
  --run-log "/private/run.jsonl" --output "/private/comparison/run.json"
python3 -B "/absolute/plugin/scripts/review_compare.py" --project "/absolute/project" compare \
  "/private/comparison/one.json" "/private/comparison/two.json" \
  --matches "/private/comparison/matches.json" --output "/private/comparison/result.json"
```

Omit `--run-log` for historical captures without valid finalized lifecycle
evidence. The snapshot explicitly lacks those measurements; it does not claim
completion. Output is immutable and repeatable. Use a new destination for changed
evidence instead of overwriting history. Concurrent writers serialize retention;
if a writer is active, retry after it finishes. The `review-comparison` opt-out disables
capture and comparison without affecting review, posting or timing.

Matching is a source-grounded annotation, not string similarity. A schema-1
match map contains `snapshots`, mapping each run ID to its capture identity, and
`issues`. Each issue has a stable underlying `issue` key, `status` (`confirmed`
or `ambiguous`), an evidence-backed `reason`, and `occurrences` containing
`{run, attempt, key}` references. Include multiple category sightings when they
describe the same failure. Similar titles, shared line numbers and public IDs
alone do not establish equivalence. Preserve unmatched and ambiguous records.
Historical reason codes remain missing unless recorded by the original judge;
never infer a rejection rationale from its severity or invent a coded reason.

For confirmed matches, output distinguishes which categories discovered the
issue from how report and merge adjudicators classified it. It compares validity,
severity, priority level, action, disposition, materiality and recorded reason
codes, retaining the original prose reasons and evidence. Differences inside
one run remain visible alongside cross-run differences. Missing values are not
agreement. Context differences are reported, not silently normalized away.
The context includes governing project-source content identities, category,
applicability, exceptions and selected ranges, category instruction identities,
language inventory, constraints, exclusions and normalized display/check options.
Sources inside the reviewed root use root-relative names for comparison.
Missing historical context stays unavailable. `comparability` distinguishes
different recorded inputs from unverified equivalence; it is not an execution
gate. Equal requested models never establish equal observed execution.
These records measure consistency of captured decisions, not correctness or
future model reproducibility.

Before a controlled rerun, pin source snapshot, scope, policy, host and role
settings. Retain observed models, effort, native turns/tokens and timing when
exposed. Unknown values remain unknown. Code replay checks preservation and
comparison logic; repeated comparable native runs are still needed to measure
model consistency. Do not start a live run solely to populate this corpus
without caller authorization.
