"""Check development review coverage without launching workers or changing evidence."""

from collections import Counter
import argparse
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import development_jobs as jobs
import development_manifest as manifest
import review_assignments as assignments
import review_ledger as ledger
from review_loop_state import checks_pass
from review_loop_state import checks_valid


MATERIALIZATION_FEATURE = "autonomous-development-review-materialization"


def observed_identity(batch, number):
    label = f"{batch['id']}:{number}:{batch['spec']['jobs'][number - 1]['role']}"
    agents = [item for item in batch.get("native_observation", {}).get("agents", [])
              if item["label"] == label]
    manifest.require(len(agents) <= 1, "Ambiguous native worker observation; reconcile the original batch")
    return agents[0]["agentId"] if agents else None


def unlaunched_job(batch, number, worker):
    key = str(number)
    if worker is not None or key in batch["submitted"] or key in batch.get("started", {}) or batch.get("native"):
        return False
    return batch["status"] == "prepared" or (
        batch["status"] == "released" and bool(batch.get("release", {}).get("evidence")))


def phase_attempts(state, assignment, phase):
    attempts, rounds, owned, pending = [], {}, {}, []
    for batch in state.get("handoffs", {}).values():
        if batch["assignment"] != assignment["id"]:
            continue
        for number, job in enumerate(batch["spec"]["jobs"], 1):
            if job["role"] != "reviewer":
                continue
            packet = job["packet"]
            if packet.get("phase_id") != phase["phase_id"]:
                continue
            assignments.verify_packet(phase, packet)
            worker = observed_identity(batch, number)
            submitted = str(number) in batch["submitted"]
            if unlaunched_job(batch, number, worker):
                continue
            category = packet["review_type"]
            files = set(packet["scope_files"]) or {""}
            current = rounds.setdefault(category, 0)
            if owned.get((category, current), set()).intersection(files):
                current += 1
                rounds[category] = current
            owned.setdefault((category, current), set()).update(files)
            collected = batch["status"] in ("collected", "reconciled") and submitted
            result = jobs.retained_report(batch, number) if collected else None
            if batch["status"] not in ("collected", "reconciled"):
                pending.append(packet["result_file"])
            attempts.append({
                "id": packet["assignment"], "round": current, "packet": packet,
                "worker": worker, "result": result,
                "observation": {"kind": "native" if worker else "caller",
                                "source": f"Retained batch {batch['id']} job {number}; "
                                          "unexposed native identities remain unknown"},
            })
    return attempts, pending


def require_assessment_phase(phase, job, report):
    packet = job.get("packet") or {}
    if job["role"] == "adjudicator" and packet.get("role") in ("report-adjudicator", "merge-adjudicator"):
        assignments.verify_identity(packet)
        manifest.require(packet.get("research", {}).get("run_id") == phase["phase_id"] and
                         all(packet.get(key) == phase["request"][key] for key in ("root", "base", "snapshot")),
                         "Independent assessment packet belongs to another review phase")
        return
    manifest.require(report.get("snapshot") == phase["request"]["snapshot"] and
                     report.get("phase_identity") == phase["identity"],
                     "Independent assessment must name the current snapshot and phase_identity")


