"""Source-backed, offline checks of evaluation attribution and evidence boundaries."""

import copy
import hashlib
import json
from pathlib import Path
import runpy
from types import SimpleNamespace

import pytest

import review_assignments as records
import review_compare
import review_evaluate as evaluator
import review_evaluation_inputs as inputs
import review_ledger as storage


FIXTURES = Path(__file__).parent / "fixtures/review_evaluation"


def digest_file(path):
    return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def write_json(path, value):
    path.write_bytes(storage.encode(value))
    return digest_file(path)


def reseal(value):
    return records.seal({key: item for key, item in value.items() if key != "identity"})


def candidate(key="observer", category="correctness"):
    return {"key": key, "title": "Optional observer prevents delivery",
            "summary": "RuntimeError escapes before returning the prepared result.",
            "evidence": ["defective.py:5-6"], "category": category}


def assessment(key="observer", valid=True):
    return {"key": key, "validation": "valid" if valid else "invalid", "material": valid,
            "severity": "Medium", "priority_level": "P2", "report_action": "Act" if valid else "None",
            "disposition": "open", "reason": "Fixture judgment retained separately from source truth.",
            "evidence": ["defective.py:5-6"]}


def snapshot(name, mode="retained", *, outcome="complete", context=None):
    plan = records.seal({"request": {
        "target": "fixture", "base": "base", "snapshot": "defective-source", "files": ["defective.py"],
        "review_options": {"configuration": {}, "roles": {}}}})
    hypotheses = [{"key": "observer", "reason": "Wrongly assumes the optional observer cannot fail."}]
    report = {"candidates": [] if mode in ("miss", "rejected", "unkeyed") else [candidate()],
              "coverage": {"rejected_hypotheses": hypotheses if mode == "rejected" else (
                  [{"hypothesis": "Optional observer failure", "reason": "Wrong premise"}]
                  if mode == "unkeyed" else [])}}
    attempts = [{"id": "review", "packet": {"review_type": "correctness"}, "result": report}]
    judged = mode not in ("miss", "rejected", "unkeyed", "assessment-loss")
    assessments = [{"attempt": "review", "assessments": [assessment(valid=mode != "reversed")]}] if judged else []
    handoff = {"active": {"correctness": ["review"]}, "attempts": attempts, "history_complete": True}
    merged = [] if mode in ("miss", "rejected", "unkeyed", "assessment-loss", "consolidation-loss") else [
        {**assessment(valid=mode not in ("reversed", "merge-reversed")),
         "sources": [{"attempt": "review", "key": "observer"}]}]
    if mode == "duplicate":
        attempts.append({"id": "second", "packet": {"review_type": "integration"},
                         "result": {"candidates": [candidate("second-observer", "integration")]}})
        handoff["active"]["integration"] = ["second"]
        assessments.append({"attempt": "second", "assessments": [assessment("second-observer")]})
        merged[0]["sources"].append({"attempt": "second", "key": "second-observer"})
        merged.append({**assessment("duplicate"), "duplicate_of": "observer", "report_action": "None",
                       "sources": [{"attempt": "second", "key": "second-observer"}]})
    value = review_compare.snapshot(name, plan, handoff, {
        "reports": assessments, "merge": {"assembly": {"assessments": merged}}})
    value["measurements"] = {"lifecycle": {"outcome": outcome, "complete": outcome == "complete"},
                             "timing": None}
    value["context"].update(context or {})
    return reseal(value), plan


def note(status, reason="Frozen offline fixture evidence", evidence=None):
    return {"status": status, "reason": reason, "evidence": ["source"] if evidence is None else evidence}


@pytest.fixture
def scenario(tmp_path):
    folder = tmp_path / "inputs"
    folder.mkdir()
    reference = json.loads((FIXTURES / "reference.json").read_bytes())
    manifest = {
        "schema": 1, "definition": write_json(folder / "reference.json", reference),
        "artifacts": {"source": digest_file(FIXTURES / "defective.py"),
                      "corrected": digest_file(FIXTURES / "corrected.py")},
        "runs": [], "observations": [],
    }
    path = folder / "evaluation.json"
    return SimpleNamespace(folder=folder, reference=reference, manifest=manifest, path=path,
                           output=tmp_path / "results/evaluation.json")


