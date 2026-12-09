#!/usr/bin/env python3
"""Import retained review evidence and explicit owner decisions into a current ledger."""

import argparse
import json
from pathlib import Path
import sys
from types import SimpleNamespace

from report_json import strict_loads
from development_review import require_impact
import review_assignments as assignments
import review_coverage
import review_history
import review_ledger as ledger
import review_ownership
import review_records
import review_run
import review_setup
from review_loop_state import checks_pass, checks_valid, strings

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks" / "scripts"))
import plugin_config


FEATURE = "review-handback-import"
UNOBSERVED = "unobserved (non-identity marker)"
require = ledger.require


def evidence(value):
    return ledger.encode(value).decode().strip()


def json_object(value):
    try:
        parsed = strict_loads(value)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def event(kind, actor, identity, **values):
    return {"type": kind, "actor": actor,
            "reason": evidence({"handback_import": identity, **values.pop("reason", {})}), **values}


def prior_import(saved, identity, revision):
    return any(row["sequence"] == revision + 1 and json_object(row["reason"]).get("handback_import") == identity
               for row in saved["events"])


def checkpoint_plan(saved):
    for previous in reversed(saved["events"]):
        if previous["type"] == "stop" and previous["outcome"] in ("blocked", "interrupted"):
            reason = json_object(previous["reason"])
            if "phase_plan" in reason:
                return reason["phase_plan"]
        if previous["type"] in ("start_review", "fix_done"):
            return json_object(previous["reason"]).get("phase_plan")
    return None


def bind(path, saved, state, plan):
    require(state["outcome"] == "running" and state["phase"] in ("reviewing", "reviewing_fixes"),
            "Import needs an active counted review; resume the same checkpoint first")
    request = plan["request"]
    require(request["root"] == saved["root"] and request["base"] == saved["base"]
            and request["snapshot"] == state["snapshot"], "Handback source does not match the current ledger snapshot")
    expected = "full" if state["phase"] == "reviewing" else "focused"
    require(request["kind"] == expected and checkpoint_plan(saved) == plan,
            "Plan is not the latest retained plan for this counted review")
    if expected == "focused":
        cycle = state["loops"][-1]["cycles"][-1]
        correction = request["correction"]
        delta = ledger.diff(SimpleNamespace(ledger=str(path), from_snapshot=cycle["before"],
                                            to_snapshot=cycle["after"]), None)
        require(correction["before"] == cycle["before"] and correction["after"] == cycle["after"]
                and correction["delta"] == delta
                and {row["file"] for row in delta} <= set(request["files"]),
                "Focused plan must cover the exact recorded correction delta")


def indexed_attempts(handoff, adjudication):
    attempts = [*handoff["attempts"]]
    if adjudication and adjudication.get("merge"):
        supplemental = adjudication["merge"].get("assembly", {}).get("supplemental", [])
        attempts.extend(row["attempt"] for row in supplemental)
    index = {row["id"]: row for row in attempts}
    require(len(index) == len(attempts), "Attempt identities collide")
    return index


def completed_passes(plan, handoff, index, checked):
    active = {key: index[key] for keys in handoff["active"].values() for key in keys}
    replaced = review_coverage.replaced_attempts(active)
    resolutions = (checked.get("adjudication") or {}).get("coverage_resolutions", [])
    passes = []
    for key, item in sorted(active.items()):
        if key in replaced:
            continue
        packet, result = item["packet"], item["result"]
        details = {
            "attempt": key, "assignment": packet["assignment"], "review_type": packet["review_type"],
            "instruction_set": packet["instruction_set"]["identity"], "snapshot": packet["snapshot"],
            "review_options": plan["request"]["review_options"], "observation": item["observation"],
            "worker": item["worker"], "reported_worker": result.get("worker"),
            "coverage": result["coverage"], "report_outcome": result["outcome"], "report_path": packet["result_file"],
            "report_identity": assignments.digest(result), "limitations": result.get("limitations", []),
            "coverage_resolutions": [row for row in resolutions if row["attempt"] == key],
        }
        passes.append({"name": packet["review_type"], "worker": item["worker"] or UNOBSERVED,
                       "result": "complete", "evidence": evidence(details)})
    return passes


def observation(ref, item, candidate):
    packet = item["packet"]
    return {"reference": ref, "assignment": packet["assignment"], "category": packet["review_type"],
            "instruction_set": packet["instruction_set"]["identity"], "snapshot": packet["snapshot"],
            "worker": item["worker"], "observation": item["observation"], "candidate": candidate,
            "report_identity": assignments.digest(item["result"])}


