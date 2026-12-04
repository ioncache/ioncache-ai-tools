"""Verify code-owned assessment expansion and frozen legacy compatibility."""

import copy
import json
from pathlib import Path

import pytest

import review_assignments as records
import review_progress
import review_options
import review_assembly
from review_dispatch_self_check import Fixture, decision, legacy_review
from review_setup_self_check import source


@pytest.fixture
def assessment(source):
    review = Fixture(source)
    candidate = {
        "key": "original-key", "origin": "specialist", "title": "Original title",
        "summary": "Original detailed account " * 200, "locations": ["app.txt:1"],
        "next_step": "Correct the caller.", "done_when": "Exercise the normal caller.",
        "extension": {"evidence": ["Unknown candidate fields survive"]},
    }
    job = review.finish_review("security-initial", candidate=candidate)
    packet = records.read_json(job["packet"])
    attempt = records.read_json(next(path for path in packet["inputs"] if "/attempt-" in path))
    judgment = decision({
        "key": candidate["key"], "validation": "valid", "material": True, "priority_level": "P1",
        "report_action": "Act", "disposition": "open", "basis": "observed", "introduced": True,
        "sensitive": False, "reason_code": "supported", "reason": "The caller demonstrates the failure.",
    })
    return review, packet, attempt, {"coverage": "complete", "evidence": ["Original coverage assessed"],
                                     "decisions": [judgment]}


def test_decisions_preserve_candidate_payload_and_original_judgment(assessment):
    _, packet, attempt, draft = assessment
    before = copy.deepcopy((attempt, draft))
    bound = review_progress.bind_assessment(packet, attempt, draft, "independent-judge")
    candidate, result = attempt["result"]["candidates"][0], bound["assessments"][0]
    assert result["summary"] == candidate["summary"]
    assert result["extension"] == candidate["extension"]
    assert result["severity"] == draft["decisions"][0]["judgment"]["severity"]
    assert "summary" not in draft["decisions"][0]["changes"]
    assert bound["source_assessment"]["result_identity"] == records.digest(draft)
    assert (attempt, draft) == before


@pytest.mark.parametrize("empty", [False, True])
def test_assessment_inputs_must_deliver_the_bound_report(assessment, empty):
    review, packet, attempt, _ = assessment
    attempt = copy.deepcopy(attempt)
    if empty:
        attempt["result"]["candidates"] = []
        attempt["result"]["coverage"]["claim_sources"] = []
    other = copy.deepcopy(attempt["result"])
    other["limitations"].append("Evidence from a different report")
    path = review.private / "different-report.json"
    path.write_text(json.dumps(other))
    with pytest.raises(ValueError, match="original report"):
        records.assessment_packet(review.plan, "report-adjudicator", "direct-assessor",
                                  str(review.private / "direct-result.json"), [str(path)], attempt=attempt)
    path.write_text(json.dumps(attempt["result"]))
    bound = records.assessment_packet(review.plan, "report-adjudicator", "direct-assessor",
                                     str(review.private / "direct-result.json"), [str(path)], attempt=attempt)
    assert bound["report_input"]["result_identity"] == records.digest(attempt["result"])


def test_binding_rechecks_the_delivered_report_identity(assessment):
    _, packet, attempt, draft = assessment
    reference = packet["report_input"]
    path = Path(reference["path"])
    value = json.loads(path.read_text())
    report = value["result"] if reference["kind"] == "attempt" else value
    report["limitations"].append("Replaced after packet preparation")
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="original report"):
        review_progress.bind_assessment(packet, attempt, draft, "independent-judge")


@pytest.mark.parametrize("damage", ["missing-decision", "duplicate", "missing-judgment", "identity-change",
                                   "unknown-reason", "silent-payload", "new-candidate"])
def test_missing_or_conflicting_decisions_do_not_inherit_approval(assessment, damage):
    _, packet, attempt, draft = assessment
    if damage == "missing-decision":
        draft["decisions"] = []
    elif damage == "duplicate":
        draft["decisions"] *= 2
    elif damage == "missing-judgment":
        draft["decisions"][0]["judgment"].pop("severity")
    elif damage == "identity-change":
        draft["decisions"][0]["changes"]["key"] = "new-key"
    elif damage == "unknown-reason":
        draft["decisions"][0]["judgment"]["reason_code"] = "guess"
    elif damage == "silent-payload":
        draft["assessments"] = []
    else:
        draft["decisions"][0]["key"] = "new-key"
    original = copy.deepcopy(draft)
    with pytest.raises(ValueError):
        review_progress.bind_assessment(packet, attempt, draft, "independent-judge")
    assert draft == original


