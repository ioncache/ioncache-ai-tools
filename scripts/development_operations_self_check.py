"""Exercise approved command execution without models or external services."""

import copy
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import pytest

import development_operations as operations
import development_run as run
import development_lifecycle_self_check as lifecycle_fixtures
from self_check_support import run_main


class DevelopmentOperationsTests(unittest.TestCase):
    def setUp(self):
        self.case = lifecycle_fixtures.DraftFirstDevelopmentTests(methodName="runTest")
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.fixture = self.case.fixture
        self.fixture.plan = copy.deepcopy(self.fixture.plan)
        self.fixture.plan["tasks"][0]["checks"] = copy.deepcopy(self.fixture.plan["tasks"][0]["checks"])

    def execute(self, *, timeout=10):
        state = run.load(self.fixture.store)
        return operations.execute_verification(state, state["active"], timeout)

    def test_exact_approved_checks_produce_collectable_receipts(self):
        root = self.case.start()
        state = run.load(self.fixture.store)
        result = run_main(operations, ["checks", str(self.fixture.store),
                                      "--assignment", state["active"]["id"]],
                          env=self.fixture.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        result = json.loads(result.stdout)
        record = json.loads(Path(result["verification_receipt"]).read_bytes())
        self.assertEqual(len(record["executions"]), 1)
        self.assertEqual(record["executions"][0]["exit_code"], 0)
        self.assertEqual(set(result["verification"]), {"task:change", "pr:first"})
        data = {key: result[key] for key in ("verification", "verification_receipt")}
        data["verification_assessment"] = "Observed exit zero matches both approved expectations"
        settings = run.feature_settings({"cwd": str(root)})
        operations.require_verification(state, state["active"], data, run.capture(root), settings)
        original = Path(result["verification_receipt"]).read_bytes()
        for field, value in (("assignment", "another-assignment"), ("approval", "unapproved"),
                             ("before", "a" * 64), ("outcome", "failed")):
            with self.subTest(field=field):
                Path(result["verification_receipt"]).write_text(json.dumps({**record, field: value}))
                with self.assertRaisesRegex(ValueError, "missing, failed, interrupted or stale"):
                    operations.require_verification(state, state["active"], data, run.capture(root), settings)
        Path(result["verification_receipt"]).write_bytes(original)
        missing = copy.deepcopy(data)
        missing["verification"].pop("task:change")
        with self.assertRaisesRegex(ValueError, "every required"):
            run.jobs.verification(missing["verification"], record["expectations"], snapshot=record["after"])

    def test_failed_checks_preserve_output_and_cannot_pass(self):
        self.fixture.plan["tasks"][0]["checks"][0]["command"] = "printf 'failed-check-output'; exit 7"
        self.case.start()
        result = self.execute()
        self.assertEqual(result["outcome"], "failed")
        record = json.loads(Path(result["verification_receipt"]).read_bytes())
        self.assertEqual(record["executions"][0]["exit_code"], 7)
        self.assertIn("failed-check-output", record["executions"][0]["output"])
        self.assertEqual(result["verification"]["task:change"]["checks"][0]["result"], "failed")

    @staticmethod
    def descendant_alive(pid):
        result = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                                capture_output=True, text=True, timeout=2)
        return bool(result.stdout.strip()) and not result.stdout.lstrip().startswith("Z")

    def descendant_command(self):
        folder = self.fixture.folder / "descendant"
        folder.mkdir()
        pid_path = folder / "pid"

        def cleanup():
            if pid_path.exists():
                pid = int(pid_path.read_text())
                if self.descendant_alive(pid):
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass

        self.addCleanup(cleanup)
        child = (
            "import os, sys, time\n"
            "from pathlib import Path\n"
            "folder = Path(sys.argv[1])\n"
            "(folder / 'pid').write_text(str(os.getpid()))\n"
            "deadline = time.monotonic() + 15\n"
            "while not (folder / 'release').exists() and time.monotonic() < deadline:\n"
            "    time.sleep(0.01)\n"
            "if (folder / 'release').exists():\n"
            "    (folder / 'late-write').write_text('descendant survived command return')\n"
        )
        parent = (
            f"import subprocess, sys; "
            f"child = subprocess.Popen([sys.executable, '-c', {child!r}, {str(folder)!r}]); "
            "child.wait(timeout=20)"
        )
        return folder, shlex.join([sys.executable, "-c", parent])

    def assert_descendant_stopped(self, folder):
        self.assertTrue((folder / "pid").exists(), "The owned descendant must start before shutdown")
        pid = int((folder / "pid").read_text())
        (folder / "release").touch()
        deadline = time.monotonic() + 3
        while self.descendant_alive(pid) and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertFalse(self.descendant_alive(pid), "The descendant survived the command runner")
        self.assertFalse((folder / "late-write").exists(), "The descendant wrote after command return")
        recovered = operations.command_result(
            self.fixture.root, {"cwd": ".", "command": "printf recovered"}, 5)
        self.assertEqual((recovered["status"], recovered["exit_code"], recovered["output"]),
                         ("passed", 0, "recovered"))

    @pytest.mark.process(helpers=False)
    def test_timeout_stops_owned_descendant_before_returning_failed_receipt(self):
        folder, command = self.descendant_command()
        self.fixture.plan["tasks"][0]["checks"][0]["command"] = command
        self.case.start()
        result = self.execute(timeout=2)
        record = json.loads(Path(result["verification_receipt"]).read_bytes())
        self.assert_descendant_stopped(folder)
        self.assertEqual(record["executions"][0]["status"], "timed_out")
        self.assertEqual(result["outcome"], "failed")

    @pytest.mark.process(helpers=False)
    def test_interruption_stops_owned_descendant_before_returning_failed_receipt(self):
        folder, command = self.descendant_command()
        self.fixture.plan["tasks"][0]["checks"][0]["command"] = command
        self.case.start()
        select = operations.selectors.DefaultSelector.select

        def interrupt_after_child_starts(selector, timeout):
            if (folder / "pid").exists():
                raise KeyboardInterrupt
            return select(selector, timeout)

        with patch.object(operations.selectors.DefaultSelector, "select", interrupt_after_child_starts):
            result = self.execute(timeout=5)
        record = json.loads(Path(result["verification_receipt"]).read_bytes())
        self.assert_descendant_stopped(folder)
        self.assertEqual(record["executions"][0]["status"], "interrupted")
        self.assertEqual(record["executions"][1]["status"], "not_run")
        self.assertEqual(result["outcome"], "failed")

    @pytest.mark.process(helpers=False)
    def test_receipts_bound_output_at_byte_limit_and_drain_verbose_commands(self):
        limit = operations.OUTPUT_BYTES
        cases = {
            "below": (f"b'A' * {limit - 1}", b"A" * (limit - 1)),
            "exact": (f"b'B' * {limit}", b"B" * limit),
            "above": (f"b'C' * {limit + 1}", b"C" * (limit + 1)),
            "verbose": (f"b'D' * {limit * 128}", b"D" * (limit * 128)),
            "multibyte": (f"b'E' * {limit - 1} + chr(0x20ac).encode('utf-8')",
                          b"E" * (limit - 1) + chr(0x20ac).encode("utf-8")),
        }
        checks = []
        for name, (expression, _) in cases.items():
            code = f"import sys; sys.stdout.buffer.write({expression}); sys.stdout.buffer.flush()"
            if name == "verbose":
                code += f"; sys.stderr.buffer.write(b'F' * {limit * 128})"
            checks.append({"name": name, "command": shlex.join([sys.executable, "-c", code]),
                           "cwd": ".", "expected": "Exit zero after draining all output"})
        self.fixture.plan["tasks"][0]["checks"] = checks
        self.case.start()
        result = self.execute(timeout=5)
        path = Path(result["verification_receipt"])
        record = json.loads(path.read_bytes())
        self.assertEqual(result["outcome"], "passed")
        executions = {item["command"]: item for item in record["executions"]}
        for check in checks:
            with self.subTest(case=check["name"]):
                output = cases[check["name"]][1]
                observed = executions[check["command"]]
                self.assertEqual((observed["status"], observed["exit_code"]), ("passed", 0))
                self.assertEqual(observed["output"], output[:limit].decode("utf-8", errors="replace"))
                self.assertEqual(observed["output_truncated"], len(output) > limit)
        self.assertLess(path.stat().st_size, limit * (len(cases) + 1))

    def test_check_generated_source_drift_is_not_verified(self):
        self.fixture.plan["tasks"][0]["checks"][0]["command"] = "printf changed > app.txt"
        root = self.case.start()
        result = self.execute()
        record = json.loads(Path(result["verification_receipt"]).read_bytes())
        self.assertNotEqual(record["before"], record["after"])
        self.assertEqual(result["outcome"], "failed")
        self.assertEqual((root / "app.txt").read_text(), "changed")
        self.assertTrue(all(check["result"] == "failed" for value in result["verification"].values()
                            for check in value["checks"]))

    def test_escaped_cwd_and_stale_assignment_do_not_execute_commands(self):
        self.fixture.plan["tasks"][0]["checks"][0].update(cwd="outside", command="touch unwanted")
        root = self.case.start()
        (root / "outside").symlink_to(self.fixture.folder, target_is_directory=True)
        result = self.execute()
        record = json.loads(Path(result["verification_receipt"]).read_bytes())
        self.assertEqual(record["executions"][0]["status"], "unavailable")
        self.assertFalse((self.fixture.folder / "unwanted").exists())
        paths = list((self.fixture.store / "operations").rglob("checks-*.json"))
        result = run_main(operations, ["checks", str(self.fixture.store), "--assignment", "A9999"],
                          env=self.fixture.env)
        self.assertEqual(result.returncode, 2)
        self.assertIn("no longer owns", result.stderr)
        self.assertEqual(list((self.fixture.store / "operations").rglob("checks-*.json")), paths)

    def test_disabled_runner_retains_manual_verification_and_other_safeguards(self):
        config = self.fixture.root / ".claude/ioncache-ai-tools.local.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"features": {operations.CHECK_FEATURE: False}}))
        root = self.case.start()
        result = run_main(operations, ["checks", str(self.fixture.store),
                                      "--assignment", self.fixture.state["assignment"]["id"]],
                          env=self.fixture.env)
        self.assertEqual(result.returncode, 2)
        self.assertIn("disabled", result.stderr)
        self.assertIn("did not pass", self.fixture.finish(
            {"verification": self.case.verification(root, result="failed")}, ok=False))
        self.fixture.finish({"verification": self.case.verification(root)})
        self.assertEqual(self.fixture.next()["role"], "commit")

    def test_publication_is_observed_before_owned_state_is_promoted(self):
        self.fixture.plan["repository"]["url"] = "https://github.com/fixture/project.git"
        self.fixture.git("remote", "set-url", "origin", self.fixture.plan["repository"]["url"])
        root = self.case.start()
        self.fixture.finish({"verification": self.case.verification(root)})
        self.fixture.execute_fixture(self.fixture.next())
        self.fixture.next()
        state = run.load(self.fixture.store)
        assignment = state["active"]
        settings = run.feature_settings({"cwd": state["root"]})
        settings = SimpleNamespace(catalog=settings.catalog,
                                   disabled=settings.disabled - {operations.PUBLICATION_FEATURE})
        data = {"url": "https://github.com/fixture/project/pull/1", "state": "draft",
                "commit": self.fixture.git("rev-parse", "HEAD", root=root), "evidence": "Fake API boundary"}
        pull = {"state": "open", "draft": True, "html_url": data["url"],
                "head": {"sha": data["commit"], "ref": "fixture-feature",
                         "repo": {"full_name": "fixture/project"}},
                "base": {"ref": "main", "repo": {"full_name": "fixture/project"}}}
        with patch.object(run.audit, "api", return_value=pull) as api:
            with self.assertRaisesRegex(ValueError, "approved repository"):
                run.delivery_result(state, assignment, {**data, "url": data["url"].replace(
                    "/fixture/", "/another/")}, settings)
            api.assert_not_called()
        cases = [
            {**pull, "state": "closed"}, {**pull, "draft": False},
            {**pull, "head": {**pull["head"], "sha": "a" * 40}},
            {**pull, "head": {**pull["head"], "ref": "another-branch"}},
            {**pull, "base": {**pull["base"], "ref": "another-base"}},
        ]
        for observed in cases:
            with self.subTest(observed=observed), patch.object(run.audit, "api", return_value=observed):
                with self.assertRaises(ValueError):
                    run.delivery_result(state, assignment, data, settings)
                self.assertIsNone(state["prs"]["first"]["url"])
                self.assertNotIn("published", state["prs"]["first"])
        with patch.object(run.audit, "api", side_effect=OSError("PR not found")):
            with self.assertRaisesRegex(OSError, "PR not found"):
                run.delivery_result(state, assignment, data, settings)
        with patch.object(run.audit, "api", return_value=pull):
            run.delivery_result(state, assignment, data, settings)
        self.assertEqual(state["prs"]["first"]["published"]["observation"]["commit"], data["commit"])

    def test_materialization_cli_writes_bound_evidence_without_advancing_or_changing_reports(self):
        fixture = self.fixture
        root = self.case.published_first()
        fixture.next()
        snapshot = run.plan.digest(run.plan.encode(run.capture(root)))
        paths, phase = fixture.review_records(root, snapshot)
        original = json.loads(Path(paths["handoff"]).read_bytes())
        state = run.load(fixture.store)
        batch = {"id": "B000001", "assignment": state["active"]["id"], "status": "collected",
                 "spec": {"store": str(fixture.store), "jobs": []}, "submitted": {}}
        sources = [({"role": "reviewer", "packet": item["packet"],
                     "result_file": item["packet"]["result_file"]}, item["result"]) for item in original["attempts"]]
        adjudicator = str(Path(paths["plan"]).with_name("adjudicator.json"))
        sources.append(({"role": "adjudicator", "result_file": adjudicator},
                        {"outcome": "complete", "snapshot": snapshot, "phase_identity": phase["identity"],
                         "summary": "Independent fixture assessment, no candidates", "worker": None}))
        for number, (job, report) in enumerate(sources, 1):
            content = run.plan.encode(report)
            identity = run.plan.digest(content)
            archive = fixture.store / "handoffs" / batch["id"] / f"{number}-{identity}.json"
            archive.parent.mkdir(parents=True, exist_ok=True)
            archive.write_bytes(content)
            batch["spec"]["jobs"].append(job)
            batch["submitted"][str(number)] = {"sha256": identity}
        state["handoffs"] = {batch["id"]: batch}
        run.save(fixture.store, state)
        lifecycle_fixtures.fixtures.handoffs.executor.pin(fixture.store)
        selection = Path(paths["plan"]).with_name("selection.json")
        selection.write_text(json.dumps({"active": [item["packet"]["result_file"] for item in original["attempts"]],
                                         "other_reports": [adjudicator]}))
        checks = selection.with_name("checks.json")
        checks.write_text(json.dumps([{"name": "fixture", "result": "passed",
                                       "evidence": "Observed the approved fixture command"}]))
        args = [str(fixture.store), "--assignment", state["active"]["id"], "--plan", paths["plan"],
                "--selection", str(selection), "--checks", str(checks)]
        before = (fixture.store / "RUN.json").read_bytes()
        result = run_main(run.review_acceptance, args, env=fixture.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        result = json.loads(result.stdout)
        self.assertTrue(result["check"]["structurally_complete"])
        payload = json.loads(Path(result["ledger_payload"]).read_bytes())
        handoff = json.loads(Path(result["handoff"]).read_bytes())
        self.assertEqual(payload["type"], "review_done")
        run.review_acceptance.require_passes(payload, handoff)
        self.assertEqual((fixture.store / "RUN.json").read_bytes(), before)
        self.assertEqual(json.loads(Path(paths["handoff"]).read_bytes()), original)
        config = Path(fixture.env["HOME"]) / ".claude/ioncache-ai-tools.local.json"
        features = json.loads(config.read_text())
        features["features"][run.review_acceptance.MATERIALIZATION_FEATURE] = False
        config.write_text(json.dumps(features))
        rejected = run_main(run.review_acceptance, args, env=fixture.env)
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("Materialization is disabled", rejected.stderr)
        self.assertEqual((fixture.store / "RUN.json").read_bytes(), before)
        assignment = run.request(state, run.feature_settings({"cwd": state["root"]}))
        prompt = run.jobs.instructions(assignment, {"role": "review-owner"}, str(fixture.store / "executor"))
        self.assertNotIn("--selection <selection.json>", prompt)

    def test_refresh_requires_checks_assessment_and_an_unchanged_exact_lease(self):
        fixture = self.fixture
        fixture.plan["permissions"]["restack_owned_branches"] = True
        self.case.finish_parent()
        fixture.next()
        state = run.load(fixture.store)
        assignment = state["active"]
        root = Path(assignment["root"])
        settings = run.feature_settings({"cwd": state["root"]})
        original = assignment["dependency_refresh"]["published"]["commit"]
        refused = copy.deepcopy(state)
        refused["manifest"]["permissions"]["restack_owned_branches"] = False
        with self.assertRaisesRegex(ValueError, "not approved"):
            operations.execute_refresh(refused, assignment, settings)
        generated = root / "untracked-check-output"
        generated.write_text("Retain local output")
        with self.assertRaisesRegex(ValueError, "clean owned worktree"):
            operations.execute_refresh(state, assignment, settings)
        self.assertEqual(generated.read_text(), "Retain local output")
        generated.unlink()
        prepared = operations.execute_refresh(state, assignment, settings)
        self.assertEqual(prepared["outcome"], "awaiting_assessment")
        self.assertEqual(operations.remote_head(root, "origin", "second"), original)
        with self.assertRaisesRegex(ValueError, "non-empty text"):
            operations.execute_refresh(state, assignment, settings, publish=True)
        original_git = operations.git_operation
        concurrent = fixture.git("commit-tree", fixture.git("rev-parse", f"{original}^{{tree}}"),
                                 "-p", original, "-m", "Concurrent fixture publisher")

        def race_before_push(directory, *arguments):
            if arguments[0] == "push":
                fixture.git("push", "origin", f"{concurrent}:refs/heads/second")
            return original_git(directory, *arguments)

        with patch.object(operations, "git_operation", side_effect=race_before_push):
            with self.assertRaisesRegex(ValueError, "stale info|rejected"):
                operations.execute_refresh(state, assignment, settings, publish=True,
                                           assessment="Fixture checks satisfy the approved expectations")
        self.assertEqual(operations.remote_head(root, "origin", "second"), concurrent)
        self.assertEqual(fixture.git("rev-parse", assignment["dependency_refresh"]["backup_ref"], root=root),
                         assignment["before"]["head"])
        with self.assertRaisesRegex(ValueError, "lease changed"):
            operations.execute_refresh(state, assignment, settings, publish=True,
                                       assessment="Original checks still available; no new lease")

    def prepared_refresh(self):
        self.fixture.plan["permissions"]["restack_owned_branches"] = True
        self.case.finish_parent()
        self.fixture.next()
        state = run.load(self.fixture.store)
        settings = run.feature_settings({"cwd": state["root"]})
        prepared = operations.execute_refresh(state, state["active"], settings)
        self.assertEqual(prepared["outcome"], "awaiting_assessment")
        return state, settings, prepared["data"]

    def test_refresh_rejects_all_extra_push_destinations_before_remote_contact(self):
        state, settings, prepared = self.prepared_refresh()
        fixture = self.fixture
        assignment = state["active"]
        root = Path(assignment["root"])
        approved = state["manifest"]["repository"]["url"]
        extra = fixture.folder / "unapproved.git"
        fixture.git("clone", "--bare", approved, str(extra))
        original = assignment["dependency_refresh"]["published"]["commit"]
        self.assertEqual(fixture.git("rev-parse", "refs/heads/second", root=extra), original)
        fixture.git("remote", "set-url", "--add", "--push", "origin", approved)
        fixture.git("remote", "set-url", "--add", "--push", "origin", str(extra))
        with patch.object(operations, "git_operation", wraps=operations.git_operation) as calls:
            with self.assertRaisesRegex(ValueError, "destination"):
                operations.execute_refresh(state, assignment, settings, publish=True,
                                           assessment="Approved checks passed")
        self.assertFalse(any(call.args[1] in ("push", "fetch", "ls-remote")
                             for call in calls.call_args_list))
        for remote in (Path(approved), extra):
            self.assertEqual(fixture.git("rev-parse", "refs/heads/second", root=remote), original)
        fixture.git("config", "--unset-all", "remote.origin.pushurl")
        fixture.git("config", "remote.origin.pushurl", approved)
        fixture.git("config", f"url.{extra}.pushInsteadOf", approved)
        completed = operations.execute_refresh(state, assignment, settings, publish=True,
                                               assessment="Approved checks passed")
        self.assertEqual(completed["outcome"], "complete")
        self.assertEqual(operations.remote_head(root, approved, "second"), prepared["commit"])
        self.assertEqual(fixture.git("rev-parse", "refs/heads/second", root=extra), original)

    def test_refresh_rejects_effective_push_and_fetch_url_rewrites_before_contact(self):
        state, settings, _ = self.prepared_refresh()
        fixture = self.fixture
        assignment = state["active"]
        approved = state["manifest"]["repository"]["url"]
        extra = fixture.folder / "unapproved.git"
        fixture.git("clone", "--bare", approved, str(extra))
        configurations = [
            [("remote.origin.pushurl", str(extra))],
            [(f"url.{extra}.pushInsteadOf", approved)],
            [(f"url.{extra}.insteadOf", approved)],
            [("remote.origin.pushurl", "fixture-push-alias"),
             (f"url.{extra}.insteadOf", "fixture-push-alias")],
        ]
        for configuration in configurations:
            with self.subTest(configuration=configuration):
                for key, value in configuration:
                    fixture.git("config", "--add", key, value)
                try:
                    with patch.object(operations, "git_operation", wraps=operations.git_operation) as calls:
                        with self.assertRaisesRegex(ValueError, "destination"):
                            operations.execute_refresh(state, assignment, settings, publish=True,
                                                       assessment="Approved checks passed")
                    self.assertFalse(any(call.args[1] in ("push", "fetch", "ls-remote")
                                         for call in calls.call_args_list))
                finally:
                    for key, _ in configuration:
                        fixture.git("config", "--unset-all", key)

    def test_refresh_does_not_publish_eligible_tags_when_follow_tags_is_enabled(self):
        state, settings, prepared = self.prepared_refresh()
        fixture = self.fixture
        root = Path(state["active"]["root"])
        approved = Path(state["manifest"]["repository"]["url"])
        before = fixture.git("for-each-ref", "--format=%(refname) %(objectname)", root=approved).splitlines()
        fixture.git("tag", "-a", "local-only", "-m", "Unpublished fixture annotation", prepared["commit"], root=root)
        fixture.git("config", "push.followTags", "true", root=root)
        completed = operations.execute_refresh(state, state["active"], settings, publish=True,
                                               assessment="Approved checks passed")
        self.assertEqual(completed["outcome"], "complete")
        self.assertEqual(fixture.git("tag", "--list", "local-only", root=root), "local-only")
        self.assertEqual(fixture.git("tag", "--list", root=approved), "")
        after = fixture.git("for-each-ref", "--format=%(refname) %(objectname)", root=approved).splitlines()
        expected = [f"refs/heads/second {prepared['commit']}" if row.startswith("refs/heads/second ") else row
                    for row in before]
        self.assertEqual(after, expected)

    def test_interrupted_refresh_and_failed_checks_resume_without_rebasing_or_republishing(self):
        fixture = self.fixture
        fixture.plan["permissions"]["restack_owned_branches"] = True
        self.case.finish_parent()
        fixture.next()
        state = run.load(fixture.store)
        assignment = state["active"]
        root = Path(assignment["root"])
        settings = run.feature_settings({"cwd": state["root"]})
        original = assignment["dependency_refresh"]["published"]["commit"]
        git = operations.git_operation

        def lose_rebase_reply(directory, *arguments):
            result = git(directory, *arguments)
            if "rebase" in arguments:
                raise OSError("Lost reply after completed rebase")
            return result

        with patch.object(operations, "git_operation", side_effect=lose_rebase_reply):
            with self.assertRaisesRegex(OSError, "Lost reply"):
                operations.execute_refresh(state, assignment, settings)
        rebased = fixture.git("rev-parse", "HEAD", root=root)
        self.assertNotEqual(rebased, original)
        failed = {"status": "failed", "exit_code": 7, "output": "Fixture check execution failed"}
        with patch.object(operations, "command_result", return_value=failed):
            with self.assertRaisesRegex(ValueError, "checks failed"):
                operations.execute_refresh(state, assignment, settings)
        self.assertEqual(operations.remote_head(root, "origin", "second"), original)
        prepared = operations.execute_refresh(state, assignment, settings)
        self.assertEqual(prepared["data"]["commit"], rebased)
        self.assertEqual(fixture.git("rev-parse", assignment["dependency_refresh"]["backup_ref"], root=root), original)
        remote_head = operations.remote_head
        parent_branch = fixture.plan["prs"][0]["branch"]
        with patch.object(operations, "remote_head", side_effect=lambda directory, remote, branch:
                          "a" * 40 if branch == parent_branch else remote_head(directory, remote, branch)):
            with self.assertRaisesRegex(ValueError, "Prerequisite remote head moved"):
                operations.execute_refresh(state, assignment, settings, publish=True, assessment="Checks passed")

        def lose_push_reply(directory, *arguments):
            result = git(directory, *arguments)
            if arguments[0] == "push":
                raise OSError("Lost reply after completed push")
            return result

        with patch.object(operations, "git_operation", side_effect=lose_push_reply):
            with self.assertRaisesRegex(OSError, "Lost reply"):
                operations.execute_refresh(state, assignment, settings, publish=True,
                                           assessment="Observed exit zero matches approved expectations")
        self.assertEqual(remote_head(root, "origin", "second"), rebased)
        with patch.object(operations, "git_operation", wraps=git) as calls:
            completed = operations.execute_refresh(state, assignment, settings)
        self.assertEqual(completed["outcome"], "complete")
        self.assertFalse(any(call.args[1] == "push" or "rebase" in call.args for call in calls.call_args_list))
        fixture.finish(completed["data"])
        self.assertEqual(fixture.next()["role"], "review")

    def test_conflicting_refresh_preserves_backup_and_allows_owned_resolution(self):
        fixture = self.fixture
        fixture.plan["permissions"]["restack_owned_branches"] = True
        self.case.finish_parent()
        fixture.next()
        state = run.load(fixture.store)
        assignment = state["active"]
        root = Path(assignment["root"])
        (root / "first.txt").write_text("Conflicting child edit\n")
        fixture.git("add", "first.txt", root=root)
        fixture.git("commit", "-qm", "Fixture child edit before its refresh", root=root)
        fixture.git("push", "origin", "HEAD:refs/heads/second", root=root)
        assignment["before"] = run.capture(root)
        original = assignment["before"]["head"]
        assignment["dependency_refresh"]["published"]["commit"] = original
        settings = run.feature_settings({"cwd": state["root"]})
        with self.assertRaisesRegex(ValueError, "conflict|CONFLICT|could not apply"):
            operations.execute_refresh(state, assignment, settings)
        self.assertEqual(operations.remote_head(root, "origin", "second"), original)
        self.assertEqual(fixture.git("rev-parse", assignment["dependency_refresh"]["backup_ref"], root=root), original)
        self.assertIn("first.txt", fixture.git("diff", "--name-only", "--diff-filter=U", root=root))
        (root / "first.txt").write_text("Conflicting child edit\nparent correction\n")
        fixture.git("add", "first.txt", root=root)
        fixture.git("-c", "core.editor=true", "rebase", "--continue", root=root)
        prepared = operations.execute_refresh(state, assignment, settings)
        self.assertEqual(prepared["outcome"], "awaiting_assessment")
        completed = operations.execute_refresh(state, assignment, settings, publish=True,
                                               assessment="Fixture checks passed after owned conflict resolution")
        self.assertEqual(completed["outcome"], "complete")


if __name__ == "__main__":
    unittest.main()
