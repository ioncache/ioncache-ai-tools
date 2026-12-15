"""Check incremental assessment handoffs without launching or waiting for workers."""

import argparse
import copy
import json
from pathlib import Path

import review_assignments as records


def assessment_binding(attempt):
    return {"attempt": attempt["id"], "packet_identity": attempt["packet"]["identity"],
            "result_identity": records.digest(attempt["result"])}


def bind_assessment(packet, attempt, draft, worker, *, legacy=False):
    records.verify_identity(packet)
    records.verify_identity(packet["instruction_set"])
    records.verify_identity(attempt["packet"])
    records.require(packet.get("role") == "report-adjudicator", "Bind only a report-adjudicator result")
    binding = assessment_binding(attempt)
    if legacy:
        records.require("assessment_binding" not in packet and not packet.get("decision_contract"),
                        "Legacy assessment contract changed; retain the original assigned packet")
    else:
        records.require(packet.get("assessment_binding") == binding,
                        "Assessment binding changed; retain the original assigned report and packet")
    if "report_input" in packet:
        reference = packet["report_input"]
        records.require(reference["path"] in packet["inputs"] and
                        records.assessment_report_input([reference["path"]], attempt) == reference,
                        "Assessment input no longer delivers the original report")
    records.require(isinstance(draft, dict), "Assessment result must be an object")
    for key, value in binding.items():
        records.require((not legacy and key not in draft) or draft.get(key) == value,
                        f"Assessment binding conflicts at {key}; establish which report was assessed")
    records.require(worker is None or isinstance(worker, str) and bool(worker.strip()),
                    "Supply an observed native adjudicator identity or --unknown-worker")
    records.require(worker is None or worker != attempt["worker"], "Assessment reused a reviewer context")
    records.require("source_assessment" not in draft, "Bind the original leaf output, not an already bound copy")
    if packet.get("decision_contract") == 1:
        from review_assessment import expand

        expanded = expand(attempt, draft)
    else:
        expanded = copy.deepcopy(draft)
    result = {**expanded, **binding, "worker": worker,
              "source_assessment": {"packet_identity": packet["identity"],
                                    "result_identity": records.digest(draft),
                                    "reported_worker": draft.get("worker")}}
    checked_assessment(result, attempt, require_coverage=False)
    return result


def candidate_keys(result):
    candidates = result["candidates"]
    records.require(isinstance(candidates, list) and all(isinstance(item, dict) for item in candidates),
                    "Candidates must be a list of objects")
    keys = [records.text(item.get("key"), "Candidate key") for item in candidates]
    records.strings(keys, "Candidate keys within a report")
    return set(keys)


def checked_assessment(record, attempt, *, require_coverage=True):
    records.require(isinstance(record, dict), "Report assessment must be an object")
    records.require(isinstance(attempt["result"], dict), "Assessment needs the original returned report")
    records.require(record.get("packet_identity") == attempt["packet"]["identity"] and
                    record.get("result_identity") == records.digest(attempt["result"]),
                    "Stale report assessment; assess the changed report, not another discovery pass")
    records.require(record.get("coverage") in ("complete", "incomplete"), "Missing assessed coverage")
    if attempt["packet"].get("coverage_recovery_enabled"):
        from review_coverage import gaps

        gaps(record)
    records.strings(record.get("evidence"), "Assessment evidence")
    records.require(bool(record["evidence"]), "Assessment requires evidence")
    assessments = record.get("assessments")
    records.require(isinstance(assessments, list), "Missing candidate assessments")
    records.require(all(isinstance(item, dict) for item in assessments),
                    "Candidate assessments must be objects")
    keys = records.strings([item.get("key") for item in assessments], "Assessed keys")
    records.require(set(keys) == candidate_keys(attempt["result"]), "Assessment omits or adds candidate keys")
    for item in assessments:
        records.require(item.get("validation") in ("valid", "invalid", "uncertain", "pending"),
                        "Invalid assessment validation")
        records.require(bool(records.strings(item.get("evidence"), "Candidate assessment evidence")),
                        "Each assessment needs evidence")
    return (not require_coverage or record["coverage"] == "complete") and all(
        item["validation"] != "pending" for item in assessments)


def observe_worker(record, workers, declared):
    records.require(isinstance(record, dict), "Assessment record must be an object")
    worker = record.get("worker")
    records.require("worker" in record and
                    (worker is None or isinstance(worker, str) and bool(worker.strip())),
                    "Assessment worker must be an observed identity or null")
    records.require(worker is None or worker not in workers, "Assessment reused a worker context")
    records.require(worker is None or worker in declared,
                    "Record the observed assessment worker as an adjudicator in other_workers")
    if worker is not None:
        workers.add(worker)