def test_partial_coverage_and_pending_claims_remain_separate(assessment):
    _, packet, attempt, draft = assessment
    draft["coverage"] = "incomplete"
    bound = review_progress.bind_assessment(packet, attempt, draft, "independent-judge")
    assert bound["assessments"][0]["validation"] == "valid"
    assert not review_progress.checked_assessment(bound, attempt)
    draft["coverage"] = "complete"
    draft["decisions"][0]["judgment"].update(validation="pending", report_action="None",
                                            reason_code="insufficient-evidence")
    bound = review_progress.bind_assessment(packet, attempt, draft, "independent-judge")
    assert bound["coverage"] == "complete"
    assert not review_progress.checked_assessment(bound, attempt)


def test_explicit_corrections_and_changed_merge_reason_preserve_originals(assessment):
    _, packet, attempt, draft = assessment
    draft["decisions"][0]["changes"] = {"title": "Corrected title"}
    bound = review_progress.bind_assessment(packet, attempt, draft, "independent-judge")
    assert bound["assessments"][0]["title"] == "Corrected title"
    assert attempt["result"]["candidates"][0]["title"] == "Original title"
    reference = {"attempt": attempt["id"], "key": "original-key"}
    manifest = records.seal({"workers": ["independent-judge"], "records": [
        {"ref": reference, "assessment": bound["assessments"][0]}]})
    judgment = {"schema": 1, "input_identity": manifest["identity"], "worker": "merge-judge",
                "outcome": "complete", "summary": "Changed severity only", "evidence": ["Original sources"],
                "decisions": [{"record": reference, "reason": "Changed severity",
                               "changes": {"severity": "High", "reason": "The caller has wider impact."}}]}
    with pytest.raises(ValueError, match="reason_code"):
        review_assembly.decisions_for(manifest, judgment)
    judgment["decisions"][0]["changes"]["reason_code"] = "supported"
    assert review_assembly.decisions_for(manifest, judgment)


def test_opt_out_and_frozen_phases_keep_original_assessment_format(source, monkeypatch):
    original = review_options.plugin_config.defaults
    with monkeypatch.context() as patch:
        patch.setattr(review_options.plugin_config, "defaults",
                      lambda: {**original(), "review-assessment-decisions": False})
        review = Fixture(source)
        job = review.finish_review("security-initial")
    packet = records.read_json(job["packet"])
    assert "decision_contract" not in packet
    resumed = records.prepare(review.plan["request"], review.plan)
    assert resumed["decision_contract"] == 0
    changed = copy.deepcopy(review.plan["request"])
    changed["review_options"]["configuration"]["assessment_decisions_enabled"] = True
    with pytest.raises(ValueError, match="requires a new phase"):
        records.prepare(changed, review.plan)
    result = review.finish_assessment(job)
    bound = records.read_json(result["adjudication"])["reports"][0]
    assert bound["assessments"] == []


@pytest.mark.parametrize("field", ["attempt", "packet_identity", "result_identity"])
@pytest.mark.parametrize("damage", ["missing", "changed"])
def test_legacy_assessments_require_the_original_report_identity(legacy_review, field, damage):
    job = legacy_review.finish_review("security-initial")
    packet = records.read_json(job["packet"])
    assert "assessment_binding" not in packet
    attempt = records.read_json(next(path for path in packet["inputs"] if "/attempt-" in path))
    draft = {
        **review_progress.assessment_binding(attempt), "worker": None,
        "coverage": "complete", "evidence": ["Legacy coverage assessed"], "assessments": [],
    }
    if damage == "missing":
        draft.pop(field)
    else:
        draft[field] = "different-report"
    before = copy.deepcopy(draft)
    with pytest.raises(ValueError, match="Assessment binding conflicts"):
        review_progress.bind_assessment(packet, attempt, draft, "independent-judge", legacy=True)
    assert draft == before


def test_modern_assessment_cannot_silently_downgrade_a_missing_binding(assessment):
    _, packet, attempt, draft = assessment
    packet = records.seal({
        key: value for key, value in packet.items() if key not in ("identity", "assessment_binding")})
    with pytest.raises(ValueError, match="Assessment binding changed"):
        review_progress.bind_assessment(packet, attempt, draft, "independent-judge")
