"""Offline successor-plan accounting and source preservation checks."""

import copy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import development_manifest as manifest
import development_replan as replan
import development_run as run
import development_run_self_check as fixtures


class DevelopmentReplanTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.DevelopmentRunTests(methodName="runTest")
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.fixture.init()
        self.fixture.preflight()
        self.root = self.fixture.prepare()
        self.state = run.load(self.fixture.store)
        self.state["outcome"] = "blocked"
        self.mapping = {"split-one": ["first"], "split-two": ["first"]}

    def successor(self):
        value = copy.deepcopy(self.fixture.plan)
        first = {**value["prs"][0], "id": "split-one", "branch": "split-one",
                 "worktree": ".worktrees/split-one"}
        second = {**first, "id": "split-two", "branch": "split-two",
                  "worktree": ".worktrees/split-two", "target": "split-one", "dependencies": ["split-one"]}
        value["prs"] = [first, second]
        value["tasks"] = [{**value["tasks"][0], "id": pr["id"], "pr": pr["id"],
                           "dependencies": []} for pr in value["prs"]]
        return {"manifest": value}

    def test_export_retains_commits_findings_and_spent_allowances_without_acceptance(self):
        self.state["prs"]["first"]["finding_inventory"] = [{"key": "retained", "disposition": "open"}]
        before = copy.deepcopy(self.state)
        carry = replan.export(self.state, self.mapping)
        replan.validate_successor(self.state, self.successor(), carry)
        self.assertEqual(carry["consumed_assignments"], 2)
        self.assertEqual(carry["attempts"], self.state["attempts"])
        self.assertEqual(carry["sources"]["first"]["head"], self.fixture.git("rev-parse", "HEAD", root=self.root))
        self.assertEqual(carry["sources"]["first"]["finding_inventory"][0]["key"], "retained")
        self.assertFalse(carry["acceptance_transferred"])
        self.assertEqual(self.state, before)

    def test_active_worker_and_changed_source_cannot_be_silently_adopted(self):
        self.state["active"] = {"id": "live"}
        with self.assertRaisesRegex(ValueError, "retire"):
            replan.export(self.state, self.mapping)
        self.state["active"] = None
        carry = replan.export(self.state, self.mapping)
        (self.root / "app.txt").write_text("new source\n")
        self.fixture.git("add", "app.txt", root=self.root)
        self.fixture.git("commit", "-qm", "changed source", root=self.root)
        with self.assertRaisesRegex(ValueError, "Source evidence changed"):
            replan.validate_successor(self.state, self.successor(), carry)
        updated = replan.export(self.state, self.mapping)
        replan.validate_successor(self.state, self.successor(), updated)
        self.assertNotEqual(carry["sources"], updated["sources"])

    def test_successor_cannot_refund_assignments_or_overwrite_original_branch(self):
        carry = replan.export(self.state, self.mapping)
        approved = self.successor()
        approved["manifest"]["limits"]["assignments"] = 2
        with self.assertRaisesRegex(ValueError, "spent assignments"):
            replan.validate_successor(self.state, approved, carry)
        approved = self.successor()
        approved["manifest"]["prs"][0]["branch"] = self.fixture.plan["prs"][0]["branch"]
        with self.assertRaisesRegex(ValueError, "source branches"):
            replan.validate_successor(self.state, approved, carry)

    def test_lineage_keeps_cumulative_assignment_usage(self):
        self.state["continuation"] = {
            "consumed_assignments": 9, "review_dispatches": {"earlier": 4, "unobserved": None},
            "previous_continuation": {"review_dispatches": {"oldest": 3}}}
        carry = replan.export(self.state, self.mapping)
        self.assertEqual(carry["consumed_assignments"], 11)
        self.assertEqual(carry["previous_continuation"]["consumed_assignments"], 9)
        self.assertEqual(replan.consumed(self.state), 11)
        budget = run.monitoring.human.budget(self.state)
        self.assertEqual(budget["review_calls"]["observed"], 7)
        self.assertEqual(budget["review_calls"]["unobserved_reviews"], 1)

    def approved_successor(self):
        carry = replan.export(self.state, self.mapping)
        content = manifest.encode(carry)
        (self.fixture.bundle / "carry-over.json").write_bytes(content)
        value = self.successor()["manifest"]
        value["artifacts"].append({"id": "carry-over", "role": "plan", "source": "local:retained-run",
                                   "snapshot": "carry-over.json", "sha256": manifest.digest(content)})
        for task in value["tasks"]:
            task["artifacts"] = [*task["artifacts"], "carry-over"]
        path = self.fixture.bundle / "successor.json"
        path.write_bytes(manifest.encode(value))
        identity = self.fixture.cli("validate", path)["identity"]
        run.save(self.fixture.store, self.state)
        return path, identity, self.fixture.store.parent / "successor"

    def test_controller_continuation_pins_source_and_retries_without_refunding(self):
        path, identity, successor = self.approved_successor()
        fixture = self.fixture
        source_manifest = (fixture.store / "MANIFEST.json").read_bytes()
        error = fixture.cli("init", path, "--approved", identity, "--root", fixture.root,
                            "--store", successor, ok=False)
        self.assertIn("Use replan", error)
        args = ("--manifest", path, "--approved", identity, "--successor", successor,
                "--reason", "Approved two smaller PRs")
        result = fixture.cli("replan", fixture.store, "--revision", self.state["revision"], *args)
        self.assertEqual(result["successor"]["consumed_assignments"], 2)
        self.assertEqual(result["source"]["successor"], str(successor))
        original = (successor / "RUN.json").read_bytes()
        repeated = fixture.cli("replan", fixture.store, "--revision", result["source"]["revision"], *args)
        self.assertEqual(repeated["successor"], result["successor"])
        self.assertEqual((successor / "RUN.json").read_bytes(), original)
        self.assertEqual((fixture.store / "MANIFEST.json").read_bytes(), source_manifest)
        error = fixture.cli("next", fixture.store, "--revision", repeated["source"]["revision"], ok=False)
        self.assertIn("continue the successor", error)
        next_state = fixture.cli("next", successor, "--revision", 0)
        self.assertEqual(next_state["consumed_assignments"], 3)
        self.assertEqual(next_state["assignment"]["continuation"]["sources"]["first"]["head"],
                         fixture.git("rev-parse", "HEAD", root=self.root))
        continued = run.load(successor)
        self.assertIsNone(continued["prs"]["split-one"]["accepted"])
        context = replan.assignment_context(continued, {"pr": "split-two"})["continuation"]
        self.assertEqual(set(context["sources"]), {"first"})
        self.assertFalse(context["acceptance_transferred"])
        self.assertEqual(run.monitoring.human.budget(continued)["assignments"]["consumed"], 3)

    def test_failed_initialization_can_cancel_and_retry_and_opt_out_preserves_source(self):
        path, identity, successor = self.approved_successor()
        fixture = self.fixture
        args = ("--manifest", path, "--approved", identity, "--successor", successor,
                "--reason", "Approved replacement plan")
        original = (fixture.store / "RUN.json").read_bytes()
        disabled = SimpleNamespace(catalog={replan.FEATURE}, disabled={replan.FEATURE})
        with patch.object(run, "feature", return_value=disabled):
            error = fixture.cli("replan", fixture.store, "--revision", self.state["revision"], *args, ok=False)
        self.assertIn("disabled", error)
        self.assertEqual((fixture.store / "RUN.json").read_bytes(), original)
        with patch.object(run, "initialize", side_effect=ValueError("Observed fixture initialization failure")):
            error = fixture.cli("replan", fixture.store, "--revision", self.state["revision"], *args, ok=False)
        self.assertIn("initialization failure", error)
        self.assertFalse(successor.exists())
        failed = run.load(fixture.store)
        self.assertIn("replan_intent", failed)
        cancelled = fixture.cli("replan-cancel", fixture.store, "--revision", failed["revision"],
                                "--reason", "Repair destination before retrying")
        self.assertEqual(cancelled["consumed_assignments"], 2)
        self.assertEqual(len(run.load(fixture.store)["abandoned_replans"]), 1)
        result = fixture.cli("replan", fixture.store, "--revision", cancelled["revision"], *args)
        self.assertTrue((successor / "RUN.json").is_file())
        self.assertEqual(result["successor"]["consumed_assignments"], 2)

    def test_expired_model_request_cannot_reserve_a_successor_and_defaults_recover(self):
        fixture = self.fixture
        choice = {"model": "native-requested", "effort": None, "fallback": "fail"}
        fixture.request_models({"preflight": choice})
        fixture.plan["configuration"]["execution"]["models"] = {"preflight": choice}
        path, identity, successor = self.approved_successor()
        original = (fixture.store / "RUN.json").read_bytes()
        error = fixture.cli(
            "replan", fixture.store, "--revision", self.state["revision"],
            "--manifest", path, "--approved", identity, "--successor", successor,
            "--reason", "Split the work with an expired model request", ok=False)
        self.assertIn("another run", error)
        self.assertEqual((fixture.store / "RUN.json").read_bytes(), original)
        self.assertFalse(successor.exists())
        execution = fixture.plan["configuration"]["execution"]
        del execution["models"], execution["model_requests"]
        path, identity, successor = self.approved_successor()
        result = fixture.cli(
            "replan", fixture.store, "--revision", self.state["revision"],
            "--manifest", path, "--approved", identity, "--successor", successor,
            "--reason", "Approved successor uses configured defaults")
        self.assertEqual(result["successor"]["consumed_assignments"], 2)
        self.assertTrue(all(item["selected_model"] is None
                            for item in result["successor"]["role_models"].values()))


if __name__ == "__main__":
    unittest.main()