def mapped_observations(index, mappings):
    require(isinstance(mappings, list), "Supply explicit candidate-to-issue mappings")
    supplied = {}
    for row in mappings:
        ledger.fields(row, "attempt candidate issue summary severity locations")
        ref = ledger.text(row["attempt"]), ledger.text(row["candidate"])
        require(ref not in supplied, "Multiple mappings for one candidate")
        supplied[ref] = row
    actual = {(key, candidate["key"]): (item, candidate)
              for key, item in index.items() if isinstance(item.get("result"), dict)
              for candidate in item["result"].get("candidates", [])}
    require(actual.keys() == supplied.keys(), "Map every retained candidate exactly once, including rejected and historical observations")
    return [(supplied[ref], observation(list(ref), *actual[ref])) for ref in sorted(actual)]


def findings(state, mapped, actor, identity):
    known = {item["key"]: key for key, item in state["findings"].items()}
    rows = []
    accepted = {}
    for item in state["findings"].values():
        for row in item["observations"]:
            for item_evidence in row["evidence"]:
                details = json_object(item_evidence).get("observation")
                if details:
                    accepted[assignments.digest(details)] = item["key"]
    for mapping, observed in mapped:
        issue = ledger.text(mapping["issue"])
        prior = accepted.get(assignments.digest(observed))
        if prior is not None:
            require(prior == issue, "Previously imported observation must retain its issue key")
            continue
        if issue not in known:
            known[issue] = f"F{len(known) + 1:03}"
        rows.append(event("finding", actor, identity, key=issue, summary=mapping["summary"],
                          severity=mapping["severity"], locations=mapping["locations"],
                          evidence=[evidence({"observation": observed})]))
    return rows, known


def decisions(rows, known, issues, actor, identity, adjudication, mapped):
    require(isinstance(rows, list), "Supply explicit owner decisions")
    assembly = ((adjudication or {}).get("merge") or {}).get("assembly", {})
    assessments = {item["key"]: item for item in assembly.get("assessments", [])}
    issue_by_ref = {tuple(observed["reference"]): mapping["issue"] for mapping, observed in mapped}
    assembly_issues = {issue_by_ref.get((ref["attempt"], ref["key"]))
                       for assessment in assessments.values() for ref in assessment["sources"]}
    events, seen = [], set()
    for row in rows:
        ledger.fields(row, "issue validation disposition severity reason assessment independent fix_eligible accepted_risk")
        issue = ledger.text(row["issue"])
        require(issue in known and issue not in seen, "Decisions must identify distinct known ledger issue keys")
        ledger.text(row["reason"])
        require(isinstance(row["independent"], dict), "Retain independent validation evidence")
        ledger.fields(row["independent"], "worker source evidence")
        worker = row["independent"]["worker"]
        require(worker is None or ledger.text(worker), "Independent worker must be observed or null")
        ledger.text(row["independent"]["source"])
        strings(row["independent"]["evidence"])
        selected = row["assessment"]
        if isinstance(selected, dict):
            require(issue not in assembly_issues, "Use the retained final assessment key for an assembled issue")
            require(selected.get("key") == issue and selected.get("validation") == row["validation"],
                    "Explicit assessment must identify the same ledger issue and validation")
            review_assembly_fields(selected)
            assessment = selected
        else:
            key = ledger.text(selected)
            require(key in assessments, "Final assessment key is absent from the retained assembly")
            assessment = assessments[key]
            sources = {issue_by_ref.get((ref["attempt"], ref["key"])) for ref in assessment["sources"]}
            require(sources == {issue} and not assessment.get("duplicate_of"),
                    "Use the canonical assessment for the mapped observations")
        require(assessment["validation"] == row["validation"] and assessment["validation"] != "pending",
                "Owner validation must agree with completed independent assessment")
        require(type(row["fix_eligible"]) is bool and (row["accepted_risk"] is None or
                ledger.text(row["accepted_risk"])), "Supply explicit fix eligibility and accepted-risk evidence")
        require(not row["fix_eligible"] or row["validation"] == "valid" and row["disposition"] in ("open", "fix_failed")
                and row["accepted_risk"] is None, "Fix eligibility needs an explicit valid, unresolved decision")
        events.append(event("decision", actor, identity, id=known[issue], validation=row["validation"],
                            disposition=row["disposition"], severity=row["severity"],
                            reason={"owner_reason": row["reason"]},
                            evidence=[evidence({"assessment": assessment}),
                                      evidence({"independent": row["independent"], "fix_eligible": row["fix_eligible"],
                                                "accepted_risk": row["accepted_risk"]})]))
        seen.add(issue)
    require(issues <= seen, "Resolve all newly observed issues before importing completed coverage")
    return events