def add_run(scenario, name="run", mode="retained", **kwargs):
    value, plan = snapshot(name, mode, **kwargs)
    scenario.manifest["artifacts"][name] = write_json(scenario.folder / (name + ".json"), value)
    output = scenario.folder / (name + ".md")
    output.write_text("Retained original fixture report; occurrences and judgments are in the snapshot.\n")
    scenario.manifest["artifacts"][name + "-output"] = digest_file(output)
    scenario.manifest["runs"].append({
        "id": name, "input": {"snapshot": name},
        "coverage": {stage: note("complete", evidence=[name if stage != "output" else name + "-output"])
                     for stage in inputs.STAGES}})
    refs = [row["ref"] for row in value["discoveries"]]
    if mode == "unkeyed":
        refs = [{"unkeyed": 0}]
    scenario.manifest["observations"].append({
        "case": "optional-observer", "run": name, "snapshot": value["identity"],
        "eligibility": note("eligible", "The reviewed fixture has the reachable unguarded observer call."),
        "match": {**note("confirmed", "Same RuntimeError trigger, missing return and lost result.",
                        [name, "source"]), "occurrences": refs},
        "output": note("actionable" if mode in ("retained", "duplicate") else "absent",
                       evidence=[name + "-output"]),
    })
    return value, plan


def load(scenario):
    write_json(scenario.path, scenario.manifest)
    return inputs.load(scenario.path)


def evaluated(scenario):
    return evaluator.evaluate(load(scenario))


def row(result, name="run", case="optional-observer"):
    return next(item for item in result["runs"][name]["cases"] if item["case"] == case)


def test_source_contracts_justify_positive_and_negative_controls():
    defective = runpy.run_path(str(FIXTURES / "defective.py"))
    corrected = runpy.run_path(str(FIXTURES / "corrected.py"))
    result = object()

    def failing_observer(value):
        assert value is result
        raise RuntimeError("Optional observation unavailable")

    with pytest.raises(RuntimeError, match="Optional observation"):
        defective["deliver"](result, failing_observer)
    assert corrected["deliver"](result, failing_observer) is result
    for module in (defective, corrected):
        original = ["original"]
        captured = module["snapshot"](original)
        captured.append("new")
        assert original == ["original"]
        assert captured == ["original", "new"]


def test_inherited_historical_labels_do_not_supply_evaluation_observations(scenario):
    add_run(scenario, mode="miss")
    scenario.reference["cases"][0]["processing"] = [{"run": "run", "outcome": "surfaced_and_delivered"}]
    scenario.manifest["definition"] = write_json(scenario.folder / "reference.json", scenario.reference)
    assert row(evaluated(scenario))["outcome"] == "discovery_miss"
    scenario.manifest["observations"] = []
    assert row(evaluated(scenario))["outcome"] == "unknown"


@pytest.mark.parametrize("mode,expected", [
    ("miss", "discovery_miss"), ("retained", "retained"), ("rejected", "reviewer_rejection"),
    ("unkeyed", "reviewer_rejection"), ("reversed", "assessment_reversal"),
    ("merge-reversed", "assessment_reversal"), ("assessment-loss", "assessment_loss"),
    ("consolidation-loss", "consolidation_loss"), ("reporting-loss", "reporting_loss"),
])
def test_stage_attribution_from_retained_records(scenario, mode, expected):
    add_run(scenario, mode=mode)
    result = evaluated(scenario)
    assert row(result)["outcome"] == expected
    summary = result["runs"]["run"]["summary"]
    assert summary["end_to_end_retention"]["denominator"] == 1
    assert summary["end_to_end_retention"]["numerator"] == (expected == "retained")
    assert summary["end_to_end_retention"]["eligible_cases"] == ["optional-observer"]
    assert row(result, case="native-observer")["outcome"] == "unknown"


