"""Canonical presentation from real offline dispatch and finalized records."""

import copy
import json

import pytest

import review_assignments
import review_dispatch
import review_options
import review_report
import review_run
import review_runner
import review_setup
from review_dispatch_self_check import Fixture
from review_setup_self_check import source


def finalized(source, argv=(), partial=False):
    review = Fixture(source, argv)
    for key in ("security-initial", "correctness-initial"):
        result = review.finish_assessment(review.finish_review(key),
                                          coverage="incomplete" if partial else "complete")
    result = review.finish_merge(result)
    outcome = next(row["outcome"] for row in result["actions"] if row["action"] == "finalize")
    review_run.record(review.manifest["run_log"], {"id": "skip", "type": "posting", "data": {
        "outcome": "skipped", "receipt_file": None, "source": "Publication was not requested."}})
    review_run.finalize(review.manifest["run_log"], "close", outcome)
    return review


@pytest.mark.parametrize("details,partial", [(False, False), (True, False), (True, True)])
def test_complete_report_is_repeatable_and_keeps_all_required_sections(source, details, partial, capsys):
    review = finalized(source, ["--run-details"] if details else [], partial)
    assert review_report.main(["report", review.path]) == 0
    first = capsys.readouterr().out
    assert review_report.main(["report", review.path]) == 0
    assert capsys.readouterr().out == first
    assert [line for line in first.splitlines() if line.startswith("## ")] == [
        "## Scope", "## Findings", "## Known issues not fixed here",
        "## Execution and limitations", "## Publication", "## Runtime",
        "## Artifacts"]
    assert ("### Agents" in first) is details
    assert ("### Timeline" in first) is details
    assert "Total elapsed:" in first
    assert "handback: " in first and "timing: " + review.manifest["run_log"] in first
    assert f"Outcome: {'incomplete' if partial else 'complete'}" in first
    if partial:
        assert "Incomplete coverage" in first


@pytest.mark.parametrize("details", [True, False])
def test_startup_is_generated_from_frozen_scope_and_display_choices(source, details):
    review = Fixture(source, ["--checks", "source", *(["--run-details"] if details else [])])
    runtime = review_dispatch.Dispatch(review.path)
    value = review_report.startup(runtime)
    request = runtime.plan["request"]
    table, remainder = value.split("\n\n**Selection**\n\n", 1)
    assert table.splitlines() == [
        "# Review started", "", "| Field | Value |", "| --- | --- |",
        "| Target | fixture |",
        f"| Base | {request['base']} |",
        f"| Snapshot | {request['snapshot']} |",
        "| Files | 1 |", "| Required categories | 2 |", "| Checks | source |",
        f"| Run details | {'enabled' if details else 'disabled'} |",
    ]
    assert remainder == (runtime.manifest["selection"]["disclosure"] +
                         "\n\n**Manifest**\n\n" + str(runtime.manifest_path) + "\n")
    assert value == review_report.startup(runtime)
    with pytest.raises(ValueError, match="not finalized"):
        review_report.document(runtime)


def test_startup_table_escapes_cell_boundaries_without_shortening_identifiers(source):
    runtime = review_dispatch.Dispatch(Fixture(source).path)
    runtime.plan["request"]["target"] = "pr:97 | branch\\name\r\ncontinued"
    value = review_report.startup(runtime)
    assert "| Target | pr:97 \\| branch\\\\name continued |" in value
    assert f"| Base | {runtime.plan['request']['base']} |" in value
    assert f"| Snapshot | {runtime.plan['request']['snapshot']} |" in value


