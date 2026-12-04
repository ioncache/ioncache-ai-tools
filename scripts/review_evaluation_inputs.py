"""Read explicitly bound offline evaluation evidence without touching run state."""

import copy
from pathlib import Path
import re

import report_json
import review_assignments as records
import review_compare
import review_ledger as storage


STAGES = ("discovery", "assessment", "consolidation", "output")
ELIGIBILITY = ("eligible", "already_fixed", "introduced_later", "out_of_scope", "unknown")
VALIDITIES = ("supported_defect", "supported_rejection", "uncertain")


def fields(value, required, optional=()):
    records.require(isinstance(value, dict) and set(required) <= value.keys() <=
                    set(required) | set(optional), f"Expected fields {', '.join(required)}")
    return value


def sequence(value, label):
    records.require(isinstance(value, list), f"{label} must be a list")
    return value


def unique(rows, key, label):
    result = {}
    for row in sequence(rows, label):
        records.require(isinstance(row, dict), f"{label} entries must be objects")
        name = records.text(row.get(key), label)
        records.require(name not in result, f"Repeated {label}: {name}")
        result[name] = row
    return result


def input_path(path):
    path = Path(path).absolute()
    return storage.safe_path(Path(path.anchor), str(path.relative_to(path.anchor)))


def read_bound(binding, directory):
    fields(binding, ("path", "sha256"))
    name = records.text(binding["path"], "Artifact path")
    records.require(re.fullmatch(r"[a-f0-9]{64}", binding["sha256"] or ""),
                    "Artifact needs a SHA-256 digest")
    supplied = Path(name)
    path = (input_path(supplied)
            if supplied.is_absolute() else storage.safe_path(directory, name))
    content = report_json.read_bytes(path)
    records.require(storage.digest(content) == binding["sha256"], f"Artifact bytes changed: {name}")
    return content, {"path": str(path), "sha256": binding["sha256"]}


def decode(content):
    return report_json.decode(content)[0]


def definition(value):
    records.require(value.get("schema") == 1 and type(value["schema"]) is int,
                    "Unsupported reference definition schema")
    records.text(value.get("definition"), "Reference definition version")
    cases = unique(value.get("cases"), "id", "reference case")
    records.require(bool(cases), "Reference definition needs cases, not only a public inventory")
    for case in cases.values():
        records.require(case.get("validity") in VALIDITIES, "Unknown reference validity")
        for key in ("materiality", "negative_control_eligible"):
            records.require(case.get(key) is None or type(case[key]) is bool, f"Invalid {key}")
        for key in ("requirement", "reachable_trigger", "incorrect_behavior_or_rejected_premise",
                    "consequence"):
            records.text(case.get(key), key)
    return cases


def annotation(value, statuses, artifacts):
    fields(value, ("status", "reason", "evidence"))
    records.require(value["status"] in statuses, "Unknown evidence annotation status")
    records.text(value["reason"], "Evidence rationale")
    evidence = records.strings(value["evidence"], "Evidence references")
    records.require(set(evidence) <= artifacts.keys(), "Unknown evidence artifact")
    records.require(value["status"] == "unknown" or bool(evidence),
                    "A known observation needs retained evidence")
    return copy.deepcopy(value)


def unknown(reason):
    return {"status": "unknown", "reason": reason, "evidence": []}


def occurrence_key(value):
    if isinstance(value, dict) and set(value) == {"unkeyed"}:
        records.require(type(value["unkeyed"]) is int and value["unkeyed"] >= 0,
                        "Unkeyed occurrence needs a nonnegative index")
        return ("unkeyed", value["unkeyed"])
    return ("keyed", *review_compare.ref(value))


def discoveries(snapshot):
    result = {}
    for row in sequence(snapshot.get("discoveries"), "Discoveries"):
        fields(row, ("ref", "kind", "active", "candidate", "category"))
        records.require(row["kind"] in ("candidate", "rejected-hypothesis") and
                        type(row["active"]) is bool and isinstance(row["candidate"], dict),
                        "Invalid discovery record")
        key = occurrence_key(row["ref"])
        records.require(key not in result, "Repeated discovery occurrence")
        result[key] = copy.deepcopy(row)
    handoff = snapshot.get("originals", {}).get("handoff", {})
    active = handoff.get("active")
    active_ids = {item for group in active.values() for item in group} if active is not None else None
    for index, row in enumerate(sequence(snapshot.get("unkeyed"), "Unkeyed discoveries")):
        fields(row, ("attempt", "category", "kind", "record"))
        records.require(row["kind"] in ("candidate", "rejected-hypothesis"), "Unknown unkeyed kind")
        result[("unkeyed", index)] = {
            "ref": {"unkeyed": index}, "kind": row["kind"], "category": row["category"],
            "active": row["attempt"] in active_ids if active_ids is not None else None,
            "candidate": copy.deepcopy(row["record"]),
        }
    return result


def validate_snapshot(value, run):
    records.verify_identity(value)
    records.require(type(value.get("schema")) is int and value["schema"] == 1 and value.get("run") == run,
                    "Snapshot schema or run identity mismatch")
    records.require(isinstance(value.get("context"), dict), "Snapshot needs frozen context")
    indexed = discoveries(value)
    seen = set()
    for judgment in sequence(value.get("judgments"), "Judgments"):
        fields(judgment, ("stage", "ref", "assessment"))
        key = occurrence_key(judgment["ref"])
        stage = judgment["stage"]
        records.require(stage in ("report", "merge") and key in indexed and
                        isinstance(judgment["assessment"], dict), "Judgment has no discovery source")
        records.require((stage, key) not in seen, "Repeated stage judgment")
        seen.add((stage, key))
    return value