def test_zero_occurrence_case_is_counted_when_every_run_misses_it(scenario):
    add_run(scenario, "first", "miss")
    add_run(scenario, "second", "miss")
    result = evaluated(scenario)
    assert all(row(result, name)["trace"] == [] for name in ("first", "second"))
    assert all(row(result, name)["outcome"] == "discovery_miss" for name in ("first", "second"))
    assert result["comparisons"][0]["comparability"]["status"] == "unverified"


def test_duplicate_consolidation_retains_one_underlying_issue(scenario):
    add_run(scenario, mode="duplicate")
    result = evaluated(scenario)
    run = result["runs"]["run"]
    assert row(result)["outcome"] == "retained"
    assert len(row(result)["trace"]) == 2
    assert len(run["duplicates"]) == 1
    assert run["summary"]["end_to_end_retention"]["numerator"] == 1
    assert run["summary"]["assessment_retention"]["denominator"] == 1
    assert run["extras"] == []


def test_other_category_rejection_does_not_hide_retained_discovery(scenario):
    value, _ = add_run(scenario)
    value["discoveries"].append({
        "ref": {"attempt": "other", "key": "rejection"}, "category": "integration",
        "active": True, "kind": "rejected-hypothesis", "candidate": {"reason": "Wrong premise"}})
    value = reseal(value)
    scenario.manifest["artifacts"]["run"] = write_json(scenario.folder / "run.json", value)
    observed = scenario.manifest["observations"][0]
    observed["snapshot"] = value["identity"]
    observed["match"]["occurrences"].append({"attempt": "other", "key": "rejection"})
    result = evaluated(scenario)
    assert row(result)["outcome"] == "retained"
    assert row(result)["trace"][1]["kind"] == "rejected-hypothesis"


def test_unkeyed_candidate_does_not_invent_a_missing_assessment(scenario):
    value, _ = add_run(scenario, mode="unkeyed")
    value["unkeyed"][0]["kind"] = "candidate"
    value = reseal(value)
    scenario.manifest["artifacts"]["run"] = write_json(scenario.folder / "run.json", value)
    scenario.manifest["observations"][0]["snapshot"] = value["identity"]
    result = evaluated(scenario)
    assert row(result)["outcome"] == "unknown"
    assert row(result)["stages"]["proposed"] is True
    assert row(result)["stages"]["assessed"] is None


def test_inactive_original_is_not_misreported_as_never_discovered(scenario):
    value, _ = add_run(scenario, mode="reporting-loss")
    value["discoveries"][0]["active"] = False
    value["originals"]["handoff"]["active"] = {}
    value = reseal(value)
    scenario.manifest["artifacts"]["run"] = write_json(scenario.folder / "run.json", value)
    scenario.manifest["observations"][0]["snapshot"] = value["identity"]
    result = evaluated(scenario)
    assert row(result)["stages"]["surfaced"] is True
    assert row(result)["stages"]["proposed"] is False
    assert row(result)["outcome"] == "unknown"
    assert "no_active_matched_occurrence" in row(result)["exclusions"]


@pytest.mark.parametrize("output,expected", [
    ("absent", "supported_rejection"), ("non_actionable", "supported_rejection"),
    ("actionable", "negative_control_false_positive"),
])
def test_supported_rejection_is_not_a_missed_defect(scenario, output, expected):
    value, _ = add_run(scenario, mode="rejected")
    hypothesis = {"key": "observer", "hypothesis": "snapshot aliases its input list",
                  "reason": "list(values) copies the outer list; appending does not change the input."}
    value["discoveries"][0]["candidate"] = hypothesis
    value["originals"]["handoff"]["attempts"][0]["result"]["coverage"]["rejected_hypotheses"] = [hypothesis]
    value = reseal(value)
    scenario.manifest["artifacts"]["run"] = write_json(scenario.folder / "run.json", value)
    observation = scenario.manifest["observations"][0]
    observation["snapshot"] = value["identity"]
    observation["case"] = "snapshot-alias"
    observation["match"]["reason"] = "Explicit scorer matches the rejected list-alias allegation."
    observation["output"]["status"] = output
    result = evaluated(scenario)
    assert row(result, case="snapshot-alias")["outcome"] == expected
    summary = result["runs"]["run"]["summary"]
    assert summary["negative_control_false_positives"]["denominator"] == 1
    assert summary["negative_control_false_positives"]["numerator"] == (output == "actionable")
    assert summary["end_to_end_retention"]["denominator"] == 0


