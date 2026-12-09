"""Exercise import with real offline dispatch artifacts and the live ledger protocol."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import review_assignments
import review_handback_import as importer
import review_ledger as ledger
import review_ownership
import review_run
import review_setup
from review_dispatch_self_check import Fixture
from review_setup_self_check import source


def apply(root, path, revision, kind, *, reason="Offline fixture", **values):
    args = SimpleNamespace(command="apply", ledger=str(path), revision=revision,
                           event={"actor": "owner", "type": kind, "reason": reason, **values})
    with review_ownership.guard(root, [path.parent.parent], args) as validated:
        return ledger.append(args, root, validated=validated)


def start(root, plan):
    args = SimpleNamespace(command="init", objective="Review the fixture", scope="branch",
                           base="HEAD", max_loops=2, max_fix_cycles=2, storage=None)
    with review_ownership.guard(root, [ledger.storage(root)], args):
        result = ledger.init(args, root)
    path = Path(result["ledger"])
    apply(root, path, 0, "start_review", reason=importer.evidence({"phase_plan": plan}))
    return path


def collect(fixture, *, partial=False, candidates=False, outcome="complete"):
    for index, key in enumerate(fixture.plan["required"]):
        assignment = f"{key}-initial"
        candidate = {"key": assignment + "-claim", "origin": "specialist"} if candidates else None
        job = fixture.finish_review(assignment, candidate=candidate)
        assessments = [{"key": candidate["key"]}] if candidate else []
        result = fixture.finish_assessment(job, coverage="incomplete" if partial and index == 0 else "complete",
                                           assessments=assessments)
    if partial:
        return {key: Path(result[key]).read_bytes() for key in ("handoff", "adjudication")}
    result = fixture.finish_merge(result)
    final = next(row for row in result["actions"] if row["action"] == "finalize")
    assert final["outcome"] == outcome
    return {"handoff": Path(result["handoff"]).read_bytes(),
            "adjudication": Path(final["adjudication"]).read_bytes()}


def owner(*, partial=False, focused=False):
    return {"actor": "owner", "observations": [], "decisions": [],
            "checks": [] if focused else [
                {"name": "source-only", "result": "not_applicable", "evidence": "Fixture does not approve execution"}],
            "incomplete": {"outcome": "blocked", "reason": "Evidence needs recovery"} if partial else None}


def test_native_import_respects_dispatcher_final_source_verdict(source, monkeypatch):
    fixture = Fixture(source)
    path = start(source, fixture.plan)
    with monkeypatch.context() as changed:
        def unavailable(_setup):
            raise ValueError("Retained baseline source changed")

        changed.setattr(review_setup, "verify_sources", unavailable)
        collected = collect(fixture, outcome="incomplete")
    baseline = path.read_bytes()
    with pytest.raises(ValueError, match="Final review verification is incomplete"):
        importer.import_handback(source, *args_for(path, 1, fixture.plan, collected, owner()))
    assert path.read_bytes() == baseline
    stopped = importer.import_handback(source, *args_for(path, 1, fixture.plan, collected, owner(partial=True)))
    assert stopped["outcome"] == "blocked"
    assert json.loads(path.read_bytes())["events"][-1]["type"] == "stop"


def test_native_import_requires_original_verification_and_still_checks_source(source, monkeypatch):
    fixture = Fixture(source)
    path = start(source, fixture.plan)
    collected = collect(fixture)
    log = Path(fixture.manifest["run_log"])
    verified = review_run.load(log)["verification"]
    checks = Path(verified["data"]["checks_file"])
    original = checks.read_bytes()
    baseline = path.read_bytes()
    moved = log.with_suffix(".moved")
    log.rename(moved)
    with pytest.raises(ValueError, match="Final review run log is missing"):
        importer.import_handback(source, *args_for(path, 1, fixture.plan, collected, owner()))
    moved.rename(log)
    assert path.read_bytes() == baseline
    checks.write_bytes(original + b"\n")
    with pytest.raises(ValueError, match="Retained evidence changed"):
        importer.import_handback(source, *args_for(path, 1, fixture.plan, collected, owner()))
    assert path.read_bytes() == baseline
    checks.write_bytes(original)
    with monkeypatch.context() as changed:
        def unavailable(_setup):
            raise ValueError("Retained baseline source changed after final verification")

        changed.setattr(review_setup, "verify_sources", unavailable)
        with pytest.raises(ValueError, match="Retained baseline source changed after final verification"):
            importer.import_handback(source, *args_for(path, 1, fixture.plan, collected, owner()))
    assert path.read_bytes() == baseline
    result = importer.import_handback(source, *args_for(path, 1, fixture.plan, collected, owner()))
    assert json.loads(path.read_bytes())["events"][-1]["type"] == "review_done"
    assert result["revision"] == 2


def args_for(path, revision, plan, collected, judgment):
    return path, revision, {"plan": ledger.encode(plan), **collected, "owner": ledger.encode(judgment)}


def test_import_keeps_rejected_and_repeated_observations_and_exact_inputs(source, tmp_path, monkeypatch, capsys):
    fixture = Fixture(source)
    path = start(source, fixture.plan)
    collected = collect(fixture, candidates=True)
    judgment = owner()
    assessments = json.loads(collected["adjudication"])["merge"]["assembly"]["assessments"]
    handoff = json.loads(collected["handoff"])
    for item in handoff["attempts"]:
        for candidate in item["result"]["candidates"]:
            judgment["observations"].append({"attempt": item["id"], "candidate": candidate["key"], "issue": "same-issue",
                                             "summary": "Rejected fixture claim", "severity": "Low", "locations": ["app.txt"]})
    assessment = assessments[0]
    judgment["decisions"].append({
        "issue": "same-issue", "validation": "invalid", "severity": "Low", "disposition": "ignored",
        "reason": "Independent review refuted both observations", "assessment": assessment["key"],
        "independent": {"worker": None, "source": "Native caller report with unavailable identity",
                        "evidence": ["Refutation retained in the fixture assessment"]},
        "fix_eligible": False, "accepted_risk": None})
    baseline = path.read_bytes()
    missing = {**judgment, "decisions": [{**judgment["decisions"][0], "assessment": "missing"}]}
    with pytest.raises(ValueError, match="absent from the retained assembly"):
        importer.import_handback(source, *args_for(path, 1, fixture.plan, collected, missing))
    assert path.read_bytes() == baseline
    _, _, inputs = args_for(path, 1, fixture.plan, collected, judgment)
    arguments = [str(path), "--revision", "1"]
    for key, data in inputs.items():
        target = tmp_path / f"{key}.json"
        target.write_bytes(data)
        arguments.extend(["--" + key, str(target)])
    monkeypatch.chdir(source)
    with monkeypatch.context() as disabled:
        disabled.setattr(importer.plugin_config, "synchronize", lambda *args, **kwargs: {importer.FEATURE})
        assert importer.main(arguments) == 0
        assert json.loads(capsys.readouterr().out)["enabled"] is False
        assert path.read_bytes() == baseline
    assert importer.main(arguments) == 0
    state = json.loads(capsys.readouterr().out)
    item = state["findings"]["F001"]
    assert item["validation"] == "invalid" and item["disposition"] == "ignored"
    assert len(item["observations"]) == 2
    assert json.loads(item["decisions"][0]["evidence"][0])["assessment"] == assessment
    original = path.read_bytes()
    assert [row["type"] for row in json.loads(original)["events"]] == [
        "start_review", "finding", "finding", "review_done", "decision"]
    assert importer.main(arguments) == 0
    assert json.loads(capsys.readouterr().out)["already_imported"]
    assert path.read_bytes() == original
    archive = path.parent / "handback-imports" / state["import"]
    assert {item.stem: item.read_bytes() for item in archive.iterdir()} == inputs


def test_assembled_handback_can_settle_a_historical_only_candidate(source):
    fixture = Fixture(source)
    collected = collect(fixture, candidates=True)
    adjudication = json.loads(collected["adjudication"])
    assessment = adjudication["merge"]["assembly"]["assessments"][0]
    active = [({"issue": "active"}, {"reference": [ref["attempt"], ref["key"]]})
              for ref in assessment["sources"]]
    mapped = [*active, ({"issue": "historical"}, {"reference": ["superseded", "retained-claim"]})]
    known = {"active": "F001", "historical": "F002"}
    row = {"issue": "historical", "validation": "invalid", "severity": "Low", "disposition": "ignored",
           "reason": "Independently refuted the historical observation",
           "assessment": {**assessment, "key": "historical", "sources": []},
           "independent": {"worker": None, "source": "Retained independent review",
                           "evidence": ["Checked the superseded claim against the frozen source"]},
           "fix_eligible": False, "accepted_risk": None}
    [decision] = importer.decisions([row], known, {"historical"}, "owner", "fixture", adjudication, mapped)
    assert decision["id"] == "F002"
    assert json.loads(decision["evidence"][0])["assessment"] == row["assessment"]
    with pytest.raises(ValueError, match="Use the retained final assessment key"):
        importer.decisions([{**row, "issue": "active", "assessment": {**row["assessment"], "key": "active"}}],
                           known, {"active"}, "owner", "fixture", adjudication, mapped)


@pytest.mark.parametrize("checkpoint", ("before-witness", "after-witness"))
def test_batch_interruption_restores_exact_witnessed_history(source, monkeypatch, checkpoint):
    fixture = Fixture(source)
    path = start(source, fixture.plan)
    args = args_for(path, 1, fixture.plan, collect(fixture), owner())
    original = path.read_bytes()
    atomic = ledger.atomic_write
    with monkeypatch.context() as patch:
        def interrupt(target, data):
            if checkpoint == "before-witness" and target.name.startswith("HISTORY-") or (
                    checkpoint == "after-witness" and target == path):
                raise OSError("fixture interruption")
            return atomic(target, data)

        patch.setattr(ledger, "atomic_write", interrupt)
        with pytest.raises(OSError, match="fixture interruption"):
            importer.import_handback(source, *args)
    assert path.read_bytes() == original
    state = importer.import_handback(source, *args)
    assert state["already_imported"] is (checkpoint == "after-witness")
    assert state["revision"] == 2 and len(state["loops"]) == 1
    history = json.loads(path.read_bytes())["events"]
    assert [row["type"] for row in history] == ["start_review", "review_done"]


def test_unreadable_stage_is_rejected_before_advancing_history(source, monkeypatch):
    fixture = Fixture(source)
    path = start(source, fixture.plan)
    args = args_for(path, 1, fixture.plan, collect(fixture), owner())
    original = path.read_bytes()
    bounded_encode = importer.review_records.bounded_encode
    with monkeypatch.context() as patch:
        def bound_stage(value, *, message):
            patch.setattr(importer.review_records, "MAX_BYTES", 1)
            return bounded_encode(value, message=message)

        patch.setattr(importer.review_records, "bounded_encode", bound_stage)
        with pytest.raises(ValueError, match="Staged handback exceeds the recovery size limit"):
            importer.import_handback(source, *args)
    assert path.read_bytes() == original
    assert not (path.parent / ledger.HANDOFF_PENDING).exists()
    assert not (path.parent / "handback-imports").exists()
    assert importer.import_handback(source, *args)["revision"] == 2


def test_partial_stop_retries_same_counted_phase_without_duplicate_observation(source):
    fixture = Fixture(source)
    path = start(source, fixture.plan)
    assignment = fixture.manifest["launches"][0]["assignment"]
    job = fixture.finish_review(assignment, candidate={"key": "uncertain", "origin": "specialist"})
    partial = fixture.finish_assessment(job, assessments=[{"key": "uncertain"}])
    evidence = {key: Path(partial[key]).read_bytes() for key in ("handoff", "adjudication")}
    judgment = owner(partial=True)
    judgment["observations"] = [{"attempt": assignment, "candidate": "uncertain", "issue": "potential-bug",
                                 "summary": "Unsettled claim", "severity": "Low", "locations": ["app.txt"]}]
    args = args_for(path, 1, fixture.plan, evidence, judgment)
    with pytest.raises(ValueError, match="Stale revision"):
        importer.import_handback(source, path, 0, args[-1])
    (source / "app.txt").write_text("drifted\n")
    with pytest.raises(ValueError, match="Worktree drift"):
        importer.import_handback(source, *args)
    (source / "app.txt").write_text("after\n")
    state = importer.import_handback(source, *args)
    assert state["outcome"] == "blocked" and len(state["loops"]) == 1
    resumed = apply(source, path, state["revision"], "resume")
    again = importer.import_handback(source, path, resumed["revision"], args[-1])
    assert len(again["findings"]["F001"]["observations"]) == 1
    assert all(row["type"] != "review_done" for row in json.loads(path.read_bytes())["events"])


def test_focused_import_requires_exact_correction_and_independent_impact(source):
    fixture = Fixture(source)
    path = start(source, fixture.plan)
    full = collect(fixture)
    apply(source, path, 1, "finding", key="correction", summary="A fixture issue", severity="High",
          locations=["app.txt"], evidence=["Offline source evidence"])
    checks = owner()["checks"]
    apply(source, path, 2, "review_done", passes=[
        {"name": "correctness", "worker": "reviewer", "result": "complete", "evidence": "Whole file read"}],
        checks=checks)
    apply(source, path, 3, "decision", id="F001", validation="valid", disposition="open",
          severity="High", evidence=["Independent validation"])
    fixing = apply(source, path, 4, "start_fix", findings=["F001"], files=["app.txt"])
    (source / "app.txt").write_text("corrected\n")
    applied = apply(source, path, 5, "fix_done", results={"F001": {"result": "applied", "evidence": "Fixture edit"}},
                    checks=checks)
    before, after = fixing["snapshot"], applied["snapshot"]
    delta = ledger.diff(SimpleNamespace(ledger=str(path), from_snapshot=before, to_snapshot=after), None)
    request = copy.deepcopy(fixture.plan["request"])
    request["review_options"]["configuration"]["incremental_adjudication_enabled"] = False
    request["scratch_directory"] = str(fixture.private / "focused")
    request.update(kind="focused", snapshot=after, correction={
        "before": before, "after": after, "delta": delta, "impact": {
            "status": "complete", "files": ["app.txt"], "evidence": ["Offline caller trace"]}})
    wrong = review_assignments.prepare({**request, "correction": {**request["correction"], "delta": []}})
    apply(source, path, 6, "stop", outcome="interrupted", reason=importer.evidence({"phase_plan": wrong}))
    apply(source, path, 7, "resume")
    with pytest.raises(ValueError, match="exact recorded correction delta"):
        importer.import_handback(source, *args_for(path, 8, wrong, full, owner(focused=True)))
    plan = review_assignments.prepare(request)
    apply(source, path, 8, "stop", outcome="interrupted", reason=importer.evidence({"phase_plan": plan}))
    apply(source, path, 9, "resume")
    handoff = json.loads(full["handoff"])
    for attempt in handoff["attempts"]:
        packet = plan["packets"][attempt["packet"]["review_type"]]
        attempt["packet"] = packet
        attempt["result"].update(snapshot=after, packet_identity=packet["identity"],
                                 instruction_set=packet["instruction_set"]["identity"])
    evidence = {"handoff": ledger.encode(handoff)}
    with pytest.raises(ValueError, match="separate impact validator"):
        importer.import_handback(source, *args_for(path, 10, plan, evidence, owner(focused=True)))
    blocked = importer.import_handback(source, *args_for(
        path, 10, plan, evidence, owner(focused=True, partial=True)))
    assert blocked["outcome"] == "blocked"
    events = json.loads(path.read_bytes())["events"]
    assert "separate impact validator" in json.loads(events[-1]["reason"])["impact_error"]
    assert not any(event["type"] == "fixes_reviewed" for event in events)
    resumed = apply(source, path, blocked["revision"], "resume")
    handoff["other_workers"].append({"role": "validator", "worker": None, "impact_assessment": {
        "before": before, "after": after, **request["correction"]["impact"]}})
    state = importer.import_handback(source, *args_for(
        path, resumed["revision"], plan, {"handoff": ledger.encode(handoff)}, owner(focused=True)))
    assert state["phase"] == "validating_fixes"
    cycle, = state["loops"][0]["cycles"]
    assert cycle["before"] == before and cycle["after"] == after and not cycle["complete"]
