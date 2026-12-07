"""Replay post-dispatch boundaries offline; no model, network or publication calls."""

import copy
import json
from pathlib import Path
import subprocess
import sys

import pytest

import review_assignments
import review_assembly
import review_assessment
import review_coverage
import review_dispatch as dispatch
import review_options
import review_progress
import review_run
import review_setup
import review_work
from review_setup_self_check import decisions_for, source


FIXTURES = json.loads((Path(__file__).parent / "fixtures/review_dispatch.json").read_text())


class Fixture:
    def __init__(self, root, argv=(), *, manifest=None):
        self.started = review_setup.start(root, "HEAD", "fixture", list(argv)) if manifest is None else None
        self.manifest = (review_setup.finish(self.started["setup_file"], decisions_for(self.started))
                         if manifest is None else manifest)
        self.path = self.manifest["manifest_file"]
        self.plan = review_setup.read(self.manifest["plan"])
        self.private = Path(self.manifest["records"]["scratch_directory"])
        self.jobs = {row["assignment"]: row for row in self.manifest["launches"]}
        self.events = {}

    def call(self, kind, assignment, **data):
        event = {"id": kind + "-" + assignment, "type": kind, "data": {"assignment": assignment, **data}}
        self.events[(kind, assignment)] = event
        result = dispatch.operate(self.path, event)
        for action in result["actions"]:
            if action["action"] in ("launch-native", "reconcile-native"):
                self.jobs[action["assignment"]] = action
        return result

    def register(self, assignment, worker=None):
        if worker is None and self.jobs[assignment].get("continue_from"):
            worker = review_run.load(self.manifest["run_log"])["assignments"][
                self.jobs[assignment]["continue_from"]]["worker"]
        return self.call("register", assignment, worker=worker or "native-" + assignment,
                         source="Offline native tool-return fixture, not a real launch")

    def terminal(self, assignment, *, status="completed", failure=None, started=None):
        evidence = self.private / (assignment + "-notice.json")
        evidence.write_text(json.dumps({"fixture": "native terminal", "assignment": assignment, "status": status}))
        return self.call("terminal", assignment, status=status, failure_kind=failure, work_started=started,
                         source="Offline native completion fixture", native_at=None, evidence_file=str(evidence))

    def report(self, assignment, *, candidate=None, partial=False):
        job = self.jobs[assignment]
        packet = review_setup.read(job["packet"])
        files = list(dict.fromkeys([*packet["scope_files"],
                                   *(path for gap in packet.get("coverage_recovery", {}).get("gaps", [])
                                     for path in gap["files"])]))
        return {
            "assignment": assignment, "review_type": packet["review_type"], "worker": None,
            "packet_identity": packet["identity"], "instruction_set": packet["instruction_set"]["identity"],
            "snapshot": packet["snapshot"], "origin": "specialist", "selection": {"actual": "unknown"},
            "outcome": "partial" if partial else "complete", "limitations": [],
            "coverage": {
                "files": packet["scope_files"], "isolation": "uncontaminated",
                "read_log": [{"path": name, "how": "whole", "evidence": "Offline full-source receipt"}
                             for name in files],
                **({"resolved_gaps": [] if partial else [
                    gap["id"] for gap in packet["coverage_recovery"]["gaps"]]}
                   if packet.get("coverage_recovery") else {}),
                "claim_sources": [] if candidate is None else [{
                    "key": candidate["key"], "paths": files, "status": "complete",
                    "reason": "Offline source-backed candidate fixture"}],
            },
            "candidates": [] if candidate is None else [candidate],
        }

    def write(self, assignment, report, *, fence=False):
        content = json.dumps(report)
        if fence:
            content = "```json\n" + content + "\n```"
        Path(self.jobs[assignment]["result_file"]).write_text(content)

    def finish_review(self, assignment, **kwargs):
        self.register(assignment)
        self.write(assignment, self.report(assignment, **kwargs))
        result = self.terminal(assignment)
        return next(action for action in result["actions"]
                    if action["action"] == "launch-native" and action["role"] == "report-adjudicator")

    def finish_assessment(self, job, *, coverage="complete", assessments=None, gaps=None):
        assignment = job["assignment"]
        self.register(assignment)
        draft = {"coverage": coverage, "evidence": ["Offline independent assessment"],
                 "assessments": assessments or []}
        if gaps is not None:
            draft["coverage_gaps"] = gaps
        if review_setup.read(job["packet"]).get("decision_contract") == 1:
            draft["decisions"] = [decision(row) for row in draft.pop("assessments")]
        self.write(assignment, draft)
        return self.terminal(assignment)

    def finish_merge(self, result, *, fence=False):
        job = next(row for row in result["actions"] if row.get("role") == "merge-adjudicator")
        manifest = review_setup.read(result["merge_input"])
        self.register(job["assignment"])
        self.write(job["assignment"], {
            "schema": 1, "input_identity": manifest["identity"], "worker": None,
            "outcome": "complete", "summary": "Offline merge of the retained judgments",
            "evidence": ["Fixture reconciliation, not a native review"],
            "decisions": [{"record": row["ref"], "reason": "Judgment stands"} for row in manifest["records"]],
        }, fence=fence)
        return self.terminal(job["assignment"])


@pytest.fixture
def review(source):
    return Fixture(source)


@pytest.fixture
def legacy_review(source, monkeypatch):
    prepare = review_assignments.prepare

    def resumed_plan(request):
        original = prepare(request)
        legacy = review_assignments.seal({
            key: value for key, value in original.items()
            if key not in ("identity", "assessment_contract", "decision_contract")})
        return prepare(request, legacy)

    with monkeypatch.context() as patch:
        patch.setattr(review_assignments, "prepare", resumed_plan)
        result = Fixture(source)
    assert result.plan["assessment_contract"] == 0
    assert result.plan["decision_contract"] == 0
    assert result.plan["request"]["review_options"]["configuration"]["native_report_correction_enabled"]
    return result


