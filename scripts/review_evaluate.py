#!/usr/bin/env python3
"""Evaluate retained review evidence offline, without launching or changing reviews."""

import argparse
from collections import Counter
import copy
import json
from pathlib import Path
import sys

import report_json
import review_assignments as records
import review_compare
import review_evaluation_inputs as inputs
import review_ledger as storage
import review_records


def retained(assessment):
    if assessment.get("validation") == "invalid" or assessment.get("material") is False:
        return False
    if assessment.get("validation") == "valid" and assessment.get("material") is True:
        return True
    return None


def any_known(values, complete):
    if any(value is True for value in values):
        return True
    if complete and all(value is False for value in values):
        return False
    return None


def trace(snapshot, matching):
    if snapshot is None:
        return []
    indexed = inputs.discoveries(snapshot)
    result = []
    for occurrence in matching["occurrences"]:
        row = copy.deepcopy(indexed[inputs.occurrence_key(occurrence)])
        row["assessments"] = {
            stage: [copy.deepcopy(judgment["assessment"]) for judgment in snapshot["judgments"]
                    if judgment["stage"] == stage and judgment["ref"] == occurrence]
            for stage in ("report", "merge")}
        result.append(row)
    return result


def stage_values(run, occurrences, observation):
    coverage = run["coverage"]
    complete = lambda stage: coverage[stage]["status"] == "complete"
    active = [row for row in occurrences if row["active"] is True]
    candidates = [row for row in active if row["kind"] == "candidate"]
    unknown_active = any(row["active"] is None for row in occurrences)
    unkeyed_candidates = any("unkeyed" in row["ref"] for row in candidates)
    proposed = True if candidates else False if complete("discovery") and not unknown_active else None
    surfaced = True if occurrences else False if complete("discovery") else None
    report = any_known([retained(item) for row in candidates for item in row["assessments"]["report"]],
                       complete("assessment") and not unkeyed_candidates)
    merged = any_known([retained(item) for row in candidates for item in row["assessments"]["merge"]],
                       complete("consolidation") and not unkeyed_candidates)
    output = observation["output"]["status"]
    delivered = True if output in ("actionable", "non_actionable") else (
        False if output == "absent" and complete("output") else None)
    return {"surfaced": surfaced, "proposed": proposed, "assessed": report,
            "consolidated": merged, "output": delivered}


def unknown_observation(case, run):
    unknown = inputs.unknown("No case/run annotation supplied")
    return {"case": case, "run": run, "eligibility": unknown,
            "match": {**unknown, "occurrences": []}, "output": unknown}


def outcome(case, row):
    eligibility = row["eligibility"]["status"]
    if eligibility not in ("eligible", "unknown"):
        return "revision_or_scope_ineligible"
    if not row["scoreable"]:
        return "unknown"
    stages = row["stages"]
    if stages["output"] is None or stages["surfaced"] is None:
        return "unknown"
    if case["validity"] == "supported_rejection":
        if row["output"]["status"] == "actionable":
            return "negative_control_false_positive"
        rejected = [item for item in row["trace"] if item["active"] and (
            item["kind"] == "rejected-hypothesis" or any(
                retained(judgment) is False for stage in item["assessments"].values() for judgment in stage))]
        return "supported_rejection" if rejected else "negative_control_not_actionable"
    if stages["output"]:
        return "retained"
    if stages["surfaced"] is False:
        return "discovery_miss"
    if not any(item["active"] is True for item in row["trace"]):
        return "unknown"
    if stages["proposed"] is False:
        return "reviewer_rejection"
    if stages["assessed"] is None:
        return "unknown"
    if stages["assessed"] is False:
        return "assessment_reversal" if row["report_judged"] else "assessment_loss"
    if stages["consolidated"] is None:
        return "unknown"
    if stages["consolidated"] is False:
        return "assessment_reversal" if row["merge_judged"] else "consolidation_loss"
    return "reporting_loss"