@pytest.mark.parametrize("configured", [None, "sonnet"])
@pytest.mark.parametrize("mode", ["native-cli", "direct"])
def test_startup_discloses_route_and_configured_subagent_model(source, monkeypatch, configured, mode):
    runtime = review_dispatch.Dispatch(Fixture(source).path)
    if configured is None:
        monkeypatch.delenv("CLAUDE_CODE_SUBAGENT_MODEL", raising=False)
    else:
        monkeypatch.setenv("CLAUDE_CODE_SUBAGENT_MODEL", configured)
    if mode == "native-cli":
        path = runtime.private / "runner/configuration.json"
        path.parent.mkdir()
        review_setup.save(path, review_assignments.seal({"profile": {
            "host": "claude", "subagent_model": configured}}))
        monkeypatch.setenv("CLAUDE_CODE_SUBAGENT_MODEL", "changed-after-configuration")
    else:
        review_setup.save(runtime.private.parent / "entry.json",
                          review_assignments.seal({"host": "claude"}))
        monkeypatch.setenv("CLAUDE_CODE_SUBAGENT_MODEL", "unverified-reporting-default")
    text = review_report.startup(runtime)
    assert f"Execution route: {mode} (claude)." in text
    for role in ("lead", "reviewer", "validator"):
        assert f"{role}: launch model {(configured if mode == 'native-cli' else None) or 'unknown'} (" in text
    assert ("CLAUDE_CODE_SUBAGENT_MODEL" in text) is bool(configured and mode == "native-cli")
    assert "changed-after-configuration" not in text
    assert "unverified-reporting-default" not in text


def test_report_names_observed_models_without_run_details_and_keeps_frozen_selection(source, monkeypatch):
    original = Fixture.call

    def native_model(self, kind, assignment, **data):
        if kind == "terminal":
            data["model"] = {"name": "fixture-actual-sonnet", "source": data["evidence_file"]}
        return original(self, kind, assignment, **data)

    monkeypatch.setattr(Fixture, "call", native_model)
    review = finalized(source)
    runner = review_runner.Runner(review.path)
    runner.directory.mkdir()
    review_setup.save(runner.config_path, review_assignments.seal({"profile": {
        "host": "claude", "subagent_model": "sonnet"}}))
    monkeypatch.setenv("CLAUDE_CODE_SUBAGENT_MODEL", "different-current-default")
    value = review_report.build_document(runner.runtime)
    text = review_report.render(value)
    assert "Execution route: native-cli (claude)." in text
    assert "launch model sonnet (CLAUDE_CODE_SUBAGENT_MODEL)" in text
    assert "different-current-default" not in text
    assert "### Agents" not in text
    for agent in value["timing"]["agents"]:
        assert f"Agent {agent['id']} ({agent['role']}): observed model fixture-actual-sonnet." in text
    assert all(choice["model"] is None for choice in value["selection"]["roles"].values())


def test_changed_final_artifact_cannot_be_rendered_as_verified(source):
    review = finalized(source)
    state = review_run.load(review.manifest["run_log"])
    from pathlib import Path
    Path(state["verification"]["files"]["assembly_file"]["path"]).write_text("{}")
    with pytest.raises(ValueError, match="changed"):
        review_dispatch.Dispatch(review.path)


def test_opt_out_retains_records_and_other_reporting(source, monkeypatch, capsys):
    review = finalized(source)
    original = review_options.plugin_config.defaults
    monkeypatch.setattr(review_options.plugin_config, "defaults",
                        lambda: {**original(), "review-canonical-output": False})
    assert review_report.main(["report", review.path]) == 0
    assert '"enabled": false' in capsys.readouterr().out
    runtime = review_dispatch.Dispatch(review.path)
    assert runtime.config["timing_enabled"]
    assert runtime.state["closed"]["outcome"] == "complete"


