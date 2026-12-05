# Offline review evaluation

`scripts/review_evaluate.py` compares a versioned reference definition with
retained discovery, assessment and output evidence. It does not launch reviewers,
execute reviewed source, repair old runs or change their judgments. No hook,
review command, setting, canonical output or resumption path invokes it.

An evidence identity establishes which bytes were inspected, not whether a claim
is true. A separately assigned scorer supplies source-grounded eligibility,
matching and output annotations. The evaluator checks bindings and projects those
annotations together with the original records. It does not perform semantic
matching or adjudication.

## Usage

Run from a contributor checkout with Python 3.11 or later. No additional runtime
packages or plugin configuration are needed.

```sh
python3 -B scripts/review_evaluate.py evaluate /private/evaluation-inputs/input.json \
  --output /private/evaluation-results/baseline.json
python3 -B scripts/review_evaluate.py report /private/evaluation-results/baseline.json
```

The result is immutable JSON. Repeating the same evaluation at the same output
path succeeds only when the bytes match. Changed evidence needs a new input
version and output path; preserve the preceding versions. `report` renders the
retained result as Markdown on stdout without changing it.

Outputs must be outside every repository and in a separate directory from the
input files, not within an input directory or its ancestors. Inputs are bounded
regular files with explicit SHA-256 bindings. Symlinks and parent traversal are
rejected for both input and output paths. Input reads do not change permissions.
Only the separate output directory receives the existing private-directory and
writer-lock policy.

Missing files, changed hashes, malformed JSON, unsupported schemas and
contradictory bindings produce an evaluator diagnostic and exit status 2. Fix
the explicit evaluation input, retry after the output writer finishes, or use
an unused output path. No plugin runtime permission or review acceptance decision
is produced. Missing historical evidence must instead be represented as unknown;
do not claim complete coverage and substitute an empty artifact.

## Reference definition

The evaluator consumes the private schema-1 definition established by
[evaluations/pr-97.md](evaluations/pr-97.md). The public
[evaluations/pr-97-cases.json](evaluations/pr-97-cases.json) is an index with
checksums, not a complete scoring definition.

The required reference fields are `schema: 1`, a nonempty `definition` version
and a nonempty `cases` list. Each case has a unique `id`, `requirement`,
`reachable_trigger`, `incorrect_behavior_or_rejected_premise`, `consequence`
and `validity`. Validity is `supported_defect`, `supported_rejection` or
`uncertain`. `materiality` and `negative_control_eligible` are booleans or null;
absent values remain unknown. `validity_basis` and `uncertainty` are preserved
in the result.

Other reference fields remain in the bound original. In particular, historical
`processing` labels, thread resolution, recommended fixes and inventory counts
do not supply evaluation observations. The corrected PR 97 definition's inherited
archive base differs from its own location. Explicitly map the needed files from
the retained artifact index; the evaluator never follows archived absolute paths,
executes an old helper or repairs a historical store.

Keep disputed premises outside confirmed-defect scoring. A later defensive
correction does not prove an earlier native trigger. If several reference entries
describe the same underlying issue, reconcile them in a new versioned definition
with their original evidence retained. One occurrence cannot score as two cases.

## Evaluation input

An input has this schema-1 structure. Angle-bracket values are placeholders for
actual identities and paths, not literal values to submit.

```json
{
  "schema": 1,
  "definition": {
    "path": "/private/reference/private-definition.json",
    "sha256": "<SHA-256 of the definition bytes>"
  },
  "artifacts": {
    "capture": {
      "path": "/private/archive/comparison.json",
      "sha256": "<SHA-256 of the capture bytes>"
    },
    "source-check": {
      "path": "/private/archive/source-correspondence.json",
      "sha256": "<SHA-256 of the source evidence bytes>"
    },
    "report": {
      "path": "/private/archive/report.md",
      "sha256": "<SHA-256 of the retained report bytes>"
    }
  },
  "runs": [
    {
      "id": "<original run ID>",
      "input": {"snapshot": "capture"},
      "coverage": {
        "discovery": {
          "status": "complete",
          "reason": "All original candidates and rejected hypotheses are retained.",
          "evidence": ["capture"]
        },
        "output": {
          "status": "complete",
          "reason": "The complete canonical output is retained.",
          "evidence": ["report"]
        }
      }
    }
  ],
  "observations": [
    {
      "case": "<reference case ID>",
      "run": "<original run ID>",
      "snapshot": "<sealed comparison identity>",
      "eligibility": {
        "status": "eligible",
        "reason": "Source evidence establishes the trigger in the frozen scope.",
        "evidence": ["source-check"]
      },
      "match": {
        "status": "confirmed",
        "reason": "No retained occurrence matches this trigger, behavior and consequence.",
        "evidence": ["capture", "source-check"],
        "occurrences": []
      },
      "output": {
        "status": "absent",
        "reason": "The underlying issue is absent from the complete canonical output.",
        "evidence": ["report"]
      }
    }
  ]
}
```