def evaluate_case(case, run, observation):
    value = copy.deepcopy(observation)
    matching = value["match"]
    evidence_ready = matching["status"] == "confirmed" and value["eligibility"]["status"] == "eligible"
    reference_ready = (case["validity"] == "supported_defect" and case.get("materiality") is True or
                       case["validity"] == "supported_rejection" and
                       case.get("negative_control_eligible") is True)
    value.update(validity=case["validity"], materiality=case.get("materiality"),
                 uncertainty=case.get("uncertainty"), reference_basis=case.get("validity_basis"),
                 completion=run["completion"], coverage=run["coverage"])
    value["reference"] = {key: copy.deepcopy(case.get(key)) for key in (
        "requirement", "reachable_trigger", "incorrect_behavior_or_rejected_premise", "consequence", "scope")}
    value["scoreable"] = evidence_ready and reference_ready and run["completion"]["status"] == "complete"
    value["trace"] = trace(run["snapshot"], matching)
    value["stages"] = stage_values(run, value["trace"], value)
    contradiction = value["stages"]["output"] is True and value["stages"]["surfaced"] is False
    if contradiction:
        value["scoreable"] = False
    active = [item for item in value["trace"] if item["active"] is True and item["kind"] == "candidate"]
    value["report_judged"] = bool(active) and all(item["assessments"]["report"] for item in active)
    value["merge_judged"] = bool(active) and all(item["assessments"]["merge"] for item in active)
    value["outcome"] = outcome(case, value)
    value["exclusions"] = []
    for condition, reason in (
        (value["eligibility"]["status"] != "eligible", value["eligibility"]["status"]),
        (matching["status"] != "confirmed", "matching_" + matching["status"]),
        (not reference_ready, "unsupported_or_nonmaterial_reference"),
        (run["completion"]["status"] != "complete", "run_" + run["completion"]["status"]),
        (contradiction, "output_without_discovery_in_complete_records"),
        (bool(value["trace"]) and not any(item["active"] is True for item in value["trace"]),
         "no_active_matched_occurrence"),
    ):
        if condition:
            value["exclusions"].append(reason)
    value["exclusions"].extend("stage_" + stage + "_unknown" for stage, known in value["stages"].items()
                               if known is None)
    return value


def metric(rows, stage, prerequisite=None):
    eligible = [row for row in rows if row["scoreable"] and row["stages"][stage] is not None and
                (prerequisite is None or row["stages"][prerequisite] is True)]
    return {"numerator": sum(row["stages"][stage] is True for row in eligible),
            "denominator": len(eligible), "eligible_cases": [row["case"] for row in eligible],
            "excluded_cases": [row["case"] for row in rows if row not in eligible]}


def summarize(rows):
    positives = [row for row in rows if row["validity"] == "supported_defect"]
    negatives = [row for row in rows if row["validity"] == "supported_rejection"]
    measured = [row for row in positives if row["scoreable"] and row["stages"]["surfaced"] is not None]
    negative_measured = [row for row in negatives if row["scoreable"] and
                         row["stages"]["surfaced"] is not None and row["stages"]["output"] is not None]
    end_to_end = metric(measured, "output")
    end_to_end["excluded_cases"] = [row["case"] for row in positives
                                    if row["case"] not in end_to_end["eligible_cases"]]
    return {
        "reference_cases": len(rows),
        "outcomes": dict(sorted(Counter(row["outcome"] for row in rows).items())),
        "surfaced": metric(positives, "surfaced"),
        "proposed": metric(positives, "proposed"),
        "assessment_retention": metric(positives, "assessed", "proposed"),
        "consolidation_retention": metric(positives, "consolidated", "assessed"),
        "reporting_retention": metric(positives, "output", "consolidated"),
        "end_to_end_retention": end_to_end,
        "negative_control_false_positives": {
            "numerator": sum(row["outcome"] == "negative_control_false_positive" for row in negative_measured),
            "denominator": len(negative_measured),
            "eligible_cases": [row["case"] for row in negative_measured],
            "excluded_cases": [row["case"] for row in negatives if row not in negative_measured]},
    }


def extras(run_id, snapshot, observations):
    assigned = {inputs.occurrence_key(occurrence) for row in observations if row["run"] == run_id
                for occurrence in row["match"]["occurrences"]}
    return [{"status": "unassessed_extra", **copy.deepcopy(row)}
            for key, row in inputs.discoveries(snapshot).items() if key not in assigned]