def materialize(state, assignment, phase, selection, *, adjudication=None):
    assignments.verify_plan(phase)
    manifest.require(assignment["role"] == "review" and
                     phase["request"]["root"] == assignment["root"] and
                     phase["request"]["base"] == assignment["comparison_base"] and
                     phase["request"]["snapshot"] == ledger.fingerprint(None, Path(assignment["root"]))["snapshot"],
                     "Phase is stale or belongs to another review assignment; retain it and select the current phase")
    manifest.require(isinstance(selection, dict) and set(selection) == {"active", "other_reports"},
                     "Select active category result paths and independent other_reports, not copied reports")
    active_paths = assignments.strings(selection["active"], "Active result paths")
    other_paths = assignments.strings(selection["other_reports"], "Independent result paths")
    attempts, pending = phase_attempts(state, assignment, phase)
    indexed = {item["packet"]["result_file"]: item for item in attempts}
    manifest.require(set(active_paths) <= indexed.keys(), "Active result is absent from this phase's collected jobs")
    active = {}
    for path in active_paths:
        attempt = indexed[path]
        active.setdefault(attempt["packet"]["review_type"], []).append(attempt["id"])
    other_workers = []
    for path in other_paths:
        sources = [(batch, number, job) for role in ("adjudicator", "validator")
                   for batch, number, job in jobs.collected_reports(state, assignment, role)
                   if job["result_file"] == path]
        manifest.require(len(sources) == 1, "Independent result is missing, uncollected or ambiguous")
        batch, number, job = sources[0]
        report = jobs.retained_report(batch, number)
        manifest.require(report.get("outcome") == "complete", "Collected independent assessment is incomplete")
        require_assessment_phase(phase, job, report)
        other_workers.append({
            "role": job["role"], "worker": observed_identity(batch, number),
            "result_file": path, "result": report,
            **{key: report[key] for key in ("impact_assessment", "isolation_assessments") if key in report},
        })
    handoff = {"history_complete": not pending, "attempts": attempts,
               "active": active, "other_workers": other_workers}
    checked = assignments.check(phase, handoff, adjudication)
    manifest.require(checked["structurally_complete"],
                     "Collected phase is incomplete; recover its existing evidence: " + json.dumps(checked))
    checked["report_json_repairs"] = jobs.require_collected_review(state, assignment, handoff, adjudication)
    from review_coverage import replaced_attempts

    replaced = replaced_attempts({item["id"]: item for item in attempts
                                 if item["packet"]["result_file"] in active_paths})
    passes = [{"name": item["packet"]["review_type"],
               "worker": item["worker"] or "unobserved (non-identity marker)",
               "result": "complete", "evidence": item["packet"]["result_file"]}
              for item in attempts if item["packet"]["result_file"] in active_paths and item["id"] not in replaced]
    return handoff, passes, checked


def main():
    import development_executor as executor
    import development_run as run

    parser = argparse.ArgumentParser(description="Materialize collected review evidence without model-authored joins")
    parser.add_argument("store")
    parser.add_argument("--assignment", required=True)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--selection", required=True)
    parser.add_argument("--checks")
    parser.add_argument("--adjudication")
    args = parser.parse_args()
    try:
        folder = Path(args.store).resolve()
        with run.locked(folder):
            state = run.load(folder)
            settings = run.feature(Path(state["root"]))
            manifest.require(MATERIALIZATION_FEATURE in settings.catalog and
                             MATERIALIZATION_FEATURE not in settings.disabled,
                             "Materialization is disabled; retain original reports and construct the checked "
                             "handoff under the same evidence and acceptance requirements")
            executor.require_current(folder)
            manifest.validate(state["manifest"], folder / "inputs")
            assignment = run.request(state, settings)
            manifest.require(state["outcome"] == "running" and assignment and assignment["id"] == args.assignment,
                             "Materialization no longer owns the active assignment")
            paths = [jobs.report_path({**assignment, "store": str(folder)}, value)
                     for value in (args.plan, args.selection)]
            phase, selection = (assignments.read_json(path) for path in paths)
            adjudication = (assignments.read_json(jobs.report_path(
                {**assignment, "store": str(folder)}, args.adjudication)) if args.adjudication else None)
            handoff, passes, checked = materialize(state, assignment, phase, selection, adjudication=adjudication)
            payload = {"type": "fixes_reviewed" if phase["request"]["kind"] == "focused" else "review_done",
                       "passes": passes}
            if payload["type"] == "review_done":
                manifest.require(args.checks, "Full review needs independently recorded check results via --checks")
                checks = assignments.read_json(jobs.report_path(
                    {**assignment, "store": str(folder)}, args.checks))
                checks_valid(checks)
                payload["checks"] = checks
            identity = assignments.digest({"handoff": handoff, "payload": payload, "adjudication": adjudication})
            directory = ledger.safe_path(folder, f"reports/{assignment['id']}/materialized/{identity}")
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            for name, value in (("handoff", handoff), ("ledger-payload", payload)):
                ledger.atomic_write(directory / f"{name}.json", manifest.encode(value))
        print(json.dumps({"handoff": str(directory / "handoff.json"),
                          "ledger_payload": str(directory / "ledger-payload.json"), "check": checked}))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"development-review: {error}", file=sys.stderr)
        return 2