def run_input(row, artifacts):
    fields(row, ("id", "input"), ("completion", "coverage"))
    source = row["input"]
    if source is None:
        return None
    records.require(isinstance(source, dict), "Run input must be an object")
    records.require(set(source) in ({"snapshot"}, {"plan", "handoff", "adjudication"}),
                    "Run input needs a snapshot or plan, handoff and adjudication")
    records.require(all(isinstance(key, str) and key in artifacts for key in source.values()),
                    "Run input names an unknown artifact")
    documents = {name: decode(artifacts[key]["content"]) for name, key in source.items()}
    snapshot = documents.get("snapshot")
    if snapshot is None:
        snapshot = review_compare.snapshot(row["id"], documents["plan"], documents["handoff"],
                                          documents["adjudication"])
    return validate_snapshot(snapshot, row["id"])


def run_evidence(row, snapshot, artifacts):
    completion = annotation(row.get("completion", unknown("No completion evidence")),
                            ("complete", "incomplete", "cancelled", "unknown"), artifacts)
    lifecycle = ((snapshot or {}).get("measurements") or {}).get("lifecycle") or {}
    observed = lifecycle.get("outcome")
    if observed in ("complete", "incomplete", "cancelled"):
        records.require("complete" not in lifecycle or
                        lifecycle["complete"] is (observed == "complete"),
                        "Retained lifecycle has contradictory completion fields")
        records.require(completion["status"] in ("unknown", observed),
                        "Completion annotation contradicts retained lifecycle")
        completion = {"status": observed, "reason": "Retained comparison lifecycle",
                      "evidence": list(row["input"].values())}
    coverage = row.get("coverage", {})
    records.require(isinstance(coverage, dict) and coverage.keys() <= set(STAGES),
                    "Unknown stage coverage")
    checked = {stage: annotation(coverage.get(stage, unknown("Stage completeness not established")),
                                 ("complete", "unknown"), artifacts) for stage in STAGES}
    history = (snapshot or {}).get("originals", {}).get("handoff", {}).get("history_complete")
    if history is False:
        records.require(checked["discovery"]["status"] == "unknown",
                        "Incomplete original discovery history cannot establish complete coverage")
    if snapshot is None:
        records.require(all(value["status"] == "unknown" for value in checked.values()),
                        "Unavailable run inputs cannot establish complete stage coverage")
    return {"completion": completion, "coverage": checked}


def case_observation(row, inputs):
    cases, runs, artifacts = inputs["cases"], inputs["runs"], inputs["artifacts"]
    fields(row, ("case", "run", "snapshot", "eligibility", "match", "output"))
    records.require(row["case"] in cases and row["run"] in runs, "Unknown case/run observation")
    run = runs[row["run"]]
    records.require(run["snapshot"] is not None, "Cannot match a case against unavailable run inputs")
    records.require(row["snapshot"] == run["snapshot"]["identity"],
                    "Observation targets a different snapshot; retain and reconcile the old annotation")
    eligibility = annotation(row["eligibility"], ELIGIBILITY, artifacts)
    matching = row["match"]
    fields(matching, ("status", "reason", "evidence", "occurrences"))
    match = annotation({k: v for k, v in matching.items() if k != "occurrences"},
                       ("confirmed", "ambiguous", "unknown"), artifacts)
    match["occurrences"] = copy.deepcopy(sequence(matching["occurrences"], "Match occurrences"))
    indexed = discoveries(run["snapshot"])
    selected = set()
    for occurrence in match["occurrences"]:
        key = occurrence_key(occurrence)
        records.require(key in indexed and key not in selected, "Unknown or repeated matched occurrence")
        selected.add(key)
    output = annotation(row["output"], ("actionable", "non_actionable", "absent", "unknown"), artifacts)
    return {**copy.deepcopy(row), "eligibility": eligibility, "match": match, "output": output}


def load(path):
    path = input_path(path)
    content = report_json.read_bytes(path)
    manifest = decode(content)
    fields(manifest, ("schema", "definition", "artifacts", "runs", "observations"), ("baseline",))
    records.require(type(manifest["schema"]) is int and manifest["schema"] == 1,
                    "Unsupported evaluation input schema")
    reference_bytes, reference_origin = read_bound(manifest["definition"], path.parent)
    reference = decode(reference_bytes)
    cases = definition(reference)
    records.require(isinstance(manifest["artifacts"], dict), "Artifacts must be a named map")
    artifacts = {}
    for name, binding in manifest["artifacts"].items():
        records.text(name, "Artifact name")
        raw, origin = read_bound(binding, path.parent)
        artifacts[name] = {"content": raw, **origin}
    runs = {}
    for name, row in unique(manifest["runs"], "id", "run").items():
        snapshot = run_input(row, artifacts)
        runs[name] = {"snapshot": snapshot, **run_evidence(row, snapshot, artifacts)}
    records.require(bool(runs), "Evaluation needs at least one retained run")
    baseline = manifest.get("baseline", next(iter(runs)))
    records.require(baseline in runs, "Unknown baseline run")
    inputs = {"cases": cases, "runs": runs, "artifacts": artifacts}
    observations, assigned = {}, set()
    for row in sequence(manifest["observations"], "Observations"):
        value = case_observation(row, inputs)
        pair = (row["case"], row["run"])
        records.require(pair not in observations, "Repeated case/run observation")
        observations[pair] = value
        if value["match"]["status"] != "confirmed":
            continue
        for occurrence in value["match"]["occurrences"]:
            key = (row["run"], occurrence_key(occurrence))
            records.require(key not in assigned,
                            "Occurrence matched to multiple reference cases; reconcile duplicates explicitly")
            assigned.add(key)
    return {**inputs, "observations": observations, "baseline": baseline,
            "reference": reference, "definition_origin": reference_origin,
            "manifest_origin": {"path": str(path), "sha256": storage.digest(content)}}