def pairs(runs, baseline):
    order = list(runs)
    selected = []
    for pair in [*((baseline, name) for name in order), *zip(order, order[1:])]:
        if pair[0] != pair[1] and pair not in selected:
            selected.append(pair)
    return selected


def comparisons(runs, baseline, results):
    result = []
    for left, right in pairs(runs, baseline):
        snapshots = [runs[name]["snapshot"] for name in (left, right)]
        compared = review_compare.compare(snapshots, {
            "schema": 1, "snapshots": {row["run"]: row["identity"] for row in snapshots},
            "issues": []}) if all(snapshots) else {
                "context_differences": {}, "comparability": {
                    "status": "unverified", "unavailable": {name: [] for name in (left, right)}}}
        comparability = compared["comparability"]
        for name in (left, right):
            run = runs[name]
            missing = comparability["unavailable"][name]
            missing.extend(key for key in ("target", "base", "snapshot", "files", "configuration",
                                            "policy_identity") if
                           (run["snapshot"] or {}).get("context", {}).get(key) is None)
            if run["snapshot"] is None:
                missing.append("retained_run_inputs")
            if run["completion"]["status"] != "complete":
                missing.append("complete_run")
            missing.extend("coverage_" + stage for stage, value in run["coverage"].items()
                           if value["status"] != "complete")
            comparability["unavailable"][name] = sorted(set(missing))
        if comparability["status"] != "different" and any(comparability["unavailable"].values()):
            comparability["status"] = "unverified"
        before = {row["case"]: row for row in results[left]["cases"]}
        transitions = [{"case": row["case"], "before": before[row["case"]]["outcome"],
                        "after": row["outcome"], "scoreable_both": row["scoreable"] and
                        before[row["case"]]["scoreable"] and row["outcome"] != "unknown" and
                        before[row["case"]]["outcome"] != "unknown"} for row in results[right]["cases"]]
        result.append({
            "left": left, "right": right, "baseline_comparison": left == baseline,
            "comparability": comparability, "context_differences": compared["context_differences"],
            "case_transitions": transitions,
            "interpretation": "Descriptive case outcomes only; no causal quality or drift claim.",
        })
    return result


def evaluate(bundle):
    runs, cases = bundle["runs"], bundle["cases"]
    observations = bundle["observations"]
    results = {}
    for run_id, run in runs.items():
        rows = [evaluate_case(case, run, observations.get(
            (case_id, run_id), unknown_observation(case_id, run_id))) for case_id, case in cases.items()]
        snapshot = run["snapshot"] or {}
        merge = snapshot.get("originals", {}).get("adjudication", {}).get("merge") or {}
        results[run_id] = {
            "snapshot": snapshot.get("identity"), "context": copy.deepcopy(snapshot.get("context")),
            "completion": run["completion"], "coverage": run["coverage"],
            "measurements": copy.deepcopy(snapshot.get("measurements")),
            "limitations": copy.deepcopy(snapshot.get("limitations", ["Retained run inputs unavailable."])),
            "cases": rows, "summary": summarize(rows),
            "extras": extras(run_id, snapshot, observations.values()) if snapshot else [],
            "extras_available": bool(snapshot),
            "duplicates": [copy.deepcopy(item) for item in merge.get("assembly", merge).get(
                "assessments", []) if item.get("duplicate_of")],
        }
    return records.seal({
        "schema": 1, "kind": "offline-review-evaluation", "definition": bundle["reference"]["definition"],
        "inputs": {"manifest": bundle["manifest_origin"], "definition": bundle["definition_origin"],
                   "artifacts": {name: {key: value[key] for key in ("path", "sha256")}
                                 for name, value in bundle["artifacts"].items()}},
        "baseline": bundle["baseline"], "runs": results,
        "comparisons": comparisons(runs, bundle["baseline"], results),
        "limitations": [
            "Seals and checksums bind evidence, not semantic truth or native backend identity.",
            "Eligibility, matching and output annotations are source-grounded scorer judgments.",
            "Missing observations, unsupported premises and incomplete runs are not confirmed misses.",
            "Unmatched discoveries remain unassessed extras, not false positives.",
            "Canonical output is not proof of user-visible delivery.",
        ],
    })