def review_files(root, base):
    changed = ledger.git(root, ["diff", "--name-only", "--no-renames", "-z", base, "--"])
    untracked = ledger.git(root, ["ls-files", "--others", "--exclude-standard", "-z"])
    return sorted({os.fsdecode(name) for name in (changed + untracked).split(b"\0") if name})


def read_phase(state, record):
    manifest.require(isinstance(record, dict) and {"plan", "handoff"} <= record.keys(),
                     "A review phase needs its original plan and handoff")
    directory = (Path(state["store"]) / "reports").resolve()
    paths, records = {}, {}
    for key in ("plan", "handoff", *(("adjudication",) if record.get("adjudication") else ())):
        path = Path(record[key]).resolve()
        manifest.require(path.is_relative_to(directory) and path != directory,
                         "Review records must remain in this run's private reports")
        paths[key], records[key] = str(path), assignments.read_json(path)
    return paths, records["plan"], records["handoff"], records.get("adjudication")


def checked_phase(state, assignment, record):
    paths, phase, handoff, adjudication = read_phase(state, record)
    checked = assignments.check(phase, handoff, adjudication)
    manifest.require(checked["structurally_complete"],
                     "Category review is incomplete: " + json.dumps(checked))
    checked["report_json_repairs"] = jobs.require_collected_review(state, assignment, handoff, adjudication)
    if adjudication is not None:
        checked["adjudication_evidence"] = {
            "path": paths["adjudication"], "identity": assignments.digest(adjudication),
            "records": adjudication,
        }
    return phase, handoff, {**paths, "identity": phase["identity"],
                            "files": phase["request"]["files"], **checked}


def require_files(expected, observed, context):
    omitted = set(expected) - set(observed)
    manifest.require(not omitted, context + ": " + json.dumps(sorted(omitted)))


def current_ledger(assignment, report):
    root = Path(assignment["root"])
    current = ledger.status(SimpleNamespace(ledger=report["ledger"]), root)
    manifest.require(current["outcome"] in ("completed", "completed_with_exceptions") and
                     current["drift"] is False, "Review is incomplete or stale")
    for key in ("snapshot", "base", "loops", "completion_policy"):
        manifest.require(current[key] == report.get(key), "Completed review evidence changed: " + key)
    saved, _ = ledger.load(Path(current["ledger"]))
    manifest.require(saved["root"] == assignment["root"], "Review root does not match its assignment")
    return saved, current


def policy_identity(phase):
    request = phase["request"]
    return assignments.digest({
        "registry": phase["registry"], "resources": phase["policy_resources"],
        "review_options": request["review_options"], "exclusions": request.get("exclusions", []),
        "constraints": request["constraints"],
    })


def observed_workers(handoff):
    return [item["worker"] for item in [*handoff["attempts"], *handoff["other_workers"]]
            if item["worker"] is not None and item.get("role") != "coordinator"]


def require_passes(event, handoff):
    from review_coverage import replaced_attempts

    active = {key for values in handoff["active"].values() for key in values}
    active -= replaced_attempts({item["id"]: item for item in handoff["attempts"] if item["id"] in active})
    expected = Counter((item["packet"]["review_type"], item["worker"])
                       for item in handoff["attempts"] if item["id"] in active)
    observed = Counter((item["name"], None if item["worker"] == "unobserved (non-identity marker)"
                        else item["worker"]) for item in event["passes"])
    manifest.require(not expected or expected == observed,
                     "Ledger passes do not match the original active category workers")


