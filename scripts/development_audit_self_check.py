"""Check human audit output against replayed findings and isolated wiki files."""

import copy
from contextlib import nullcontext
import json
import os
from pathlib import Path
import re
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

import development_audit as audit
import development_audit_data as projection
import development_audit_render as rendering
import development_followups as followups
import development_manifest as plan
import review_loop_state


def reviewed_fixture(*, extra_review_fixes=False, category_format="token", retry_failed_fix=False):
    ledger = {"schema": 1, "run_id": "a" * 32, "root": "/private/fixture",
              "objective": "Fixture", "scope": "Fixture", "base": "b" * 40,
              "limits": {"outer": 3 if extra_review_fixes else 2, "inner": 2}, "initial": "before",
              "snapshots": {"before": {}, "after": {}}, "events": []}
    snapshot = "before"

    def event(kind, **data):
        value = {"type": kind, "sequence": len(ledger["events"]) + 1, "snapshot": snapshot,
                 "actor": "PRIVATE-ACTOR", "reason": "PRIVATE-REASON", "time": "2026-11-24T12:00:00Z"}
        ledger["events"].append(value | data)

    def finding(number, category="documentation", severity="Low"):
        event("finding", key=f"PRIVATE-KEY-{number}", summary="PRIVATE-SUMMARY",
              severity=severity, locations=["/private/fixture/source.py:9"],
              evidence=[category_evidence(category)])

    def category_evidence(category):
        if category_format == "json":
            return json.dumps({"review_type": category, "details": "PRIVATE-EVIDENCE"})
        if category_format == "missing":
            return "PRIVATE-EVIDENCE"
        return f"review_type={category} PRIVATE-EVIDENCE"

    def decision(number, disposition, validation="valid", severity="Low"):
        event("decision", id=f"F{number:03}", validation=validation, disposition=disposition,
              severity=severity, evidence=["PRIVATE-DECISION"])

    passes = [{"name": name if category_format == "token" else f"Full {name} assessment",
               "worker": "unobserved", "result": "complete",
               "evidence": "PRIVATE-PASS" if category_format == "token" else category_evidence(name)}
              for name in ("correctness", "documentation")]
    checks = [{"name": "PRIVATE-CHECK", "result": "passed", "evidence": "PRIVATE-CHECK-EVIDENCE"}]
    event("start_review")
    for number in range(1, 7):
        finding(number, "correctness" if number == 2 else "documentation",
                "Medium" if number == 1 else "Low")
    event("review_done", passes=passes, checks=checks)
    for number, disposition, validation in (
            (1, "open", "valid"), (2, "out_of_scope", "valid"), (3, "ignored", "valid"),
            (4, "ignored", "invalid"), (5, "open", "valid"), (6, "ignored", "invalid")):
        decision(number, disposition, validation, "Medium" if number == 1 else "Low")
    event("start_fix", findings=["F001", "F005"], files=["source.py"])
    snapshot = "after"
    event("fix_done", results={name: {"result": "failed" if retry_failed_fix and name == "F001" else "applied",
                                    "evidence": "PRIVATE-FIX"}
                              for name in ("F001", "F005")}, checks=checks)
    event("fixes_reviewed", passes=passes)
    decision(1, "fix_failed" if retry_failed_fix else "fixed", severity="Medium")
    decision(5, "fixed")
    finding(7, "project:autonomous-continuation")
    decision(7, "ignored")
    event("advance")
    if retry_failed_fix:
        event("start_fix", findings=["F001"], files=["source.py"])
        event("fix_done", results={"F001": {"result": "applied", "evidence": "PRIVATE-FIX"}}, checks=checks)
        event("fixes_reviewed", passes=passes)
        decision(1, "fixed", severity="Medium")
        event("advance")
    event("start_review")
    event("review_done", passes=passes, checks=checks)
    finding(8)
    decision(8, "ignored", "invalid")
    if extra_review_fixes:
        finding(9)
        decision(9, "open")
        event("start_fix", findings=["F009"], files=["source.py"])
        event("fix_done", results={"F009": {"result": "applied", "evidence": "PRIVATE-FIX"}}, checks=checks)
        event("fixes_reviewed", passes=passes)
        finding(10)
        decision(10, "ignored")
        decision(9, "fixed")
        event("advance")
        event("start_review")
        event("review_done", passes=passes, checks=checks)
    event("advance")
    state = review_loop_state.replay(ledger)
    assert state["outcome"] == "completed_with_exceptions"
    phases, event_pass = projection.review_passes(ledger, state)
    record = {"id": ledger["run_id"], "available": True, "passes": phases,
              "findings": projection.review_findings(state, event_pass)}
    public = {
        "summary": "The change shipped with bounded, recorded exceptions.",
        "method": "Independent category reviews and adjudication.",
        "verification": [{"check": "Targeted tests", "result": "Passed", "runner": "implementer"},
                         {"check": "Manual check", "result": "Passed",
                          "runner": "run by hand after the run stopped"}],
        "not_verified": "Live host behavior.",
        "planning": {"model": "planning-model", "effort": "session default", "human_approved": True},
        "issues": ["https://github.com/fixture/project/issues/61"],
        "findings": [{
            "review": record["id"], "id": item["id"], "summary": f"Public report for {item['id']}.",
            "rationale": "Public explanation.", "key": f"documentation-pr-links-{number}",
            "locations": [f"source.py:{line}" for line in range(1, 6)],
            "decisions": [{"sequence": entry["sequence"],
                           "reason": ("Links were broken. Further detail." if index == 0
                                      else "The links now resolve. Checked all consumers.")}
                          for index, entry in enumerate(item["decisions"])],
            "tracking_issues": ["https://github.com/fixture/project/issues/71"] if number == 2 else [],
        } for number, item in enumerate(record["findings"], 1)],
        "regressions": [], "limitations": ["Offline fixture only."],
    }
    audit.public_narrative(public, [record])
    projection.add_public_findings([record], public)
    return {
        "schema": 2, "run": "c" * 32, "assignment": "A0010", "stage": "audit-final",
        "code_commit": "d" * 40, "reviews": [record], "public": public,
        "verification_backing": [True, False],
        "models": [{"role": "reviewer", "selected_model": "requested-review",
                    "selected_effort": "high", "actual_model": "actual-private-model"}],
        "requested_models": {
            "implement": [{"model": "implementation-model", "effort": "high"}],
            "fixer": [{"model": "implementation-model", "effort": "high"}],
            "prepare": [{"model": "setup-model", "effort": "medium"}],
        },
        "models_unavailable": False, "limitations": [],
        "publication": {"title": "Incremental delivery planning for autonomous development",
                        "pr_url": "https://github.com/fixture/project/pull/69",
                        "head": "d" * 40, "date": "2026-11-24"},
        "history": [{"id": "A0001", "role": "prepare", "attempt": 1, "outcome": "complete"},
                    {"id": "A0010", "role": "audit-final", "attempt": 1, "outcome": "reserved"}],
    }