def decision(assessment):
    judgment = {
        "validation": "invalid", "severity": "Low", "priority_level": None, "report_action": "None",
        "material": False, "disposition": "refuted", "confidence": "High", "reachability": "Fixture caller",
        "priority": "No action", "reason": "Offline fixture judgment", "reason_code": "other",
        "evidence": ["Offline source evidence"], "basis": None, "introduced": None, "sensitive": None,
    }
    judgment.update({key: value for key, value in assessment.items() if key in review_assessment.JUDGMENTS})
    return {"key": assessment["key"], "judgment": judgment,
            "changes": {key: value for key, value in assessment.items() if key in review_assessment.CORRECTIONS}}


def test_first_report_prepares_assessment_before_other_review_finishes(review):
    first = review.finish_review("security-initial")
    state = review_run.load(review.manifest["run_log"])
    assert state["assignments"]["correctness-initial"]["status"] == "reserved"
    assert state["assignments"][first["assignment"]]["status"] == "reserved"
    packet = review_setup.read(first["packet"])
    assert packet["role"] == "report-adjudicator"
    assert packet["assessment_binding"]["attempt"] == "security-initial"
    assert "PROTOCOL.md" not in {Path(item["source"]).name for item in packet["instruction_set"]["sources"]}
    assert packet["execution_instructions"]["result_check_helper"] is None
    result = review.finish_assessment(first)
    assert result["progress"]["merge_ready"] is False
    assert result["merge_input"] is None
    assert len(review_setup.read(result["adjudication"])["reports"]) == 1


def test_file_existence_never_substitutes_for_native_completion(review):
    review.register("security-initial")
    review.write("security-initial", review.report("security-initial"))
    result = dispatch.operate(review.path)
    assert not result["actions"]
    assert review_run.load(review.manifest["run_log"])["assignments"]["security-initial"]["result"] is None
    result = review.terminal("security-initial")
    assert any(row["action"] == "launch-native" for row in result["actions"])


def test_repeated_delivery_retains_reservations_instead_of_relaunching(review):
    first = review.finish_review("security-initial")
    before = Path(review.manifest["run_log"]).read_bytes()
    result = dispatch.operate(review.path, review.events[("terminal", "security-initial")])
    assert Path(review.manifest["run_log"]).read_bytes() == before
    assert [row["action"] for row in result["actions"]] == ["reconcile-native"]
    assert result["actions"][0]["assignment"] == first["assignment"]
    review.register(first["assignment"])
    result = dispatch.operate(review.path)
    assert not result["actions"]
    assert first["assignment"] in result["waiting"]


