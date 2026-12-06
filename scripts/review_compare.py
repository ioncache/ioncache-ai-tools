#!/usr/bin/env python3
"""Retain review evidence and compare explicitly matched issues without judging them."""

import argparse
import copy
from itertools import combinations
import json
from pathlib import Path
import sys

import report_json
import review_assignments as records
import review_options
import review_process
import review_records
import review_run
import review_timing
import review_ledger as storage


FEATURE = "review-comparison"
FIELDS = ("validation", "severity", "priority_level", "report_action", "disposition",
          "material", "reason_code")


def enabled(project):
    catalog = review_options.plugin_config.defaults()
    disabled = review_options.plugin_config.synchronize(str(project), catalog=catalog, persist=False, strict=True)
    return FEATURE in catalog and FEATURE not in disabled


def availability(project):
    try:
        return {"status": "enabled" if enabled(project) else "disabled"}
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, storage.LedgerError) as error:
        return {"status": "unavailable", "reason": str(error),
                "recovery": "Retain the finalized review; repair comparison settings before a separate capture."}


def ref(value):
    records.require(isinstance(value, dict) and set(value) == {"attempt", "key"},
                    "Issue reference needs attempt and key")
    return tuple(records.text(value[key], key) for key in ("attempt", "key"))


def context(plan):
    request = plan["request"]
    options = request["review_options"]
    sources = {}
    for category, entry in sorted(plan.get("registry", {}).items()):
        sources[category] = {
            "enabled": entry["enabled"],
            "instructions": [item["identity"] for item in entry["sources"]],
            "project": [source_identity(item, request.get("root")) for item in entry["project_sources"]],
        }
    return {
        **{key: copy.deepcopy(request[key]) for key in ("target", "base", "snapshot", "files")},
        "configuration": copy.deepcopy(options["configuration"]),
        "roles": copy.deepcopy(options.get("roles")),
        "policy_identity": records.digest({
            name: item["identity"] for name, item in plan.get("policy_resources", {}).items()}),
        "governing_sources": sources if "registry" in plan else None,
        "review_inputs": {key: copy.deepcopy(request.get(key)) for key in (
            "objective", "kind", "constraints", "exclusions", "language_inventory", "premises")},
        "options": {key: copy.deepcopy(value) for key, value in options.items()
                    if key not in ("configuration", "roles", "specified", "option_sources", "resume")},
        "observed_execution": None,
    }


def source_identity(value, root):
    result = copy.deepcopy(value)
    result.pop("content", None)
    source = Path(result["source"])
    if root and source.is_relative_to(Path(root)):
        result["source"] = str(source.relative_to(root))
    return result


def snapshot(run, plan, handoff, adjudication):
    records.verify_identity(plan)
    active = {key for values in handoff["active"].values() for key in values}
    merge = adjudication.get("merge")
    extra = (merge or {}).get("assembly", {}).get("supplemental", [])
    attempts = [*handoff["attempts"], *(item["attempt"] for item in extra)]
    active.update(item["attempt"]["id"] for item in extra)
    discoveries, judgments, unkeyed, seen = [], [], [], set()
    for attempt in attempts:
        result = attempt.get("result")
        if result is None:
            continue
        for kind, candidates in (
            ("candidate", result["candidates"]),
            ("rejected-hypothesis", result.get("coverage", {}).get("rejected_hypotheses", [])),
        ):
            for candidate in candidates:
                if "key" not in candidate:
                    unkeyed.append({"attempt": attempt["id"], "category": attempt["packet"]["review_type"],
                                    "kind": kind, "record": copy.deepcopy(candidate)})
                    continue
                reference = {"attempt": attempt["id"], "key": candidate["key"]}
                identity = ref(reference)
                records.require(identity not in seen, "Repeated discovery reference")
                seen.add(identity)
                discoveries.append({"ref": reference, "category": attempt["packet"]["review_type"],
                                    "kind": kind, "active": attempt["id"] in active,
                                    "candidate": copy.deepcopy(candidate)})
    for report in [*adjudication["reports"], *(item["assessment"] for item in extra)]:
        for item in report["assessments"]:
            judgments.append({"stage": "report", "ref": {"attempt": report["attempt"], "key": item["key"]},
                              "assessment": copy.deepcopy(item)})
    if merge is not None:
        for item in merge.get("assembly", merge).get("assessments", []):
            if item.get("duplicate_of"):
                continue
            records.require(bool(item.get("sources")), "Merged assessments need original discovery references")
            for source in item["sources"]:
                judgments.append({"stage": "merge", "ref": copy.deepcopy(source),
                                  "assessment": copy.deepcopy(item)})
    for judgment in judgments:
        records.require(ref(judgment["ref"]) in seen, "Assessment has no retained discovery source")
    identities = [(item["stage"], ref(item["ref"])) for item in judgments]
    records.require(len(identities) == len(set(identities)), "Repeated stage assessment reference")
    return records.seal({
        "schema": 1, "run": records.text(run, "Run identity"),
        "context": context(plan),
        "discoveries": sorted(discoveries, key=lambda row: ref(row["ref"])),
        "judgments": sorted(judgments, key=lambda row: (row["stage"], ref(row["ref"]))),
        "unkeyed": unkeyed,
        "originals": {"handoff": copy.deepcopy(handoff), "adjudication": copy.deepcopy(adjudication)},
        "sources": [], "measurements": None,
        "source_batches": {
            attempt["id"]: copy.deepcopy((attempt.get("result") or {}).get("coverage", {}).get(
                "source_batch_metrics")) for attempt in attempts},
        "limitations": ["Record comparison does not establish semantic truth, native execution or model consistency.",
                        "Unmatched and ambiguous records are not evidence of a discovery miss.",
                        "Requested role settings do not establish observed models or effort."],
    })