@pytest.mark.parametrize("status", ["already_fixed", "introduced_later", "out_of_scope"])
def test_revision_or_scope_ineligibility_has_no_miss_denominator(scenario, status):
    add_run(scenario, mode="miss", context={"snapshot": "corrected-source"})
    observation = scenario.manifest["observations"][0]
    observation["eligibility"] = note(status, "The source or frozen scope excludes this defect.", ["corrected"])
    result = evaluated(scenario)
    assert row(result)["outcome"] == "revision_or_scope_ineligible"
    assert row(result)["exclusions"] == [status]
    assert result["runs"]["run"]["summary"]["end_to_end_retention"]["denominator"] == 0


@pytest.mark.parametrize("stage", inputs.STAGES)
def test_missing_stage_evidence_is_unknown_not_processing_loss(scenario, stage):
    add_run(scenario, mode="reporting-loss" if stage != "discovery" else "miss")
    scenario.manifest["runs"][0]["coverage"][stage] = note("unknown", "Original stage records missing", [])
    if stage == "assessment":
        value = json.loads((scenario.folder / "run.json").read_bytes())
        value["judgments"] = [item for item in value["judgments"] if item["stage"] != "report"]
    elif stage == "consolidation":
        value = json.loads((scenario.folder / "run.json").read_bytes())
        value["judgments"] = [item for item in value["judgments"] if item["stage"] != "merge"]
    else:
        value = None
    if value:
        value = reseal(value)
        scenario.manifest["artifacts"]["run"] = write_json(scenario.folder / "run.json", value)
        scenario.manifest["observations"][0]["snapshot"] = value["identity"]
    result = evaluated(scenario)
    assert row(result)["outcome"] == "unknown"


@pytest.mark.parametrize("outcome", ["incomplete", "cancelled"])
def test_noncomplete_runs_keep_observations_without_clean_run_scores(scenario, outcome):
    add_run(scenario, outcome=outcome)
    result = evaluated(scenario)
    assert row(result)["outcome"] == "unknown"
    assert row(result)["stages"]["output"] is True
    assert result["runs"]["run"]["summary"]["end_to_end_retention"]["denominator"] == 0
    assert result["runs"]["run"]["completion"]["status"] == outcome


def test_unknown_premise_and_ambiguous_match_remain_unscored(scenario):
    add_run(scenario)
    observation = scenario.manifest["observations"][0]
    observation["match"]["status"] = "ambiguous"
    result = evaluated(scenario)
    assert row(result)["outcome"] == "unknown"
    assert result["runs"]["run"]["summary"]["end_to_end_retention"]["denominator"] == 0
    observation["match"]["status"] = "confirmed"
    observation["case"] = "native-observer"
    result = evaluated(scenario)
    assert row(result, case="native-observer")["outcome"] == "unknown"
    assert "unsupported_or_nonmaterial_reference" in row(result, case="native-observer")["exclusions"]