Artifact paths may be absolute or relative to the input file without `..`.
Every artifact is read and checked, even if no case references it. Do not include
unneeded private files. An unknown annotation may have an empty `evidence` list;
every known annotation needs a rationale and at least one named artifact.

Run inputs accept either an existing schema-1 comparison `snapshot` or the three
artifact names `plan`, `handoff` and `adjudication`. The latter uses the existing
pure snapshot projection, not live-run loading or recovery. It works on explicitly
mapped relocated archives and preserves original records. It does not invent
missing native measurements. An initial input with `observations: []` produces
unscored rows and the snapshot identities needed for subsequent annotations.

Use `input: null` for a retained allocation whose plan/original inputs are
unavailable. Explain the boundary in its completion annotation and retain any
supporting allocation record as a named artifact. Such a run has no invented
snapshot, no available extra-discovery count and no scoreable cases. Its stage
coverage must remain unknown, and no case matches can target it.

Run `completion` uses `status`, `reason` and `evidence`. Status is `complete`,
`incomplete`, `cancelled` or `unknown`. A retained lifecycle outcome takes
precedence, and a conflicting supplied outcome is an error. Without either,
completion is unknown. Worker completion alone does not establish review
completion.

`coverage` has independent `discovery`, `assessment`, `consolidation` and `output`
annotations. Each status is `complete` or `unknown`; omitted stages are unknown.
An original handoff declaring incomplete history cannot have complete discovery
coverage. Complete coverage means the stage records are available, not that the
review found every defect.

Each case/run observation binds the exact comparison identity, so changing the
source, base, options, instructions or retained judgments requires explicit
reconciliation. Omitted case/run observations remain unknown.

| Annotation | Allowed statuses and interpretation |
| --- | --- |
| `eligibility` | `eligible`, `already_fixed`, `introduced_later`, `out_of_scope`, `unknown`. Establish source correspondence and frozen scope rather than relying on timestamps or filenames. |
| `match` | `confirmed`, `ambiguous`, `unknown`. Occurrences are `{attempt, key}` references, or `{unkeyed: index}` for legacy unkeyed records in the bound snapshot. Empty occurrences explicitly represent zero sightings. |
| `output` | `actionable`, `non_actionable`, `absent`, `unknown`. Inspect the complete output, including applicable known-issue sections. Do not infer absence from a missing report or a rejection's action field. |

Matching must address counterevidence, not equate titles, locations, totals or a
bot's verdict. Include every supported category sighting, even a rejection beside
a retained finding. Inactive occurrences establish that the issue surfaced but
do not count as an active proposal. Without an active match, failure-stage
attribution stays unknown rather than becoming a discovery miss. Ambiguous
matches are not confirmed misses. Ambiguous and unknown matches may share
occurrences with other observations but remain unscored. Only confirmed matches
reserve an occurrence for one case.

## Results and denominators

The JSON retains the input identities, original matching occurrences and stage
judgments, duplicate records, context, measurement availability and annotations.
Its readable report shows per-run outcomes, stage denominators and comparison
limitations. Every metric also records its eligible and excluded case IDs.

Only supported material defects, or explicitly eligible negative controls, can
be scored. They require confirmed matching, revision/scope eligibility and a
complete run. An incomplete or cancelled run may demonstrate a local event, but
its observations remain outside complete-run denominators.

| Measure | Numerator / denominator |
| --- | --- |
| `surfaced` | Issues with a candidate or rejected hypothesis / eligible defects with known discovery observations |
| `proposed` | Issues with an active candidate / eligible defects with known candidate observations |
| `assessment_retention` | Issues with a supported report assessment / proposed defects with known report-stage outcomes |
| `consolidation_retention` | Issues retained by consolidation / report-retained defects with known consolidation outcomes |
| `reporting_retention` | Issues retained in output / consolidated defects with known output outcomes |
| `end_to_end_retention` | Issues retained in output / eligible defects with known discovery and output observations |
| `negative_control_false_positives` | Negative controls reported as actionable / eligible negative controls with known discovery and output observations |

A known positive observation can survive incomplete stage records. A negative
observation needs complete records for that stage. Unknown values never count
as false, and a denominator of zero means no measurement, not success.

Outcomes distinguish `discovery_miss`, `reviewer_rejection`, `assessment_reversal`,
`assessment_loss`, `consolidation_loss`, `reporting_loss`, `retained`, supported
rejections, negative-control false positives, ineligible cases and unknowns.
An explicit rejecting judgment differs from a missing judgment in otherwise
complete stage records. Uncertain validity/materiality is not an established
rejection. A retained finding in another category prevents an overall miss.
Duplicate occurrences consolidate into one case, not multiple successful finds.