def differences(observations):
    conflicts, unavailable = {}, []
    for field in FIELDS:
        groups = {}
        for observation in observations:
            value = observation["assessment"].get(field)
            if value is None:
                unavailable.append({"run": observation["run"], "ref": observation["ref"], "field": field})
                continue
            groups.setdefault(json.dumps(value, sort_keys=True), []).append(
                {"run": observation["run"], "ref": observation["ref"]})
        if len(groups) > 1:
            conflicts[field] = [{"value": json.loads(value), "sources": sources}
                                for value, sources in sorted(groups.items())]
    return {"disagreements": conflicts, "unavailable": unavailable,
            "observations": observations}


def observed_difference(left, right):
    if left is None or right is None:
        return False
    if isinstance(left, dict) and isinstance(right, dict):
        return any(observed_difference(left[key], right[key]) for key in left.keys() & right.keys())
    return left != right


def worker_groups(execution):
    groups = {}
    for worker in execution.get("workers", []):
        group = (worker["role"], worker["category"])
        groups.setdefault(group, []).append({
            key: worker.get(key) for key in ("model", "effort", "plugin_source")})
    return groups


def match_worker(start, compatible, assigned):
    queue, previous = [(start, None)], {}
    for worker, prior in queue:
        for counterpart in compatible[worker]:
            if counterpart in previous:
                continue
            previous[counterpart] = (worker, prior)
            if counterpart in assigned:
                queue.append((assigned[counterpart], counterpart))
                continue
            while counterpart is not None:
                worker, prior = previous[counterpart]
                assigned[counterpart] = worker
                counterpart = prior
            return True
    return False


def incompatible_workers(left, right):
    if len(left) > len(right):
        left, right = right, left
    compatible = [[index for index, other in enumerate(right) if not observed_difference(worker, other)]
                  for worker in left]
    assigned = {}
    return not all(match_worker(index, compatible, assigned) for index in range(len(left)))


def execution_difference(left, right):
    if left is None or right is None:
        return False
    if any(left.get(key) != right.get(key) for key in ("profile", "concurrency")):
        return True
    left_groups, right_groups = worker_groups(left), worker_groups(right)
    for key in left_groups.keys() & right_groups.keys():
        if incompatible_workers(left_groups[key], right_groups[key]):
            return True
    return False


