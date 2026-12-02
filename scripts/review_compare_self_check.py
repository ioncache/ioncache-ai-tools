"""Offline evidence comparisons, without semantic matching or model calls."""

import copy
import json
from pathlib import Path

import pytest

import review_assignments as records
import review_compare as compare
import review_options
from review_setup_self_check import source
from review_dispatch_self_check import Fixture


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