Extra unmatched discoveries, including rejected hypotheses and superseded
attempts, retain their original records as `unassessed_extra`. They are not
automatically false positives. Validate worthwhile extras independently and
add them to a new reference version before scoring them. Actionable precision
over the complete output remains unavailable until all relevant extras have
been assessed; the evaluator does not invent a precision score.

Canonical output is not proof of user-visible delivery. A preserved non-actionable
finding is not automatically a negative-control false positive. A missing original,
uncertain producer or ambiguous match is not proof that a reviewer was wrong.

## Before and after instruction changes

This procedure specifies future approved trials; it does not authorize launches.

The retained
[review redesign for better discovery](review-evaluation.md#review-redesign-for-better-discovery)
considered replacing the review architecture, not only its instructions.
Its first candidate combines two independent whole-change source reviews and
verification; execution-assisted discovery is a separate alternative. Evaluation
judges additional supported findings and their cost. The separately authorized
[whole-change comparison](review-evaluation.md#independent-whole-change-comparison)
records complementary discoveries and missed ordinary findings. The later
[execution-assisted comparison](review-evaluation.md#execution-assisted-comparison)
found one supported defect absent from both prior approaches, but missed other
supported findings and matched none of the fixed eligible correctness positives.
Neither trial shipped a replacement. The maintainer ended the investigation as
unsuccessful; its records remain evidence, not an active implementation plan.
The design itself authorizes no launches. Earlier scores remain unchanged.

1. Freeze the reference version, eligibility rules and exposure record. Keep
   calibration cases distinct from reserved cases. PR 97's public feedback and
   the implementer's prior access remain disclosed. A designer who sees reserved
   answers makes those cases exposed; removing the answers does not restore
   their held-out status.
2. Freeze the reviewed source, base, full change and scope independently of the
   initial plugin baseline. A historical defective subject is not the executing
   plugin baseline. Preserve plugin content, category/policy instruction identities,
   project contracts, options and configuration. Record the authorized finite
   budget, quality/false-positive criteria and acceptable runtime/cost effects
   before any behavior-changing trial. This tool supplies no thresholds or model
   rankings.
3. Use fresh single-purpose native contexts for each discovery assignment.
   Keep existing whole-scope category responsibilities. Supply only source,
   required caller boundaries, original objective and the frozen candidate
   instructions. Withhold references, expected findings, prior reports,
   feedback URLs, correction diffs and split labels. Give expected judgments
   to a separate scorer only after discovery results are frozen.
4. Include held-out cases and full-change reviews, not only isolated exposed
   examples. Hold the host, topology, tool permissions, requested role settings,
   source and scope fixed except for the declared treatment. Retain observed
   models and effort separately from requested values. Keep host/version,
   plugin-source observations, instruction/configuration identities, timing
   windows and available usage in the original capture. Missing observations
   stay null or explicitly unavailable; do not infer cost from invented rates
   or elapsed time from overlapping worker-duration sums.
5. Freeze outputs, source-grounded matches and all scoring judgments, including
   counterevidence and extras. Keep every initial and per-step result. Order the
   input `runs` chronologically and optionally specify `baseline` as a run ID
   (the first run is the default). The evaluator compares each run with the
   baseline and its immediate predecessor, retaining case-outcome transitions.
6. Inspect correct findings, supported rejections, uncertainties, stage loss and
   runtime/usage separately. Preserve complete evidence on both sides of a
   correction. Resolve demonstrated regressions before landing a behavior change.
   Unknowns and unevaluated routes remain limitations, not inferred improvements.

Comparisons reuse the existing comparison context and observed-execution matching.
Changed source/base/options, instructions, project contracts, plugin content or
mutually observed model/effort differences stay visible as `different`. Missing
observations and noncomplete evidence leave equivalence `unverified`, not measured
drift. Even `recorded-inputs-match` does not establish hidden-context equivalence
or semantic quality.

Instruction changes are expected recorded differences, not a reason to suppress
those fields. The evaluator reports descriptive before/after case transitions,
not causal quality deltas or directly comparable scores for unverified runs.
The approved trial record must explain the intended treatment and other controls.

## Offline verification

The exposed source pair in `scripts/fixtures/review_evaluation/` establishes an
optional-observer defect and a supported list-alias rejection. Tests exercise the
source contract separately from simulated review judgments. They then verify
zero occurrences, stage loss, duplicate consolidation, changed-revision
ineligibility, uncertainty, archive ingestion and immutable-output recovery.
They do not measure model quality or execute historical PR 97 source.

```sh
.venv/bin/python -m pytest -n auto \
  scripts/review_evaluate_self_check.py scripts/review_compare_self_check.py
```