def compare(snapshots, matches):
    records.require(len(snapshots) >= 2, "Compare at least two retained runs")
    by_run = {}
    for value in snapshots:
        records.verify_identity(value)
        records.require(value["schema"] == 1 and value["run"] not in by_run, "Duplicate run or unknown schema")
        by_run[value["run"]] = value
    records.require(set(matches) == {"schema", "snapshots", "issues"} and matches["schema"] == 1,
                    "Match map needs schema, snapshots and issues")
    records.require(matches["snapshots"] == {key: value["identity"] for key, value in by_run.items()},
                    "Match map targets different snapshots; retain the old mapping and reconcile explicitly")
    candidates = {(run, *ref(row["ref"])): row for run, value in by_run.items()
                  for row in value["discoveries"]}
    selected, issues, issue_ids = set(), [], set()
    for issue in matches["issues"]:
        records.require(set(issue) == {"issue", "status", "reason", "occurrences"},
                        "Match needs issue, status, reason and occurrences")
        key = records.text(issue["issue"], "Underlying issue key")
        records.require(key not in issue_ids, "Repeated underlying issue key")
        issue_ids.add(key)
        records.require(issue["status"] in ("confirmed", "ambiguous"), "Match status is confirmed or ambiguous")
        records.text(issue["reason"], "Source-grounded matching reason")
        records.require(isinstance(issue["occurrences"], list) and bool(issue["occurrences"]),
                        "Match needs discovery occurrences")
        occurrences = []
        for occurrence in issue["occurrences"]:
            records.require(set(occurrence) == {"run", "attempt", "key"}, "Invalid match occurrence")
            identity = (occurrence["run"], *ref({key: occurrence[key] for key in ("attempt", "key")}))
            records.require(identity in candidates and identity not in selected,
                            "Unknown or multiply matched discovery")
            selected.add(identity)
            occurrences.append((identity, candidates[identity]))
        row = {**copy.deepcopy(issue), "discovered_by": {}, "classifications": {}}
        if issue["status"] == "confirmed":
            row["discovered_by"] = {
                run: sorted({candidate["category"] for identity, candidate in occurrences
                             if identity[0] == run and candidate["active"] and candidate["kind"] == "candidate"})
                for run in by_run}
            for stage in ("report", "merge"):
                observations = [{"run": run, **copy.deepcopy(judgment)}
                                for run, value in by_run.items() for judgment in value["judgments"]
                                if judgment["stage"] == stage and
                                any(identity == (run, *ref(judgment["ref"])) and candidate["active"]
                                    for identity, candidate in occurrences)]
                row["classifications"][stage] = differences(observations)
                assessed = {(item["run"], *ref(item["ref"])) for item in observations}
                row["classifications"][stage]["missing_assessments"] = [
                    {"run": identity[0], "ref": candidate["ref"]}
                    for identity, candidate in occurrences if candidate["active"] and
                    candidate["kind"] == "candidate" and identity not in assessed]
        issues.append(row)
    keys = sorted({key for value in by_run.values() for key in value["context"]})
    contexts = {key: {run: value["context"].get(key) for run, value in by_run.items()} for key in keys}
    drift = {key: value for key, value in contexts.items()
             if key != "observed_execution" and
             len({json.dumps(item, sort_keys=True) for item in value.values() if item is not None}) > 1}
    executions = contexts.get("observed_execution", {})
    if any(execution_difference(left, right) for left, right in combinations(executions.values(), 2)):
        drift["observed_execution"] = executions
    unavailable = {run: sorted(key for key in ("governing_sources", "review_inputs", "options",
                                             "observed_execution") if value["context"].get(key) is None or
                              key == "observed_execution" and
                              not value["context"][key].get("complete", False))
                   for run, value in by_run.items()}
    groups = {run: {key: len(rows) for key, rows in worker_groups(value).items()}
              for run, value in executions.items() if value is not None}
    expected_groups = {key: max(counts.get(key, 0) for counts in groups.values())
                       for key in set().union(*groups.values())}
    for run, observed in groups.items():
        if observed != expected_groups and "observed_execution" not in unavailable[run]:
            unavailable[run].append("observed_execution")
            unavailable[run].sort()
    return {
        "schema": 1, "snapshots": matches["snapshots"], "context_differences": drift,
        "comparability": {"status": "different" if drift else "unverified" if any(unavailable.values())
                          else "recorded-inputs-match", "unavailable": unavailable},
        "issues": sorted(issues, key=lambda row: row["issue"]),
        "unmatched": [{"run": identity[0], **copy.deepcopy(row)} for identity, row in sorted(candidates.items())
                      if identity not in selected],
        "measurements": {run: value["measurements"] for run, value in by_run.items()},
        "source_batches": {run: value.get("source_batches") for run, value in by_run.items()},
        "unkeyed": {run: value["unkeyed"] for run, value in by_run.items()},
        "limitations": ["Matching is an explicit evidence-backed annotation, not a title/ID similarity guess.",
                        "No aggregate consistency score: missing judgments, ambiguous matches and changed "
                        "contexts must remain visible. Inspect original reasons and evidence."],
    }


def read(path):
    content = report_json.read_bytes(Path(path))
    return report_json.strict_loads(content.decode()), {"path": str(Path(path).absolute()),
                                                      "sha256": storage.digest(content)}


