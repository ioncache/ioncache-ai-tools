"""Exercise draft-first delivery using isolated development-run fixtures."""

import copy
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import development_run as development
import development_run_self_check as fixtures


class DraftFirstDevelopmentTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.DevelopmentRunTests(methodName="runTest")
        self.fixture.lifecycle = 2
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        # These state-machine fixtures simulate PR receipts; operations tests exercise the real API boundary.
        config = Path(self.fixture.env["HOME"]) / ".claude/ioncache-ai-tools.local.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({"features": {development.operations.PUBLICATION_FEATURE: False}}))

    def start(self):
        fixture = self.fixture
        fixture.init()
        if hasattr(fixture, "audit_git_env"):
            fixture.env.update(fixture.audit_git_env)
        fixture.preflight()
        root = fixture.prepare()
        self.assertEqual(fixture.next()["role"], "implement")
        (root / "app.txt").write_text("after\n")
        return root

    def verification(self, root, *, result="passed"):
        fixture = self.fixture
        snapshot = development.plan.digest(development.plan.encode(development.capture(root)))
        requirements = fixture.state["assignment"]["verification_requirements"]
        return {scope: {"snapshot": snapshot, "checks": [
            {key: check[key] for key in ("name", "command", "cwd")} |
            {"result": result, "evidence": "Synthetic check receipt for offline contract validation"}
            for check in checks]} for scope, checks in requirements.items()}

    def test_initial_commit_and_draft_do_not_claim_review_acceptance(self):
        root = self.start()
        fixture = self.fixture
        fixture.finish({"verification": self.verification(root)})
        self.assertEqual(fixture.next()["role"], "commit")
        fixture.execute_fixture(fixture.state["assignment"])
        self.assertIsNone(development.load(fixture.store)["prs"]["first"]["accepted"])
        self.assertEqual(fixture.next()["role"], "draft")
        fixture.execute_fixture(fixture.state["assignment"])
        saved = development.load(fixture.store)
        self.assertIsNone(saved["prs"]["first"]["accepted"])
        self.assertEqual(saved["prs"]["first"]["published"]["commit"],
                         fixture.git("rev-parse", "HEAD", root=root))
        self.assertEqual(fixture.next()["role"], "review")

    def test_failed_or_stale_task_checks_recover_without_a_review(self):
        root = self.start()
        fixture = self.fixture
        self.assertIn("did not pass", fixture.finish(
            {"verification": self.verification(root, result="failed")}, ok=False))
        stale = self.verification(root)
        (root / "app.txt").write_text("another change\n")
        self.assertIn("snapshot", fixture.finish({"verification": stale}, ok=False))
        fixture.finish({"verification": self.verification(root)})
        self.assertEqual(fixture.next()["role"], "commit")

    def test_collected_failure_allows_one_counted_configured_retry(self):
        fixture = self.fixture
        fixture.plan["configuration"]["execution"]["models"] = {
            "implement": {"model": "unavailable-fixture", "effort": "high", "fallback": "configured"}}
        fixture.request_models(fixture.plan["configuration"]["execution"]["models"])
        root = self.start()
        assignment = fixture.state["assignment"]
        args = ("--key", assignment["key"], "--role", "implement",
                "--reason", "Native model rejected", "--shutdown-evidence", "Fixture worker exited")
        self.assertIn("Collect or retire", fixture.mutate("model-fallback", *args, ok=False))
        fixture.finish({}, outcome="blocked")
        self.assertEqual(fixture.state["outcome"], "blocked")
        self.assertNotIn("incomplete", fixture.state["prs"]["first"])
        fixture.mutate("model-fallback", *args)
        fixture.mutate("resume", "--reason", "Retry after observed shutdown")
        retry = fixture.next()
        self.assertEqual((retry["role"], retry["attempt"]), ("implement", 2))
        self.assertEqual(retry["configured_model_fallbacks"], ["implement"])
        self.assertEqual((root / "app.txt").read_text(), "after\n")
        fixture.finish({}, outcome="blocked")
        self.assertIn("incomplete", fixture.state["prs"]["first"])
        self.assertIn("Collect or retire", fixture.mutate("model-fallback", *args, ok=False))
        self.assertIsNone(fixture.next())
        self.assertEqual(fixture.state["outcome"], "incomplete")
        self.assertEqual(development.load(fixture.store)["attempts"][assignment["key"]], 2)

    def test_nested_setup_failure_restores_environment_and_temporary_files(self):
        environment = dict(os.environ)
        case = type(self)("test_new_runs_identify_the_lifecycle_without_changing_approval")
        result = unittest.TestResult()
        with patch.object(fixtures.DevelopmentRunTests, "git", side_effect=RuntimeError("Fixture setup failure")):
            case.run(result)
        self.assertEqual(len(result.errors), 1)
        self.assertIn("Fixture setup failure", result.errors[0][1])
        self.assertEqual(dict(os.environ), environment)
        self.assertFalse(case.fixture.folder.exists())

    def test_large_snapshot_inventories_do_not_expand_generated_owner_jobs(self):
        root = self.start()
        fixture = self.fixture
        saved = development.load(fixture.store)
        snapshot = development.capture(root)
        snapshot["files"].update({
            f"src/representative/source-{number:04d}.py": {"mode": "100644", "blob": "a" * 64}
            for number in range(1000)})
        published = {"commit": snapshot["head"], "snapshot": snapshot,
                     "base": saved["prs"]["first"]["base"], "url": "https://example.invalid/pull/1"}
        refresh = {"published": published, "before": {}, "after": {}}
        saved["prs"]["first"].update(verified=snapshot, published=published, dependency_refreshes=[refresh])
        saved["active"]["dependency_refresh"] = refresh
        original = copy.deepcopy(saved)
        assignment = development.request(saved, development.feature_settings({"cwd": str(root)}))
        assignment["dependencies"] = {"parent": copy.deepcopy(assignment["progress"])}
        executor = fixtures.handoffs.executor.pin(fixture.store)
        prompt = development.jobs.instructions(assignment, {"role": "review-owner"}, str(executor))
        spec = {"store": str(fixture.store), "pluginRoot": str(executor),
                "batch": "B000001", "assignment": assignment["id"],
                "jobs": [{"role": "review-owner", "options": {},
                          "result_file": assignment["result_file"], "prompt": prompt}]}
        script = fixtures.handoffs.script_text(fixture.store, spec)
        self.assertLess(len(script.encode()), fixtures.handoffs.SCRIPT_BYTES)
        self.assertNotIn("source-0999.py", script)
        self.assertIn(development.plan.digest(development.plan.encode(snapshot)), script)
        self.assertEqual(saved, original)

    def test_private_fixed_findings_remain_visible_until_their_review_is_published(self):
        fixture = self.fixture
        fixture.init()
        settings = development.feature_settings({"cwd": str(fixture.root)})
        item = {"key": "unpublished-fix", "validation": "valid", "disposition": "fixed",
                "material": True, "snapshot": "reviewed-snapshot", "sensitive": False,
                "public": {"title": "Known defect", "summary": "A verified defect",
                           "reason": "Needs correction", "locations": ["app.txt:1"]}}
        progress = {"finding_inventory": [item], "published": {"review_snapshot": None}}
        result = development.followups.presentation(progress, settings)
        self.assertEqual([entry["key"] for entry in result["known_issues"]], ["unpublished-fix"])
        self.assertIn("Known defect", result["known_issues_pr_draft"])
        self.assertEqual(item["disposition"], "fixed")
        progress["published"]["review_snapshot"] = "reviewed-snapshot"
        result = development.followups.presentation(progress, settings)
        self.assertEqual(result["known_issues"], [])
        self.assertEqual(result["fixed"], 1)

    def test_new_runs_identify_the_lifecycle_without_changing_approval(self):
        fixture = self.fixture
        fixture.init()
        saved = development.load(fixture.store)
        self.assertEqual(saved["lifecycle"], 2)
        self.assertEqual(saved["manifest"], fixture.plan)
        self.assertEqual(saved["approval"], development.plan.digest(development.plan.encode(fixture.plan)))

    def add_independent_pr(self):
        fixture = self.fixture
        fixture.plan["prs"].append({
            **copy.deepcopy(fixture.plan["prs"][0]), "id": "second", "branch": "second",
            "worktree": ".worktrees/second"})
        fixture.plan["tasks"].append({
            **copy.deepcopy(fixture.plan["tasks"][0]), "id": "second", "pr": "second"})

    def test_new_nonstack_dependencies_are_rejected_before_run_creation(self):
        fixture = self.fixture
        self.add_independent_pr()
        fixture.plan["prs"][1]["dependencies"] = ["first"]
        fixture.path.write_bytes(development.plan.encode(fixture.plan))
        validated = fixture.cli("validate", fixture.path)
        approval = validated["identity"]
        self.assertIn("predecessor", fixture.cli(
            "init", fixture.path, "--approved", approval, "--root", fixture.root,
            "--store", fixture.store, ok=False))
        self.assertFalse(fixture.store.exists())
        self.assertEqual(development.plan.digest(fixture.path.read_bytes()), approval)
        self.assertEqual(fixture.cli("validate", fixture.path)["identity"], approval)

    def test_retained_nonstack_dependency_can_report_and_continue_an_independent_pr(self):
        fixture = self.fixture
        self.add_independent_pr()
        fixture.plan["prs"][1]["dependencies"] = ["first"]
        fixture.plan["prs"].append({
            **copy.deepcopy(fixture.plan["prs"][0]), "id": "third", "branch": "third",
            "worktree": ".worktrees/third"})
        fixture.plan["tasks"].append({
            **copy.deepcopy(fixture.plan["tasks"][0]), "id": "third", "pr": "third"})
        with patch.object(development.plan, "require_stacked_dependencies"):
            fixture.init()
        fixture.preflight()
        first = fixture.prepare()
        fixture.next()
        (first / "app.txt").write_text("parent\n")
        fixture.finish({"verification": self.verification(first)})
        fixture.execute_fixture(fixture.next())
        fixture.execute_fixture(fixture.next())
        parent = development.load(fixture.store)["prs"]["first"]["published"]["commit"]
        third = fixture.prepare()
        fixture.next()
        (third / "app.txt").write_text("independent\n")
        fixture.finish({"verification": self.verification(third)})
        fixture.execute_fixture(fixture.next())
        fixture.execute_fixture(fixture.next())
        assignment = fixture.next()
        self.assertEqual((assignment["pr"], assignment["role"]), ("second", "prepare"))
        second = Path(assignment["root"])
        fixture.git("worktree", "add", "-b", "second", str(second), parent)
        fixture.finish({"base": parent, "dependency_heads": {"first": parent}})
        fixture.next()
        (second / "app.txt").write_text("child\n")
        fixture.finish({"verification": self.verification(second)})
        fixture.execute_fixture(fixture.next())
        fixture.execute_fixture(fixture.next())
        approved = (fixture.store / "MANIFEST.json").read_bytes()
        assignment = fixture.next()
        self.assertEqual((assignment["pr"], assignment["role"]), ("first", "review"))
        (first / "app.txt").write_text("parent correction\n")
        self.accept_review(assignment)
        fixture.execute_fixture(fixture.next())
        fixture.execute_fixture(fixture.next())
        self.verify_published()
        fixture.execute_fixture(fixture.next())
        self.assertNotEqual(development.load(fixture.store)["prs"]["first"]["published"]["commit"], parent)
        independent = fixture.next()
        self.assertEqual((independent["pr"], independent["role"]), ("third", "review"))
        self.accept_review(independent)
        fixture.execute_fixture(fixture.next())
        fixture.execute_fixture(fixture.next())
        self.verify_published()
        fixture.execute_fixture(fixture.next())
        self.assertEqual(fixture.next()["role"], "draft-status")
        self.assertIn("predecessor", fixture.state["prs"]["second"]["incomplete"]["reason"])
        published = development.load(fixture.store)["prs"]["second"]["published"]
        fixture.finish({"commit": published["commit"], "url": published["url"], "state": "draft",
                        "evidence": "Status-only report for retained nonstack dependency"})
        self.assertIsNone(fixture.next())
        self.assertEqual(fixture.state["outcome"], "incomplete")
        self.assertEqual((fixture.store / "MANIFEST.json").read_bytes(), approved)
        self.assertEqual(development.load(fixture.store)["attempts"]["third:review:pr"], 1)

    def test_retired_task_commit_preserves_effect_and_allows_independent_work(self):
        self.add_independent_pr()
        root = self.start()
        fixture = self.fixture
        fixture.finish({"verification": self.verification(root)})
        batch = self.start_handoff("commit")
        before = development.load(fixture.store)
        fixture.git("add", "app.txt", root=root)
        fixture.git("commit", "-qm", "Completed task before lost response", root=root)
        committed = fixture.git("rev-parse", "HEAD", root=root)
        fixture.retire_fixture()
        assignment = fixture.next()
        self.assertEqual((assignment["pr"], assignment["role"]), ("second", "prepare"))
        saved = development.load(fixture.store)
        self.assertIn("incomplete", saved["prs"]["first"])
        self.assertEqual(saved["prs"]["first"]["verified"], before["prs"]["first"]["verified"])
        self.assertIsNone(saved["prs"]["first"].get("published"))
        self.assertIsNone(saved["prs"]["first"]["accepted"])
        self.assertEqual(saved["attempts"]["first:commit:change"], 1)
        self.assertEqual(saved["approval"], before["approval"])
        self.assertEqual(saved["history"][-2]["outcome"], "retired")
        self.assertEqual(saved["handoffs"][batch["batch"]]["started"],
                         before["handoffs"][batch["batch"]]["started"])
        self.assertEqual(fixture.git("rev-parse", "HEAD", root=root), committed)
        fixture.finish({}, outcome="waiting")
        self.assertIsNone(fixture.next())
        self.assertEqual(fixture.state["outcome"], "incomplete")

    def test_retired_task_commit_without_effect_keeps_counted_retry(self):
        root = self.start()
        fixture = self.fixture
        fixture.finish({"verification": self.verification(root)})
        self.start_handoff("commit")
        fixture.retire_fixture()
        retry = fixture.next()
        self.assertEqual((retry["role"], retry["attempt"]), ("commit", 2))
        fixture.execute_fixture(retry)
        self.assertEqual(fixture.next()["role"], "draft")

    def test_child_delivery_precedes_parent_review(self):
        fixture = self.fixture
        fixture.init()
        saved = development.load(fixture.store)
        parent = fixture.plan["prs"][0]
        child = {**copy.deepcopy(parent), "id": "second", "branch": "second",
                 "target": parent["branch"], "dependencies": ["first"]}
        saved["manifest"]["prs"].append(child)
        saved["manifest"]["tasks"].append({
            **copy.deepcopy(fixture.plan["tasks"][0]), "id": "second", "pr": "second"})
        saved["preflight"] = True
        saved["prs"]["first"].update(position=4, url="https://example.invalid/pull/1",
                                      published={"commit": parent["base"]})
        saved["prs"]["second"] = {"position": 0, "waiting": False, "accepted": None, "url": None}
        self.assertEqual(development.current_target(saved), ("second", "prepare", None))

    def published_first(self):
        root = self.start()
        fixture = self.fixture
        fixture.finish({"verification": self.verification(root)})
        fixture.execute_fixture(fixture.next())
        fixture.execute_fixture(fixture.next())
        return root

    def report_incomplete(self):
        fixture = self.fixture
        assignment = fixture.next()
        self.assertEqual(assignment["role"], "draft-status")
        published = development.load(fixture.store)["prs"]["first"]["published"]
        fixture.finish({"commit": published["commit"], "url": published["url"], "state": "draft",
                        "evidence": "Updated only the existing draft description"})

    def test_failed_review_reports_without_claiming_acceptance(self):
        self.fixture.plan["limits"]["attempts"] = 1
        self.published_first()
        fixture = self.fixture
        self.assertEqual(fixture.next()["role"], "review")
        fixture.finish({}, outcome="blocked")
        self.assertEqual(fixture.state["outcome"], "running")
        self.assertIsNone(development.load(fixture.store)["prs"]["first"]["accepted"])
        self.report_incomplete()
        self.assertIsNone(fixture.next())
        self.assertEqual(fixture.state["outcome"], "incomplete")
        self.assertIsNotNone(fixture.state["prs"]["first"]["url"])
        self.assertIn("Inventory gap", fixture.state["prs"]["first"]["known_issues_report"])

    def test_reporting_capacity_is_retained_before_starting_review(self):
        fixture = self.fixture
        fixture.plan["limits"]["assignments"] = 6
        self.published_first()
        self.report_incomplete()
        self.assertIsNone(fixture.next())
        self.assertEqual(fixture.state["outcome"], "incomplete")
        self.assertEqual(fixture.state["consumed_assignments"], 6)
        self.assertNotIn("review", [item["role"] for item in development.load(fixture.store)["history"]])

    def test_final_task_rechecks_earlier_tasks_before_the_only_review(self):
        fixture = self.fixture
        fixture.plan["tasks"].append({
            **copy.deepcopy(fixture.plan["tasks"][0]), "id": "second", "dependencies": ["change"]})
        root = self.start()
        self.assertEqual(set(self.verification(root)), {"task:change"})
        fixture.finish({"verification": self.verification(root)})
        fixture.execute_fixture(fixture.next())
        self.assertEqual(fixture.next()["task"], "second")
        (root / "app.txt").write_text("completed second task\n")
        checks = self.verification(root)
        self.assertEqual(set(checks), {"task:change", "task:second", "pr:first"})
        missing = copy.deepcopy(checks)
        missing.pop("task:change")
        self.assertIn("every required", fixture.finish({"verification": missing}, ok=False))
        fixture.finish({"verification": checks})
        fixture.execute_fixture(fixture.next())
        fixture.execute_fixture(fixture.next())
        self.assertEqual(fixture.next()["role"], "review")
        history = development.load(fixture.store)["history"]
        self.assertEqual([item["role"] for item in history].count("review"), 1)

    def reviewed_publication(self):
        fixture = self.fixture
        root = self.published_first()
        self.accept_review(fixture.next())
        fixture.execute_fixture(fixture.next())
        self.assertEqual(fixture.next()["role"], "publish")
        fixture.execute_fixture(fixture.state["assignment"])
        self.prepare_verification()
        return root

    def test_final_checks_are_snapshot_bound_before_readiness(self):
        root = self.reviewed_publication()
        fixture = self.fixture
        commit = fixture.git("rev-parse", "HEAD", root=root)
        self.assertIn("did not pass", fixture.finish({
            "commit": commit, "verification": self.verification(root, result="failed")}, ok=False))
        stale = self.verification(root)
        stale["pr:first"]["snapshot"] = "0" * 64
        self.assertIn("snapshot", fixture.finish({"commit": commit, "verification": stale}, ok=False))
        self.verify_published()
        saved = development.load(fixture.store)
        self.assertEqual(saved["prs"]["first"]["delivery_verification"]["commit"], commit)
        self.assertEqual(fixture.next()["role"], "ready")

    def rebased_publication(self, *, retry_checks=False):
        self.local_publication_fixture()
        root = self.reviewed_publication()
        fixture = self.fixture
        if retry_checks:
            fixture.finish({}, outcome="blocked")
            fixture.mutate("resume", "--reason", "Retry failed final check within its allowance")
        self.verify_published()
        before = development.load(fixture.store)
        old_head = before["prs"]["first"]["published"]["commit"]
        fixture.git("push", "origin", f"{old_head}:refs/heads/fixture-feature")
        new_base = fixture.advance_rebase_target(root)
        fixture.git("push", "origin", "main")
        with self.assertRaises(subprocess.CalledProcessError):
            fixture.git("push", "origin", "HEAD:refs/heads/fixture-feature", root=root)
        self.assertEqual(fixture.git("ls-remote", "origin", "refs/heads/fixture-feature").split()[0], old_head)
        external_publication = {"branch": "fixture-feature", "expected": old_head,
                                "commit": fixture.git("rev-parse", "HEAD", root=root)}
        fixture.git("push", "origin", f"--force-with-lease=refs/heads/fixture-feature:{old_head}",
                    f"{external_publication['commit']}:refs/heads/fixture-feature", root=root)
        return root, before, new_base, external_publication

    def test_rebase_recovery_requires_republication_and_fresh_checks(self):
        fixture = self.fixture
        fixture.plan["permissions"]["restack_owned_branches"] = False
        config = fixture.root / ".claude/ioncache-ai-tools.local.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"features": {"autonomous-development-stack-refresh": False}}))
        root, before, new_base, external_publication = self.rebased_publication()
        review = before["prs"]["first"]["review"]
        ledger = Path(review["ledger"])
        original_ledger = ledger.read_bytes()
        fixture.mutate("rebase-review", "--pr", "first", "--new-base", new_base,
                       "--reason", "Separately authorized exact-lease publication already completed")
        saved = development.load(fixture.store)
        current = external_publication["commit"]
        self.assertEqual(saved["prs"]["first"]["review"], review)
        self.assertEqual(saved["attempts"], before["attempts"])
        self.assertEqual(saved["prs"]["first"]["review_rebases"][-1]["delivery_refresh"], ["publish", "verify"])
        with self.assertRaisesRegex(ValueError, "Complete verification"):
            development.require_assignment_evidence(saved, {"pr": "first", "role": "ready", "root": str(root)})
        assignment = fixture.next()
        self.assertEqual((assignment["role"], assignment["attempt"]), ("publish", 2))
        self.publish(assignment)
        self.prepare_verification()
        self.assertEqual(fixture.state["assignment"]["attempt"], 2)
        self.assertIn("snapshot", fixture.finish({
            "commit": current, "verification": before["prs"]["first"]["delivery_verification"]["checks"]},
            ok=False))
        self.verify_published()
        self.publish(fixture.next())
        self.assertIsNone(fixture.next())
        saved = development.load(fixture.store)
        self.assertEqual(saved["outcome"], "completed")
        self.assertEqual(saved["prs"]["first"]["published"]["commit"], current)
        self.assertEqual(saved["prs"]["first"]["delivery_verification"]["commit"], current)
        self.assertEqual(saved["attempts"]["first:review:pr"], before["attempts"]["first:review:pr"])
        self.assertEqual(ledger.read_bytes(), original_ledger)
        self.assertEqual(fixture.git("ls-remote", "origin", "refs/heads/fixture-feature").split()[0], current)
        self.assertEqual(fixture.git("ls-remote", "origin", "refs/heads/main").split()[0], new_base)

    def assert_rebase_capacity_preserved(self, expected, *, retry_checks=False):
        fixture = self.fixture
        _, before, new_base, _ = self.rebased_publication(retry_checks=retry_checks)
        original = (fixture.store / "RUN.json").read_bytes()
        self.assertIn(expected, fixture.mutate(
            "rebase-review", "--pr", "first", "--new-base", new_base,
            "--reason", "Insufficient retained delivery allowance", ok=False))
        self.assertEqual((fixture.store / "RUN.json").read_bytes(), original)
        self.assertEqual(development.load(fixture.store)["attempts"], before["attempts"])

    def test_rebase_recovery_preserves_state_without_publication_attempts(self):
        self.fixture.plan["limits"]["attempts"] = 1
        self.assert_rebase_capacity_preserved("No attempts remain for first:publish:pr")

    def test_rebase_recovery_preserves_state_without_verification_attempts(self):
        self.assert_rebase_capacity_preserved("No attempts remain for first:verify:pr", retry_checks=True)

    def test_rebase_recovery_preserves_state_without_delivery_capacity(self):
        self.fixture.plan["limits"]["assignments"] = 10
        self.assert_rebase_capacity_preserved("Not enough assignment allowance")

    def test_failed_reporting_does_not_spend_another_review(self):
        self.fixture.plan["limits"]["attempts"] = 1
        self.published_first()
        fixture = self.fixture
        fixture.next()
        fixture.finish({}, outcome="blocked")
        self.assertEqual(fixture.next()["role"], "draft-status")
        fixture.finish({}, outcome="blocked")
        self.assertIsNone(fixture.next())
        self.assertEqual(fixture.state["outcome"], "incomplete")
        saved = development.load(fixture.store)
        self.assertIn("draft-status", saved["prs"]["first"]["reporting_errors"])
        self.assertEqual(saved["attempts"]["first:review:pr"], 1)

    def test_focused_optout_preserves_draft_first_delivery(self):
        fixture = self.fixture
        config = fixture.root / ".claude/ioncache-ai-tools.local.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"features": {"autonomous-development-focused-acceptance": False}}))
        self.published_first()
        assignment = fixture.next()
        self.assertEqual(assignment["role"], "review")
        self.assertEqual(assignment["review_completion_policy"], "full")
        self.assertIsNone(development.load(fixture.store)["prs"]["first"]["accepted"])

    def test_incomplete_review_does_not_stop_an_independent_pr(self):
        fixture = self.fixture
        fixture.plan["limits"]["attempts"] = 1
        fixture.plan["prs"].append({
            **copy.deepcopy(fixture.plan["prs"][0]), "id": "second", "branch": "second",
            "worktree": ".worktrees/second"})
        fixture.plan["tasks"].append({
            **copy.deepcopy(fixture.plan["tasks"][0]), "id": "second", "pr": "second"})
        self.published_first()
        root = fixture.prepare()
        self.assertEqual(fixture.next()["pr"], "second")
        (root / "app.txt").write_text("independent increment\n")
        fixture.finish({"verification": self.verification(root)})
        fixture.execute_fixture(fixture.next())
        fixture.execute_fixture(fixture.next())
        self.assertEqual(fixture.next()["pr"], "first")
        fixture.finish({}, outcome="blocked")
        self.report_incomplete()
        assignment = fixture.next()
        self.assertEqual((assignment["pr"], assignment["role"]), ("second", "review"))
        self.accept_review(assignment)
        fixture.execute_fixture(fixture.next())
        fixture.execute_fixture(fixture.next())
        self.verify_published()
        fixture.execute_fixture(fixture.next())
        self.assertIsNone(fixture.next())
        self.assertEqual(fixture.state["outcome"], "incomplete")
        saved = development.load(fixture.store)
        self.assertIsNone(saved["prs"]["first"]["accepted"])
        self.assertIsNotNone(saved["prs"]["second"]["accepted"])
        self.assertEqual(saved["history"][-1]["role"], "ready")

    def configure_audit(self):
        self.fixture.configure_audit()

    def test_initial_and_final_audits_follow_publication_and_verification(self):
        self.configure_audit()
        fixture = self.fixture
        self.published_first()
        self.assertEqual(fixture.next()["role"], "audit-initial")
        fixture.execute_fixture(fixture.state["assignment"])
        self.assertIsNone(development.load(fixture.store)["prs"]["first"]["accepted"])
        self.accept_review(fixture.next())
        fixture.execute_fixture(fixture.next())
        fixture.execute_fixture(fixture.next())
        self.verify_published()
        self.assertEqual(fixture.next()["role"], "audit-final")
        fixture.execute_fixture(fixture.state["assignment"])
        self.assertEqual(fixture.next()["role"], "ready")
        fixture.execute_fixture(fixture.state["assignment"])
        self.assertIsNone(fixture.next())
        self.assertEqual(fixture.state["outcome"], "completed")
        audits = development.load(fixture.store)["prs"]["first"]["audits"]
        self.assertEqual([item["stage"] for item in audits], ["audit-initial", "audit-final"])

    def test_incomplete_audit_preserves_published_draft_and_private_attempt(self):
        self.configure_audit()
        fixture = self.fixture
        fixture.plan["limits"]["attempts"] = 1
        root = self.published_first()
        fixture.execute_fixture(fixture.next())
        self.assertEqual(fixture.next()["role"], "review")
        (root / "app.txt").write_text("Unaccepted private correction\n")
        fixture.finish({}, outcome="blocked")
        self.assertEqual(fixture.next()["role"], "draft-status")
        fixture.execute_fixture(fixture.state["assignment"])
        self.assertEqual(fixture.next()["role"], "audit-incomplete")
        fixture.execute_fixture(fixture.state["assignment"])
        self.assertIsNone(fixture.next())
        saved = development.load(fixture.store)
        self.assertEqual(saved["outcome"], "incomplete")
        self.assertIsNone(saved["prs"]["first"]["accepted"])
        self.assertEqual(saved["prs"]["first"]["audits"][-1]["stage"], "audit-incomplete")
        published = saved["prs"]["first"]["published"]["commit"]
        self.assertEqual(fixture.git("ls-remote", "origin", "refs/heads/fixture-feature").split()[0],
                         published)
        self.assertEqual((root / "app.txt").read_text(), "Unaccepted private correction\n")

    def test_new_external_effect_roles_refuse_blind_restarts(self):
        for role in ("publish", "draft-status", "refresh", "audit-incomplete"):
            with self.subTest(role=role), self.assertRaisesRegex(ValueError, "has external effects"):
                fixtures.handoffs.restart(None, None, {"spec": {}}, {"role": role}, "1", None)

    def publish(self, assignment):
        fixture = self.fixture
        pr = assignment["pr_plan"]
        root = Path(assignment["root"])
        fixture.git("push", "origin", f"HEAD:refs/heads/{pr['branch']}", root=root)
        fixture.finish({
            "commit": fixture.git("rev-parse", "HEAD", root=root),
            "url": f"https://example.invalid/pull/{len(assignment['dependencies']) + 1}",
            "state": "ready" if assignment["role"] == "ready" else "draft",
            "base_branch": pr["target"],
            "base_commit": fixture.git("rev-parse", f"refs/heads/{pr['target']}", root=root),
            "evidence": "Published to isolated Git remote",
            "stack": {"tool": "branches", "available": False,
                      "evidence": "No native stack tool in offline fixture"},
        })

    def deliver_stack(self):
        fixture = self.fixture
        fixture.stacked_pr_fixture()
        while True:
            target = development.current_target(development.load(fixture.store))
            if target[1] == "review":
                break
            if target[1] == "prepare":
                fixture.prepare_stacked_fixture()
                continue
            assignment = fixture.next()
            root = Path(assignment["root"])
            if assignment["role"] == "implement":
                (root / f"{assignment['pr']}.txt").write_text(f"{assignment['pr']} increment\n")
                fixture.finish({"verification": self.verification(root)})
            elif assignment["role"] == "draft":
                self.publish(assignment)
            else:
                fixture.execute_stacked_fixture(assignment)
        saved = development.load(fixture.store)
        self.assertTrue(all(item.get("published") for item in saved["prs"].values()))
        self.assertFalse(any(item["role"] == "review" for item in saved["history"]))
        return saved

    def test_claude_delivers_three_unmerged_drafts_before_review(self):
        self.deliver_stack()

    def test_copilot_delivers_three_unmerged_drafts_before_review(self):
        self.fixture.plan["configuration"]["execution"]["provider"] = "copilot-workflows"
        self.deliver_stack()

    def generated_delivery_failure(self, provider):
        fixture = self.fixture
        self.local_publication_fixture()
        fixture.plan["configuration"]["execution"]["provider"] = provider
        fixture.plan["limits"]["attempts"] = 1
        fixture.init()
        fixture.preflight()
        fixture.prepare()
        self.assertEqual(fixture.workflow("lifecycle"),
                         ["implement", "commit", "draft", "review-owner", "draft-status"],
                         fixture.state["reason"])
        self.assertEqual(fixture.state["outcome"], "incomplete")
        self.assertIsNotNone(fixture.state["prs"]["first"]["published"])
        self.assertIsNone(development.load(fixture.store)["prs"]["first"]["accepted"])

    def generated_private_commit_failure(self, provider):
        fixture = self.fixture
        self.local_publication_fixture()
        fixture.plan["configuration"]["execution"]["provider"] = provider
        fixture.plan["limits"]["attempts"] = 1
        root = self.published_first()
        published = copy.deepcopy(development.load(fixture.store)["prs"]["first"]["published"])
        fixture.git("push", "origin", "HEAD:refs/heads/fixture-feature", root=root)
        assignment = fixture.next()
        (root / "app.txt").write_text("accepted but unpublished correction\n")
        self.accept_review(assignment)
        fixture.execute_fixture(fixture.next())
        private_head = fixture.git("rev-parse", "HEAD", root=root)
        self.assertNotEqual(private_head, published["commit"])
        self.assertEqual(fixture.next()["role"], "publish")
        fixture.finish({}, outcome="blocked")
        original_git = fixture.git

        def without_publication(*args, **kwargs):
            self.assertNotIn("push", args, "Status-only reporting attempted publication")
            return original_git(*args, **kwargs)

        with patch.object(fixture, "git", side_effect=without_publication):
            self.assertEqual(fixture.workflow("lifecycle"), ["draft-status"], fixture.state["reason"])
        saved = development.load(fixture.store)
        self.assertEqual(saved["outcome"], "incomplete")
        self.assertEqual(saved["prs"]["first"]["published"], published)
        self.assertEqual(fixture.git("rev-parse", "HEAD", root=root), private_head)
        self.assertEqual(fixture.git("ls-remote", "origin", "refs/heads/fixture-feature").split()[0],
                         published["commit"])
        self.assertEqual(saved["history"][-1]["report"]["data"]["commit"], published["commit"])
        self.assertNotIn("ready", [item["role"] for item in saved["history"]])

    def test_claude_generated_status_preserves_unpublished_commit(self):
        self.generated_private_commit_failure("claude-workflows")

    def test_copilot_generated_status_preserves_unpublished_commit(self):
        self.generated_private_commit_failure("copilot-workflows")

    def test_claude_generated_delivery_preserves_draft_after_review_failure(self):
        self.generated_delivery_failure("claude-workflows")

    def test_copilot_generated_delivery_preserves_draft_after_review_failure(self):
        self.generated_delivery_failure("copilot-workflows")

    def generated_publication_verification(self, provider):
        fixture = self.fixture
        self.local_publication_fixture()
        fixture.plan["configuration"]["execution"]["provider"] = provider
        root = self.published_first()
        self.accept_review(fixture.next())
        fixture.execute_fixture(fixture.next())
        self.assertEqual(fixture.workflow("lifecycle-malformed"), ["publish", "verify", "ready"],
                         fixture.state["reason"])
        self.assertEqual(fixture.state["outcome"], "completed")
        self.assertEqual(fixture.git("ls-remote", "origin", "refs/heads/fixture-feature").split()[0],
                         fixture.git("rev-parse", "HEAD", root=root))

    def test_claude_generated_publish_verify_and_ready_correct_malformed_report(self):
        self.generated_publication_verification("claude-workflows")

    def test_copilot_generated_publish_verify_and_ready_correct_malformed_report(self):
        self.generated_publication_verification("copilot-workflows")

    def generated_stale_verification(self, provider):
        fixture = self.fixture
        self.local_publication_fixture()
        fixture.plan["configuration"]["execution"]["provider"] = provider
        root = self.published_first()
        self.accept_review(fixture.next())
        fixture.execute_fixture(fixture.next())
        self.assertEqual(fixture.workflow("lifecycle-stale"), ["publish", "verify"], fixture.state["reason"])
        self.assertEqual(fixture.state["outcome"], "blocked")
        self.assertNotIn("ready", [item["role"] for item in development.load(fixture.store)["history"]])
        (root / "app.txt").write_text(fixture.git("show", "HEAD:app.txt", root=root) + "\n")
        fixture.retire_fixture()
        self.assertEqual(fixture.workflow("lifecycle"), ["verify", "ready"], fixture.state["reason"])
        self.assertEqual(fixture.state["outcome"], "completed")
        verifications = [item for item in development.load(fixture.store)["history"] if item["role"] == "verify"]
        self.assertEqual([item["attempt"] for item in verifications], [1, 2])

    def test_claude_generated_stale_verification_recovers_with_counted_retry(self):
        self.generated_stale_verification("claude-workflows")

    def test_copilot_generated_stale_verification_recovers_with_counted_retry(self):
        self.generated_stale_verification("copilot-workflows")

    def local_publication_fixture(self):
        fixture = self.fixture
        remote = fixture.folder / "generated-remote.git"
        fixture.git("init", "--bare", "-q", str(remote))
        fixture.git("remote", "set-url", "origin", str(remote))
        fixture.plan["repository"]["url"] = str(remote)
        fixture.git("push", "origin", "main")

    def generated_refresh(self, provider):
        fixture = self.fixture
        fixture.plan["configuration"]["execution"]["provider"] = provider
        fixture.plan["permissions"]["restack_owned_branches"] = True
        fixture.plan["limits"].update(attempts=1, assignments=40)
        self.finish_parent()
        roles = fixture.workflow("lifecycle")
        self.assertEqual(roles, ["refresh", "review-owner", "draft-status",
                                 "refresh", "review-owner", "draft-status"], fixture.state["reason"])
        self.assertEqual(fixture.state["outcome"], "incomplete")
        saved = development.load(fixture.store)
        self.assertTrue(all(saved["prs"][key]["dependency_refreshes"] for key in ("second", "third")))
        self.assertTrue(all(item["status"] == "collected" for item in saved["handoffs"].values()))

    def test_claude_generated_refresh_preserves_drafts_after_blocked_reviews(self):
        self.generated_refresh("claude-workflows")

    def test_copilot_generated_refresh_preserves_drafts_after_blocked_reviews(self):
        self.generated_refresh("copilot-workflows")

    def generated_incomplete_audit(self, provider):
        fixture = self.fixture
        fixture.plan["configuration"]["execution"]["provider"] = provider
        fixture.plan["limits"]["attempts"] = 1
        self.configure_audit()
        self.published_first()
        roles = fixture.workflow("lifecycle")
        self.assertEqual(roles, ["audit-initial", "review-owner", "draft-status", "audit-incomplete"],
                         fixture.state["reason"])
        self.assertEqual(fixture.state["outcome"], "incomplete")
        audits = development.load(fixture.store)["prs"]["first"]["audits"]
        self.assertEqual([item["stage"] for item in audits], ["audit-initial", "audit-incomplete"])

    def test_claude_generated_failure_publishes_incomplete_audit(self):
        self.generated_incomplete_audit("claude-workflows")

    def test_copilot_generated_failure_publishes_incomplete_audit(self):
        self.generated_incomplete_audit("copilot-workflows")

    def accept_review(self, assignment, *, correction=False):
        fixture = self.fixture
        root = Path(assignment["root"])
        if correction:
            path = root / f"{assignment['pr']}.txt"
            path.write_text(path.read_text() + "parent correction\n")
        data = fixture.review(root, record=False)
        data["verification"] = self.verification(root)
        fixture.finish(data)

    def finish_parent(self):
        fixture = self.fixture
        self.deliver_stack()
        assignment = fixture.next()
        self.assertEqual((assignment["pr"], assignment["role"]), ("first", "review"))
        self.accept_review(assignment, correction=True)
        fixture.execute_stacked_fixture(fixture.next())
        self.publish(fixture.next())
        self.verify_published()
        self.publish(fixture.next())

    def start_handoff(self, role):
        fixture = self.fixture
        native = (fixture.copilot_handoff if fixture.plan["configuration"]["execution"]["provider"] ==
                  "copilot-workflows" else fixture.handoff)
        batch = native("prepare")
        native("claim", "--batch", batch["batch"])
        fixture.handoff("start", "--batch", batch["batch"], "--job", 1)
        fixture.state = fixture.cli("status", fixture.store)
        self.assertEqual(fixture.state["assignment"]["role"], role)
        return batch

    def prepare_verification(self):
        self.start_handoff("verify")

    def verify_published(self):
        fixture = self.fixture
        if fixture.state["assignment"] is None:
            self.prepare_verification()
        assignment = fixture.state["assignment"]
        self.assertEqual(assignment["role"], "verify")
        batch = assignment["handoff"]
        root = Path(assignment["root"])
        fixture.report({"commit": fixture.git("rev-parse", "HEAD", root=root),
                        "verification": self.verification(root)})
        fixture.handoff("finish", "--batch", batch, "--job", 1)
        fixture.handoff("collect", "--batch", batch)
        fixture.state = fixture.cli("status", fixture.store)

    def refresh(self, assignment):
        fixture = self.fixture
        state = development.load(fixture.store)
        settings = development.feature_settings({"cwd": state["root"]})
        prepared = development.operations.execute_refresh(state, state["active"], settings)
        self.assertEqual(prepared["outcome"], "awaiting_assessment")
        result = development.operations.execute_refresh(
            state, state["active"], settings, publish=True,
            assessment="Observed exit zero matches each fixture's approved Exit zero expectation")
        self.assertEqual(result["outcome"], "complete")
        fixture.finish(result["data"])

    def abandoned_refresh(self, *, lost_push=False):
        fixture = self.fixture
        fixture.plan["permissions"]["restack_owned_branches"] = True
        fixture.plan["limits"]["assignments"] = 40
        fixture.plan["prs"][0]["checks"] = [{
            **fixtures.CHECK, "command": "python3 -c 'import os; assert not os.environ.get(\"FAIL_REFRESH\")'"}]
        self.finish_parent()
        batch = self.start_handoff("refresh")
        before = development.load(fixture.store)
        active = before["active"]
        root = Path(active["root"])
        original = active["dependency_refresh"]["published"]["commit"]
        settings = development.feature_settings({"cwd": str(root)})
        if lost_push:
            development.operations.execute_refresh(before, active, settings)
            operation = development.operations.git_operation

            def lost_reply(checkout, *args):
                result = operation(checkout, *args)
                if "push" in args:
                    raise ValueError("Lost successful publication response")
                return result

            with patch.object(development.operations, "git_operation", side_effect=lost_reply):
                with self.assertRaisesRegex(ValueError, "Lost successful publication"):
                    development.operations.execute_refresh(
                        before, active, settings, publish=True, assessment="Approved expectations passed")
            fixture.retire_fixture()
        else:
            with patch.dict(os.environ, {"FAIL_REFRESH": "1"}):
                with self.assertRaisesRegex(ValueError, "Refresh checks failed"):
                    development.operations.execute_refresh(before, active, settings)
            fixture.report({}, outcome="blocked")
            fixture.handoff("finish", "--batch", batch["batch"], "--job", 1)
            fixture.handoff("collect", "--batch", batch["batch"])
            fixture.state = fixture.cli("status", fixture.store)
            fixture.mutate("resume", "--reason", "Retain the failed operation without repeating its effects")
        retained = fixture.git("rev-parse", "HEAD", root=root)
        self.assertNotEqual(retained, original)
        journal = fixture.store / "operations" / active["id"] / "refresh.json"
        original_journal = journal.read_bytes()
        self.assertEqual(fixture.git("rev-parse", active["dependency_refresh"]["backup_ref"], root=root), original)
        with patch.object(development.operations, "execute_refresh",
                          side_effect=AssertionError("Retired operation must not be replayed")):
            assignment = fixture.next()
        self.assertEqual((assignment["pr"], assignment["role"]), ("second", "draft-status"))
        saved = development.load(fixture.store)
        self.assertEqual(saved["attempts"][active["key"]], 1)
        self.assertEqual(saved["history"][-2]["dependency_refresh"], active["dependency_refresh"])
        self.assertEqual(saved["prs"]["second"]["published"], before["prs"]["second"]["published"])
        self.assertIsNone(saved["prs"]["second"]["accepted"])
        self.assertEqual(journal.read_bytes(), original_journal)
        self.assertEqual(fixture.git("rev-parse", "HEAD", root=root), retained)
        self.assertEqual(fixture.git("ls-remote", "origin", "refs/heads/second").split()[0],
                         retained if lost_push else original)
        fixture.finish({"commit": original, "url": before["prs"]["second"]["url"], "state": "draft",
                        "evidence": "Status only; retained original publication and abandoned refresh journal"})
        self.assertEqual((fixture.next()["pr"], fixture.state["assignment"]["role"]), ("third", "refresh"))

    def test_refresh_check_failure_collection_reaches_status_without_replay(self):
        self.abandoned_refresh()

    def test_refresh_lost_push_retirement_reaches_status_without_replay(self):
        self.abandoned_refresh(lost_push=True)

    def test_parent_correction_refreshes_published_descendants_without_merges(self):
        fixture = self.fixture
        fixture.plan["permissions"]["restack_owned_branches"] = True
        fixture.plan["limits"]["assignments"] = 40
        original = fixture.git("rev-parse", "main")
        self.finish_parent()
        for pr in ("second", "third"):
            assignment = fixture.next()
            self.assertEqual((assignment["pr"], assignment["role"]), (pr, "refresh"))
            self.refresh(assignment)
            self.accept_review(fixture.next())
            fixture.execute_stacked_fixture(fixture.next())
            self.publish(fixture.next())
            self.verify_published()
            self.publish(fixture.next())
        self.assertIsNone(fixture.next())
        self.assertEqual(fixture.state["outcome"], "completed")
        self.assertEqual(fixture.git("rev-parse", "main"), original)
        self.assertEqual(fixture.git("ls-remote", "origin", "refs/heads/main").split()[0], original)
        self.assertEqual(fixture.git("rev-list", "--merges", f"{original}..third"), "")
        for pr in fixture.plan["prs"]:
            self.assertEqual(fixture.git("diff", "--name-only", f"{pr['target']}...{pr['branch']}"),
                             f"{pr['id']}.txt")

    def assert_restack_preserves_drafts(self):
        self.finish_parent()
        fixture = self.fixture
        before = fixture.git("rev-parse", "second")
        assignment = fixture.next()
        self.assertEqual((assignment["pr"], assignment["role"]), ("second", "draft-status"))
        self.assertIn("restacking", fixture.state["prs"]["second"]["incomplete"]["reason"])
        self.assertEqual(fixture.git("rev-parse", "second"), before)

    def test_unapproved_restack_preserves_drafts(self):
        self.assert_restack_preserves_drafts()

    def test_disabled_restack_preserves_drafts(self):
        self.fixture.plan["permissions"]["restack_owned_branches"] = True
        config = self.fixture.root / ".claude/ioncache-ai-tools.local.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"features": {"autonomous-development-stack-refresh": False}}))
        self.assert_restack_preserves_drafts()

    def test_restack_race_preserves_remote_changes_and_reports_incomplete(self):
        fixture = self.fixture
        fixture.plan["limits"]["attempts"] = 1
        fixture.plan["permissions"]["restack_owned_branches"] = True
        self.finish_parent()
        assignment = fixture.next()
        self.assertEqual(assignment["role"], "refresh")
        original = assignment["dependency_refresh"]["published"]["commit"]
        tree = fixture.git("rev-parse", f"{original}^{{tree}}")
        concurrent = fixture.git("commit-tree", tree, "-p", original, "-m", "Concurrent publisher")
        fixture.git("push", "origin", f"{concurrent}:refs/heads/second")
        with self.assertRaisesRegex(ValueError, "remote head moved"):
            self.refresh(assignment)
        self.assertEqual(fixture.git("ls-remote", "origin", "refs/heads/second").split()[0], concurrent)
        saved = development.load(fixture.store)
        self.assertEqual(saved["active"]["dependency_refresh"]["published"]["commit"], original)
        fixture.finish({}, outcome="blocked")
        self.assertEqual((fixture.next()["pr"], fixture.state["assignment"]["role"]),
                         ("second", "draft-status"))
        self.assertIsNone(development.load(fixture.store)["prs"]["second"]["accepted"])


if __name__ == "__main__":
    unittest.main()