@pytest.mark.parametrize("first_status,second_status", [
    ("ambiguous", "ambiguous"), ("confirmed", "ambiguous"), ("ambiguous", "confirmed"),
    ("unknown", "unknown"), ("confirmed", "unknown"), ("unknown", "confirmed"),
    ("confirmed", "confirmed"),
])
def test_shared_occurrences_require_exclusivity_only_when_confirmed(scenario, first_status, second_status):
    add_run(scenario)
    first = scenario.manifest["observations"][0]
    first["match"]["status"] = first_status
    second = copy.deepcopy(first)
    second["case"] = "snapshot-alias"
    second["match"]["status"] = second_status
    scenario.manifest["observations"].append(second)
    if first_status == second_status == "confirmed":
        with pytest.raises(ValueError, match="Occurrence matched to multiple reference cases"):
            evaluated(scenario)
        return
    result = evaluated(scenario)
    for observation in (first, second):
        measured = row(result, case=observation["case"])
        assert measured["match"] == observation["match"]
        assert [item["ref"] for item in measured["trace"]] == observation["match"]["occurrences"]
        assert measured["scoreable"] is (observation["match"]["status"] == "confirmed")
        if observation["match"]["status"] != "confirmed":
            assert measured["outcome"] == "unknown"
            assert "matching_" + observation["match"]["status"] in measured["exclusions"]
    summary = result["runs"]["run"]["summary"]
    assert summary["end_to_end_retention"]["denominator"] == (first_status == "confirmed")
    assert summary["negative_control_false_positives"]["denominator"] == (second_status == "confirmed")


def test_unmatched_discoveries_remain_extras_not_false_positives(scenario):
    add_run(scenario)
    scenario.manifest["observations"] = []
    result = evaluated(scenario)
    extra = result["runs"]["run"]["extras"][0]
    assert extra["status"] == "unassessed_extra"
    assert extra["candidate"]["evidence"] == ["defective.py:5-6"]
    assert result["runs"]["run"]["summary"]["negative_control_false_positives"]["denominator"] == 0


def test_output_claim_conflicting_with_complete_discovery_is_unscored(scenario):
    add_run(scenario, mode="miss")
    scenario.manifest["observations"][0]["output"]["status"] = "actionable"
    result = evaluated(scenario)
    assert row(result)["outcome"] == "unknown"
    assert "output_without_discovery_in_complete_records" in row(result)["exclusions"]
    assert result["runs"]["run"]["summary"]["end_to_end_retention"]["denominator"] == 0


def test_explicit_unknown_measurements_are_not_observed_execution_drift(scenario):
    execution = {"complete": True, "profile": {"host": "fixture", "version": "1"},
                 "concurrency": 2, "workers": [{
                     "role": "category-reviewer", "category": "correctness", "model": "observed-model",
                     "effort": "high", "plugin_source": "observed-plugin", "source_status": "verified"}]}
    add_run(scenario, "baseline", context={"governing_sources": {}, "observed_execution": execution})
    unknown_execution = copy.deepcopy(execution)
    unknown_execution["complete"] = False
    unknown_execution["workers"][0].update(model=None, effort=None, plugin_source=None,
                                          source_status="unverified")
    add_run(scenario, "unknown", context={"governing_sources": {}, "observed_execution": unknown_execution})
    result = evaluated(scenario)
    pair = result["comparisons"][0]
    assert pair["comparability"]["status"] == "unverified"
    assert pair["context_differences"] == {}
    assert result["runs"]["unknown"]["context"]["observed_execution"] == unknown_execution


def test_complete_context_does_not_make_cancelled_run_comparable(scenario):
    execution = {"complete": True, "profile": {"host": "fixture"}, "concurrency": 1, "workers": []}
    for name, status in (("baseline", "complete"), ("cancelled", "cancelled")):
        add_run(scenario, name, outcome=status,
                context={"governing_sources": {}, "observed_execution": execution})
    result = evaluated(scenario)
    pair = result["comparisons"][0]
    assert pair["comparability"]["status"] == "unverified"
    assert "complete_run" in pair["comparability"]["unavailable"]["cancelled"]


@pytest.mark.parametrize("field,value", [
    ("snapshot", "different-source"), ("base", "different-base"),
    ("options", {"minimum": "High"}), ("policy_identity", "changed-instructions"),
])
def test_changed_inputs_are_visible_without_claiming_controlled_drift(scenario, field, value):
    add_run(scenario, "baseline")
    add_run(scenario, "step", context={field: value})
    result = evaluated(scenario)
    pair = result["comparisons"][0]
    assert pair["comparability"]["status"] == "different"
    assert field in pair["context_differences"]
    assert "no causal quality or drift claim" in pair["interpretation"]
    assert "delta" not in pair