def review_assembly_fields(assessment):
    from review_assembly import checked_fields

    checked_fields(assessment, complete=True, posting=None)


def verification_artifact(verification, key):
    ref = verification["files"][key]
    content = review_records.private_file(Path(ref["path"]))
    require(len(content) == ref["bytes"] and ledger.digest(content) == ref["sha256"],
            "Retained evidence changed; recover the original final verification artifacts")
    return strict_loads(content)


def verify_final_dispatch(plan, handoff, adjudication, checked, index):
    request = plan["request"]
    scratch = ledger.external_directory(Path(request["scratch_directory"]), Path(request["root"]))
    log = ledger.safe_path(scratch, "run.jsonl")
    dispatched = ledger.safe_path(scratch, "dispatch").exists()
    manifest_path = ledger.safe_path(scratch, "launches.json")
    manifest = review_setup.read(manifest_path) if manifest_path.exists() else None
    if not dispatched and not log.exists() and not (manifest and manifest["run_log"]):
        return
    require(log.exists(), "Final review run log is missing; recover the original log before importing completion")
    run = review_run.load(log)
    require(run["plan"] == plan, "Final review verification belongs to a different frozen plan")
    verification = run["verification"]
    if not dispatched and verification is None:
        return
    require(verification is not None, "Final review verification is missing; finish the existing dispatch")
    require(verification["data"]["outcome"] == "complete"
            and (run["closed"] is None or run["closed"]["outcome"] == "complete"),
            "Final review verification is incomplete; recover the existing evidence before importing completion")
    if dispatched:
        final = verification_artifact(verification, "checks_file")
        assembled = verification_artifact(verification, "assembly_file")
        require(final["structurally_complete"] is True and final["assignments"] == checked,
                "Imported coverage does not match the dispatcher's final assignment checks")
        require(final["source"] == {"source_integrity": "unchanged", "snapshot": request["snapshot"]},
                "Imported source does not match the dispatcher's final source checks")
        require(assembled["request"] == request and assembled["adjudication"] == adjudication
                and assembled["attempts"] == [*index.values()],
                "Imported evidence does not match the dispatcher's final assembly")
        raw = ledger.safe_path(scratch, "dispatch/handoff-" + assignments.digest(handoff) + ".json")
        require(review_setup.read(raw) == handoff, "Imported evidence differs from the retained handoff")
        require(manifest is not None and manifest["plan_identity"] == plan["identity"]
                and manifest["run_log"] == str(log),
                "Dispatch manifest does not match the frozen plan and run log")
        setup = review_setup.load(manifest["setup_file"])
        require(setup["records"]["scratch_directory"] == str(scratch) and
                setup["scope"]["root"] == request["root"] and setup["scope"]["snapshot"] == request["snapshot"],
                "Dispatch setup does not match the frozen source")
        review_setup.verify_sources(setup)


def build(path, saved, state, plan, handoff, adjudication, owner, identity):
    ledger.fields(owner, "actor observations decisions checks incomplete")
    actor = ledger.text(owner["actor"])
    assignments.verify_plan(plan)
    bind(path, saved, state, plan)
    checked = assignments.check(plan, handoff, adjudication)
    index = indexed_attempts(handoff, adjudication)
    mapped = mapped_observations(index, owner["observations"])
    rows, known = findings(state, mapped, actor, identity)
    full = state["phase"] == "reviewing"
    if full and (checked["structurally_complete"] or owner["checks"]):
        checks_valid(owner["checks"])
    require(full or owner["checks"] == [], "Focused review keeps checks on the existing fix_done event")
    incomplete = not checked["structurally_complete"] or full and not checks_pass(owner["checks"])
    verification_error = None
    if not incomplete:
        try:
            verify_final_dispatch(plan, handoff, adjudication, checked, index)
        except (OSError, ValueError, TypeError, KeyError) as error:
            if owner["incomplete"] is None:
                raise
            verification_error = str(error)
    impact_error = None
    if not full and not incomplete and not verification_error:
        try:
            require_impact(plan, handoff)
        except ValueError as error:
            if owner["incomplete"] is None:
                raise
            impact_error = str(error)
    if incomplete or verification_error or impact_error:
        require(not owner["decisions"], "Do not import final dispositions for incomplete coverage")
        ledger.fields(owner["incomplete"], "outcome reason")
        outcome = owner["incomplete"]["outcome"]
        require(outcome in ("blocked", "interrupted", "failed", "stalled"), "Incomplete work requires a non-success outcome")
        return [*rows, event("stop", actor, identity, outcome=outcome, reason={
            "phase_plan": plan, "owner_reason": ledger.text(owner["incomplete"]["reason"]),
            "checks": checked, "verification_checks": owner["checks"], "active": handoff["active"],
            **({"verification_error": verification_error} if verification_error else {}),
            **({"impact_error": impact_error} if impact_error else {}),
            "attempts": handoff["attempts"], "other_workers": handoff["other_workers"]})]
    require(owner["incomplete"] is None, "Completed handback cannot carry an incomplete disposition")
    done = event("review_done" if full else "fixes_reviewed", actor, identity,
                 passes=completed_passes(plan, handoff, index, checked),
                 reason={"plan_identity": plan["identity"], "phase_id": plan["phase_id"],
                         "checks": checked, "other_workers": handoff["other_workers"]},
                 **({"checks": owner["checks"]} if full else {}))
    issues = {row["key"] for row in rows}
    issues.update(row["key"] for row in state["findings"].values() if row["validation"] == "pending")
    return [*rows, done, *decisions(owner["decisions"], known, issues, actor, identity, adjudication, mapped)]


