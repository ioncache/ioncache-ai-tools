"""Offline evidence comparisons, without semantic matching or model calls."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import review_assignments as records
import review_compare as compare
import review_options
import review_run
import review_runner
import review_setup
from review_setup_self_check import source
from review_dispatch_self_check import Fixture
from review_runner_self_check import install_launch, native


def captured(run, key, *, validation="valid", severity="Medium"):
    candidate = {"key": key, "title": "Identical titles do not identify issues", "custom": {"retained": True}}
    assessment = {"key": key, "validation": validation, "severity": severity, "priority_level": "P2",
                  "report_action": "Act" if validation == "valid" else "None", "material": True,
                  "disposition": "open", "reason": "The original source-grounded rationale",
                  "evidence": ["source.py:4"]}
    plan = records.seal({"request": {"target": "fixture", "base": "base", "snapshot": "same",
                                    "files": ["source.py"], "review_options": {"configuration": {}, "roles": {}}}})
    handoff = {"active": {"correctness": ["review"]}, "attempts": [{
        "id": "review", "packet": {"review_type": "correctness"}, "result": {"candidates": [candidate]}}],
        "history_complete": True, "other_workers": []}
    adjudication = {"reports": [{"attempt": "review", "assessments": [assessment]}], "merge": None}
    return compare.snapshot(run, plan, handoff, adjudication)


def matches(*snapshots, status="confirmed"):
    return {"schema": 1, "snapshots": {row["run"]: row["identity"] for row in snapshots}, "issues": [{
        "issue": "underlying-boundary-error", "status": status, "reason": "Same affected boundary and failure",
        "occurrences": [{"run": row["run"], **row["discoveries"][0]["ref"]} for row in snapshots]}]}


def test_classification_changes_are_separate_from_discovery_and_preserve_evidence():
    left, right = captured("left", "COR1"), captured("right", "SEC9", validation="invalid", severity="Low")
    result = compare.compare([left, right], matches(left, right))
    issue = result["issues"][0]
    assert issue["discovered_by"] == {"left": ["correctness"], "right": ["correctness"]}
    decisions = issue["classifications"]["report"]
    assert set(decisions["disagreements"]) == {"validation", "severity", "report_action"}
    assert {row["field"] for row in decisions["unavailable"]} == {"reason_code"}
    assert decisions["observations"][0]["assessment"]["reason"] == "The original source-grounded rationale"
    assert left["discoveries"][0]["candidate"]["custom"] == {"retained": True}


def test_captured_no_action_agreement_does_not_hide_validity_disagreement():
    fixture = json.loads((Path(__file__).parent / "fixtures/review_comparison.json").read_text())
    snapshots = []
    for index, assessment in enumerate(fixture["assessments"]):
        value = captured(f"trial-{index}", fixture["issue"])
        value["judgments"][0]["assessment"] = {**assessment, "key": fixture["issue"]}
        snapshots.append(records.seal({key: item for key, item in value.items() if key != "identity"}))
    result = compare.compare(snapshots, matches(*snapshots))
    assert set(result["issues"][0]["classifications"]["report"]["disagreements"]) == {
        "validation", "disposition"}


def test_equal_titles_are_not_matches_and_ambiguity_is_not_a_miss():
    left, right = captured("left", "one"), captured("right", "one")
    mapping = matches(left, right)
    mapping["issues"] = []
    assert len(compare.compare([left, right], mapping)["unmatched"]) == 2
    result = compare.compare([left, right], matches(left, right, status="ambiguous"))
    assert result["issues"][0]["classifications"] == {}
    assert result["issues"][0]["discovered_by"] == {}


def test_historical_unkeyed_rejections_and_missing_judgments_remain_unresolved():
    left = captured("left", "one")
    handoff = copy.deepcopy(left["originals"]["handoff"])
    handoff["attempts"][0]["result"]["coverage"] = {
        "rejected_hypotheses": [{"hypothesis": "Historical unkeyed rejection", "reason": "No evidence"}]}
    plan = records.seal({"request": {**left["context"], "review_options": {"configuration": {}, "roles": {}}}})
    right = compare.snapshot("right", plan, handoff, {"reports": [], "merge": None})
    result = compare.compare([left, right], matches(left, right))
    assert result["unkeyed"]["right"][0]["record"]["hypothesis"] == "Historical unkeyed rejection"
    assert result["issues"][0]["classifications"]["report"]["missing_assessments"] == [
        {"run": "right", "ref": {"attempt": "review", "key": "one"}}]


def test_source_batch_counters_survive_capture_without_inventing_historical_measurements():
    left = captured("left", "one")
    handoff = copy.deepcopy(left["originals"]["handoff"])
    counters = {"calls": 3, "output_bytes": 11000, "receipts_issued": 6, "receipts_acknowledged": 5}
    handoff["attempts"][0]["result"]["coverage"] = {"source_batch_metrics": counters}
    plan = records.seal({"request": {**left["context"], "review_options": {"configuration": {}, "roles": {}}}})
    right = compare.snapshot("right", plan, handoff, {"reports": [], "merge": None})
    result = compare.compare([left, right], matches(left, right))
    assert result["source_batches"] == {"left": {"review": None}, "right": {"review": counters}}
    assert result["measurements"] == {"left": None, "right": None}


def test_context_drift_and_stale_or_repeated_matches_are_visible():
    left, right = captured("left", "one"), captured("right", "two")
    right["context"]["snapshot"] = "changed"
    right = records.seal({key: value for key, value in right.items() if key != "identity"})
    mapping = matches(left, right)
    assert "snapshot" in compare.compare([left, right], mapping)["context_differences"]
    mapping["snapshots"]["left"] = "stale"
    with pytest.raises(ValueError, match="different snapshots"):
        compare.compare([left, right], mapping)
    mapping = matches(left, right)
    mapping["issues"][0]["occurrences"].append(mapping["issues"][0]["occurrences"][0])
    with pytest.raises(ValueError, match="multiply matched"):
        compare.compare([left, right], mapping)


def test_capture_of_closed_dispatch_run_is_idempotent_and_preserves_metrics(source):
    review = Fixture(source)
    for key in ("security-initial", "correctness-initial"):
        result = review.finish_assessment(review.finish_review(key))
    result = review.finish_merge(result)
    action = next(row for row in result["actions"] if row["action"] == "finalize")
    args = action["comparison_command"][3:]
    assert compare.main(args) == 2
    import review_run
    review_run.record(review.manifest["run_log"], {"id": "skip", "type": "posting", "data": {
        "outcome": "skipped", "receipt_file": None, "source": "Offline fixture"}})
    review_run.finalize(review.manifest["run_log"], "close", "complete")
    assert compare.main(args) == 0
    output = Path(args[-1])
    original = output.read_bytes()
    value = json.loads(original)
    assert value["measurements"]["lifecycle"]["complete"]
    assert value["originals"]["handoff"]["attempts"]
    assert compare.main(args) == 0
    assert output.read_bytes() == original


def test_opt_out_does_not_read_inputs_or_write_output(source, monkeypatch, tmp_path):
    original = review_options.plugin_config.defaults
    monkeypatch.setattr(review_options.plugin_config, "defaults",
                        lambda: {**original(), "review-comparison": False})
    output = tmp_path / "not-created.json"
    assert compare.main(["--project", str(source), "compare", "missing.json", "--matches", "missing.json",
                         "--output", str(output)]) == 0
    assert not output.exists()


@pytest.mark.parametrize("field,value", [
    ("content", "different governing requirement"),
    ("applicability", "different applicable scope"),
    ("exceptions", ["different exception"]),
    ("ranges", [{"start": 2, "end": 3}]),
])
def test_governing_source_drift_is_detected_even_with_the_same_code(source, field, value):
    review = Fixture(source)
    plan = copy.deepcopy(review.plan)
    governing = {"source": str(source / "CONTEXT.md"), "source_identity": "whole-file",
                 "content": "original requirement", "applicability": "all changes",
                 "exceptions": [], "ranges": [{"start": 1, "end": 3}], "category": "correctness"}
    plan["registry"]["correctness"]["project_sources"] = [records.project_source(governing)]
    empty = {"active": {}, "attempts": []}
    left = compare.snapshot("left", records.seal({k: v for k, v in plan.items() if k != "identity"}),
                            empty, {"reports": [], "merge": None})
    governing[field] = value
    plan["registry"]["correctness"]["project_sources"] = [records.project_source(governing)]
    right = compare.snapshot("right", records.seal({k: v for k, v in plan.items() if k != "identity"}),
                             empty, {"reports": [], "merge": None})
    mapping = {"schema": 1, "snapshots": {row["run"]: row["identity"] for row in (left, right)}, "issues": []}
    result = compare.compare([left, right], mapping)
    assert "governing_sources" in result["context_differences"]
    assert result["comparability"]["status"] == "different"
    assert "snapshot" not in result["context_differences"]


def test_new_and_legacy_comparisons_keep_missing_inputs_unverified():
    left, right = captured("left", "one"), captured("right", "two")
    for key in ("governing_sources", "review_inputs", "options", "observed_execution"):
        right["context"].pop(key)
    right = records.seal({key: item for key, item in right.items() if key != "identity"})
    result = compare.compare([left, right], matches(left, right))
    assert "governing_sources" in result["comparability"]["unavailable"]["right"]
    assert "observed_execution" in result["comparability"]["unavailable"]["left"]
    assert result["comparability"]["status"] == "unverified"
    assert result["context_differences"] == {}


def test_keyed_rejected_hypothesis_does_not_require_candidate_assessment():
    left = captured("left", "one")
    right = copy.deepcopy(left)
    right["run"] = "right"
    right["discoveries"][0]["kind"] = "rejected-hypothesis"
    right["judgments"] = []
    right = records.seal({key: value for key, value in right.items() if key != "identity"})
    issue = compare.compare([left, right], matches(left, right))["issues"][0]
    assert issue["classifications"]["report"]["missing_assessments"] == []
    assert issue["discovered_by"]["right"] == []


def test_comparison_retains_supplemental_discovery_and_assessment_from_merge_receipt():
    original = captured("original", "one")
    handoff = copy.deepcopy(original["originals"]["handoff"])
    extra = copy.deepcopy(handoff["attempts"][0])
    extra["id"] = "supplement"
    extra["result"]["candidates"][0]["key"] = "additional"
    assessment = copy.deepcopy(original["originals"]["adjudication"]["reports"][0])
    assessment["attempt"] = "supplement"
    assessment["assessments"][0]["key"] = "additional"
    adjudication = copy.deepcopy(original["originals"]["adjudication"])
    adjudication["merge"] = {"assembly": {
        "supplemental": [{"attempt": extra, "assessment": assessment}],
        "assessments": [{"sources": [{"attempt": "supplement", "key": "additional"}]}]}}
    plan = records.seal({"request": {**original["context"],
                                    "review_options": {"configuration": {}, "roles": {}}}})
    value = compare.snapshot("supplemented", plan, handoff, adjudication)
    added = next(row for row in value["discoveries"] if row["ref"]["attempt"] == "supplement")
    assert added["active"] and added["candidate"]["key"] == "additional"
    assert {row["stage"] for row in value["judgments"] if row["ref"] == added["ref"]} == {"report", "merge"}
    assert value["originals"]["handoff"] == handoff


def test_display_options_are_captured_outside_feature_configuration(source):
    review = Fixture(source, ["--run-details"])
    value = compare.snapshot("run", review.plan, {"active": {}, "attempts": []}, {"reports": [], "merge": None})
    assert value["context"]["options"]["run_details"] is True
    assert "run_details" not in value["context"]["configuration"]


def execution_snapshot(run, workers, *, version="fixture"):
    value = captured(run, "one")
    value["context"]["governing_sources"] = {}
    value["context"]["observed_execution"] = {
        "complete": bool(workers) and all(
            all(row.get(field) is not None for field in ("model", "effort", "plugin_source"))
            for row in workers),
        "profile": {"host": "claude", "version": version}, "concurrency": 2, "workers": workers}
    return records.seal({key: item for key, item in value.items() if key != "identity"})


def observed_worker(**changes):
    return {"role": "category-reviewer", "category": "correctness", "model": "model-a",
            "effort": "high", "plugin_source": "same-source", "source_status": "verified", **changes}


@pytest.mark.parametrize("changes", [
    {"effort": None}, {"model": None, "effort": None, "plugin_source": None, "source_status": "unverified"},
])
def test_missing_execution_observations_are_unverified_not_drift(changes):
    left = execution_snapshot("left", [observed_worker()])
    right = execution_snapshot("right", [observed_worker(**changes)])
    result = compare.compare([left, right], matches(left, right))
    assert result["context_differences"] == {}
    assert result["comparability"]["status"] == "unverified"
    assert "observed_execution" in result["comparability"]["unavailable"]["right"]


@pytest.mark.parametrize("field,value", [("model", "model-b"), ("effort", "low"),
                                        ("plugin_source", "other-source")])
def test_mutually_observed_worker_conflicts_survive_other_missing_facts(field, value):
    left = execution_snapshot("left", [observed_worker()])
    right = execution_snapshot("right", [observed_worker(**{field: value, "source_status": "unverified"})])
    right["context"]["observed_execution"]["complete"] = False
    right = records.seal({key: item for key, item in right.items() if key != "identity"})
    result = compare.compare([left, right], matches(left, right))
    assert "observed_execution" in result["context_differences"]
    assert result["comparability"]["status"] == "different"


def test_execution_profiles_conflict_even_when_receipts_are_missing():
    left = execution_snapshot("left", [])
    right = execution_snapshot("right", [], version="other-version")
    assert "observed_execution" in compare.compare([left, right], matches(left, right))["context_differences"]


@pytest.mark.parametrize("setting", ["concurrency", "plugin_source"])
def test_explicit_null_execution_settings_differ_from_configured_values(setting):
    left = execution_snapshot("left", [observed_worker()])
    right = execution_snapshot("right", [observed_worker()])
    if setting == "concurrency":
        left["context"]["observed_execution"]["concurrency"] = None
    else:
        left["context"]["observed_execution"]["profile"]["plugin_source"] = None
        right["context"]["observed_execution"]["profile"]["plugin_source"] = {"identity": "pinned-source"}
    left, right = [records.seal({key: value for key, value in row.items() if key != "identity"})
                   for row in (left, right)]
    result = compare.compare([left, right], matches(left, right))
    assert "observed_execution" in result["context_differences"]
    assert result["comparability"]["status"] == "different"


def test_worker_observations_are_not_paired_by_list_order():
    workers = [observed_worker(), observed_worker(model="model-b", effort="low")]
    left = execution_snapshot("left", workers)
    right = execution_snapshot("right", list(reversed(workers)))
    assert compare.compare([left, right], matches(left, right))["context_differences"] == {}
    right = execution_snapshot("right", [workers[1], observed_worker(model=None, effort=None)])
    assert compare.compare([left, right], matches(left, right))["context_differences"] == {}


def test_worker_comparison_preserves_joint_model_and_effort_observations():
    left = execution_snapshot("left", [observed_worker(), observed_worker(model="model-b", effort="low")])
    right = execution_snapshot("right", [observed_worker(effort="low"), observed_worker(model="model-b")])
    assert "observed_execution" in compare.compare([left, right], matches(left, right))["context_differences"]


@pytest.mark.parametrize("left_models,right_models,status", [
    (["X", "X", "Y"], ["X", "Y", "Y"], "different"),
    (["X", "X", "Y"], ["Y", "X", "X"], "recorded-inputs-match"),
    (["X", "X", "Y"], ["X", "Y"], "unverified"),
    (["X", "Y"], ["X", "X", "Y"], "unverified"),
    (["X", "X", "Y"], ["X", None, None], "unverified"),
    ([None, "X"], ["X", "Y"], "unverified"),
    (["X", "X", "X"], ["X", "Y", None], "different"),
    (["X", "X"], ["Y"], "different"),
])
def test_worker_comparison_preserves_occurrences_without_inventing_missing_facts(
        left_models, right_models, status):
    left = execution_snapshot("left", [observed_worker(model=value) for value in left_models])
    right = execution_snapshot("right", [observed_worker(model=value) for value in right_models])
    result = compare.compare([left, right], matches(left, right))
    assert result["comparability"]["status"] == status
    assert ("observed_execution" in result["context_differences"]) is (status == "different")
    if len(left_models) != len(right_models):
        fewer = "left" if len(left_models) < len(right_models) else "right"
        assert "observed_execution" in result["comparability"]["unavailable"][fewer]


def test_missing_worker_group_is_unavailable_not_an_ordinal_model_conflict():
    left = execution_snapshot("left", [observed_worker(), observed_worker(category="security", model="model-b")])
    right = execution_snapshot("right", [observed_worker(category="security", model="model-b")])
    result = compare.compare([left, right], matches(left, right))
    assert result["context_differences"] == {}
    assert "observed_execution" in result["comparability"]["unavailable"]["right"]


def test_runtime_error_from_optional_settings_preserves_finalization(source, native, monkeypatch, capsys):
    review = Fixture(source)
    launches = install_launch(monkeypatch, review)

    def unavailable(project):
        raise RuntimeError("Symlink loop from Python 3.11 Path.resolve")

    monkeypatch.setattr(compare, "enabled", unavailable)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 0
    assert review_run.load(review.manifest["run_log"])["closed"]["outcome"] == "complete"
    text = (review.private / "runner/report.md").read_text()
    assert "Automatic comparison capture unavailable" in text
    assert "Symlink loop" in text
    assert len(launches) == 5


@pytest.mark.parametrize("failure", ["invalid-json", "unreadable", "invalid-outcome"])
def test_existing_comparison_status_failure_preserves_canonical_delivery(
        source, native, monkeypatch, capsys, failure):
    review = Fixture(source)
    install_launch(monkeypatch, review)
    directory = review.private / "runner"
    directory.mkdir()
    status_path = directory / "comparison-status.json"
    original = b'null' if failure == "invalid-outcome" else b'{"unfinished":'
    status_path.write_bytes(original)
    read = review_setup.read

    def unreadable(path):
        if Path(path) == status_path:
            raise OSError("Unreadable comparison status")
        return read(path)

    with monkeypatch.context() as patch:
        if failure == "unreadable":
            patch.setattr(review_setup, "read", unreadable)
        assert review_runner.main(["run", review.path, "--host", "claude"]) == 0
    assert status_path.read_bytes() == original
    assert review_run.load(review.manifest["run_log"])["closed"]["outcome"] == "complete"
    text = (directory / "report.md").read_text()
    assert "Automatic comparison capture unavailable" in text
    inputs = review_setup.read(directory / "comparison-inputs.json")
    runtime = review_runner.Runner(review.path).runtime
    assert "writable private path" in compare.automatic(runtime)["recovery"]
    args = ["--project", str(source), "capture", "--output", str(directory / "recovered-comparison.json")]
    for key in ("run", "plan", "handoff", "adjudication", "run_log"):
        args.extend(["--" + key.replace("_", "-"), inputs[key]])
    assert compare.main(args) == 0
    assert (directory / "report.md").read_text() == text


@pytest.fixture
def finalized_capture(source, request):
    review = Fixture(source)
    for key in ("security-initial", "correctness-initial"):
        result = review.finish_assessment(review.finish_review(key),
                                          coverage="incomplete" if getattr(request, "param", False) else "complete")
    result = review.finish_merge(result)
    action = next(row for row in result["actions"] if row["action"] == "finalize")
    review_run.record(review.manifest["run_log"], {"id": "skip", "type": "posting", "data": {
        "outcome": "skipped", "receipt_file": None, "source": "Offline fixture"}})
    review_run.finalize(review.manifest["run_log"], "close", action["outcome"])
    return SimpleNamespace(**action["comparison_inputs"])


def test_finalized_capture_rejects_another_run_identity(finalized_capture):
    args = copy.copy(finalized_capture)
    args.run = "unrelated-run"
    with pytest.raises(ValueError, match="another run"):
        compare.capture(args)
    assert compare.capture(finalized_capture)["run"] == finalized_capture.run


@pytest.mark.parametrize("finalized_capture", [True], indirect=True)
def test_finalized_capture_accepts_matching_incomplete_assembly(finalized_capture):
    value = compare.capture(finalized_capture)
    assert value["measurements"]["lifecycle"]["outcome"] == "incomplete"
    assert value["measurements"]["lifecycle"]["complete"] is False
    assert value["originals"]["adjudication"] == review_setup.read(finalized_capture.adjudication)


@pytest.mark.parametrize("field", ["handoff", "adjudication"])
def test_finalized_capture_rejects_different_reports(finalized_capture, field):
    args = copy.copy(finalized_capture)
    original = Path(getattr(args, field))
    value = review_setup.read(original)
    if field == "handoff":
        value["attempts"][0]["result"]["limitations"].append("Unrelated discovery result")
    else:
        value["reports"][0]["evidence"].append("Unrelated assessment result")
    replacement = original.with_name("unrelated-" + field + ".json")
    review_setup.save(replacement, value)
    setattr(args, field, str(replacement))
    with pytest.raises(ValueError, match="finalized"):
        compare.capture(args)
    assert compare.capture(finalized_capture)["measurements"]["lifecycle"]["complete"]


def test_incomplete_automatic_capture_keeps_retained_diagnostics(source, native, monkeypatch):
    review = Fixture(source)
    install_launch(monkeypatch, review, failure="Offline runtime failure")
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 1
    value = review_setup.read(review.private / "runner/comparison.json")
    assert value["measurements"]["lifecycle"]["complete"] is False
    inputs = review_setup.read(review.private / "runner/comparison-inputs.json")
    assert value["originals"]["handoff"] == review_setup.read(inputs["handoff"])
    changed = {**value["originals"]["handoff"], "history_complete": False}
    path = review.private / "unrelated-handoff.json"
    review_setup.save(path, changed)
    args = SimpleNamespace(**{**inputs, "handoff": str(path)})
    with pytest.raises(ValueError, match="finalized diagnostics"):
        compare.capture(args)


def test_capture_respects_an_existing_writer_lock_and_recovers(source, tmp_path, monkeypatch):
    value = captured("run", "one")
    output = tmp_path / "comparison.json"
    monkeypatch.setattr(compare, "capture", lambda args: value)
    args = ["--project", str(source), "capture", "--run", "run", "--plan", "unused",
            "--handoff", "unused", "--adjudication", "unused", "--output", str(output)]
    with compare.review_records.locked(tmp_path):
        assert compare.main(args) == 2
        assert not output.exists()
    assert compare.main(args) == 0
    original = output.read_bytes()
    assert compare.main(args) == 0
    assert output.read_bytes() == original
    monkeypatch.setattr(compare, "capture", lambda args: captured("different", "two"))
    assert compare.main(args) == 2
    assert output.read_bytes() == original


def test_capture_holds_writer_lock_through_publication(source, tmp_path, monkeypatch):
    output = tmp_path / "racing-comparison.json"
    first, second = captured("first", "one"), captured("second", "two")
    args = ["--project", str(source), "capture", "--run", "first", "--plan", "unused",
            "--handoff", "unused", "--adjudication", "unused", "--output", str(output)]
    monkeypatch.setattr(compare, "capture", lambda args: first)
    write = compare.storage.atomic_write
    results = []

    def competing_writer(path, content):
        if path == output:
            with monkeypatch.context() as patch:
                patch.setattr(compare, "capture", lambda args: second)
                patch.setattr(compare.storage, "atomic_write", write)
                results.append(compare.main(args))
        return write(path, content)

    monkeypatch.setattr(compare.storage, "atomic_write", competing_writer)
    assert compare.main(args) == 0
    assert results == [2]
    assert json.loads(output.read_bytes()) == first