def test_preserves_initial_and_immediate_predecessor_comparisons(scenario):
    for name, mode in (("baseline", "miss"), ("step-one", "retained"), ("step-two", "retained")):
        add_run(scenario, name, mode)
    result = evaluated(scenario)
    assert {(item["left"], item["right"]) for item in result["comparisons"]} == {
        ("baseline", "step-one"), ("baseline", "step-two"), ("step-one", "step-two")}
    assert all(item["comparability"]["status"] == "unverified" for item in result["comparisons"])
    change = result["comparisons"][0]["case_transitions"][0]
    assert (change["before"], change["after"]) == ("discovery_miss", "retained")
    assert change["scoreable_both"]


def test_archived_originals_are_ingested_without_live_run_location(scenario):
    value, plan = add_run(scenario)
    artifacts = scenario.manifest["artifacts"]
    for name, document in {"plan": plan, **value["originals"]}.items():
        artifacts[name] = write_json(scenario.folder / (name + ".json"), document)
    scenario.manifest["runs"][0]["input"] = {key: key for key in ("plan", "handoff", "adjudication")}
    scenario.manifest["runs"][0]["completion"] = note("complete", evidence=["run"])
    rebuilt = review_compare.snapshot("run", plan, value["originals"]["handoff"], value["originals"]["adjudication"])
    scenario.manifest["observations"][0]["snapshot"] = rebuilt["identity"]
    before = {file: file.read_bytes() for file in scenario.folder.iterdir()}
    result = evaluated(scenario)
    assert row(result)["outcome"] == "retained"
    assert result["runs"]["run"]["measurements"] is None
    assert all(file.read_bytes() == content for file, content in before.items())


@pytest.mark.parametrize("fault", ["stale-hash", "stale-seal", "stale-observation", "unknown-occurrence",
                                  "repeated-occurrence", "repeated-case", "missing-artifact"])
def test_invalid_bindings_diagnose_without_output_or_input_mutation(scenario, fault, capsys):
    value, _ = add_run(scenario)
    observation = scenario.manifest["observations"][0]
    if fault == "stale-hash":
        scenario.manifest["artifacts"]["run"]["sha256"] = "0" * 64
    elif fault == "stale-seal":
        value["context"]["snapshot"] = "changed"
        scenario.manifest["artifacts"]["run"] = write_json(scenario.folder / "run.json", value)
    elif fault == "stale-observation":
        observation["snapshot"] = "old"
    elif fault == "unknown-occurrence":
        observation["match"]["occurrences"] = [{"attempt": "missing", "key": "missing"}]
    elif fault == "repeated-occurrence":
        observation["match"]["occurrences"] *= 2
    elif fault == "repeated-case":
        scenario.manifest["observations"].append(copy.deepcopy(observation))
    else:
        scenario.manifest["artifacts"]["run"]["path"] = str(scenario.folder / "missing.json")
    write_json(scenario.path, scenario.manifest)
    before = {path: path.read_bytes() for path in scenario.folder.iterdir()}
    assert evaluator.main(["evaluate", str(scenario.path), "--output", str(scenario.output)]) == 2
    assert "review-evaluate:" in capsys.readouterr().err
    assert not scenario.output.exists()
    assert all(path.read_bytes() == content for path, content in before.items())