def require_impact(phase, handoff):
    correction = phase["request"]["correction"]
    impact = correction.get("impact")
    manifest.require(isinstance(impact, dict) and impact.get("status") == "complete",
                     "Correction impact is unknown; recover independently checked impact evidence "
                     "or retain this review as incomplete")
    expected = {"before": correction["before"], "after": correction["after"],
                "status": "complete", "files": impact["files"]}
    validators = [item for item in handoff["other_workers"] if item["role"] == "validator"]
    manifest.require(len(validators) == 1, "Focused acceptance needs one separate impact validator")
    assessment = validators[0].get("impact_assessment")
    manifest.require(isinstance(assessment, dict) and
                     set(assessment) == {*expected, "evidence"} and
                     all(assessment.get(key) == value for key, value in expected.items()),
                     "Independent impact assessment does not match this correction")
    manifest.require(bool(assignments.strings(assessment["evidence"], "Impact assessment evidence")),
                     "Independent impact assessment needs evidence")


def baseline_files(root, saved, loop, final_files):
    before = saved["snapshots"][loop["snapshot"]]
    candidates = set(final_files)
    for cycle in loop["cycles"]:
        candidates.update(ledger.changed(saved["snapshots"][cycle["before"]],
                                         saved["snapshots"][cycle["after"]]))
    tree = {}
    for row in ledger.git(root, ["ls-tree", "-r", "-z", saved["base"]]).split(b"\0"):
        if not row:
            continue
        metadata, raw_name = row.split(b"\t", 1)
        name = os.fsdecode(raw_name)
        if name in candidates:
            mode, kind, object_id = metadata.decode().split()
            manifest.require(kind == "blob", "Unsupported comparison-base entry: " + name)
            tree[name] = {"mode": mode, "blob": ledger.digest(
                ledger.git(root, ["cat-file", "blob", object_id]))}
    return [name for name in candidates if tree.get(name) != before["files"].get(name)]


def require_phase_identity(phase, assignment, saved, snapshot, kind):
    request = phase["request"]
    manifest.require(request["root"] == assignment["root"] and request["base"] == saved["base"] and
                     request["snapshot"] == snapshot and request["kind"] == kind,
                     "Category coverage has the wrong root, base, snapshot or review kind")
    manifest.require(request.get("run_id", saved["run_id"]) == saved["run_id"],
                     "Category coverage belongs to a different review run")


def require_language_continuity(previous, phase, delta):
    current = assignments.language_inventory(phase["request"])
    changed = {item["file"] for item in delta}
    for name in current.keys() & previous.keys() - changed:
        manifest.require(current[name]["languages"] == previous[name]["languages"],
                         "Unchanged language applicability cannot be relabeled: " + name)
    return {**{name: record for name, record in previous.items() if name not in changed}, **current}


def checked_correction(context, record, cycle):
    state, assignment, saved, baseline = (context[key] for key in
                                        ("state", "assignment", "saved", "baseline"))
    phase, handoff, checked = checked_phase(state, assignment, record)
    require_phase_identity(phase, assignment, saved, cycle["after"], "focused")
    manifest.require(policy_identity(phase) == policy_identity(baseline),
                     "Changed review policy cannot reuse baseline coverage; retain incomplete evidence. "
                     "A counted full review must precede ledger completion")
    correction = phase["request"]["correction"]
    delta = ledger.diff(SimpleNamespace(ledger=context["report"]["ledger"],
                                       from_snapshot=cycle["before"], to_snapshot=cycle["after"]), None)
    manifest.require(correction["before"] == cycle["before"] and correction["delta"] == delta,
                     "Focused correction must contain the complete recorded snapshot delta")
    require_files([item["file"] for item in delta], phase["request"]["files"],
                  "Focused coverage omits correction files")
    require_impact(phase, handoff)
    validator = next(item for item in handoff["other_workers"] if item["role"] == "validator")
    jobs.require_collected_worker(state, assignment, validator)
    require_passes(cycle["review"], handoff)
    context["language_inventory"] = require_language_continuity(context["language_inventory"], phase, delta)
    workers = observed_workers(handoff)
    manifest.require(not context["workers"].intersection(workers),
                     "Focused correction reused an earlier worker context")
    context["workers"].update(workers)
    context["previous"] = phase
    return checked