def archive(path, identity, inputs):
    folder = ledger.safe_path(path.parent, "handback-imports/" + identity)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, data in inputs.items():
        target = ledger.safe_path(folder, name + ".json")
        if target.exists():
            require(review_records.private_file(target) == data, "Retained import evidence differs")
        else:
            ledger.atomic_write(target, data)


def import_handback(root, target, revision, inputs):
    parsed = {name: strict_loads(data) for name, data in inputs.items()}
    path = ledger.ledger_path(root, target)
    base = path.parent.parent
    require(base.name == ledger.root_key(root) and base != root / ".review-loop",
            "Use the live external ledger, not a legacy or offline copy")
    args = SimpleNamespace(command="apply", ledger=str(path))
    with review_ownership.guard(root, [base], args) as (path, saved, state):
        identity = assignments.digest([saved["run_id"], revision,
                                       {key: ledger.digest(value) for key, value in inputs.items()}])
        if prior_import(saved, identity, revision):
            return {"ledger": str(path), "import": identity, "already_imported": True, **state}
        require(state["revision"] == revision, "Stale revision; read ledger status before retrying")
        before = ledger.digest(ledger.encode(saved))
        current = ledger.snapshot(root, path.parent)
        require(current == ledger.snapshot(root) and ledger.digest(ledger.encode(current)) == state["snapshot"],
                "Worktree drift; reconcile before importing evidence")
        rows = build(path, saved, state, parsed["plan"], parsed["handoff"], parsed.get("adjudication"),
                     parsed["owner"], identity)
        for row in rows:
            ledger.record_event(saved, state, row, current)
        staged = review_records.bounded_encode(
            {"before": before, "ledger": saved}, message="Staged handback exceeds the recovery size limit")
        require(current == ledger.snapshot(root), "Worktree changed before import commit")
        archive(path, identity, inputs)
        stage = ledger.safe_path(path.parent, ledger.HANDOFF_PENDING)
        ledger.atomic_write(stage, staged)
        review_history.remember(path, saved, state)
        ledger.atomic_write(path, ledger.encode(saved))
        stage.unlink()
        ledger.sync_directory(path.parent)
        return {"ledger": str(path), "import": identity, "already_imported": False, **state}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("ledger")
    parser.add_argument("--revision", type=int, required=True)
    for name in ("plan", "handoff", "adjudication", "owner"):
        parser.add_argument("--" + name, type=Path, required=name != "adjudication")
    args = parser.parse_args(argv)
    try:
        root = ledger.worktree()
        catalog = plugin_config.defaults()
        disabled = plugin_config.synchronize(str(root), catalog=catalog, strict=True, persist=False)
        if FEATURE not in catalog or FEATURE in disabled:
            result = {"enabled": False, "reason": "Use the documented manual handback mapping."}
        else:
            inputs = {name: review_records.private_file(path) for name in ("plan", "handoff", "adjudication", "owner")
                      if (path := getattr(args, name)) is not None}
            result = import_handback(root, args.ledger, args.revision, inputs)
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"review-handback-import: {error}. Preserve the original inputs and use the same revision to recover an attempted import.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