def test_resume_after_collection_before_assessment_reservation(review, monkeypatch):
    review.register("security-initial")
    review.write("security-initial", review.report("security-initial"))
    original = review_run.record

    def fail_reserve(log, event, **kwargs):
        if event["type"] == "reserve" and event["data"]["role"] == "report-adjudicator":
            raise OSError("fixture interruption before reservation")
        return original(log, event, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(review_run, "record", fail_reserve)
        result = review.terminal("security-initial")
    assert any("interruption" in row.get("error", "") for row in result["actions"])
    state = review_run.load(review.manifest["run_log"])
    assert state["assignments"]["security-initial"]["result"]["outcome"] == "complete"
    resumed = dispatch.operate(review.path)
    assert [row["action"] for row in resumed["actions"]] == ["reconcile-native"]
    assert len(review_run.load(review.manifest["run_log"])["assignments"]) == 3


def test_observed_format_repairs_and_copied_identity_preserve_originals(review):
    review.register("security-initial", worker="source-reviewer")
    report = review.report("security-initial")
    shape = FIXTURES["format_recovery"]
    report["selection"], report["limitations"] = shape["selection"], shape["limitations"]
    report["coverage"]["reference_sources"] = shape["reference_sources"]
    report["instruction_set"] = {"identity": report["instruction_set"]}
    review.write("security-initial", report, fence=True)
    original = Path(review.jobs["security-initial"]["result_file"]).read_bytes()
    result = review.terminal("security-initial")
    job = next(row for row in result["actions"] if row["action"] == "launch-native")
    handoff = review_setup.read(result["handoff"])
    assert handoff["attempts"][0]["result"] == report
    assert handoff["attempts"][0]["observation"]["json_repairs"]["changes"] == [{"kind": "code_fence"}]
    review.register(job["assignment"], worker="observed-judge")
    draft = copy.deepcopy(FIXTURES["copied_reviewer_identity"])
    if review_setup.read(job["packet"]).get("decision_contract") == 1:
        draft["decisions"] = draft.pop("assessments")
    review.write(job["assignment"], draft)
    result = review.terminal(job["assignment"])
    bound = review_setup.read(result["adjudication"])["reports"][0]
    assert bound["worker"] == "observed-judge"
    assert bound["source_assessment"]["reported_worker"] == "source-reviewer"
    assert json.loads(Path(job["result_file"]).read_text()) == draft
    assert Path(review.jobs["security-initial"]["result_file"]).read_bytes() == original
    records = review_setup.read(Path(review.manifest["records"]["directory"]) / "RUN.json")
    assert len(records["reports"]) == 2


def test_missing_required_read_does_not_discard_other_work_or_claim_completion(review):
    review.register("correctness-initial")
    report = review.report("correctness-initial")
    report["coverage"] = copy.deepcopy(FIXTURES["missing_required_read"])
    review.write("correctness-initial", report)
    result = review.terminal("correctness-initial")
    assert any("whole-file" in row.get("error", "") for row in result["actions"])
    good = review.finish_review("security-initial")
    result = review.finish_assessment(good)
    assert len(review_setup.read(result["adjudication"])["reports"]) == 1
    assert not result["progress"]["merge_ready"]
    assert len([row for row in review_run.load(review.manifest["run_log"])["assignments"].values()
                if row["role"] == "category-reviewer"]) == 2
    assert json.loads(Path(review.jobs["correctness-initial"]["result_file"]).read_text()) == report


def test_systemic_startup_failure_never_allocates_another_roster(review):
    for key in ("correctness-initial", "security-initial"):
        review.register(key)
        result = review.terminal(key, status="failed", failure="startup", started=False)
    assert result["systemic"] is True
    assert result["status"] == "incomplete"
    assert result["actions"] == []
    assert len(review_run.load(review.manifest["run_log"])["assignments"]) == 2
    assert all(row["failure_kind"] == "startup" for row in result["failures"])


def test_missing_completed_output_can_arrive_without_resetting_native_history(review):
    review.register("security-initial")
    missing = review.terminal("security-initial")
    assert missing["actions"][0]["action"] == "recover-report"
    assert review_run.load(review.manifest["run_log"])["assignments"]["security-initial"]["result"] is None
    review.write("security-initial", review.report("security-initial"))
    recovered = dispatch.operate(review.path)
    assert any(row["action"] == "launch-native" for row in recovered["actions"])
    assert len(review_run.load(review.manifest["run_log"])["assignments"]) == 3


def test_complete_assessments_prepare_one_merge_and_downstream_contracts_accept_them(review):
    for key in ("security-initial", "correctness-initial"):
        job = review.finish_review(key)
        result = review.finish_assessment(job)
    merge = next(row for row in result["actions"] if row["role"] == "merge-adjudicator")
    handoff = review_setup.read(result["handoff"])
    adjudication = review_setup.read(result["adjudication"])
    assert review_progress.progress(review.plan, handoff, adjudication)["merge_ready"]
    assert review_setup.read(result["merge_input"])["coverage"]["complete"]
    packet = review_setup.read(merge["packet"])
    assert packet["inputs"] == [result["merge_input"]]
    repeated = dispatch.operate(review.path)
    assert [row["action"] for row in repeated["actions"]] == ["reconcile-native"]
    assert repeated["merge_input"] == result["merge_input"]
    assert repeated["handoff"] == result["handoff"]


def test_assessed_coverage_gap_remains_incomplete_but_mergeable(review):
    for key in ("security-initial", "correctness-initial"):
        job = review.finish_review(key)
        result = review.finish_assessment(job, coverage="incomplete" if key == "security-initial" else "complete")
    assert result["progress"]["merge_ready"] is True
    assert result["progress"]["coverage_complete"] is False
    assert review_setup.read(result["merge_input"])["coverage"]["complete"] is False
    result = review.finish_merge(result)
    final = next(row for row in result["actions"] if row["action"] == "finalize")
    assert final["outcome"] == "incomplete"
    assert review_setup.read(final["handback"])["outcome"] == "incomplete"
    assert not review_setup.read(final["checks"])["structurally_complete"]


GAPS = [{"id": "producer-trace", "description": "Trace the source producer and its consuming contract.",
         "files": ["app.txt"]}]


def begin_recovery(review, candidate=None):
    judge = review.finish_review("security-initial", candidate=candidate)
    assessments = [] if candidate is None else [{
        "key": candidate["key"], "validation": "valid", "severity": "High", "material": True,
        "report_action": "Act", "disposition": "open", "priority_level": "P1",
        "basis": "inferred", "introduced": True, "sensitive": False}]
    result = review.finish_assessment(judge, coverage="incomplete", gaps=GAPS, assessments=assessments)
    recovery = next(row for row in result["actions"] if row.get("role") == "category-reviewer")
    assert not result["progress"]["merge_ready"]
    return judge, recovery


def test_missing_coverage_is_completed_and_independently_assessed_without_replacing_discovery(review):
    judge, recovery = begin_recovery(review)
    originals = {name: Path(review.jobs[name]["result_file"]).read_bytes()
                 for name in ("security-initial", judge["assignment"])}
    assert review_run.load(review.manifest["run_log"])["assignments"]["correctness-initial"]["status"] == "reserved"
    packet = review_setup.read(recovery["packet"])
    assert packet["scope_files"] == [] and packet["review_type"] == "security"
    assert packet["coverage_recovery"]["gaps"] == GAPS
    before = Path(review.manifest["run_log"]).read_bytes()
    resumed = dispatch.operate(review.path)
    assert Path(review.manifest["run_log"]).read_bytes() == before
    assert next(row for row in resumed["actions"] if row.get("role") == "category-reviewer")["assignment"] == (
        recovery["assignment"])
    result = review.finish_assessment(review.finish_review("correctness-initial"))
    assert result["merge_input"] is None
    recovery_judge = review.finish_review(recovery["assignment"])
    assert recovery_judge["assignment"] != judge["assignment"]
    result = review.finish_assessment(recovery_judge)
    assert result["progress"]["coverage_complete"], result
    assert result["progress"]["coverage_resolutions"][0]["attempt"] == "security-initial"
    result = review.finish_merge(result)
    final = next(row for row in result["actions"] if row["action"] == "finalize")
    assert final["outcome"] == "complete", result
    assert len(review_setup.read(final["handback"])["attempts"]) == 3
    for name, original in originals.items():
        assert Path(review.jobs[name]["result_file"]).read_bytes() == original
    assert review_run.load(review.manifest["run_log"])["verification"]["data"]["outcome"] == "complete"


@pytest.mark.parametrize("failure", ["partial", "failed", "cancelled"])
def test_unresolved_supplement_is_bounded_and_still_delivers_the_original_findings(review, failure):
    candidate = {"key": "original-finding", "origin": "specialist", "title": "Handle the failing branch",
                 "summary": "The caller receives the wrong result.", "locations": ["app.txt:1"],
                 "next_step": "Correct the branch.", "done_when": "Exercise the failing branch."}
    _, recovery = begin_recovery(review, candidate)
    review.finish_assessment(review.finish_review("correctness-initial"))
    if failure == "partial":
        judge = review.finish_review(recovery["assignment"], partial=True)
        result = review.finish_assessment(judge, coverage="incomplete", gaps=GAPS)
    else:
        review.register(recovery["assignment"])
        result = review.terminal(recovery["assignment"], status=failure,
                                 failure="runtime" if failure == "failed" else None, started=True)
    assert result["progress"]["merge_ready"], result
    assert not result["progress"]["coverage_complete"]
    assert not any(row.get("role") == "category-reviewer" for row in result["actions"])
    result = review.finish_merge(result)
    final = next(row for row in result["actions"] if row["action"] == "finalize")
    assert final["outcome"] == "incomplete"
    handback = review_setup.read(final["handback"])
    assert handback["merge"]["assembly"]["coverage"]["gaps"]
    assert handback["ids"] == {"original-finding": "SEC1"}
    finding = handback["assessments"][0]
    assert finding["validation"] == "valid" and finding["report_action"] == "Act"
    assert finding["sources"] == [{"attempt": "security-initial", "key": "original-finding"}]
    original = next(row for row in handback["attempts"] if row["id"] == "security-initial")
    assert original["result"]["candidates"] == [candidate]
    assert len([row for row in review_run.load(review.manifest["run_log"])["assignments"].values()
                if row["role"] == "category-reviewer"]) == 3


def test_unsettled_candidate_cannot_allocate_a_coverage_supplement(review):
    candidate = {"key": "claim", "origin": "specialist", "title": "Check the caller",
                 "summary": "The caller changes.", "locations": ["app.txt:1"],
                 "next_step": "Trace the caller.", "done_when": "Caller contract established."}
    begin_recovery(review, candidate)
    result = dispatch.operate(review.path)
    attempt = review_setup.read(result["handoff"])["attempts"][0]
    report = review_setup.read(result["adjudication"])["reports"][0]
    assert review_coverage.descriptor(review.plan, attempt, report)
    report["assessments"][0]["validation"] = "pending"
    assert review_coverage.descriptor(review.plan, attempt, report) is None

def test_honest_partial_discovery_finishes_in_original_reviewer_without_erasing_evidence(review):
    review.finish_assessment(review.finish_review("correctness-initial"))
    original_id = "security-initial"
    review.register(original_id)
    partial = review.report(original_id, partial=True)
    partial["coverage"]["read_log"] = []
    partial["limitations"] = ["The app.txt source read was interrupted"]
    review.write(original_id, partial)
    result = review.terminal(original_id)
    judge = next(row for row in result["actions"] if row.get("role") == "report-adjudicator")
    result = review.finish_assessment(judge, coverage="incomplete", gaps=GAPS)
    continuation = next(row for row in result["actions"] if row.get("role") == "category-reviewer")
    assert continuation["continue_from"] == original_id
    original = Path(review.jobs[original_id]["result_file"]).read_bytes()
    result = review.finish_assessment(review.finish_review(continuation["assignment"]))
    assert result["progress"]["coverage_complete"], result
    result = review.finish_merge(result)
    assert next(row for row in result["actions"] if row["action"] == "finalize")["outcome"] == "complete"
    state = review_run.load(review.manifest["run_log"])
    assert state["assignments"][original_id]["worker"] == state["assignments"][continuation["assignment"]]["worker"]
    assert Path(review.jobs[original_id]["result_file"]).read_bytes() == original


@pytest.mark.parametrize("legacy_receipt", [False, True])
def test_invalid_merge_can_be_corrected_without_replacing_valid_judgments_or_discovery(review, legacy_receipt):
    for key in ("security-initial", "correctness-initial"):
        result = review.finish_assessment(review.finish_review(key))
    job = next(row for row in result["actions"] if row.get("role") == "merge-adjudicator")
    merge_input = review_setup.read(result["merge_input"])
    review.register(job["assignment"])
    judgment = {"schema": 1, "input_identity": "wrong", "worker": None,
                "outcome": "complete", "summary": "Original merge decisions",
                "evidence": ["Retained source assessments"], "decisions": []}
    review.write(job["assignment"], judgment)
    original = Path(job["result_file"]).read_bytes()
    runtime = dispatch.Dispatch(review.path)
    receipt_path = runtime.path("judgment", job["assignment"])
    if legacy_receipt:
        review_setup.retain(receipt_path, review_assignments.seal({
            "original_sha256": dispatch.storage.digest(original), "json_repairs": {},
            "reported_worker": None,
            "judgment": {**judgment, "worker": "native-" + job["assignment"]}}))
    rejected = review.terminal(job["assignment"])
    assert any("different inputs" in row.get("error", "") for row in rejected["actions"])
    judgment["input_identity"] = merge_input["identity"]
    review.write(job["assignment"], judgment)
    resumed = dispatch.operate(review.path)
    assert next(row for row in resumed["actions"] if row["action"] == "finalize")["outcome"] == "complete"
    preserved = [review_setup.read(path) for path in runtime.directory.glob("merge-submission-*.json")]
    assert any(item["content"].encode() == original for item in preserved)
    accepted = receipt_path.read_bytes()
    accepted_output = Path(job["result_file"]).read_bytes()
    Path(job["result_file"]).write_text(json.dumps({**judgment, "summary": "Changed after acceptance"}))
    with pytest.raises(ValueError, match="Retained evidence changed"):
        dispatch.operate(review.path)
    assert receipt_path.read_bytes() == accepted
    Path(job["result_file"]).write_bytes(accepted_output)
    assert len(review_run.load(review.manifest["run_log"])["assignments"]) == 5


@pytest.mark.parametrize("when", ["before-freeze", "after-freeze"])
def test_coverage_recovery_opt_out_keeps_the_gap_and_does_not_change_other_reviews(source, monkeypatch, when):
    review = Fixture(source) if when == "after-freeze" else None
    defaults = review_options.plugin_config.defaults
    monkeypatch.setattr(review_options.plugin_config, "defaults",
                        lambda: {**defaults(), "review-coverage-recovery": False})
    review = review or Fixture(source)
    for key in ("security-initial", "correctness-initial"):
        result = review.finish_assessment(review.finish_review(key),
                                          coverage="incomplete" if key == "security-initial" else "complete",
                                          gaps=GAPS if key == "security-initial" else [])
    assert result["progress"]["merge_ready"] and not result["progress"]["coverage_complete"]
    assert len([row for row in review_run.load(review.manifest["run_log"])["assignments"].values()
                if row["role"] == "category-reviewer"]) == 2
    result = review.finish_merge(result)
    assert next(row for row in result["actions"] if row["action"] == "finalize")["outcome"] == "incomplete"


def test_frozen_continuation_opt_out_does_not_reserve_an_unlaunchable_recovery(source, monkeypatch):
    defaults = review_options.plugin_config.defaults
    with monkeypatch.context() as patch:
        patch.setattr(review_options.plugin_config, "defaults",
                      lambda: {**defaults(), "review-native-continuation": False})
        review = Fixture(source)
    review.finish_assessment(review.finish_review("correctness-initial"))
    result = review.finish_assessment(review.finish_review("security-initial", partial=True),
                                     coverage="incomplete", gaps=GAPS)
    state = review_run.load(review.manifest["run_log"])
    assert not any(row.get("coverage_recovery") for row in state["assignments"].values())
    result = review.finish_merge(result)
    assert next(row for row in result["actions"] if row["action"] == "finalize")["outcome"] == "incomplete"


def test_failed_supplement_assessment_retains_raw_candidates_and_merges_available_findings(review):
    candidate = {"key": "original-finding", "origin": "specialist", "title": "Handle the failing branch",
                 "summary": "The caller receives the wrong result.", "locations": ["app.txt:1"],
                 "next_step": "Correct the branch.", "done_when": "Exercise the failing branch."}
    _, recovery = begin_recovery(review, candidate)
    review.finish_assessment(review.finish_review("correctness-initial"))
    judge = review.finish_review(recovery["assignment"], candidate={"key": "unassessed", "origin": "specialist"})
    review.register(judge["assignment"])
    result = review.terminal(judge["assignment"], status="failed", failure="runtime", started=True)
    assert result["progress"]["merge_ready"] and not result["progress"]["coverage_complete"], result
    result = review.finish_merge(result)
    final = next(row for row in result["actions"] if row["action"] == "finalize")
    assert final["outcome"] == "incomplete"
    handback = review_setup.read(final["handback"])
    retained = next(row for row in handback["attempts"] if row["id"] == recovery["assignment"])
    assert retained["result"]["candidates"] == [{"key": "unassessed", "origin": "specialist"}]
    assert handback["ids"] == {"original-finding": "SEC1"}
    assert handback["assessments"][0]["validation"] == "valid"
    assert handback["merge"]["assembly"]["coverage"]["gaps"]


@pytest.mark.parametrize("field,message", [("read_log", "whole-file"), ("resolved_gaps", "named coverage gaps")])
def test_supplement_cannot_claim_completion_without_its_required_evidence(review, field, message):
    candidate = {"key": "original-finding", "origin": "specialist", "title": "Handle the failing branch",
                 "summary": "The caller receives the wrong result.", "locations": ["app.txt:1"],
                 "next_step": "Correct the branch.", "done_when": "Exercise the failing branch."}
    _, recovery = begin_recovery(review, candidate)
    review.finish_assessment(review.finish_review("correctness-initial"))
    review.register(recovery["assignment"])
    report = review.report(recovery["assignment"])
    report["coverage"][field] = []
    review.write(recovery["assignment"], report)
    result = review.terminal(recovery["assignment"])
    assert any(message in row.get("error", "") for row in result["warnings"]), result
    assert result["progress"]["merge_ready"] and not result["progress"]["coverage_complete"]
    assert not any(row.get("role") == "category-reviewer" and row["action"] in (
        "launch-native", "reconcile-native") for row in result["actions"])
    assert json.loads(Path(recovery["result_file"]).read_text()) == report
    result = review.finish_merge(result)
    final = next(row for row in result["actions"] if row["action"] == "finalize")
    assert final["outcome"] == "incomplete"
    handback = review_setup.read(final["handback"])
    assert handback["ids"] == {"original-finding": "SEC1"}
    assert handback["assessments"][0]["validation"] == "valid"
    assert next(row for row in handback["attempts"] if row["id"] == recovery["assignment"])["result"] == report
    assert handback["merge"]["assembly"]["coverage"]["gaps"]
    assert len(review_run.load(review.manifest["run_log"])["assignments"]) == 6


@pytest.mark.parametrize("repair", ["identity", "retained-reads", "retained-malformed-coverage", "malformed-json"])
def test_supplement_representation_can_be_repaired_before_disposition(review, repair):
    _, recovery = begin_recovery(review)
    review.finish_assessment(review.finish_review("correctness-initial"))
    review.register(recovery["assignment"])
    report = review.report(recovery["assignment"])
    broken = copy.deepcopy(report)
    if repair == "identity":
        broken["packet_identity"] = "incorrect copied identity"
    elif repair.startswith("retained-"):
        packet = review_setup.read(recovery["packet"])
        progress = review_work.checkpoint(packet, {
            "reads": [{"path": "app.txt", "start": 1, "end": 1, "evidence": "Offline full read fixture"}]})
        assert not progress["pending"]
        report["coverage"]["read_log"] = progress["read_log"]
        if repair == "retained-reads":
            broken["coverage"]["read_log"] = []
        else:
            broken["coverage"] = None
    review.write(recovery["assignment"], broken)
    if repair == "malformed-json":
        Path(recovery["result_file"]).write_text('{"assignment":')
    result = review.terminal(recovery["assignment"])
    assert any(row["action"] == "recover-report" for row in result["actions"])
    assert review_run.load(review.manifest["run_log"])["assignments"][recovery["assignment"]]["result"] is None
    review.write(recovery["assignment"], report)
    result = dispatch.operate(review.path)
    job = next(row for row in result["actions"] if row.get("role") == "report-adjudicator")
    review.jobs[job["assignment"]] = job
    result = review.finish_assessment(job)
    assert result["progress"]["coverage_complete"]
    result = review.finish_merge(result)
    assert next(row for row in result["actions"] if row["action"] == "finalize")["outcome"] == "complete"


def test_disabled_unregistered_supplement_requires_native_nonlaunch_reconciliation(review, monkeypatch):
    _, recovery = begin_recovery(review)
    review.finish_assessment(review.finish_review("correctness-initial"))
    defaults = review_options.plugin_config.defaults
    monkeypatch.setattr(review_options.plugin_config, "defaults",
                        lambda: {**defaults(), "review-coverage-recovery": False})
    result = dispatch.operate(review.path)
    assert any(row["action"] == "reconcile-disabled-recovery" for row in result["actions"])
    assert review_run.load(review.manifest["run_log"])["assignments"][recovery["assignment"]]["status"] == "reserved"
    assert not result["progress"]["merge_ready"]
    result = review.finish_assessment(review.finish_review(recovery["assignment"]))
    assert result["progress"]["coverage_complete"]
    assert not any(row.get("role") == "category-reviewer" for row in result["actions"])


def test_continuation_cannot_replace_the_original_assessment_or_use_another_worker(review):
    judge, recovery = begin_recovery(review)
    review.finish_assessment(review.finish_review("correctness-initial"))
    result = review.finish_assessment(review.finish_review(recovery["assignment"]))
    handoff = review_setup.read(result["handoff"])
    adjudication = review_setup.read(result["adjudication"])
    changed = copy.deepcopy(adjudication)
    original = next(row for row in changed["reports"] if row["attempt"] == "security-initial")
    original["evidence"].append("Changed original assessment")
    checked = review_progress.progress(review.plan, handoff, changed)
    assert not checked["merge_ready"]
    assert any("original assessment" in error for error in checked["errors"])
    changed = copy.deepcopy(handoff)
    supplement = next(row for row in changed["attempts"] if row["id"] == recovery["assignment"])
    supplement["worker"] = "native-" + judge["assignment"]
    checked = review_progress.progress(review.plan, changed, adjudication)
    assert not checked["merge_ready"]
    assert any("original reviewer session" in error for error in checked["errors"])


def test_category_opt_out_archives_recovery_without_requiring_inactive_assessments(review):
    _, recovery = begin_recovery(review)
    review.finish_assessment(review.finish_review("correctness-initial"))
    result = review.finish_assessment(review.finish_review(recovery["assignment"]))
    original = review_setup.read(result["handoff"])
    assessments = review_setup.read(result["adjudication"])["reports"]
    plan = review.plan
    for enabled in (False, True):
        request = copy.deepcopy(plan["request"])
        request["review_options"]["configuration"]["review_features"]["review-security"] = enabled
        plan = review_assignments.prepare(request, previous=plan)
        assert ("security" in plan["required"]) is enabled
        handoff = copy.deepcopy(original)
        handoff["active"] = {key: value for key, value in handoff["active"].items() if key in plan["required"]}
        active = {key for values in handoff["active"].values() for key in values}
        reports = [row for row in assessments if row["attempt"] in active]
        state = {"reports": reports, "merge": None}
        progress = review_progress.progress(plan, handoff, state)
        assert progress["merge_ready"] and progress["coverage_complete"], progress
        manifest = review_assembly.prepare(plan, handoff, reports)
        judgment = {"schema": 1, "input_identity": manifest["identity"], "worker": None,
                    "outcome": "complete", "summary": "Reconcile current category obligations",
                    "evidence": ["Offline retained-history fixture"], "decisions": []}
        state["merge"] = review_assembly.assemble(manifest, judgment)["merge"]
        checked = review_assignments.check(plan, handoff, state)
        assert checked["structurally_complete"], checked
        assert handoff["attempts"] == original["attempts"]
        assert plan["packets"] == review.plan["packets"]
    stale = copy.deepcopy(state)
    next(row for row in stale["reports"] if row["attempt"] == "security-initial")["evidence"].append("Changed")
    checked = review_progress.progress(plan, handoff, stale)
    assert not checked["merge_ready"]
    assert any("original assessment" in error for error in checked["errors"])


@pytest.mark.parametrize("other_gap", [False, True])
def test_interrupted_coverage_reservation_cannot_freeze_a_premature_merge(review, monkeypatch, other_gap):
    judge = review.finish_review("security-initial")
    other = review.finish_assessment(review.finish_review("correctness-initial"),
                                     coverage="incomplete" if other_gap else "complete",
                                     gaps=GAPS if other_gap else [])
    record = review_run.record

    def interrupt(log, event, **kwargs):
        if event["type"] == "reserve" and event["data"].get("coverage_recovery", {}).get(
                "attempt") == "security-initial":
            raise OSError("Interrupted coverage reservation")
        return record(log, event, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(review_run, "record", interrupt)
        interrupted = review.finish_assessment(judge, coverage="incomplete", gaps=GAPS)
        if other_gap:
            recovery = next(row for row in other["actions"] if row.get("role") == "category-reviewer")
            interrupted = review.finish_assessment(review.finish_review(recovery["assignment"]))
    assert not interrupted["progress"]["merge_ready"]
    assert interrupted["merge_input"] is None
    assert any("Interrupted coverage" in row.get("error", "") for row in interrupted["actions"])
    resumed = dispatch.operate(review.path)
    recovery = next(row for row in resumed["actions"] if row.get("role") == "category-reviewer")
    assert recovery["action"] == "reconcile-native"
    review.jobs[recovery["assignment"]] = recovery
    result = review.finish_assessment(review.finish_review(recovery["assignment"]))
    result = review.finish_merge(result)
    assert next(row for row in result["actions"] if row["action"] == "finalize")["outcome"] == "complete"
    assert len(review_run.load(review.manifest["run_log"])["assignments"]) == (9 if other_gap else 7)


@pytest.mark.parametrize("order", [
    ("security-initial", "correctness-initial"), ("correctness-initial", "security-initial"),
])
def test_arrival_orders_preserve_accepted_and_rejected_judgments_through_finalization(review, order):
    expected = []
    for key in order:
        candidate = {"key": key + "-claim", "origin": "specialist"}
        valid = key == "security-initial"
        assessment = {
            "key": candidate["key"], "validation": "valid" if valid else "invalid",
            "severity": "High" if valid else "Low", "material": valid,
            "disposition": "open" if valid else "refuted", "confidence": "High",
            "reachability": "Normal caller", "priority": "Before merge" if valid else "No action",
            "priority_level": "P1" if valid else "P3", "report_action": "Act" if valid else "None",
            "reason": "Retain the original evidence-backed fixture judgment", "evidence": ["app.txt:1"],
            "title": "Preserve the expected value", "summary": "The caller receives the wrong value.",
            "next_step": "Return the expected value.", "basis": "inferred", "introduced": True,
            "done_when": "Exercise the normal caller.", "locations": ["app.txt:1"],
            "sensitive": False, "public": None, "related_keys": [],
            "extra_evidence": {"original": "Unrecognized fields must survive"},
        }
        expected.append(assessment)
        job = review.finish_review(key, candidate=candidate)
        result = review.finish_assessment(job, assessments=[assessment])
    result = review.finish_merge(result)
    final = next(row for row in result["actions"] if row["action"] == "finalize")
    assert final["outcome"] == "complete", result
    handback = review_setup.read(final["handback"])
    assert handback["ids"] == {"security-initial-claim": "SEC1"}
    for original in expected:
        actual = next(row for row in handback["assessments"] if row["key"] == original["key"])
        assert {key: actual[key] for key in original} == original
    log = review.manifest["run_log"]
    before = Path(log).read_bytes()
    resumed = dispatch.operate(review.path)
    assert Path(log).read_bytes() == before
    assert next(row for row in resumed["actions"] if row["action"] == "finalize") == final
    review_run.record(log, {"id": "posting-skipped", "type": "posting", "data": {
        "outcome": "skipped", "receipt_file": None, "source": "No publication in offline fixture"}})
    review_run.finalize(log, "closed", "complete")
    assert review_run.finalized_evidence(log)["complete"]
    assert dispatch.operate(review.path)["status"] == "closed"


@pytest.mark.parametrize("partial_retry", [False, True])
def test_successful_startup_retry_can_finalize_without_erasing_the_failed_attempt(review, partial_retry):
    review.finish_assessment(review.finish_review("security-initial"))
    review.register("correctness-initial")
    review.terminal("correctness-initial", status="failed", failure="startup", started=False)
    assignment = "correctness-retry"
    filename = str(review.private / "correctness-retry.json")
    packet = review_assignments.derive_packet(review.plan, "correctness", assignment, filename)
    packet_path = review.private / "correctness-retry-packet.json"
    review_setup.retain(packet_path, packet)
    review_run.record(review.manifest["run_log"], {"id": "reserve-retry", "type": "reserve", "data": {
        "assignment": assignment, "category": "correctness", "role": "category-reviewer",
        "result_file": filename, "retry_of": "correctness-initial", "required": True}})
    review.jobs[assignment] = {"packet": str(packet_path), "result_file": filename}
    result = review.finish_assessment(
        review.finish_review(assignment, partial=partial_retry),
        coverage="incomplete" if partial_retry else "complete", gaps=GAPS if partial_retry else [])
    if partial_retry:
        recovery = next(row for row in result["actions"] if row.get("role") == "category-reviewer")
        result = review.finish_assessment(review.finish_review(recovery["assignment"]))
    assert result["progress"]["coverage_complete"]
    result = review.finish_merge(result)
    final = next(row for row in result["actions"] if row["action"] == "finalize")
    assert final["outcome"] == "complete", result
    state = review_run.load(review.manifest["run_log"])
    assert state["assignments"]["correctness-initial"]["status"] == "failed"
    assert state["assignments"]["correctness-initial"]["result"]["outcome"] == "failed"
    handback = review_setup.read(final["handback"])
    assert len(handback["attempts"]) == (4 if partial_retry else 3)
    before = Path(review.manifest["run_log"]).read_bytes()
    resumed = dispatch.operate(review.path)
    assert next(row for row in resumed["actions"] if row["action"] == "finalize") == final
    assert Path(review.manifest["run_log"]).read_bytes() == before


def test_source_drift_prevents_complete_finalization_without_restarting_review(review):
    for key in ("security-initial", "correctness-initial"):
        result = review.finish_assessment(review.finish_review(key))
    (Path(review.plan["request"]["root"]) / "app.txt").write_text("unreviewed concurrent change\n")
    result = review.finish_merge(result)
    final = next(row for row in result["actions"] if row["action"] == "finalize")
    assert final["outcome"] == "incomplete"
    assert review_setup.read(final["checks"])["source"]["source_integrity"] == "unavailable-or-changed"
    assert len(review_run.load(review.manifest["run_log"])["assignments"]) == 5


def test_resume_between_merge_collection_and_verification_reuses_original_work(review, monkeypatch):
    for key in ("security-initial", "correctness-initial"):
        result = review.finish_assessment(review.finish_review(key))
    original = review_run.record

    def interrupted(log, event, **kwargs):
        if event["type"] == "verification":
            raise OSError("fixture interruption before final verification")
        return original(log, event, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(review_run, "record", interrupted)
        interrupted_result = review.finish_merge(result, fence=True)
    assert any("interruption" in row.get("error", "") for row in interrupted_result["actions"])
    before = review_run.load(review.manifest["run_log"])
    assert len(before["assignments"]) == 5
    defaults = review_options.plugin_config.defaults
    monkeypatch.setattr(review_options.plugin_config, "defaults",
                        lambda: {**defaults(), "review-report-json-recovery": False})
    recovered = dispatch.operate(review.path)
    assert [row["action"] for row in recovered["actions"]] == ["finalize"]
    assert recovered["actions"][0]["outcome"] == "complete"
    assert review_run.load(review.manifest["run_log"])["assignments"] == before["assignments"]


@pytest.mark.parametrize("role", ["report-adjudicator", "merge-adjudicator"])
@pytest.mark.parametrize("status", ["failed", "cancelled"])
def test_native_assessment_failures_remain_incomplete_without_automatic_replacement(review, role, status):
    job = review.finish_review("security-initial")
    if role == "merge-adjudicator":
        review.finish_assessment(job)
        result = review.finish_assessment(review.finish_review("correctness-initial"))
        job = next(row for row in result["actions"] if row.get("role") == role)
    review.register(job["assignment"])
    failed = review.terminal(job["assignment"], status=status,
                            failure="runtime" if status == "failed" else None, started=True)
    assert any(row["action"] == "recover-report" and row["assignment"] == job["assignment"]
               for row in failed["actions"])
    before = Path(review.manifest["run_log"]).read_bytes()
    resumed = dispatch.operate(review.path)
    assert not any(row["action"] in ("launch-native", "finalize") for row in resumed["actions"])
    assert any(row["assignment"] == job["assignment"] and row["status"] == status
               for row in resumed["failures"])
    assert Path(review.manifest["run_log"]).read_bytes() == before


def test_pending_claim_gets_one_independent_validator_and_can_finish_without_rediscovery(review):
    job = review.finish_review("security-initial", candidate={"key": "unsettled"})
    result = review.finish_assessment(job, assessments=[
        {"key": "unsettled", "validation": "pending", "evidence": ["Missing decisive source"]}])
    validator = next(row for row in result["actions"] if row.get("role") == "finding-validator")
    assert validator["selection_role"] == "validator"
    assert not result["progress"]["merge_ready"]
    assert len(review_run.load(review.manifest["run_log"])["assignments"]) == 4
    review.register(validator["assignment"])
    review.write(validator["assignment"], {
        "coverage": "complete", "evidence": ["Independent decisive source"],
        "decisions": [decision({"key": "unsettled", "validation": "invalid"})]})
    result = review.terminal(validator["assignment"])
    report = review_setup.read(result["adjudication"])["reports"][0]
    assert report["assessments"][0]["validation"] == "invalid"
    assert report["claim_validation"]["assessment"]["assessments"][0]["validation"] == "pending"
    result = review.finish_assessment(review.finish_review("correctness-initial"))
    assert result["progress"]["merge_ready"], result
    result = review.finish_merge(result)
    assert next(row for row in result["actions"] if row["action"] == "finalize")["outcome"] == "complete"
    assert len([row for row in review_run.load(review.manifest["run_log"])["assignments"].values()
                if row["role"] == "category-reviewer"]) == 2


def test_syntax_recovery_toggle_reevaluates_unprocessed_output_and_preserves_receipts(review, monkeypatch):
    original_defaults = review_options.plugin_config.defaults
    enabled = False

    def defaults():
        return {**original_defaults(), "review-report-json-recovery": enabled}

    monkeypatch.setattr(review_options.plugin_config, "defaults", defaults)
    review.register("security-initial")
    review.write("security-initial", review.report("security-initial"), fence=True)
    rejected = review.terminal("security-initial")
    assert any(row["action"] == "recover-report" for row in rejected["actions"])
    enabled = True
    recovered = dispatch.operate(review.path)
    assert any(row["action"] == "launch-native" for row in recovered["actions"])
    before = Path(review.manifest["run_log"]).read_bytes()
    enabled = False
    resumed = dispatch.operate(review.path)
    assert not any(row["action"] == "recover-report" for row in resumed["actions"])
    assert Path(review.manifest["run_log"]).read_bytes() == before


def test_missing_candidate_assessment_retains_original_and_requires_evidence_recovery(review):
    job = review.finish_review("security-initial", candidate={"key": "credible-issue", "summary": "Retain me"})
    review.register(job["assignment"])
    review.write(job["assignment"], {"coverage": "complete", "evidence": ["fixture"], "decisions": []})
    result = review.terminal(job["assignment"])
    assert any("omits or adds" in row.get("error", "") for row in result["actions"])
    assert review_setup.read(result["adjudication"])["reports"] == []
    assert review_setup.read(result["handoff"])["attempts"][0]["result"]["candidates"][0]["key"] == "credible-issue"


def test_posting_ineligibility_can_be_recorded_without_blocking_merge(source):
    review = Fixture(source, ["--post-comments"])
    for key in ("security-initial", "correctness-initial"):
        result = review.finish_assessment(review.finish_review(key))
    assert any(row["action"] == "posting-context" for row in result["actions"])
    result = dispatch.operate(review.path, posting={"skip": "Offline eligibility fixture is not a PR"})
    assert any(row["action"] == "launch-native" for row in result["actions"])
    assert review_setup.read(result["merge_input"])["posting"] is None
    assert dispatch.operate(review.path)["merge_input"] == result["merge_input"]


@pytest.mark.parametrize("feature", ["review-dispatch", "review-run-log", "review-incremental-adjudication"])
def test_opt_outs_preserve_work_and_use_existing_protocols(source, monkeypatch, feature):
    defaults = review_options.plugin_config.defaults

    def disabled():
        return {**defaults(), feature: False}

    monkeypatch.setattr(review_options.plugin_config, "defaults", disabled)
    review = Fixture(source)
    result = dispatch.operate(review.path)
    assert result["enabled"] is False
    assert result["actions"] == []
    assert not (review.private / "dispatch").exists()


def test_archive_failure_does_not_stop_assessment_preparation(review, monkeypatch):
    def unavailable(*args, **kwargs):
        raise OSError("fixture archive failure")

    with monkeypatch.context() as patch:
        patch.setattr(dispatch.review_records, "record", unavailable)
        job = review.finish_review("security-initial")
        assert job["role"] == "report-adjudicator"
        result = dispatch.operate(review.path)
        assert any("archive failure" in row["archive_error"] for row in result["warnings"])
    recovered = dispatch.operate(review.path)
    assert not recovered["warnings"]
    archive = Path(review.manifest["records"]["directory"]) / "RUN.json"
    assert len(review_setup.read(archive)["reports"]) == 1
    original = archive.read_bytes()
    dispatch.operate(review.path)
    assert archive.read_bytes() == original


@pytest.mark.process
def test_cli_rejects_non_native_event_without_changing_lifecycle(review):
    before = Path(review.manifest["run_log"]).read_bytes()
    result = subprocess.run(
        [sys.executable, "-B", str(Path(dispatch.__file__)), review.path, "--event", "-"],
        input=json.dumps({"id": "not-native", "type": "close", "data": {"outcome": "complete"}}),
        capture_output=True, text=True)
    assert result.returncode == 2
    assert "native lifecycle event" in result.stderr
    assert Path(review.manifest["run_log"]).read_bytes() == before