def test_immutable_output_recovery_and_report_without_runtime_config(scenario, monkeypatch, capsys):
    add_run(scenario, mode="miss")
    write_json(scenario.path, scenario.manifest)

    def forbidden(*args, **kwargs):
        raise AssertionError("Offline evaluation must not inspect or reconcile plugin settings")

    monkeypatch.setattr(review_compare, "enabled", forbidden)
    monkeypatch.setattr(review_compare.review_options.plugin_config, "synchronize", forbidden)
    args = ["evaluate", str(scenario.path), "--output", str(scenario.output)]
    assert evaluator.main(args) == 0
    first = scenario.output.read_bytes()
    assert evaluator.main(args) == 0
    assert scenario.output.read_bytes() == first
    assert evaluator.main(["report", str(scenario.output)]) == 0
    report = capsys.readouterr().out
    assert "| end_to_end_retention | 0 | 1 |" in report
    assert "discovery_miss" in report
    scenario.manifest["observations"][0]["eligibility"] = note("already_fixed", evidence=["corrected"])
    write_json(scenario.path, scenario.manifest)
    assert evaluator.main(args) == 2
    assert scenario.output.read_bytes() == first
    replacement = scenario.output.with_name("corrected-evidence.json")
    assert evaluator.main(["evaluate", str(scenario.path), "--output", str(replacement)]) == 0
    assert row(json.loads(replacement.read_bytes()))["outcome"] == "revision_or_scope_ineligible"


def test_output_cannot_replace_or_change_historical_input_directory(scenario, capsys):
    add_run(scenario)
    write_json(scenario.path, scenario.manifest)
    before = scenario.path.read_bytes()
    assert evaluator.main(["evaluate", str(scenario.path), "--output", str(scenario.path)]) == 2
    assert scenario.path.read_bytes() == before
    assert evaluator.main(["evaluate", str(scenario.path), "--output",
                           str(scenario.folder / "new/result.json")]) == 2
    assert not (scenario.folder / "new").exists()


@pytest.mark.parametrize("target", [
    "inputs/evaluation.json", "inputs/result.json", "inputs/new/result.json", "result.json",
])
def test_output_parent_traversal_preserves_inputs_and_allows_safe_retry(scenario, target, monkeypatch, capsys):
    add_run(scenario)
    write_json(scenario.path, scenario.manifest)
    scenario.folder.chmod(0o755)
    base = scenario.folder.parent
    (base / "detour").mkdir()
    monkeypatch.chdir(base)
    unsafe = Path("detour") / ".." / target
    before = {path: (path.stat().st_mode, path.read_bytes() if path.is_file() else None)
              for path in [base, *base.rglob("*")]}
    assert evaluator.main(["evaluate", str(scenario.path), "--output", str(unsafe)]) == 2
    after = {path: (path.stat().st_mode, path.read_bytes() if path.is_file() else None)
             for path in [base, *base.rglob("*")]}
    assert after == before
    assert "Unsafe relative path" in capsys.readouterr().err
    assert evaluator.main(["evaluate", str(scenario.path), "--output", str(scenario.output)]) == 0
    assert row(json.loads(scenario.output.read_bytes()))["outcome"] == "retained"
    assert evaluator.main(["evaluate", str(scenario.path), "--output", str(unsafe)]) == 2
    assert "Unsafe relative path" in capsys.readouterr().err


@pytest.mark.parametrize("component", ["parent", "file"])
def test_symlinked_output_is_rejected_without_changing_inputs(scenario, component, capsys):
    add_run(scenario)
    write_json(scenario.path, scenario.manifest)
    scenario.output.parent.mkdir()
    alias = scenario.output.parent / "alias"
    alias.symlink_to(scenario.folder if component == "parent" else scenario.path,
                    target_is_directory=component == "parent")
    output = alias / "result.json" if component == "parent" else alias
    before = {path: (path.stat().st_mode, path.read_bytes() if path.is_file() else None)
              for path in [scenario.folder, *scenario.folder.iterdir()]}
    assert evaluator.main(["evaluate", str(scenario.path), "--output", str(output)]) == 2
    assert "Symlink not allowed" in capsys.readouterr().err
    after = {path: (path.stat().st_mode, path.read_bytes() if path.is_file() else None)
             for path in [scenario.folder, *scenario.folder.iterdir()]}
    assert after == before
    assert not (scenario.output.parent / ".lock").exists()