def render(result):
    records.verify_identity(result)
    records.require(result.get("kind") == "offline-review-evaluation" and result.get("schema") == 1,
                    "Expected an offline evaluation result")
    lines = ["# Offline review evaluation", "", f"Definition: `{result['definition']}`",
             f"Result identity: `{result['identity']}`", ""]
    for name, run in result["runs"].items():
        lines.extend([f"## Run `{name}`", "", f"Completion: {run['completion']['status']}", "",
                      "| Measure | Numerator | Eligible denominator |",
                      "| --- | ---: | ---: |"])
        for key, value in run["summary"].items():
            if isinstance(value, dict) and "denominator" in value:
                lines.append(f"| {key} | {value['numerator']} | {value['denominator']} |")
        extra_count = str(len(run["extras"])) if run["extras_available"] else "unavailable"
        lines.extend(["", f"Unassessed extra occurrences: {extra_count}", "",
                      f"Retained duplicate records: {len(run['duplicates'])}", "",
                      "| Case | Outcome | Eligibility | Exclusions |",
                      "| --- | --- | --- | --- |"])
        for row in run["cases"]:
            cells = [row["case"], row["outcome"], row["eligibility"]["status"],
                     ", ".join(row["exclusions"]) or "-"]
            lines.append("| " + " | ".join(str(cell).replace("|", "\\|").replace("\n", " ")
                                           for cell in cells) + " |")
        lines.append("")
    for pair in result["comparisons"]:
        lines.extend([f"Comparison `{pair['left']}` -> `{pair['right']}`: "
                      f"{pair['comparability']['status']}.",
                      f"Recorded differences: {', '.join(pair['context_differences']) or 'none observed'}.",
                      "Unknown fields: " + json.dumps(pair["comparability"]["unavailable"], sort_keys=True),
                      pair["interpretation"], ""])
        for change in pair["case_transitions"]:
            if change["before"] != change["after"]:
                lines.append(f"- `{change['case']}`: {change['before']} -> {change['after']}"
                             + (" (both measured)." if change["scoreable_both"] else " (unresolved evidence)."))
        lines.append("")
    lines.extend(["## Limitations", "", *("- " + value for value in result["limitations"])])
    return "\n".join(lines) + "\n"


def publish(path, result):
    path = Path(path).absolute()
    path = storage.safe_path(Path(path.anchor), str(path.relative_to(path.anchor)))
    source_paths = [Path(item["path"]) for item in (
        result["inputs"]["manifest"], result["inputs"]["definition"],
        *result["inputs"]["artifacts"].values())]
    records.require(all(not source.is_relative_to(path.parent) and
                        not path.parent.is_relative_to(source.parent) for source in source_paths),
                    "Choose a separate output directory, not a historical input directory")
    storage.external_directory(path.parent)
    content = review_records.bounded_encode(result)
    review_records.private_directory(path.parent)
    with review_records.locked(path.parent):
        if path.exists():
            records.require(report_json.read_bytes(path) == content,
                            "Output exists with different evidence; choose a new output path")
        else:
            storage.atomic_write(path, content)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    scoring = commands.add_parser("evaluate", allow_abbrev=False)
    scoring.add_argument("manifest", type=Path)
    scoring.add_argument("--output", type=Path, required=True)
    report = commands.add_parser("report", allow_abbrev=False)
    report.add_argument("result", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "report":
            print(render(inputs.decode(report_json.read_bytes(inputs.input_path(args.result)))), end="")
        else:
            result = evaluate(inputs.load(args.manifest))
            publish(args.output, result)
            print(json.dumps({"output": str(args.output.absolute()), "identity": result["identity"]}))
        return 0
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, storage.LedgerError) as error:
        print(f"review-evaluate: {error}; preserve original evidence and correct the explicit "
              "evaluation input or use an unused private output path. No review state was changed.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