def progress(plan, handoff, state):
    records.verify_plan(plan)
    records.require(isinstance(handoff, dict) and set(handoff) ==
                    {"history_complete", "attempts", "active", "other_workers"}, "Invalid handoff fields")
    records.require(isinstance(state, dict) and set(state) == {"reports", "merge"},
                    "Adjudication state needs reports and merge")
    records.require(isinstance(state["reports"], list), "Reports must be a list")
    errors, diagnostics, workers = [], [], set()
    indexed, workers, _ = records.attempt_index(
        plan, handoff["attempts"], errors, records.isolation_assessments(handoff))
    declared = set()
    for other in handoff["other_workers"]:
        worker = other.get("worker")
        records.require(worker is None or isinstance(worker, str) and bool(worker.strip()),
                        "Invalid other-worker identity")
        if worker is not None:
            if other["role"] == "adjudicator":
                declared.add(worker)
            else:
                workers.add(worker)
    partial = records.partial_consolidation_enabled(plan["request"])
    missing = records.active_coverage(plan, handoff["active"], indexed, errors, diagnostics,
                                     require_complete=not partial)
    active = {key for keys in handoff["active"].values() for key in keys}
    selected = {key: attempt for key, attempt in indexed.items() if key in active}
    complete, checked_reports = {}, []
    for record in state["reports"]:
        try:
            key = record["attempt"]
            records.require(key in selected, "Assessment must name a current active attempt")
            observe_worker(record, workers, declared)
            attempt = indexed[key]
            ready = checked_assessment(record, attempt, require_coverage=not partial)
            records.require(key not in complete, "Duplicate active report assessment")
            complete[key] = (ready, records.digest(record))
            checked_reports.append(record)
        except (KeyError, TypeError, ValueError) as error:
            errors.append(str(error))
    ready = [key for key, attempt in selected.items()
             if isinstance(attempt["result"], dict) and not attempt["result_error"] and key not in complete]
    enabled = records.enabled_categories(plan["request"], plan["registry"])
    unresolved = [key for key in enabled if plan["technical_applicability"][key]["status"] == "unknown"]
    incomplete = sorted(record["attempt"] for record in state["reports"]
                        if isinstance(record, dict) and record.get("attempt") in complete and
                        record.get("coverage") != "complete")
    incomplete = sorted(set(incomplete) | {
        key for key, attempt in selected.items()
        if attempt["normalized_result"] is not None and attempt["normalized_result"]["outcome"] != "complete"
        and attempt["isolation_assessment"] is None})
    resolutions, shortfalls = [], {}
    if plan.get("coverage_contract", 0) == 1:
        from review_coverage import resolved

        resolutions = resolved(selected, checked_reports, errors, shortfalls)
        diagnostics.extend(f"{parent}: {message}" for parent, messages in shortfalls.items()
                           for message in messages)
        recovered = {row["attempt"] for row in resolutions}
        incomplete = [key for key in incomplete if key not in recovered]
        incomplete = sorted(set(incomplete) | {
            key for key, attempt in selected.items() if attempt["packet"].get("coverage_recovery") and
            (attempt["normalized_result"] is None or attempt["normalized_result"]["outcome"] != "complete")})
    coverage_complete = not missing and not unresolved and not incomplete
    merge_ready = (not errors and not missing and not unresolved and handoff["history_complete"] is True and
                   set(complete) == active and all(item[0] for item in complete.values()))
    merged, consolidated = False, False
    if state["merge"] is not None:
        try:
            merge = state["merge"]
            observe_worker(merge, workers, declared)
            records.require(merge_ready, "Merge cannot complete before required report assessments")
            records.require(merge.get("snapshot") == plan["request"]["snapshot"] and
                            merge.get("plan_identity") == plan["identity"], "Merge targets another phase")
            identities = records.strings(merge.get("report_identities"), "Merged report identities")
            records.require(set(identities) == {item[1] for item in complete.values()},
                            "Merge must consume the current assessments exactly once")
            records.require(bool(records.strings(merge.get("evidence"), "Merge evidence")),
                            "Merge needs evidence")
            records.require(merge.get("outcome") in ("complete", "incomplete"), "Invalid merge outcome")
            if records.assembly_enabled(plan["request"]):
                from review_assembly import verify_receipt

                verify_receipt(plan, handoff, state["reports"], merge)
            merged = merge["outcome"] == "complete"
            consolidated = True
        except (KeyError, TypeError, ValueError) as error:
            errors.append(str(error))
    return {"ready": ready, "merge_ready": merge_ready,
            "coverage_complete": coverage_complete and set(complete) == active,
            "incomplete_attempts": incomplete, "consolidated": consolidated and not errors,
            **({"coverage_resolutions": resolutions, "coverage_shortfalls": shortfalls}
               if plan.get("coverage_contract", 0) == 1 else {}),
            "complete": merged and coverage_complete and not errors,
            "errors": errors, "limitations": diagnostics,
            "evidence_limit": "Record checks cannot prove semantic assessment or native overlap."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("handoff", type=Path)
    parser.add_argument("adjudication", type=Path)
    args = parser.parse_args()
    try:
        result = progress(*(json.loads(path.read_text()) for path in
                            (args.plan, args.handoff, args.adjudication)))
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(2, f"review-progress: {error}; retain reports and repair the handoff\n")


if __name__ == "__main__":
    raise SystemExit(main())