class AuditFormatTests(unittest.TestCase):
    def setUp(self):
        self.bundle = reviewed_fixture()

    def test_outcome_counts_order_statuses_and_separators(self):
        report = audit.render(self.bundle).decode()
        self.assertNotRegex(report, r"(?m)^# ")
        self.assertTrue(report.startswith("Pull request: [#69](https://github.com/fixture/project/pull/69)"))
        self.assertIn("Issue: [#61]", report)
        self.assertIn("Published 2026-11-24 as a final audit", report)
        for label, count in (("Fixed", 2), ("Real but not fixed here", 1),
                             ("Accurate with no change needed", 2), ("Rejected", 3)):
            self.assertIn(f"| {label} | {count} |", report)
        self.assertIn("| **Total** | **8** |", report)
        headings = re.findall(r"(?m)^## (.+)", report)
        self.assertEqual(headings, ["Outcome", "How it was reviewed", "What was verified", "Known gaps",
                                    "Fixed (2)", "Real problems not fixed in this PR (1)",
                                    "Accurate observations, no change needed (2)", "Rejected (3)",
                                    "Process record", "Identifiers"])
        fixed = report.split("## Fixed (2)")[1].split("## Real problems")[0]
        self.assertLess(fixed.index("Finding 1:"), fixed.index("Finding 5:"))
        self.assertEqual(fixed.count("\n---\n"), 1)
        self.assertNotIn("\n---\n", fixed.split("#### Finding")[0])
        self.assertIn("**Confirmed, fixed** &#183; medium impact", fixed)
        self.assertIn("Initial decision: Confirmed, to be fixed.", fixed)
        self.assertIn("Then: Confirmed, fixed.", fixed)
        self.assertIn("**Why it mattered:** Links were broken.", fixed)
        self.assertIn("**How it was fixed:** The links now resolve.", fixed)
        self.assertNotIn("**How it was fixed:** The links now resolve. Checked", fixed)
        self.assertIn("`source.py:4` and more", fixed)
        self.assertNotIn("`source.py:5`", fixed)
        self.assertIn("**Confirmed, outside this PR**", report)
        self.assertIn("tracked in [#71](https://github.com/fixture/project/issues/71)", report)
        self.assertIn("**Confirmed, no change needed**", report)
        rejected = report.split("## Rejected (3)")[1].split("## Process record")[0]
        self.assertIn("<details><summary>Show all rejected findings</summary>", rejected)
        self.assertEqual(rejected.count("**Rejected, not a defect**"), 3)
        self.assertEqual(rejected.count("\n---\n"), 2)
        self.assertNotIn("**Where:**", rejected)

    def test_passes_models_checks_and_identifier_boundary(self):
        report = audit.render(self.bundle).decode()
        for row in ("| First review | 2 recorded category passes | 6 findings assessed; 2 to fix |",
                    "| Fix cycle | Fixer assigned 2 corrections | 2 applied; 0 failed |",
                    "| Check of the fixes | 2 recorded category passes | 3 findings assessed; 0 to fix |",
                    "| Second review | 2 recorded category passes | 1 finding assessed; 0 to fix |"):
            self.assertIn(row, report)
        self.assertIn("| Planning and design | Prepare in the launching session, before the run; human approval recorded | planning-model | session default |", report)
        self.assertIn("| Implementation and fixes | Implementer, Fixer | implementation-model | high |", report)
        self.assertIn("| Setup and delivery | Worktree and branch setup (prepare) | setup-model | medium |", report)
        self.assertIn("| Review and judgment | Category reviewers | requested-review | high |", report)
        self.assertNotIn("actual-private-model", report)
        self.assertIn("Setup and delivery roles make no design decisions", report)
        self.assertIn("requested models, not observed identities", report)
        self.assertIn("| Fix cycle recorded checks | 1 passed (fixer) |", report)
        self.assertIn("| Targeted tests | Passed (implementer) |", report)
        self.assertIn("run by hand after the run stopped", report)
        self.assertIn("Not verified: Live host behavior.", report)
        above, identifiers = report.split("## Identifiers")
        self.assertNotRegex(above, r"[a-f0-9]{32,}")
        for value in (self.bundle["run"], self.bundle["code_commit"], self.bundle["reviews"][0]["id"]):
            self.assertIn(value, identifiers)
        self.assertIn(plan.digest(plan.encode(self.bundle)), identifiers)
        self.assertNotIn("PRIVATE-", json.dumps(self.bundle))

    def test_structured_details_include_rejected_and_no_action_findings(self):
        for item in self.bundle["reviews"][0]["findings"]:
            with self.subTest(finding=item["id"]):
                self.assertTrue(item["reason"])
                self.assertEqual(len(item["locations"]), 5)
                expected = {"F002": "correctness", "F007": "project:autonomous-continuation"}
                self.assertEqual(item["category"], [expected.get(item["id"], "documentation")])
                self.assertTrue(item["pass"])
                self.assertTrue(item["details_available"])
                self.assertEqual(len(item["decisions"]), len(item["observations"]) + (item["id"] in {"F001", "F005"}))
        items = self.bundle["reviews"][0]["findings"]
        self.assertEqual(items[6]["pass"], "Check of the fixes")
        self.assertEqual(items[7]["pass"], "Second review")

    def test_json_category_evidence_survives_ledger_projection_and_missing_evidence_stays_unknown(self):
        for encoding in ("json", "missing"):
            with self.subTest(encoding=encoding):
                bundle = reviewed_fixture(category_format=encoding)
                record = bundle["reviews"][0]
                for item in record["findings"]:
                    category = {"F002": "correctness", "F007": "project:autonomous-continuation"}.get(
                        item["id"], "documentation")
                    self.assertEqual(item["category"], [category] if encoding == "json" else [])
                for phase in record["passes"]:
                    expected = ["correctness", "documentation"] if phase["kind"] == "review" else []
                    self.assertEqual(phase["categories"], expected if encoding == "json" else [])
                report = audit.contents(bundle)
                exported = json.loads(report["audit.json"])
                self.assertEqual(exported["reviews"][0]["findings"], record["findings"])
                if encoding == "json":
                    self.assertIn("2 recorded category passes", report["AUDIT.md"].decode())
                    self.assertNotIn("Category unavailable", report["AUDIT.md"].decode())
                else:
                    self.assertIn("0 recorded category passes", report["AUDIT.md"].decode())
                    self.assertIn("Category unavailable", report["AUDIT.md"].decode())
                self.assertNotIn("PRIVATE-EVIDENCE", report["audit.json"].decode())

    def test_category_metadata_ignores_unrecognized_and_nested_values(self):
        categories = {"correctness", "integration"}
        for evidence in ('{"review_type":', '{"review_type":[]}', '{"review_type":null}',
                         '{"review_type":"unknown"}', '["integration"]',
                         '{"details":{"review_type":"integration"}}'):
            with self.subTest(evidence=evidence):
                self.assertEqual(projection.evidence_categories(evidence, categories), set())
        self.assertEqual(projection.evidence_categories(
            'review_type=correctness review_type=integration review_type=correctness', categories),
            {"correctness", "integration"})

    def test_category_tokens_do_not_credit_identifier_prefixes(self):
        categories = {"correctness", "integration"}
        for suffix in ("_extra", ".extra", "/extra", ",", '"'):
            with self.subTest(suffix=suffix):
                evidence = f"review_type=correctness{suffix} review_type=project:recovery{suffix}"
                self.assertEqual(projection.evidence_categories(evidence, categories), set())
        self.assertEqual(projection.evidence_categories(
            "review_type=correctness\nreview_type=project:recovery\t review_type=integration", categories),
            {"correctness", "project:recovery", "integration"})

    def test_partial_model_observations_keep_all_saved_requests(self):
        bundle = copy.deepcopy(self.bundle)
        bundle["requested_models"]["reviewer"] = [
            {"model": "requested-review", "effort": "high"},
            {"model": "retry-review", "effort": "medium"},
        ]
        report = audit.render(bundle).decode()
        self.assertEqual(report.count(
            "| Review and judgment | Category reviewers | requested-review | high |"), 1)
        self.assertIn("| Review and judgment | Category reviewers | retry-review | medium |", report)
        self.assertNotIn("actual-private-model", report)
        bundle["models"][0].update(selected_model=None, selected_effort=None)
        rows = rendering.model_rows(bundle)
        self.assertIn(["Review and judgment", "Category reviewers", "requested-review", "high"], rows)
        self.assertIn(["Review and judgment", "Category reviewers", "retry-review", "medium"], rows)

    def test_requested_models_use_scoped_saved_jobs_not_configuration_or_private_fields(self):
        state = {
            "history": [{"id": "A1", "pr": None}, {"id": "A2", "pr": "first"},
                        {"id": "A3", "pr": "other"}],
            "handoffs": {
                "B1": {"assignment": "A1", "spec": {"jobs": [
                    {"role": "preflight", "options": {}, "prompt": "PRIVATE-PROMPT"}]}},
                "B2": {"assignment": "A2", "spec": {"jobs": [
                    {"role": "reviewer", "options": {"model": "requested", "effort": "high"}},
                    {"role": "reviewer", "options": {"model": "requested", "effort": "high"}},
                    {"role": "validator", "options": {"effort": "medium"}},
                    {"role": "fixer"}]}},
                "B3": {"assignment": "A2", "spec": {"jobs": [
                    {"role": "reviewer", "options": {}}]}},
                "B4": {"assignment": "A3", "spec": {"jobs": [
                    {"role": "reviewer", "options": {"model": "PRIVATE-OTHER-PR"}}]}},
            },
        }
        expected = {"preflight": [{"model": None, "effort": None}],
                    "reviewer": [{"model": "requested", "effort": "high"}, {"model": None, "effort": None}],
                    "validator": [{"model": None, "effort": "medium"}]}
        self.assertEqual(projection.requested_models(state, "first"), expected)
        state.pop("handoffs")
        self.assertEqual(projection.requested_models(state, "first"), {})

    def test_impact_category_and_number_break_sorting_ties(self):
        items = rendering.findings(self.bundle)
        fixed = [item for item in items if item["id"] in ("F001", "F005")]
        fixed[1]["severity"] = "High"
        report = "\n".join(rendering.finding_sections(fixed, "fixture/project"))
        self.assertLess(report.index("Finding 5:"), report.index("Finding 1:"))
        fixed[0]["severity"] = fixed[1]["severity"] = "Low"
        fixed[0]["category"] = ["privacy"]
        fixed[1]["category"] = ["documentation"]
        report = "\n".join(rendering.finding_sections(fixed, "fixture/project"))
        self.assertLess(report.index("Finding 5:"), report.index("Finding 1:"))
        fixed[0]["category"] = ["documentation"]
        report = "\n".join(rendering.finding_sections(list(reversed(fixed)), "fixture/project"))
        self.assertLess(report.index("Finding 1:"), report.index("Finding 5:"))

    def test_later_fix_reviews_keep_distinct_pass_names(self):
        bundle = reviewed_fixture(extra_review_fixes=True)
        report = audit.render(bundle).decode()
        self.assertIn("| Fix cycle (review 2) |", report)
        self.assertIn("| Check of the fixes (review 2) |", report)
        self.assertIn("| Review pass 3 |", report)
        self.assertEqual(bundle["reviews"][0]["findings"][-1]["pass"], "Check of the fixes (review 2)")

    def test_failed_corrections_remain_to_fix_until_a_successful_retry(self):
        bundle = reviewed_fixture(retry_failed_fix=True)
        report = audit.render(bundle).decode()
        self.assertIn("| Fix cycle | Fixer assigned 2 corrections | 1 applied; 1 failed |", report)
        self.assertIn("| Check of the fixes | 2 recorded category passes | 3 findings assessed; 1 to fix |", report)
        self.assertIn("| Fix cycle 2 | Fixer assigned 1 correction | 1 applied; 0 failed |", report)
        self.assertIn("| Check of the fixes 2 | 2 recorded category passes | 1 finding assessed; 0 to fix |", report)

    def test_multiple_ledgers_have_distinct_display_numbers_and_regression_references(self):
        bundle = copy.deepcopy(self.bundle)
        second = copy.deepcopy(bundle["reviews"][0])
        second["id"] = "e" * 32
        second["findings"] = second["findings"][:1]
        bundle["reviews"].append(second)
        bundle["public"]["regressions"] = [{
            "cause": {"review": bundle["reviews"][0]["id"], "id": "F001"},
            "effect": {"review": second["id"], "id": "F001"},
            "basis": "observed", "evidence": "Public evidence",
        }]
        report = audit.render(bundle).decode()
        self.assertEqual(report.count("#### Finding 1:"), 1)
        self.assertEqual(report.count("#### Finding 9:"), 1)
        self.assertIn("Finding 1 to finding 9 (observed)", report)
        self.assertIn("| Review 2: First review |", report)
        self.assertIn(f"`{second['id']}` (findings 9)", report)

    def test_partial_passes_failed_checks_and_pending_decisions_remain_visible(self):
        bundle = copy.deepcopy(self.bundle)
        phases = bundle["reviews"][0]["passes"]
        phases[0].update(complete=False, settled=False)
        phases[1].update(complete=False, checks=["failed", "unavailable"])
        phases[2].update(settled=False, invalidated=True)
        bundle["reviews"][0]["findings"][0]["decisions"] = []
        bundle["reviews"][0]["findings"][0].update(validation="pending", disposition="open")
        report = audit.render(bundle).decode()
        self.assertIn("Review started; completion not recorded", report)
        self.assertIn("Incomplete; no fix result recorded", report)
        self.assertIn("adjudication completion not recorded; superseded after reconciliation", report)
        self.assertIn("| Fix cycle recorded checks | 1 failed, 1 unavailable (fixer) |", report)
        self.assertIn("No adjudication decision was recorded.", report)
        bundle["public"]["planning"] = {"model": None, "effort": None, "human_approved": False}
        bundle["models"] = []
        bundle["requested_models"]["fixer"].append({"model": "retry-model", "effort": "medium"})
        rows = rendering.model_rows(bundle)
        self.assertEqual(rows[0][-2:], ["Not recorded", "Not recorded"])
        self.assertIn(["Implementation and fixes", "Fixer", "retry-model", "medium"], rows)

    def test_legacy_narrative_keeps_public_rationale_without_copying_private_details(self):
        public = copy.deepcopy(self.bundle["public"])
        for item in public["findings"]:
            for key in ("key", "locations", "decisions", "tracking_issues"):
                del item[key]
        records = copy.deepcopy(self.bundle["reviews"])
        audit.public_narrative(public, records)
        projection.add_public_findings(records, public)
        report = audit.render({**self.bundle, "public": public, "reviews": records}).decode()
        self.assertIn("Legacy narrative lacks structured public finding details", report)
        self.assertIn("Public decision reason not supplied.", report)
        self.assertEqual(records[0]["findings"][3]["reason"], "Public explanation.")
        self.assertEqual(records[0]["findings"][3]["locations"], [])
        self.assertNotIn("PRIVATE-", report)

    def test_narrative_verification_must_agree_with_the_recorded_result(self):
        recorded = {"Targeted tests": ["passed", "failed"], "Manifest check": ["passed"]}
        records = self.bundle["reviews"]
        public = copy.deepcopy(self.bundle["public"])
        with self.assertRaises(plan.ManifestError) as caught:
            audit.public_narrative(public, records, recorded)
        message = str(caught.exception)
        for part in ("Targeted tests", "Passed", "failed", "export again"):
            self.assertIn(part, message)
        public["verification"][0]["result"] = "Failed (3 runs)"
        public["verification"][1]["check"] = "Manifest check"
        audit.public_narrative(public, records, recorded)
        self.assertEqual(audit.verification_backing(public, recorded), [True, True])
        bundle = {**self.bundle, "public": public, "verification_backing": [True, True]}
        report = audit.render(bundle).decode()
        self.assertIn("| Targeted tests | Failed (3 runs) (implementer) |", report)
        self.assertNotIn("not ledger-backed", report)

    def test_unmatched_or_unreadable_verification_is_not_rejected_and_is_labelled(self):
        recorded = {"Targeted tests": ["failed"]}
        public = copy.deepcopy(self.bundle["public"])
        public["verification"] = [
            {"check": "targeted tests", "result": "Passed", "runner": "implementer"},
            {"check": "Targeted tests extra", "result": "Passed", "runner": "implementer"},
            {"check": "Targeted tests", "result": "Mostly fine", "runner": "implementer"}]
        audit.public_narrative(public, self.bundle["reviews"], recorded)
        self.assertEqual(audit.verification_backing(public, recorded), [False, False, True])
        self.assertEqual(audit.verification_backing({"verification": "Legacy checks."}, recorded), [])
        report = audit.render({**self.bundle, "public": public,
                               "verification_backing": [False, False, True]}).decode()
        self.assertIn("| targeted tests | Passed (implementer), not ledger-backed |", report)
        self.assertIn("| Targeted tests | Mostly fine (implementer) |", report)

    def test_recorded_checks_combine_ledger_and_manifest_receipts_latest_last(self):
        state = {"prs": {"pr": {
            "accepted": {"head": "h"},
            "review": {"verification": {"task:T1": {"checks": [{"name": "Suite", "result": "passed"}]}},
                       "acceptance_checks": {"checks": [{"name": "Lint", "result": "passed"}]}},
            "delivery_verification": {"checks": {"pr:P1": {"checks": [{"name": "Suite", "result": "failed"}]}}}}}}
        manifest = audit.manifest_checks(state, "pr")
        self.assertEqual(manifest, {"Suite": ["passed", "failed"], "Lint": ["passed"]})
        merged = audit.merge_recorded({"Suite": ["unavailable"]}, manifest)
        self.assertEqual(merged["Suite"], ["unavailable", "passed", "failed"])
        self.assertEqual(audit.manifest_checks({"prs": {"pr": {}}}, "pr"), {})

    def test_receipts_of_a_superseded_review_do_not_decide_claims_without_acceptance(self):
        progress = {"accepted": None,
                    "review": {"verification": {"task:T1": {"checks": [{"name": "Unit", "result": "passed"}]}},
                               "acceptance_checks": {"checks": [{"name": "Lint", "result": "passed"}]}},
                    "delivery_verification": {"checks": {"pr:P1": {"checks": [{"name": "Unit", "result": "passed"}]}}}}
        state = {"prs": {"pr": progress}}
        self.assertEqual(audit.manifest_checks(state, "pr"), {})
        recorded = audit.merge_recorded(audit.ledger_results(
            [(audit.event_time("2026-01-02T00:00:00+00:00"), "Unit", "failed")]), audit.manifest_checks(state, "pr"))
        public = copy.deepcopy(self.bundle["public"])
        public["verification"][0].update(check="Unit", result="Failed")
        audit.public_narrative(public, self.bundle["reviews"], recorded)
        progress["accepted"] = {"head": "h"}
        self.assertEqual(audit.manifest_checks(state, "pr")["Unit"], ["passed", "passed"])

    def test_status_is_read_only_from_the_start_of_the_result(self):
        for text, expected in (("Failed (3 runs)", "failed"), ("  passed; offline", "passed"),
                               ("Unavailable", "unavailable"), ("3 failed assertions were expected", None),
                               ("Mostly fine, passed", None), ("", None)):
            with self.subTest(text=text):
                self.assertEqual(audit.claimed_status(text), expected)
        recorded = {"Suite": ["passed"]}
        public = copy.deepcopy(self.bundle["public"])
        public["verification"][0].update(check="Suite", result="3 failed assertions were expected")
        audit.public_narrative(public, self.bundle["reviews"], recorded)
        self.assertEqual(audit.verification_backing(public, recorded), [True, False])

    def test_implementation_receipts_are_oldest_and_reject_a_contradicting_claim(self):
        state = {"prs": {"pr": {"task_verification": {"T1": {"task:T1": {
            "snapshot": "s", "checks": [{"name": "Unit", "result": "passed"}]}}}}}}
        implementation = audit.implementation_checks(state, "pr")
        self.assertEqual(implementation, {"Unit": ["passed"]})
        self.assertEqual(audit.implementation_checks({"prs": {"pr": {}}}, "pr"), {})
        merged = audit.merge_recorded(implementation, {"Unit": ["failed"]})
        self.assertEqual(merged["Unit"], ["passed", "failed"])
        public = copy.deepcopy(self.bundle["public"])
        public["verification"][0].update(check="Unit", result="Failed")
        with self.assertRaises(plan.ManifestError):
            audit.public_narrative(public, self.bundle["reviews"], implementation)
        public["verification"][0]["result"] = "Passed"
        audit.public_narrative(public, self.bundle["reviews"], implementation)
        self.assertEqual(audit.verification_backing(public, implementation), [True, False])

    def test_ledger_results_follow_recorded_time_not_review_order(self):
        old, new = (audit.event_time("2026-01-01T00:00:00+00:00"),
                    audit.event_time("2026-01-02T00:00:00+00:00"))
        # The later retry is listed first, as when the older ledger has no assignment and sorts last.
        entries = [(new, "Suite", "passed"), (old, "Suite", "failed"), (old, "Lint", "passed")]
        self.assertEqual(audit.ledger_results(entries), {"Suite": ["failed", "passed"], "Lint": ["passed"]})
        public = copy.deepcopy(self.bundle["public"])
        public["verification"][0].update(check="Suite", result="Passed")
        audit.public_narrative(public, self.bundle["reviews"], audit.ledger_results(entries))
        public["verification"][0]["result"] = "Failed"
        with self.assertRaises(plan.ManifestError):
            audit.public_narrative(public, self.bundle["reviews"], audit.ledger_results(entries))

    def test_unreadable_event_times_sort_as_oldest_and_naive_times_are_utc(self):
        unreadable = audit.event_time("not a time")
        self.assertLess(unreadable, audit.event_time("2026-01-01T00:00:00+00:00"))
        self.assertEqual(audit.event_time(None), unreadable)
        self.assertEqual(audit.event_time("2026-01-01T00:00:00"), audit.event_time("2026-01-01T00:00:00+00:00"))
        entries = [(audit.event_time("2026-01-01T00:00:00+00:00"), "Suite", "passed"),
                   (unreadable, "Suite", "failed")]
        self.assertEqual(audit.ledger_results(entries)["Suite"], ["failed", "passed"])

    def test_bundle_without_backing_data_renders_no_ledger_labels(self):
        bundle = copy.deepcopy(self.bundle)
        del bundle["verification_backing"]
        report = audit.render(bundle).decode()
        self.assertIn("| Targeted tests | Passed (implementer) |", report)
        self.assertNotIn("not ledger-backed", report)

    def test_invalid_public_details_fail_before_output(self):
        public = self.bundle["public"]
        mutations = [
            ("missing decisions", lambda value: value["findings"][0]["decisions"].clear()),
            ("unknown decision", lambda value: value["findings"][0]["decisions"][0].update(sequence=999)),
            ("private path", lambda value: value["findings"][0].update(locations=["/private/run/source.py"])),
            ("traversal", lambda value: value["findings"][0].update(locations=["../private/source.py"])),
            ("Windows path", lambda value: value["findings"][0].update(locations=["C:\\private\\source.py:1"])),
            ("bad issue", lambda value: value["findings"][0].update(tracking_issues=["javascript:alert(1)"])),
            ("missing runner", lambda value: value["verification"][0].pop("runner")),
            ("implicit approval", lambda value: value["planning"].update(human_approved="yes")),
            ("empty title", lambda value: value["findings"][0].update(key="documentation-")),
        ]
        for label, mutate in mutations:
            with self.subTest(case=label):
                changed = copy.deepcopy(public)
                mutate(changed)
                with self.assertRaises(plan.ManifestError):
                    audit.public_narrative(changed, self.bundle["reviews"])

    def test_unresolved_and_missing_evidence_never_claim_fixed_or_clean(self):
        for validation, disposition, expected in (
                ("valid", "open", "Confirmed, to be fixed"),
                ("valid", "fix_applied", "Confirmed, fix awaiting verification"),
                ("valid", "fix_failed", "Confirmed, fix failed"),
                ("pending", "open", "Not yet assessed"),
                ("uncertain", "ignored", "Uncertain, needs assessment")):
            with self.subTest(state=(validation, disposition)):
                bundle = copy.deepcopy(self.bundle)
                bundle["reviews"][0]["findings"] = [bundle["reviews"][0]["findings"][0]]
                bundle["reviews"][0]["findings"][0].update(validation=validation, disposition=disposition)
                report = audit.render(bundle).decode()
                self.assertIn("| Fixed | 0 |", report)
                self.assertIn(f"**{expected}**", report)
                if validation != "valid":
                    self.assertIn("## Unresolved findings (1)", report)
                else:
                    self.assertIn("| Real but not fixed here | 1 |", report)
                    self.assertIn("| Accurate with no change needed | 0 |", report)
                    self.assertIn("## Real problems not fixed in this PR (1)", report)
                    unfixed = report.split("## Real problems not fixed in this PR (1)")[1].split(
                        "## Accurate observations, no change needed")[0]
                    self.assertIn("#### Finding 1:", unfixed)
        bundle = copy.deepcopy(self.bundle)
        bundle["reviews"] = [{"id": "e" * 32, "available": False}]
        bundle["models_unavailable"] = True
        bundle["public"].pop("planning")
        bundle["public"]["verification"] = "Legacy checks."
        bundle["publication"]["head"] = "f" * 40
        report = audit.render(bundle).decode()
        self.assertIn("| **Total** | **0** |", report)
        self.assertIn("their findings and counters were not reconstructed", report)
        self.assertIn("Some model records are unavailable", report)
        self.assertIn("approval not recorded", report)
        self.assertIn("runner not recorded", report)
        self.assertIn("Commit mismatch:", report)

    def test_incomplete_review_does_not_present_private_fixes_as_published(self):
        bundle = copy.deepcopy(self.bundle)
        bundle.update(stage="audit-incomplete", review_status="incomplete", snapshot="f" * 64,
                      comparison_base="b" * 40,
                      attempted_review={"code_commit": "e" * 40, "snapshot": "a" * 64,
                                        "matches_published": False})
        report = audit.render(bundle).decode()
        self.assertIn("as an incomplete audit", report)
        self.assertIn("Review acceptance was not obtained", report)
        self.assertIn("private, uncommitted changes", report)
        self.assertIn("does not establish accepted-final evidence or authorize readiness", report)
        self.assertIn("| Fixed in attempted review only | 2 |", report)
        self.assertIn("## Corrections recorded in attempted review (2)", report)
        self.assertIn("**Confirmed, fixed in attempted review only**", report)
        self.assertNotIn("**How it was fixed:**", report)
        above, identifiers = report.split("## Identifiers")
        self.assertNotRegex(above, r"[a-f0-9]{32,}")
        self.assertIn("- Audited published commit: `" + bundle["code_commit"], identifiers)
        self.assertIn("- Attempted-review local HEAD: `" + "e" * 40, identifiers)

    def test_text_cannot_create_headings_tables_or_html_and_regressions_use_display_numbers(self):
        bundle = copy.deepcopy(self.bundle)
        bundle["public"]["summary"] = "# Injected\n<script>alert(1)</script> | fake"
        bundle["public"]["regressions"] = [{
            "cause": {"review": bundle["reviews"][0]["id"], "id": "F001"},
            "effect": {"review": bundle["reviews"][0]["id"], "id": "F007"},
            "basis": "inferred", "evidence": "Public evidence",
        }]
        report = audit.render(bundle).decode()
        self.assertIn(r"\# Injected &lt;script&gt;alert(1)&lt;/script&gt; \| fake", report)
        self.assertIn("Finding 1 to finding 7 (inferred): Public evidence", report)
        self.assertNotRegex(report, r"(?m)^# ")
        self.assertEqual(rendering.code("source`name.py:1"), "`` source`name.py:1 ``")

    def test_narrative_tildes_cannot_consume_the_outcome_table(self):
        for summary, escaped in (("~~~", r"\~\~\~"), ("~~~~ python", r"\~\~\~\~ python"),
                                 ("~~~\nexample", r"\~\~\~ example")):
            with self.subTest(summary=summary):
                bundle = copy.deepcopy(self.bundle)
                bundle["public"]["summary"] = summary
                audit.public_narrative(bundle["public"], bundle["reviews"])
                report = audit.contents(bundle)["AUDIT.md"].decode()
                self.assertIn(f"## Outcome\n\n{escaped}\n\n| Result | Findings | Meaning |", report)
                self.assertNotRegex(report, r"(?m)^ {0,3}~{3,}")

    def test_human_page_name_encodes_fragments_and_preserves_literal_hyphens(self):
        state = {"manifest": {"repository": {"url": "https://github.com/fixture/project.git"}},
                 "prs": {"first": {"url": "https://github.com/fixture/project/pull/69"}}}
        result = audit.publication_links(state, {"pr": "first"}, self.bundle["publication"]["title"])
        self.assertEqual(result["page"], "Audit:-PR-#69,-incremental-delivery-planning-for-autonomous-development")
        self.assertEqual(result["url"], "https://github.com/fixture/project/wiki/Audit:-PR-%2369,-incremental-delivery-planning-for-autonomous-development")
        self.assertEqual(urlsplit(result["url"]).fragment, "")
        self.assertEqual(unquote(result["url"].rsplit("/", 1)[1]), result["page"])
        page = audit.page_name("69", "PR-safe: parser / names #2 (new) ?")
        self.assertIn("PR" + chr(0x2010) + "safe:", page)
        self.assertNotIn("/", page)
        self.assertLess(len(audit.page_name("69", "word " * 100).encode()), 240)
        with self.assertRaises(plan.ManifestError):
            audit.page_name("69", "///")

    def test_archive_metadata_does_not_project_private_goals_or_unvalidated_links(self):
        state = {"manifest": {"repository": {"url": "https://github.com/fixture/project.git"},
                              "prs": [{"goal": "PRIVATE-GOAL"}]},
                 "prs": {"first": {"url": "https://private.invalid/PRIVATE-URL"}}}
        metadata = audit.default_publication(state, {"pr": "first"})
        self.assertIsNone(metadata["pr_url"])
        self.assertNotIn("PRIVATE", json.dumps(metadata))
        bundle = {**self.bundle, "publication": metadata, "stage": "archive"}
        report = audit.render(bundle).decode()
        self.assertTrue(report.startswith("Pull request: Not recorded"))
        self.assertIn("as a historical export", report)
        self.assertIn("PR head at publication: Not observed", report)

    def test_new_link_block_roundtrips_and_replaces_legacy_links(self):
        publication = {"url": "https://github.com/fixture/project/wiki/Audit:-PR-%2369,-readable",
                       "data_url": "https://github.com/fixture/project/wiki/Audit:-PR-%2369,-readable.json",
                       "index_url": "https://github.com/fixture/project/wiki/Automated-Pull-Request-Audits"}
        legacy = {**publication, "url": "https://github.com/fixture/project/wiki/Audit-PR-69-old",
                  "data_url": "https://github.com/fixture/project/wiki/Audit-PR-69-old.json"}
        body = "Human notes\n\n## Checklist\n- [ ] Keep me\n"
        previous = audit.pr_body(body, legacy)
        current = audit.pr_body(previous, publication)
        self.assertNotIn("Audit-PR-69-old", current)
        self.assertEqual(audit.pr_body(current, publication), current)
        self.assertIn("Human notes", current)
        self.assertTrue(current.endswith("## Checklist\n- [ ] Keep me\n"))

    def test_wiki_replacement_refuses_partial_foreign_and_symlinked_pages_then_recovers(self):
        state = {"manifest": {"repository": {"url": "https://github.com/fixture/project.git"}},
                 "prs": {"first": {"url": "https://github.com/fixture/project/pull/69"}}}
        publication = audit.publication_links(state, {"pr": "first"}, self.bundle["publication"]["title"])
        publication.update(title=self.bundle["publication"]["title"], date="2026-11-24")
        files = audit.contents(self.bundle)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            report = root / (publication["page"] + ".md")
            data = root / (publication["page"] + ".json")
            report.write_bytes(files["AUDIT.md"])
            with self.assertRaisesRegex(plan.ManifestError, "matching report/data pair"):
                audit.wiki_files(root, publication, files)
            legacy = {"schema": 1, "stage": "audit-final", "run": "a" * 32}
            data.write_bytes(plan.encode(legacy))
            with self.assertRaisesRegex(plan.ManifestError, "ownership metadata"):
                audit.wiki_files(root, publication, files)
            self.assertEqual(data.read_bytes(), plan.encode(legacy))
            self.assertEqual(report.read_bytes(), files["AUDIT.md"])
            foreign = copy.deepcopy(self.bundle)
            foreign["publication"]["pr_url"] = "https://github.com/other/repository/pull/69"
            data.write_bytes(plan.encode(foreign))
            with self.assertRaisesRegex(plan.ManifestError, "another PR"):
                audit.wiki_files(root, publication, files)
            data.write_bytes(files["audit.json"])
            report.unlink()
            report.symlink_to(data)
            with self.assertRaises(ValueError):
                audit.wiki_files(root, publication, files)
            report.unlink()
            report.write_bytes(files["AUDIT.md"])
            expected = audit.wiki_files(root, publication, files)
            self.assertEqual(expected[report.name], files["AUDIT.md"])
            self.assertEqual(expected[data.name], files["audit.json"])

    def test_identical_republish_keeps_index_order_but_changed_bytes_move_row_to_top(self):
        state = {"manifest": {"repository": {"url": "https://github.com/fixture/project.git"}},
                 "prs": {"first": {"url": "https://github.com/fixture/project/pull/69"}}}
        publication = audit.publication_links(state, {"pr": "first"}, "Readable audit")
        publication.update(title="Readable audit", date="2026-11-24")
        files = audit.contents(self.bundle)
        other = "| 2026-11-24 | [#2 Other](https://github.com/fixture/project/pull/2) | Other audit |\n"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, data in audit.wiki_files(root, publication, files).items():
                (root / name).write_bytes(data)
            index = root / (audit.INDEX_PAGE + ".md")
            text = index.read_text().replace(audit.INDEX_SEPARATOR + "\n", audit.INDEX_SEPARATOR + "\n" + other)
            index.write_text(text)
            self.assertEqual(audit.wiki_files(root, publication, files)[index.name].decode(), text)
            changed = copy.deepcopy(self.bundle)
            changed["public"]["summary"] = "Updated audit."
            expected = audit.wiki_files(root, publication, audit.contents(changed))[index.name].decode()
            self.assertLess(expected.index("/pull/69)"), expected.index("/pull/2)"))
            self.assertEqual(expected.count("[#69 "), 1)

    def test_index_rejects_fenced_and_indented_tables_before_update_or_confirmation(self):
        publication = {**self.bundle["publication"], "url": "https://example.invalid/report",
                       "data_url": "https://example.invalid/data"}
        table = audit.index_entry(f"{audit.INDEX_HEADER}\n{audit.INDEX_SEPARATOR}\n", publication)
        prefixes = ("```\n", "~~~markdown\n", "   ````python\n",
                    "````\n```\n", "```\n~~~\n", "```\n```not-a-close\n",
                    "```\n    ```\n", "- Note\n2. continued\n\n  ```text\n",
                    "1. Note\n100. continued\n\n   ```text\n", "- Note\n-\n\n  ```text\n")
        for prefix in prefixes:
            with self.subTest(prefix=prefix):
                text = prefix + table + "````\n"
                for unchanged in (False, True):
                    with self.assertRaisesRegex(plan.ManifestError, "outside fenced code blocks"):
                        audit.index_entry(text, publication, unchanged=unchanged)
                with self.assertRaisesRegex(plan.ManifestError, "outside fenced code blocks"):
                    audit.published_index_matches(text.encode(), publication)
        for indent in (" ", "    ", "\t"):
            with self.subTest(indent=indent):
                text = "".join(indent + line for line in table.splitlines(keepends=True))
                with self.assertRaisesRegex(plan.ManifestError, "unindented"):
                    audit.index_entry(text, publication)

    def test_index_replaces_an_angle_wrapped_pr_destination_without_adding_a_row(self):
        publication = {**self.bundle["publication"], "url": "https://example.invalid/report",
                       "data_url": "https://example.invalid/data"}
        table = audit.index_entry(f"{audit.INDEX_HEADER}\n{audit.INDEX_SEPARATOR}\n", publication)
        alternate = table.replace(f"]({publication['pr_url']})", f"](<{publication['pr_url']}>)")
        self.assertFalse(audit.published_index_matches(alternate.encode(), publication))
        for unchanged in (False, True):
            with self.subTest(unchanged=unchanged):
                self.assertEqual(audit.index_entry(alternate, publication, unchanged=unchanged), table)
        self.assertTrue(audit.published_index_matches(table.encode(), publication))

    def test_index_rejects_duplicate_rows_with_equivalent_pr_destinations(self):
        publication = {**self.bundle["publication"], "url": "https://example.invalid/report",
                       "data_url": "https://example.invalid/data"}
        table = audit.index_entry(f"{audit.INDEX_HEADER}\n{audit.INDEX_SEPARATOR}\n", publication)
        row = table.splitlines(keepends=True)[-1]
        alternate = row.replace(f"]({publication['pr_url']})", f"](<{publication['pr_url']}>)")
        for rows in (row + alternate, alternate + row, alternate + alternate):
            with self.subTest(rows=rows):
                duplicate = table.removesuffix(row) + rows
                with self.assertRaisesRegex(plan.ManifestError, "consolidate this PR's row"):
                    audit.index_entry(duplicate, publication)
                with self.assertRaisesRegex(plan.ManifestError, "consolidate this PR's row"):
                    audit.published_index_matches(duplicate.encode(), publication)

    def test_index_preserves_closed_code_examples_when_updating_the_real_table(self):
        publication = {**self.bundle["publication"], "url": "https://example.invalid/report",
                       "data_url": "https://example.invalid/data"}
        empty = f"{audit.INDEX_HEADER}\n{audit.INDEX_SEPARATOR}\n"
        for opening, closing in (("```markdown", "```"), ("  ~~~~", "   ~~~~~\t"),
                                 ("```", "````")):
            with self.subTest(opening=opening):
                example = f"{opening}\n{empty}{closing}\n\nHuman notes\n\n"
                updated = audit.index_entry(example + empty, publication)
                self.assertEqual(updated, example + audit.index_entry(empty, publication))
                self.assertTrue(audit.published_index_matches(updated.encode(), publication))
        invalid_fence = "```not`a`fence\n\n"
        updated = audit.index_entry(invalid_fence + empty, publication)
        self.assertTrue(updated.startswith(invalid_fence))
        self.assertTrue(audit.published_index_matches(updated.encode(), publication))

    def test_index_preserves_container_examples_without_losing_top_level_fences(self):
        publication = {**self.bundle["publication"], "url": "https://example.invalid/report",
                       "data_url": "https://example.invalid/data"}
        empty = f"{audit.INDEX_HEADER}\n{audit.INDEX_SEPARATOR}\n"
        table = audit.index_entry(empty, publication)
        examples = (
            "- ```text\n  example\n  ```\n\n",
            "1. ```text\n   example\n   ```\n\n",
            "- Human example:\n\n  ```text\n  example\n\n",
            "- Outer:\n  - ```\n    nested example\n    ```\n\n",
            "- Note\ncontinued\n\n  ```text\n  example\n\n",
            "1. Note\ncontinued\n\n   ```text\n   example\n\n",
            "- Outer\n  - Note\ncontinued\n\n    ```text\n    example\n\n",
            "> - Note\ncontinued\n>\n>   ```text\n>   example\n>\n\n",
            "- Note\n2. continued\n\n  ```text\n  example\n\n```\n\n",
            "1. Note\n100. continued\n\n   ```text\n   example\n\n```\n\n",
            "1. Note\n-\n  ```text\n  example\n\n",
            "> ```\n> Quoted example\n> ```\n\n",
            "- ```\n  example\n<custom>\n```\n</custom>\n\n",
            "<!-- Archived fence:\n```\n-->\n\n",
            "<pre>\n```\n</pre>\n\n",
            "<style>\n```\n</style>\n\n",
            "<?example\n```\n?>\n\n",
            "<!EXAMPLE\n```\n>\n\n",
            "<![CDATA[\n```\n]]>\n\n",
            "<div>\n```\n</div>\n\n",
            '<custom-tag title="example">\n```\n</custom-tag>\n\n',
            "```\n<!-- Not an HTML block inside a fence\n```\n\n",
            "Heading\n===\n<custom>\n```\n</custom>\n\n",
            "Heading\n--\n<custom>\n```\n</custom>\n\n",
            "Heading\n-\n<custom>\n```\n</custom>\n\n",
            "Heading\n   --  \n<custom>\n```\n</custom>\n\n",
            "[example]: /reference\n<custom>\n```\n</custom>\n\n",
        )
        for example in examples:
            with self.subTest(example=example):
                updated = audit.index_entry(example + empty, publication)
                self.assertEqual(updated, example + table)
                self.assertTrue(audit.published_index_matches(updated.encode(), publication))
                for content in (example + "```\n" + table + "```\n",
                                example + "~~~\n" + table + "~~~\n"):
                    with self.assertRaisesRegex(plan.ManifestError, "outside fenced code blocks"):
                        audit.index_entry(content, publication)
                    with self.assertRaisesRegex(plan.ManifestError, "outside fenced code blocks"):
                        audit.published_index_matches(content.encode(), publication)

    def test_lazy_container_paragraphs_do_not_hide_a_top_level_fence(self):
        publication = {**self.bundle["publication"], "url": "https://example.invalid/report",
                       "data_url": "https://example.invalid/data"}
        table = audit.index_entry(f"{audit.INDEX_HEADER}\n{audit.INDEX_SEPARATOR}\n", publication)
        for paragraph in ("- Human note\n", "> Human note\n", "- Note\n\n  Continued note\n",
                          "- Note\ncontinued\n", "1. Note\ncontinued\n", "> Note\ncontinued\n",
                          "- Note\n--\n", "> Note\n===\n",
                          "A paragraph\n    Indented continuation\n", "[example]: invalid reference text\n",
                          "Human introduction\n[reference]: /reference\n"):
            for fence in ("```", "~~~"):
                with self.subTest(paragraph=paragraph, fence=fence):
                    content = paragraph + f"<custom>\n{fence}\n\n" + table + f"{fence}\n"
                    with self.assertRaisesRegex(plan.ManifestError, "outside fenced code blocks"):
                        audit.index_entry(content, publication)
                    with self.assertRaisesRegex(plan.ManifestError, "outside fenced code blocks"):
                        audit.published_index_matches(content.encode(), publication)


class AuditLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name).resolve()
        self.root = self.folder / "code"
        self.root.mkdir()
        self.store = self.folder / "run"
        (self.store / "reports").mkdir(parents=True)
        self.wiki_remote = self.folder / "wiki.git"
        self.code_remote = self.folder / "code.git"
        self.enterContext(patch.dict(os.environ, {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"url.file://{self.wiki_remote}.insteadOf",
            "GIT_CONFIG_VALUE_0": "https://github.com/fixture/project.wiki.git",
        }))
        self.git("init", "-q", "-b", "fixture-feature")
        self.git("config", "user.name", "Audit fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        (self.root / "app.txt").write_text("Published implementation\n")
        self.git("add", "app.txt")
        self.git("commit", "-qm", "Verified implementation")
        self.git("init", "--bare", "-q", str(self.code_remote))
        self.git("push", str(self.code_remote), "HEAD:refs/heads/fixture-feature")
        self.git("init", "--bare", "-q", "-b", "docs", str(self.wiki_remote))
        self.wiki = self.folder / "wiki"
        self.wiki.mkdir()
        self.git("init", "-q", "-b", "docs", root=self.wiki)
        self.git("config", "user.name", "Wiki fixture", root=self.wiki)
        self.git("config", "user.email", "fixture@example.invalid", root=self.wiki)
        self.git("config", "commit.gpgsign", "false", root=self.wiki)
        (self.wiki / "Home.md").write_text("Keep human wiki notes.\n")
        (self.wiki / "Other.md").write_text("Other page.\n")
        self.git("add", ".", root=self.wiki)
        self.git("commit", "-qm", "Existing wiki", root=self.wiki)
        self.git("push", str(self.wiki_remote), "HEAD:refs/heads/docs", root=self.wiki)
        snapshot = audit.review.fingerprint(None, self.root)["manifest"]
        self.assignment = {
            "id": "A0001", "role": "audit-initial", "pr": "first", "root": str(self.root),
            "before": snapshot, "task": None, "attempt": 1, "outcome": None, "worker": "fixture",
        }
        self.state = {
            "lifecycle": 2, "id": "c" * 32, "root": str(self.root), "store": str(self.store),
            "approval": "approved-fixture", "outcome": "running", "active": self.assignment,
            "manifest": {
                "repository": {"url": "https://github.com/fixture/project.git"},
                "prs": [{"id": "first", "branch": "fixture-feature"}],
                "artifacts": [], "limits": {"assignments": 10},
                "permissions": {"publish_audit": True, "push": True, "create_pr": True},
            },
            "history": [self.assignment],
            "prs": {"first": {"accepted": None, "review": None,
                              "url": "https://github.com/fixture/project/pull/69",
                              "published": {"commit": snapshot["head"], "snapshot": snapshot,
                                            "base": snapshot["head"],
                                            "url": "https://github.com/fixture/project/pull/69"}}},
        }
        self.public = {"summary": "Published implementation; review status is recorded separately.",
                       "method": "No independent acceptance claimed.", "verification": "Implementation checks passed.",
                       "findings": [], "regressions": [], "limitations": ["Offline fixture."]}
        self.body = "Human description.\n\n## Known issues not fixed here\n\nKeep these findings.\n"
        self.updates = []
        self.lose_response = False
        self.enterContext(patch.object(audit, "api", self.api))

    def git(self, *args, root=None):
        return audit.command(["git", *args], cwd=root or self.root).decode().strip()

    def api(self, endpoint, *, data=None, method=None):
        self.assertEqual(endpoint, "repos/fixture/project/pulls/69")
        if data is not None:
            self.assertEqual((method, set(data)), ("PATCH", {"body"}))
            self.body = data["body"]
            self.updates.append(data)
            if self.lose_response:
                self.lose_response = False
                raise OSError("Lost response after update")
        return {
            "state": "open", "draft": True, "title": "Fixture draft", "body": self.body,
            "html_url": self.state["prs"]["first"]["url"],
            "head": {"sha": self.git("rev-parse", "refs/heads/fixture-feature", root=self.code_remote),
                     "ref": "fixture-feature", "repo": {"full_name": "fixture/project"}},
            "base": {"repo": {"full_name": "fixture/project"}},
        }

    def export(self):
        exported = audit.export(self.state, self.assignment, self.public)
        bundle = json.loads((Path(exported["directory"]) / "audit.json").read_bytes())
        return exported, bundle

    def test_initial_publication_precedes_review_without_establishing_acceptance(self):
        before = copy.deepcopy(self.state)
        snapshot = audit.review.fingerprint(None, self.root)
        exported, bundle = self.export()
        self.assertEqual(bundle["review_status"], "not_started")
        self.assertEqual(bundle["reviews"], [])
        self.assertNotIn("attempted_review", bundle)
        self.assertIn("Review has not started", audit.render(bundle).decode())
        receipt = audit.publish(self.state, self.assignment, exported["identity"])
        self.assertEqual(receipt["stage"], "audit-initial")
        self.assertEqual(audit.validate_receipt(self.state, self.assignment, receipt), receipt)
        self.assertEqual(self.state, before)
        self.assertEqual(audit.review.fingerprint(None, self.root), snapshot)
        self.assertIn("Keep these findings.", self.body)
        self.git("fetch", str(self.wiki_remote), "docs", root=self.wiki)
        self.assertEqual(self.git("show", "FETCH_HEAD:Other.md", root=self.wiki), "Other page.")
        self.assertTrue(self.git("show", "FETCH_HEAD:Home.md", root=self.wiki).startswith("Keep human wiki notes."))
        archived = audit.archive_bundle(self.state, "first", self.public)
        with patch.object(audit, "read_archive", return_value=(self.store, archived, audit.contents(archived))):
            with self.assertRaisesRegex(plan.ManifestError, "No accepted code commit"):
                audit.prepared_archive(self.state, "first", "unused-fixture-identity")

    def test_incomplete_publication_binds_published_code_and_recovers_lost_response(self):
        self.assignment["role"] = "audit-incomplete"
        (self.root / "app.txt").write_text("PRIVATE uncommitted attempted correction\n")
        self.assignment["before"] = audit.review.fingerprint(None, self.root)["manifest"]
        missing = self.store / "reviews" / audit.review.root_key(self.root) / ("a" * 32) / "REVIEW_LEDGER.json"
        prior = {**self.assignment, "id": "A0000", "role": "review", "outcome": "blocked",
                 "report": {"data": {"ledger": str(missing)}}}
        self.state["history"].insert(0, prior)
        before = copy.deepcopy(self.state)
        exported, bundle = self.export()
        published = self.state["prs"]["first"]["published"]
        self.assertEqual(bundle["review_status"], "incomplete")
        self.assertEqual(bundle["code_commit"], published["commit"])
        self.assertEqual(bundle["snapshot"], audit.identity(published["snapshot"]))
        self.assertEqual(bundle["attempted_review"]["snapshot"], audit.identity(self.assignment["before"]))
        self.assertFalse(bundle["attempted_review"]["matches_published"])
        self.assertFalse(bundle["reviews"][0]["available"])
        self.assertIn("Some review histories are unavailable", audit.render(bundle).decode())
        self.assertNotIn("PRIVATE", json.dumps(bundle))
        self.lose_response = True
        with self.assertRaisesRegex(OSError, "Lost response"):
            audit.publish(self.state, self.assignment, exported["identity"])
        head = self.git("rev-parse", "HEAD", root=self.wiki_remote)
        receipt = audit.publish(self.state, self.assignment, exported["identity"])
        self.assertEqual(receipt["stage"], "audit-incomplete")
        self.assertEqual(head, self.git("rev-parse", "HEAD", root=self.wiki_remote))
        self.assertEqual(len(self.updates), 1)
        self.assertEqual(audit.validate_receipt(self.state, self.assignment, receipt), receipt)
        self.assertEqual(self.state, before)
        self.assertEqual((self.root / "app.txt").read_text(), "PRIVATE uncommitted attempted correction\n")

    def test_incomplete_export_rejects_missing_or_foreign_publication_receipts(self):
        self.assignment["role"] = "audit-incomplete"
        original = self.state["prs"]["first"]["published"]
        for value in (None, {**original, "url": "https://github.com/fixture/project/pull/70"},
                      {**original, "commit": "f" * 40}):
            with self.subTest(published=value):
                self.state["prs"]["first"]["published"] = value
                with self.assertRaises(plan.ManifestError):
                    self.export()
        self.state["prs"]["first"]["published"] = original
        self.export()

    def test_late_delivery_failure_preserves_accepted_published_review(self):
        self.assignment["role"] = "audit-incomplete"
        progress = self.state["prs"]["first"]
        progress["accepted"] = copy.deepcopy(progress["published"]["snapshot"])
        progress["incomplete"] = {"role": "verify", "reason": "Final checks failed"}
        _, bundle = self.export()
        self.assertEqual(bundle["review_status"], "accepted")
        rendered = audit.render(bundle).decode()
        self.assertIn("Review acceptance was recorded for the audited snapshot", rendered)
        self.assertNotIn("Review acceptance was not obtained", rendered)
        self.assertIn("does not establish accepted-final evidence or authorize readiness", rendered)

    def test_model_table_includes_verification_and_refresh_without_inventing_observations(self):
        _, bundle = self.export()
        bundle["requested_models"] = {
            "verify": [{"model": "verification-choice", "effort": "high"}],
            "refresh": [{"model": "refresh-choice", "effort": None}]}
        rendered = audit.render(bundle).decode()
        self.assertIn("Published-head verification", rendered)
        self.assertIn("verification-choice", rendered)
        self.assertIn("Owned-child refresh", rendered)
        self.assertIn("refresh-choice", rendered)
        self.assertEqual(bundle["models"], [])
        del bundle["review_status"]
        rendered = audit.render(bundle).decode()
        self.assertNotIn("verification-choice", rendered)
        self.assertNotIn("refresh-choice", rendered)

    def test_final_export_requires_the_accepted_published_snapshot(self):
        self.assignment["role"] = "audit-final"
        progress = self.state["prs"]["first"]
        with self.assertRaisesRegex(plan.ManifestError, "accepted published snapshot"):
            self.export()
        (self.root / "app.txt").write_text("Private accepted corrections not published\n")
        progress["accepted"] = audit.review.fingerprint(None, self.root)["manifest"]
        with self.assertRaisesRegex(plan.ManifestError, "accepted published snapshot"):
            self.export()
        (self.root / "app.txt").write_text("Published implementation\n")
        progress["accepted"] = copy.deepcopy(progress["published"]["snapshot"])
        exported, bundle = self.export()
        self.assertEqual(bundle["review_status"], "accepted")
        receipt = audit.publish(self.state, self.assignment, exported["identity"])
        self.assertEqual(receipt["stage"], "audit-final")
        for stage in ("audit-initial", "audit-incomplete"):
            with self.subTest(stage=stage):
                with self.assertRaisesRegex(plan.ManifestError, "receipt does not match"):
                    audit.validate_receipt(self.state, self.assignment, {**receipt, "stage": stage})

    def test_incomplete_publication_preserves_exact_bytes_and_rejects_remote_head_drift(self):
        self.assignment["role"] = "audit-incomplete"
        exported, _ = self.export()
        report = Path(exported["directory"]) / "AUDIT.md"
        original = report.read_bytes()
        report.write_bytes(original + b"Unreviewed narrative\n")
        with self.assertRaisesRegex(plan.ManifestError, "Audit evidence changed"):
            audit.publish(self.state, self.assignment, exported["identity"])
        report.write_bytes(original)
        (self.root / "app.txt").write_text("Another published head\n")
        self.git("commit", "-qam", "Remote drift")
        self.git("push", str(self.code_remote), "HEAD:refs/heads/fixture-feature")
        with self.assertRaisesRegex(plan.ManifestError, "differs from the published code commit"):
            audit.publish(self.state, self.assignment, exported["identity"])
        self.assertEqual(self.updates, [])

    def test_live_cli_uses_stage_authority_and_keeps_audit_opt_out(self):
        import development_run as development
        from self_check_support import run_main

        public = self.store / "public.json"
        public.write_bytes(plan.encode(self.public))
        for name, value in (("locked", nullcontext()), ("load", self.state),
                            ("feature", SimpleNamespace()), ("check_worktree", self.root)):
            self.enterContext(patch.object(development, name, return_value=value))
        self.enterContext(patch.object(plan, "validate"))
        authority = self.enterContext(patch.object(development, "require_assignment_evidence", create=True))
        enabled = self.enterContext(patch.object(development, "audit_enabled", return_value=True))
        for role in ("audit-initial", "audit-incomplete"):
            self.assignment["role"] = role
            result = run_main(audit, ["export", self.store, "--public", public])
            self.assertEqual(result.returncode, 0, result.stderr)
            authority.assert_called_with(self.state, self.assignment)
        self.assignment["role"] = "audit-final"
        authority.side_effect = plan.ManifestError("Review acceptance revoked")
        result = run_main(audit, ["export", self.store, "--public", public])
        self.assertEqual(result.returncode, 2)
        self.assertIn("Review acceptance revoked", result.stderr)
        authority.reset_mock()
        enabled.return_value = False
        result = run_main(audit, ["export", self.store, "--public", public])
        self.assertEqual(result.returncode, 2)
        self.assertIn("disabled or not approved", result.stderr)
        authority.assert_not_called()

    def test_draft_status_and_accepted_publish_keep_follow_up_authority_separate(self):
        assignment = {"follow_ups": {"enabled": False, "reporting_enabled": True}}
        status = followups.instructions(assignment, "draft-status", "/executor")
        self.assertIn("Update only the existing draft description", status)
        self.assertIn("Do not change code, branches, publication heads, review acceptance or readiness", status)
        self.assertIn("Do not create follow-up issues", status)
        self.assertIn("Ticket failures are non-blocking", status)
        self.assertIn("FOLLOW_UPS.md", followups.instructions(assignment, "publish", "/executor"))
        self.assertEqual(followups.instructions(assignment, "audit-incomplete", "/executor"), "")


if __name__ == "__main__":
    unittest.main()
