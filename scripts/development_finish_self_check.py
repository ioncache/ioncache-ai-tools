"""Controlled-finish checks with retained, isolated development-run fixtures."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import development_finish as finish
import development_replan as replan
import development_run as run
import development_run_self_check as fixtures


class ControlledFinishTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.DevelopmentRunTests(methodName="runTest")
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.fixture.plan["configuration"]["execution"]["provider"] = getattr(self, "provider", "claude-workflows")
        self.fixture.init()
        self.fixture.preflight()
        self.root = self.fixture.prepare()
        self.fixture.next()
        (self.root / "app.txt").write_text("work before interrupted review\n")
        self.fixture.finish()
        self.assignment = self.fixture.next()
        self.assertEqual(self.assignment["role"], "review")
        directory = self.fixture.store / "reports" / self.assignment["id"]
        directory.mkdir()
        self.report = Path(self.assignment["result_file"])
        self.report.write_text(json.dumps({"candidates": [{"id": "finding-one", "claim": "Check this"}]}))
        self.state = run.load(self.fixture.store)
        self.settings = SimpleNamespace(catalog={finish.FEATURE}, disabled=set())
        self.args = SimpleNamespace(pr="first", reason="Split before reviewing again",
                                    authorization="User explicitly requested adjudication, one fix and local commit",
                                    shutdown_evidence="Native reviewers and owner exited")

    def start(self):
        finish.start(self.state, self.args, self.settings)

    def decisions(self):
        source = self.state["finish"]["inventory"][0]["id"]
        return {"sources": [{"source": source, "evidence": "Examined the surviving candidate",
                             "limitation": "Unvalidated report; not completed coverage"}],
                "decisions": [{"source": source, "candidate": "finding-one", "verdict": "fix",
                               "reason": "Confirmed against the actual source", "evidence": ["app.txt"]}]}

    def test_shutdown_archives_unsubmitted_reports_without_acceptance_or_refunds(self):
        attempts = copy.deepcopy(self.state["attempts"])
        count = len(self.state["history"])
        self.start()
        self.assertIsNone(self.state["active"])
        self.assertEqual(self.state["history"][-1]["outcome"], "retired")
        self.assertEqual(self.state["attempts"], attempts)
        self.assertEqual(len(self.state["history"]), count)
        inventory = self.state["finish"]["inventory"]
        self.assertEqual(inventory[0]["validation"], "unvalidated")
        self.assertEqual(Path(inventory[0]["path"]).read_bytes(), self.report.read_bytes())
        self.assertIsNone(self.state["prs"]["first"]["accepted"])
        self.assertEqual(finish.target(self.state), ("first", "adjudicator", None))
        self.assertFalse(self.state["finish"]["push"])

    def test_missing_candidate_decision_can_be_repaired_without_new_reviewers(self):
        self.start()
        data = self.decisions()
        data["decisions"] = []
        with self.assertRaisesRegex(ValueError, "original candidate"):
            finish.adjudication(self.state, data)
        self.assertNotIn("adjudication", self.state["finish"])
        finish.adjudication(self.state, self.decisions())
        self.assertEqual(self.state["finish"]["adjudication"]["decisions"][0]["verdict"], "fix")
        self.assertIsNone(self.state["prs"]["first"]["accepted"])

    def test_retained_bytes_are_immutable_and_originals_are_not_rewritten(self):
        self.start()
        original = self.report.read_bytes()
        archive = Path(self.state["finish"]["inventory"][0]["path"])
        archive.write_text('{"candidates":[]}')
        with self.assertRaisesRegex(ValueError, "archived bytes"):
            finish.adjudication(self.state, self.decisions())
        self.assertEqual(self.report.read_bytes(), original)
        archive.write_bytes(original)
        finish.adjudication(self.state, self.decisions())

    def test_validated_archive_survives_a_later_overwrite_of_the_worker_report(self):
        original = self.report.read_bytes()
        digest = run.plan.digest(original)
        archive = self.fixture.store / "handoffs" / "B000001" / f"1-{digest}.json"
        archive.parent.mkdir(parents=True)
        archive.write_bytes(original)
        self.state["handoffs"] = {"B000001": {
            "id": "B000001", "assignment": self.assignment["id"], "status": "collected",
            "spec": {"jobs": [{"result_file": str(self.report)}]},
            "submitted": {"1": {"sha256": digest}}}}
        self.report.write_text('{"candidates": []}')
        self.start()
        inventory = self.state["finish"]["inventory"]
        submitted = next(item for item in inventory if item["validation"] == "validated")
        self.assertEqual(submitted["candidates"], ["finding-one"])
        self.assertEqual(Path(submitted["path"]).read_bytes(), original)
        current = next(item for item in inventory if item["source"] == str(self.report))
        self.assertEqual(current["validation"], "unvalidated")
        self.assertEqual(current["candidates"], [])
        self.assertEqual(archive.read_bytes(), original)

    def test_only_registered_reports_and_ledgers_enter_the_finish_inventory(self):
        directory = self.fixture.store / "reports" / self.assignment["id"]
        registered = directory / "security.json"
        registered.write_bytes(self.report.read_bytes())
        self.state.setdefault("handoffs", {})["retained-review"] = {
            "id": "retained-review", "assignment": self.assignment["id"], "status": "prepared",
            "spec": {"jobs": [{"result_file": str(registered)}]}, "submitted": {}}
        private = [Path(str(registered) + suffix)
                   for suffix in (".progress.json", ".packet.json", ".candidate.json")]
        pages = Path(str(registered) + ".progress.json.sources")
        pages.mkdir()
        private.extend([pages / "source-page.json", directory / "unregistered.json"])
        for path in private:
            path.write_text('{"candidates":[{"key":"private-working-candidate"}]}')
        ledger = self.fixture.store / "retained-ledger.json"
        ledger.write_text('{"findings":{"ledger-key":{"key":"ledger-key"}}}')
        self.state["history"][-1]["finding_ledger"] = str(ledger)
        self.start()
        inventory = self.state["finish"]["inventory"]
        self.assertEqual({item["source"] for item in inventory},
                         {str(self.report), str(registered), str(ledger)})
        self.assertEqual(next(item for item in inventory if item["source"] == str(ledger))["candidates"],
                         ["ledger-key"])
        self.assertTrue(all(path.exists() for path in private))

    def test_finish_decisions_reconcile_existing_and_new_finding_inventory(self):
        candidates = [
            {"id": "finding-one", "key": "existing-key", "title": "Existing finding", "material": True},
            {"key": "deferred", "title": "Deferred finding", "material": True},
            {"key": "needs-input", "title": "Open design choice", "material": True},
            {"key": "rejected", "title": "Rejected candidate", "material": True}]
        self.report.write_text(json.dumps({"candidates": candidates}))
        self.state["prs"]["first"]["finding_inventory"] = [
            {"key": "existing-key", "validation": "valid", "disposition": "open", "severity": "Medium",
             "material": True, "ledger": "retained-original-ledger", "evidence": ["Original evidence"]}]
        self.start()
        source = self.state["finish"]["inventory"][0]["id"]
        decisions = [{"source": source, "candidate": key, "verdict": verdict,
                      "reason": "Independently assessed " + key, "evidence": ["app.txt"]}
                     for key, verdict in (("finding-one", "fix"), ("deferred", "defer"),
                                          ("needs-input", "needs-input"), ("rejected", "reject"))]
        finish.adjudication(self.state, {
            "sources": [{"source": source, "evidence": "Inspected original candidates", "limitation": ""}],
            "decisions": decisions})
        inventory = {item["key"]: item for item in self.state["prs"]["first"]["finding_inventory"]}
        self.assertEqual(inventory["existing-key"]["disposition"], "open")
        self.assertEqual(inventory["existing-key"]["ledger"], "retained-original-ledger")
        self.assertEqual(inventory["deferred"]["disposition"], "deferred")
        self.assertEqual(inventory["needs-input"]["validation"], "uncertain")
        self.assertEqual(inventory["rejected"]["validation"], "invalid")
        self.assertEqual(run.followups.presentation(self.state["prs"]["first"], self.settings)["pending"], 0)

    def test_opt_out_leaves_existing_worker_and_evidence_untouched(self):
        before = copy.deepcopy(self.state)
        self.settings.disabled.add(finish.FEATURE)
        with self.assertRaisesRegex(ValueError, "disabled"):
            self.start()
        self.assertEqual(self.state, before)
        self.assertTrue(self.report.exists())

    def test_conflicting_source_decisions_remain_unresolved(self):
        registered = self.fixture.store / "reports" / self.assignment["id"] / "security.json"
        registered.write_bytes(self.report.read_bytes())
        self.state["handoffs"] = {"retained-review": {
            "id": "retained-review", "assignment": self.assignment["id"], "status": "prepared",
            "spec": {"jobs": [{"result_file": str(registered)}]}, "submitted": {}}}
        self.start()
        inventory = self.state["finish"]["inventory"]
        finish.adjudication(self.state, {
            "sources": [{"source": item["id"], "evidence": "Read retained report", "limitation": ""}
                        for item in inventory],
            "decisions": [{"source": item["id"], "candidate": "finding-one", "verdict": verdict,
                           "reason": verdict, "evidence": ["app.txt"]}
                          for item, verdict in zip(inventory, ("fix", "reject"))]})
        finding = self.state["prs"]["first"]["finding_inventory"][0]
        self.assertEqual(finding["validation"], "uncertain")
        self.assertEqual(finding["disposition"], "open")
        self.assertEqual(len(finding["controlled_finish_decisions"]), 2)

    def test_duplicate_candidate_identifiers_do_not_collapse_distinct_records(self):
        self.report.write_text(json.dumps({"candidates": [
            {"id": "same", "claim": "First candidate"}, {"id": "same", "claim": "Second candidate"}]}))
        self.start()
        source = self.state["finish"]["inventory"][0]
        finish.adjudication(self.state, {
            "sources": [{"source": source["id"], "evidence": "Read both candidates", "limitation": ""}],
            "decisions": [{"source": source["id"], "candidate": key, "verdict": "defer",
                           "reason": "Retain separate candidate", "evidence": ["app.txt"]}
                          for key in source["candidates"]]})
        inventory = self.state["prs"]["first"]["finding_inventory"]
        self.assertEqual(len(inventory), 2)
        self.assertEqual(len({item["key"] for item in inventory}), 2)
        self.assertEqual({item["claim"] for item in inventory}, {"First candidate", "Second candidate"})

    def exercise_generated_finish(self, verification_failure=None, unresolved=False):
        fixture = self.fixture
        original_manifest = (fixture.store / "MANIFEST.json").read_bytes()
        fixture.mutate("finish-review", "--pr", "first", "--reason", self.args.reason,
                       "--authorization", self.args.authorization,
                       "--shutdown-evidence", self.args.shutdown_evidence)
        helper = (fixture.copilot_handoff if fixture.plan["configuration"]["execution"]["provider"] ==
                  "copilot-workflows" else fixture.handoff)
        for role in ("adjudicator", "fixer", "commit"):
            batch = helper("prepare")
            helper("claim", "--batch", batch["batch"])
            fixture.handoff("start", "--batch", batch["batch"], "--job", 1)
            self.state = run.load(fixture.store)
            assignment = self.state["active"]
            self.assertEqual(assignment["role"], role)
            job = self.state["handoffs"][batch["batch"]]["spec"]["jobs"][0]
            self.assertIn("Candidate fields:", job["prompt"])
            self.assertIn("scratch_directory", job)
            if role == "adjudicator":
                data = self.decisions()
            elif role == "fixer":
                (self.root / "app.txt").write_text("confirmed finding fixed\n")
                if verification_failure:
                    if verification_failure == "failed":
                        with patch.object(run.operations, "command_result", side_effect=lambda root, check, timeout: {
                                "command": check["command"], "cwd": check["cwd"], "status": "failed",
                                "exit_code": 1}):
                            rejected_checks = run.operations.execute_verification(self.state, assignment)
                        self.assertEqual(rejected_checks["outcome"], "failed")
                    else:
                        rejected_checks = run.operations.execute_verification(self.state, assignment)
                        (self.root / "app.txt").write_text("drift after verification\n")
                    invalid = {key: rejected_checks[key] for key in ("verification", "verification_receipt")}
                    invalid.update(verification_assessment="Claimed check success",
                                   fixes=[{"source": "1", "candidate": "finding-one", "outcome": "fixed",
                                           "evidence": "Claimed correction"}])
                    candidate = {"outcome": "complete", "summary": "Unusable check evidence",
                                 "evidence": ["Retained failed or stale check"], "data": invalid}
                    if verification_failure == "stale":
                        fixture.submit_fixture(batch, 1, candidate)
                        rejected = fixture.handoff("collect", "--batch", batch["batch"], ok=False)
                    else:
                        rejected = fixture.submit_fixture(batch, 1, candidate, ok=False)
                    self.assertRegex(rejected["error"], "failed|stale|incomplete|snapshot differs")
                    saved = run.load(fixture.store)
                    self.assertEqual(saved["finish"]["position"], 1)
                    self.assertNotIn("fix_report", saved["finish"])
                    self.assertEqual(saved["prs"]["first"]["finding_inventory"][0]["disposition"], "open")
                    self.assertTrue(Path(rejected_checks["verification_receipt"]).exists())
                    self.assertIsNone(saved["prs"]["first"]["accepted"])
                checks = run.operations.execute_verification(self.state, assignment)
                self.assertEqual(checks["outcome"], "passed")
                data = {key: checks[key] for key in ("verification", "verification_receipt")}
                data["verification_assessment"] = "Observed exit zero meets the approved expectation"
                data["fixes"] = [{"source": "1", "candidate": "finding-one",
                                 "outcome": "unresolved" if unresolved else "fixed",
                                 "evidence": "Corrected app.txt and passed approved checks"}]
            else:
                fixture.git("add", "app.txt", root=self.root)
                fixture.git("commit", "-qm", "checked local correction", root=self.root)
                data = {"commit": fixture.git("rev-parse", "HEAD", root=self.root)}
            fixture.submit_fixture(batch, 1, {"outcome": "complete", "summary": "Bounded finish stage",
                                             "evidence": ["Observed offline fixture execution"], "data": data})
            fixture.handoff("collect", "--batch", batch["batch"])
        self.state = run.load(fixture.store)
        self.assertEqual(self.state["outcome"], "incomplete")
        self.assertEqual(self.state["finish"]["status"], "committed_not_re_reviewed")
        self.assertIsNone(self.state["prs"]["first"]["accepted"])
        self.assertEqual(sum(item["role"] == "review" for item in self.state["history"]), 1)
        self.assertEqual((fixture.store / "MANIFEST.json").read_bytes(), original_manifest)
        self.assertEqual(helper("prepare")["action"], "inspect")
        self.assertFalse(finish.audit_summary(self.state, "first")["pushed"])
        inventory = self.state["prs"]["first"]["finding_inventory"]
        self.assertEqual(inventory[0]["key"], "finding-one")
        self.assertEqual(inventory[0]["disposition"], "open" if unresolved else "fixed")
        self.assertEqual(run.followups.presentation(self.state["prs"]["first"], self.settings)["fixed"],
                         0 if unresolved else 1)
        carry = replan.export(self.state, {f"split-{key}": [key] for key in self.state["prs"]})
        self.assertEqual(carry["sources"]["first"]["finding_inventory"], inventory)
        public = {"summary": "Local correction without re-review.", "method": "Retained findings adjudicated.",
                  "verification": "Approved checks passed.", "findings": [], "regressions": [],
                  "limitations": ["Partial review only; no acceptance or publication."]}
        archive = run.audit.archive(self.state, "first", public)
        bundle = json.loads((Path(archive["directory"]) / "audit.json").read_bytes())
        self.assertEqual(bundle["code_commit"], self.state["finish"]["commit"])
        self.assertIsNone(bundle["accepted_code_commit"])
        self.assertEqual(bundle["controlled_finish"]["fixes"],
                         {"fixed": 0, "unresolved": 1} if unresolved else {"fixed": 1, "unresolved": 0})
        self.assertIn("not re-reviewed", (Path(archive["directory"]) / "AUDIT.md").read_text())

    def test_generated_claude_and_copilot_finish_without_new_review_or_publication(self):
        self.exercise_generated_finish()
        other = type(self)(methodName="runTest")
        other.provider = "copilot-workflows"
        try:
            other.setUp()
            other.exercise_generated_finish()
        finally:
            other.doCleanups()

    def test_failed_verification_recovers_in_the_same_generated_claude_fix_pass(self):
        self.exercise_generated_finish(verification_failure="failed")

    def test_stale_verification_recovers_in_the_same_generated_copilot_fix_pass(self):
        other = type(self)(methodName="runTest")
        other.provider = "copilot-workflows"
        try:
            other.setUp()
            other.exercise_generated_finish(verification_failure="stale")
        finally:
            other.doCleanups()

    def test_unresolved_fix_remains_visible_in_successor_evidence(self):
        self.exercise_generated_finish(unresolved=True)

    def test_unrelated_assignment_and_missing_commit_permission_preserve_original_review(self):
        before = copy.deepcopy(self.state)
        self.state["manifest"]["permissions"]["commit"] = False
        with self.assertRaisesRegex(ValueError, "commit"):
            self.start()
        self.assertNotIn("finish", self.state)
        self.state = copy.deepcopy(before)
        self.state["active"]["role"] = "implement"
        with self.assertRaisesRegex(ValueError, "unrelated assignment"):
            self.start()
        self.assertNotIn("finish", self.state)
        self.assertTrue(self.report.exists())

    def test_failed_fixer_cannot_reserve_second_pass(self):
        self.start()
        self.state["finish"]["position"] = 1
        self.state["history"].append({"controlled_finish": True, "role": "fixer", "outcome": "blocked"})
        self.assertFalse(finish.reserve_once(self.state))
        self.assertEqual(self.state["outcome"], "incomplete")
        self.assertEqual(self.state["finish"]["status"], "fix_incomplete")
        self.assertFalse(finish.reserve_once(self.state))


if __name__ == "__main__":
    unittest.main()