def execution(state):
    directory = Path(state["plan"]["request"]["scratch_directory"]) / "runner"
    configuration = directory / "configuration.json"
    if not configuration.exists():
        return None, [], []
    config, origin = read(configuration)
    records.verify_identity(config)
    records.require(config["plan"] == state["plan"]["identity"], "Execution profile belongs to another plan")
    effective = review_process.model_configuration(config, directory)
    sources, workers, processes = [origin], [], []
    if effective != config:
        _, model_origin = read(directory / "model-defaults.json")
        sources.append(model_origin)
    for path in sorted(directory.glob("job-*/job.json")):
        job, job_origin = read(path)
        records.verify_identity(job)
        records.require(job["profile"] in (config["profile"], effective["profile"]),
                        "Native job differs from the frozen execution profile")
        row = state["assignments"][job["assignment"]]
        receipt_path = path.with_name("receipt.json")
        receipt, receipt_origin = read(receipt_path) if receipt_path.exists() else ({}, None)
        records.require(not receipt or receipt["job"] == job["identity"] and receipt["worker"] == row["worker"],
                        "Native receipt belongs to a different assignment")
        observed = {key: receipt.get(key) for key in ("model", "effort")}
        source = receipt.get("plugin_source", {"status": "unverified"})
        workers.append({"role": row["role"], "category": row["category"], **observed,
                        "plugin_source": source.get("identity"), "source_status": source["status"]})
        processes.append({"assignment": row["assignment"], "worker": row["worker"], "status": row["status"],
                          "requested": job["selection"], "observed": observed,
                          "native_version": receipt.get("version"), "usage": receipt.get("usage"),
                          "turns": receipt.get("turns"),
                          "plugin_source": source,
                          "receipt": str(receipt_path) if receipt_origin else None})
        sources.extend([job_origin, *([receipt_origin] if receipt_origin else [])])
    profile = {key: config["profile"][key] for key in ("host", "executable", "version", "allow_tools")}
    profile["plugin_source"] = config["profile"].get("plugin_source")
    if "subagent_model" in effective["profile"]:
        profile["subagent_model"] = effective["profile"]["subagent_model"]
    return {
        "complete": bool(workers) and all(
            all(row[key] is not None for key in ("model", "effort")) and row["source_status"] == "verified"
            for row in workers),
        "profile": profile, "concurrency": config["concurrency"],
        "workers": sorted(workers, key=lambda row: json.dumps(row, sort_keys=True)),
        "version_source": "native CLI preflight query; not inferred from requested model",
        "effort_source": "native session-declared effort only when its model matches observed assistant messages",
    }, processes, sources


def capture(args):
    inputs = [read(getattr(args, key)) for key in ("plan", "handoff", "adjudication")]
    value = snapshot(args.run, *(item[0] for item in inputs))
    value["sources"] = [item[1] for item in inputs]
    if args.run_log:
        state = review_run.load(args.run_log)
        records.require(state["plan"]["identity"] == inputs[0][0]["identity"],
                        "Measurements belong to another phase")
        records.require(args.run == state["run"], "Measurements belong to another run")
        lifecycle = review_run.finalized_evidence(args.run_log)
        finalized_inputs(state, inputs, lifecycle)
        value["measurements"] = {
            "timing": review_timing.project(review_run.timing_document(state), finalization_verified=True),
            "lifecycle": lifecycle,
        }
        observed, processes, sources = execution(state)
        value["context"]["observed_execution"] = observed
        import review_inputs

        definition = review_inputs.reference(Path(args.run_log).parent, inputs[0][0])
        value["context"]["input_definition"] = definition["identity"] if definition else None
        value["measurements"]["native_processes"] = processes
        value["sources"].extend(sources)
        value["sources"].append(read_log_identity(args.run_log))
    else:
        value["limitations"].append("No finalized lifecycle supplied; timing, tokens and turns are unavailable.")
    return records.seal({key: item for key, item in value.items() if key != "identity"})