def test_json_evidence_remains_readable_when_markdown_rendering_is_unavailable(source, monkeypatch, capsys):
    review = finalized(source, partial=True)
    expected = review_report.document(review_dispatch.Dispatch(review.path))

    def unavailable(value):
        raise ValueError("Markdown rendering unavailable")

    monkeypatch.setattr(review_report, "render", unavailable)
    assert review_report.main(["report", review.path, "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == expected


def test_missing_assembly_is_incomplete_not_a_clean_report(source):
    value = review_report.document(review_dispatch.Dispatch(finalized(source).path))
    value["handback"] = {"error": "Native merge did not complete"}
    value["outcome"] = "incomplete"
    value = review_assignments.seal({key: item for key, item in value.items() if key != "identity"})
    assert "not a clean review" in review_report.render(value)
    changed = copy.deepcopy(value)
    changed["outcome"] = "complete"
    changed = review_assignments.seal({key: item for key, item in changed.items() if key != "identity"})
    with pytest.raises(ValueError, match="lacks an assembled"):
        review_report.render(changed)


def test_legacy_runner_report_is_delivered_without_reformatting(source, capsys):
    review = finalized(source)
    runner = review_runner.Runner(review.path)
    value = review_report.document(runner.runtime)
    runner.directory.mkdir()
    path = runner.directory / ("report-" + value["identity"] + ".md")
    text = review_report.render(value) + "\nCanonical report: " + str(path) + "\n"
    path.write_text(text)
    review_setup.save(path.with_suffix(".json"), value)
    review_setup.save(runner.directory / "final-report.json", review_assignments.seal({
        "head": runner.runtime.state["head"], "outcome": value["outcome"], "filename": path.name,
        "sha256": review_setup.storage.digest(text.encode())}))
    before = path.read_bytes()
    assert runner.output()["text"] == text
    assert review_report.main(["report", review.path]) == 0
    assert capsys.readouterr().out == text
    assert review_report.main(["report", review.path, "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == value
    assert path.read_bytes() == before


def test_reduced_depth_is_named_in_the_startup_and_final_report(source, capsys):
    review = finalized(source, ["--depth", "core"], False)
    runtime = review_dispatch.Dispatch(review.path)
    assert "| Depth | core |" in review_report.startup(runtime)
    assert review_report.main(["report", review.path]) == 0
    report = capsys.readouterr().out
    assert "Depth: core. Not reviewed at this depth:" in report
    for kept in ("correctness", "integration", "security", "test-coverage"):
        assert kept not in report.split("Not reviewed at this depth:")[1].splitlines()[0]
    assert "requested effort medium" in report


def unmerged_files(tmp_path, *, drop_adjudication=False):
    candidate = {"key": "a", "title": "Leaks token", "summary": "Token is logged", "severity": "High",
                 "locations": [{"path": "x.py", "start_line": 3}], "next_step": "Stop logging it"}
    reports = [{"attempt": "sec", "assessments": [
        {**candidate, "validation": "valid", "evidence": ["Read x.py"], "confidence": "High"},
        {"key": "b", "title": "Style", "validation": "invalid", "evidence": ["Refuted"]}]}]
    handoff = {"history_complete": True, "other_workers": [],
               "active": {"security": ["sec"], "correctness": ["cor"]},
               "attempts": [
                   {"id": "sec", "result": {"candidates": [candidate, {"key": "b", "title": "Style"}]}},
                   {"id": "cor", "result": {"candidates": [
                       {"key": "c", "title": "Off by one", "summary": "Loop skips the last row",
                        "severity": "Medium", "locations": ["y.py"]}]}}]}
    paths = {"handoff": tmp_path / "handoff.json", "adjudication": tmp_path / "adjudication.json"}
    paths["handoff"].write_text(json.dumps(handoff))
    if not drop_adjudication:
        paths["adjudication"].write_text(json.dumps({"reports": reports, "merge": None}))
    return {**{key: str(path) for key, path in paths.items()},
            "progress": {"errors": ["integration: original coverage still incomplete"]}}


def test_unmerged_report_lists_assessed_and_unassessed_findings_and_counts_dismissed(tmp_path):
    import review_unmerged

    text = review_unmerged.render(review_unmerged.project(unmerged_files(tmp_path)))
    assert "shown unmerged" in text and "not a clean review" in text
    assert "integration: original coverage still incomplete" in text
    assert "### [security] Leaks token" in text and "Assessment: valid; severity High" in text
    assert "x.py:3" in text and "Fix: Stop logging it" in text
    assert "### [correctness] Off by one" in text and "Assessment: not assessed" in text
    assert "Style" not in text and "invalid, duplicate or not material: 1" in text


def test_unmerged_projection_failure_reports_itself_and_names_the_retained_records(tmp_path):
    import review_unmerged

    handback = unmerged_files(tmp_path, drop_adjudication=True)
    value = review_unmerged.project(handback)
    text = review_unmerged.render(value)
    assert value["unavailable"] and "could not be projected" in text
    assert handback["handoff"] in text and handback["adjudication"] in text
    assert "no unmerged candidate findings were recorded" not in text
    assert review_unmerged.render(review_unmerged.project({"error": "x"})).startswith("Recorded findings could not")


def test_unmerged_report_with_no_candidates_never_claims_a_clean_review(tmp_path):
    import review_unmerged

    handback = unmerged_files(tmp_path)
    for name in ("handoff", "adjudication"):
        path = tmp_path / (name + ".json")
        data = json.loads(path.read_text())
        if name == "handoff":
            for attempt in data["attempts"]:
                attempt["result"]["candidates"] = []
        path.write_text(json.dumps(data))
    text = review_unmerged.render(review_unmerged.project(handback))
    assert "no unmerged candidate findings were recorded" in text and "not a clean review" in text


def dismissal_files(tmp_path, assessments):
    keys = [row["key"] for row in assessments]
    handoff = {"history_complete": True, "other_workers": [], "active": {"security": ["sec"]},
               "attempts": [{"id": "sec", "result": {"candidates": [
                   {"key": key, "title": "Title " + key, "summary": "Summary " + key, "severity": "Low"}
                   for key in keys]}}]}
    (tmp_path / "handoff.json").write_text(json.dumps(handoff))
    (tmp_path / "adjudication.json").write_text(json.dumps({
        "reports": [{"attempt": "sec", "assessments": assessments}], "merge": None}))
    return {"handoff": str(tmp_path / "handoff.json"), "adjudication": str(tmp_path / "adjudication.json"),
            "actions": [{"action": "recover-merge-input", "error": "Merge input was malformed"}]}


@pytest.mark.parametrize("dismissal", [
    {"validation": "valid", "material": False},
    {"validation": "valid", "duplicate_of": "other"},
    {"validation": "invalid"},
])
def test_each_dismissal_term_is_counted_and_unlisted_while_open_assessments_stay_listed(tmp_path, dismissal):
    import review_unmerged

    handback = dismissal_files(tmp_path, [
        {"key": "gone", **dismissal}, {"key": "open", "validation": "uncertain"}])
    text = review_unmerged.render(review_unmerged.project(handback))
    assert "Title gone" not in text and "invalid, duplicate or not material: 1" in text
    assert "### [security] Title open" in text and "Assessment: uncertain" in text
    assert "- Merge input was malformed" in text


def test_a_report_whose_candidates_are_all_dismissed_says_so_without_claiming_a_clean_review(tmp_path):
    import review_unmerged

    handback = dismissal_files(tmp_path, [
        {"key": "a", "validation": "invalid"}, {"key": "b", "validation": "valid", "material": False}])
    text = review_unmerged.render(review_unmerged.project(handback))
    assert "###" not in text and "no unmerged candidate findings were recorded" in text
    assert "not a clean review" in text and "invalid, duplicate or not material: 2" in text
    assert "- Merge input was malformed" in text


def test_candidates_from_attempts_outside_active_coverage_are_listed_with_provenance(tmp_path):
    import review_unmerged

    handback = dismissal_files(tmp_path, [{"key": "open", "validation": "valid"}])
    handoff = json.loads((tmp_path / "handoff.json").read_text())
    handoff["attempts"].append({
        "id": "sec-cov", "packet": {"review_type": "security", "coverage_recovery": {"kind": "same-reviewer"}},
        "result": {"candidates": [{"key": "extra", "title": "Found by the continuation", "severity": "High"}]}})
    handoff["attempts"].append({"id": "failed", "result": None, "packet": {"review_type": "security"}})
    (tmp_path / "handoff.json").write_text(json.dumps(handoff))
    text = review_unmerged.render(review_unmerged.project(handback))
    assert "### [security] Title open" in text
    assert "### [security] Found by the continuation" in text
    assert "sec-cov:extra (same-reviewer, not counted as accepted coverage)" in text
    assert "Assessment: not assessed; severity High" in text
    assert text.index("Title open") < text.index("Found by the continuation")
    assert "not counted as accepted coverage (a rejected, failed or superseded attempt)" in text