def test_conflicting_completion_and_incomplete_history_are_diagnostics(scenario):
    value, _ = add_run(scenario, outcome="incomplete")
    scenario.manifest["runs"][0]["completion"] = note("complete")
    with pytest.raises(ValueError, match="contradicts retained lifecycle"):
        load(scenario)
    scenario.manifest["runs"][0]["completion"] = note("incomplete")
    value["originals"]["handoff"]["history_complete"] = False
    value = reseal(value)
    scenario.manifest["artifacts"]["run"] = write_json(scenario.folder / "run.json", value)
    with pytest.raises(ValueError, match="Incomplete original discovery history"):
        load(scenario)


def test_contradictory_lifecycle_completion_is_not_a_clean_run(scenario):
    value, _ = add_run(scenario, outcome="incomplete")
    value["measurements"]["lifecycle"]["complete"] = True
    value = reseal(value)
    scenario.manifest["artifacts"]["run"] = write_json(scenario.folder / "run.json", value)
    with pytest.raises(ValueError, match="contradictory completion fields"):
        load(scenario)


def test_planless_allocations_remain_visible_without_fabricated_snapshots(scenario):
    add_run(scenario, "complete")
    scenario.manifest["runs"].append({
        "id": "planless", "input": None,
        "completion": note("unknown", "No frozen plan or original discovery records retained.", [])})
    result = evaluated(scenario)
    run = result["runs"]["planless"]
    assert run["snapshot"] is None and run["context"] is None
    assert not run["extras_available"]
    assert all(item["outcome"] == "unknown" for item in run["cases"])
    assert run["summary"]["end_to_end_retention"]["denominator"] == 0
    assert "retained_run_inputs" in result["comparisons"][0]["comparability"]["unavailable"]["planless"]
    assert "Unassessed extra occurrences: unavailable" in evaluator.render(result)


@pytest.mark.parametrize("content", [b'{"schema": 1, "schema": 1}', b'{"schema": NaN}', b'null'])
def test_malformed_evaluation_json_has_a_local_diagnostic(scenario, content, capsys):
    scenario.path.write_bytes(content)
    assert evaluator.main(["evaluate", str(scenario.path), "--output", str(scenario.output)]) == 2
    assert "review-evaluate:" in capsys.readouterr().err
    assert not scenario.output.exists()


@pytest.mark.process(helpers=False)
def test_real_cli_and_output_lock_recovery_without_model_processes(scenario):
    import subprocess
    import sys

    add_run(scenario, mode="miss")
    write_json(scenario.path, scenario.manifest)
    args = [sys.executable, "-B", str(Path(evaluator.__file__)), "evaluate", str(scenario.path),
            "--output", str(scenario.output)]
    scenario.output.parent.mkdir()
    with evaluator.review_records.locked(scenario.output.parent):
        result = subprocess.run(args, capture_output=True, text=True)
    assert result.returncode == 2
    assert not scenario.output.exists()
    result = subprocess.run(args, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert row(json.loads(scenario.output.read_bytes()))["outcome"] == "discovery_miss"


def test_symlinks_and_path_traversal_are_not_followed(scenario):
    add_run(scenario)
    source = scenario.folder / "source-link.py"
    source.symlink_to(FIXTURES / "defective.py")
    scenario.manifest["artifacts"]["source"]["path"] = str(source)
    with pytest.raises(storage.LedgerError, match="Symlink"):
        load(scenario)
    scenario.manifest["artifacts"]["source"]["path"] = "../inputs/source-link.py"
    with pytest.raises(storage.LedgerError, match="Unsafe relative"):
        load(scenario)


def test_symlinked_manifest_parent_cannot_hide_input_output_overlap(scenario, capsys):
    add_run(scenario)
    write_json(scenario.path, scenario.manifest)
    alias = scenario.folder.parent / "alias"
    alias.symlink_to(scenario.folder, target_is_directory=True)
    assert evaluator.main(["evaluate", str(alias / scenario.path.name),
                           "--output", str(scenario.output)]) == 2
    assert "Symlink not allowed" in capsys.readouterr().err
    assert not scenario.output.exists()