def finalized_inputs(state, inputs, lifecycle):
    plan, handoff, adjudication = (item[0] for item in inputs)
    assembly, origin = read(lifecycle["assembly"]["path"])
    records.require(origin["sha256"] == lifecycle["assembly"]["sha256"],
                    "Retained finalized assembly changed; recover its original evidence")
    if "attempts" in assembly and "adjudication" in assembly:
        supplemental = (adjudication.get("merge") or {}).get("assembly", {}).get("supplemental", [])
        attempts = [*handoff["attempts"], *(item["attempt"] for item in supplemental)]
        records.require(assembly["attempts"] == attempts and assembly["adjudication"] == adjudication,
                        "Comparison inputs differ from finalized discovery or adjudication evidence")
        import review_assembly

        review_assembly.verify_receipt(plan, handoff, adjudication["reports"], adjudication["merge"])
        return
    records.require(not lifecycle["complete"], "Finalized assembly has no corresponding comparison inputs")
    for key, value in (("handoff", handoff), ("adjudication", adjudication)):
        path = review_run.private_path(assembly[key], state["paths"])
        retained, _ = read(path)
        records.require(path.name == key + "-" + records.digest(retained) + ".json" and retained == value,
                        "Comparison inputs differ from retained finalized diagnostics")


def automatic(runtime):
    import review_setup
    from types import SimpleNamespace

    directory = runtime.private / "runner"
    status_path = directory / "comparison-status.json"
    try:
        if status_path.exists():
            retained = review_setup.read(status_path)
            records.require(isinstance(retained, dict) and retained.get("status") in (
                "captured", "disabled", "unavailable"), "Comparison status has an invalid outcome")
            return retained
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, storage.LedgerError) as error:
        return {"status": "unavailable", "reason": f"Comparison status could not be read: {error}",
                "recovery": "Retain the finalized review and capture its original inputs at a writable private path."}
    configuration = availability(runtime.setup["project"])
    if configuration["status"] == "disabled":
        return configuration
    destination = directory / "comparison.json"
    try:
        records.require(configuration["status"] == "enabled", configuration.get("reason", "Comparison unavailable"))
        inputs = review_setup.read(directory / "comparison-inputs.json")
        records.verify_identity(inputs)
        records.require(inputs["plan"] == runtime.manifest["plan"] and inputs["run_log"] == runtime.log and
                        inputs["run"] == runtime.state["run"], "Comparison inputs belong to another run")
        value = capture(SimpleNamespace(**inputs))
        with review_records.locked(directory):
            review_setup.retain(destination, value)
        execution = value["context"].get("observed_execution")
        limitations = []
        if execution and any(row["source_status"] != "verified" for row in execution["workers"]):
            limitations.append("Native loaded-plugin source is unverified or mismatched; see comparison execution evidence.")
        result = {"status": "captured", "path": str(destination), "identity": value["identity"],
                  "limitations": limitations}
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, storage.LedgerError) as error:
        result = {"status": "unavailable", "reason": str(error),
                  "recovery": "Retain the finalized review and run review_compare.py capture with its original inputs."}
    try:
        review_setup.retain(status_path, result)
    except (OSError, ValueError, RuntimeError, storage.LedgerError) as error:
        result = {"status": "unavailable", "reason": f"Comparison status could not be retained: {error}",
                  "recovery": "Retain the finalized review and capture its original inputs at a writable private path."}
    return result


def read_log_identity(path):
    return {"path": str(Path(path).absolute()), "sha256": storage.digest(report_json.read_bytes(Path(path)))}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--project", type=Path, default=Path.cwd())
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("capture")
    for name in ("run", "plan", "handoff", "adjudication", "output"):
        collect.add_argument("--" + name, required=True)
    collect.add_argument("--run-log")
    comparison = commands.add_parser("compare")
    comparison.add_argument("snapshots", nargs="+", type=Path)
    comparison.add_argument("--matches", type=Path, required=True)
    comparison.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if not enabled(args.project):
            print(json.dumps({"enabled": False, "reason": "Review comparison is disabled; retain originals."}))
            return 0
        output = Path(args.output).absolute()
        storage.external_directory(output.parent)
        storage.safe_path(output.parent, output.name)
        value = capture(args) if args.command == "capture" else compare(
            [read(path)[0] for path in args.snapshots], read(args.matches)[0])
        content = review_records.bounded_encode(value)
        review_records.private_directory(output.parent)
        with review_records.locked(output.parent):
            if output.exists():
                records.require(report_json.read_bytes(output) == content, "Output exists with different evidence")
            else:
                storage.atomic_write(output, content)
        print(json.dumps({"enabled": True, "output": str(output), "identity": value.get("identity")}))
        return 0
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, storage.LedgerError) as error:
        print(f"review-compare: {error}; retain originals, correct the explicit input or match map, "
              "retry after an active writer finishes, or choose an unused private output path",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