def focused_coverage(state, assignment, report, data):
    saved, current = current_ledger(assignment, report)
    manifest.require(current["completion_policy"] == "focused",
                     "Focused completion policy does not match the reserved assignment")
    baseline, handoff, checked = checked_phase(state, assignment, data)
    loop = current["loops"][-1]
    manifest.require(loop["complete"] and not loop.get("invalidated"),
                     "Focused acceptance needs a completed, current full baseline")
    require_phase_identity(baseline, assignment, saved, loop["snapshot"], "full")
    require_passes(loop["review"], handoff)
    manifest.require(checks_pass(loop["review"]["checks"]), "Baseline review checks did not pass")
    final_files = review_files(Path(assignment["root"]), saved["base"])
    require_files(baseline_files(Path(assignment["root"]), saved, loop, final_files),
                  baseline["request"]["files"], "Full baseline omits changed files")
    records = data.get("corrections", [])
    manifest.require(isinstance(records, list) and len(records) == len(loop["cycles"]),
                     "Provide every ordered correction plan and handoff from the completed loop")
    context = {"state": state, "assignment": assignment, "saved": saved, "baseline": baseline,
               "previous": baseline, "language_inventory": assignments.language_inventory(baseline["request"]),
               "report": current, "workers": set(observed_workers(handoff))}
    endpoint = loop["snapshot"]
    corrections, files, phases = [], set(baseline["request"]["files"]), {baseline["phase_id"]}
    for record, cycle in zip(records, loop["cycles"]):
        manifest.require(cycle["complete"] and cycle["before"] == endpoint and
                         checks_pass(cycle["result"]["checks"]),
                         "Incomplete correction chain or failed correction checks")
        correction = checked_correction(context, record, cycle)
        phase = context["previous"]
        manifest.require(phase["phase_id"] not in phases, "Correction phase identity was reused")
        phases.add(phase["phase_id"])
        corrections.append(correction)
        files.update(correction["files"])
        endpoint = cycle["after"]
    manifest.require(endpoint == current["snapshot"], "Correction chain does not reach accepted snapshot")
    require_files(final_files, files, "Review chain omits final changed files")
    return {**checked, "files": sorted(files), "corrections": corrections,
            "completion_policy": "focused", "snapshot": endpoint}


def coverage(state, assignment, report, data):
    policy = assignment.get("review_completion_policy", "full")
    manifest.require(policy in ("full", "focused"), "Unsupported reserved review completion policy")
    manifest.require(report.get("completion_policy", "full") == policy,
                     "Review completion policy differs from its reserved assignment")
    if policy == "focused":
        return focused_coverage(state, assignment, report, data)
    manifest.require(not data.get("corrections"), "Full completion needs final full-phase coverage")
    phase, _, checked = checked_phase(state, assignment, data)
    request = phase["request"]
    manifest.require(request["root"] == assignment["root"] and request["base"] == report["base"] and
                     request["snapshot"] == report["snapshot"] and request["kind"] == "full",
                     "Final category coverage does not match the completed full review")
    require_files(review_files(Path(assignment["root"]), report["base"]), request["files"],
                  "Category review omits changed files")
    return checked


if __name__ == "__main__":
    sys.exit(main())
