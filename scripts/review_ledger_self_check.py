#!/usr/bin/env python3
"""Exercise persisted ledger transitions, retaining explicit real-process boundary tests."""

from contextlib import contextmanager
import fcntl
import io
import json
from itertools import count, product
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import review_ledger
import review_ownership
import review_history
import review_options
import review_assignments

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import pytest
from self_check_support import language_gated_catalog, run_main, uses_process


HELPER = Path(__file__).with_name("review_ledger.py")
PASSES = [{"name": "correctness", "worker": "independent-reviewer",
           "result": "complete", "evidence": "Traced fixture callers and requirements"}]
CHECKS = [{"name": "fixture check", "result": "passed", "evidence": "Fixture assertion passed"}]
WORKER_IDS = count()


def coordinated_pass(snapshot, mode, strategy="specialists", *, review_type="correctness"):
    return {**PASSES[0], "name": review_type,
            "worker": f"{mode}-{review_type}-specialist-{next(WORKER_IDS)}",
            "evidence": json.dumps({
                "assignment": review_type, "review_type": review_type,
                "instruction_set": {"sources": [f"fixture/{review_type}.md"],
                                    "identity": f"fixture-{review_type}-instructions"},
                "snapshot": snapshot, "mode": mode, "strategy": strategy,
                "result_file": f"/private/review-fixture/{review_type}.json",
                "review_options": review_options.parse_options("review-validate-fix-loop", [
                    "--model-selection", "configured", "--lead-model", "fixture-lead",
                    "--fallback", "configured", "--strategy", strategy,
                ]),
                "selection": {"requested": "configured default", "selected": "configured default",
                              "actual": "unknown", "reason": "Discovery unavailable in fixture",
                              "availability_source": "unavailable",
                              "suitability_source": "unavailable", "constraints": [],
                              "limitations": ["Actual model not exposed"]},
                "coverage": ["Read app.txt in full; traced fixture callers and requirements"],
                "limitations": []})}


class ReviewLedgerTests(unittest.TestCase):
    def setUp(self):
        """Isolate Git configuration and files so fixtures cannot affect a real project."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name).resolve()
        self.root = self.folder / "repository"
        self.root.mkdir()
        self.cwd = self.root
        self.env = {**os.environ, "HOME": str(self.folder / "home"),
                    "XDG_STATE_HOME": str(self.folder / "state"),
                    "CODEX_HOME": str(self.folder / "home/.codex"),
                    "COPILOT_HOME": str(self.folder / "home/.copilot"), "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": os.devnull, "PYTHONDONTWRITEBYTECODE": "1"}
        for key in list(self.env):
            if key.startswith(("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")):
                self.env.pop(key)
        environment = patch.dict(os.environ, self.env, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        self.storage = review_ledger.storage(self.root)
        if hasattr(self, "repository_seed"):
            shutil.copytree(self.repository_seed, self.root, dirs_exist_ok=True)
        else:
            self.git("init", "-q")
            self.git("config", "user.name", "Ledger fixture")
            self.git("config", "user.email", "fixture@example.invalid")
            (self.root / "app.txt").write_text("before\n")
            (self.root / ".gitignore").write_text(".review-loop/\nignored.txt\n")
            self.git("add", ".")
            self.git("commit", "-qm", "fixture")
        self.state = None

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, env=self.env,
                              check=True, capture_output=True).stdout

    def cli(self, args, event=None, ok=True):
        """Reload persisted state through the entry point, or a marked real process.

        Successful calls return decoded JSON; expected failures return stderr
        only after checking exit 2 and an empty protocol stream.
        """
        result = run_main(review_ledger, args, cwd=self.cwd, env=self.env,
                          input=json.dumps(event), process=uses_process(self))
        if not ok:
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertIn("review-ledger:", result.stderr)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def init(self, *args):
        """Retain the helper's run path so later calls exercise the same durable ledger."""
        self.state = self.cli(["init", "--objective", "Correct fixture behavior",
                               "--scope", "repository", *args])
        self.ledger = self.state["ledger"]

    def event(self, kind, **values):
        return {"type": kind, "actor": "fixture-coordinator",
                "reason": "Supported by fixture evidence", **values}

    def send(self, kind, **values):
        """Advance the fixture revision only after the CLI accepts an event."""
        self.state = self.cli(["apply", self.ledger, "--revision",
                               str(self.state["revision"])], self.event(kind, **values))
        return self.state

    def reject(self, kind, **values):
        """Require an explicit protocol failure without advancing fixture state."""
        return self.cli(["apply", self.ledger, "--revision",
                         str(self.state["revision"])], self.event(kind, **values), ok=False)

    def review(self):
        self.send("start_review")
        self.send("review_done", passes=PASSES, checks=CHECKS)

    def finding(self, key="behavior"):
        self.send("finding", key=key, summary="Incorrect fixture behavior",
                  locations=["app.txt:1"], severity="High", evidence=["Reproduced failure"])

    def decide(self, key="F001", disposition="open", validation="valid"):
        self.send("decision", id=key, validation=validation, disposition=disposition,
                  severity="High", evidence=["Compared fixture against its requirement"])

    def fix(self, result="applied"):
        """Give every attempt distinct file bytes so applied-fix checks see a real delta."""
        self.send("start_fix", findings=["F001"], files=["app.txt"])
        (self.root / "app.txt").write_text(f"fixed {self.state['revision']}\n")
        self.send("fix_done", results={"F001": {"result": result, "evidence": "Edited fixture"}},
                  checks=CHECKS)
        self.send("fixes_reviewed", passes=PASSES)

    def test_cached_invalidation_retains_failed_stop_without_readable_objects_or_closure(self):
        self.init()
        self.review()
        self.finding()
        self.decide(disposition="ignored")
        self.send("advance")
        accepted = self.cli(["status", self.ledger])
        self.assertEqual(accepted["outcome"], "completed_with_exceptions")
        self.assertIsNone(review_ledger.cached_invalidation(self.root, self.ledger, accepted))
        self.send("stop", outcome="failed")
        path = Path(self.ledger)
        next((path.parent / "objects").iterdir()).unlink()
        self.assertIn("abandon", self.cli(["status", self.ledger], ok=False))
        (path.parent / "ABANDONED.json").write_bytes(b"damaged closure")
        before = json.loads(json.dumps(accepted))
        self.assertIn("failed", review_ledger.cached_invalidation(self.root, self.ledger, accepted))
        self.assertEqual(accepted, before)

    @pytest.mark.state_logic
    def test_reconcile_reconfirms_verified_fix_without_another_edit(self):
        self.init("--max-loops", "2", "--max-fix-cycles", "1")
        self.review()
        self.finding()
        self.decide()
        self.fix()
        self.decide(disposition="fixed")
        self.send("advance")
        before = (self.root / "app.txt").read_bytes()
        self.send("reconcile", evidence=["Required category coverage changed"])
        self.review()
        self.decide(disposition="fixed")
        self.send("advance")
        self.assertEqual(self.state["outcome"], "completed")
        self.assertEqual(len(self.state["loops"]), 2)
        self.assertEqual(sum(len(loop["cycles"]) for loop in self.state["loops"]), 1)
        self.assertEqual((self.root / "app.txt").read_bytes(), before)
        self.assertEqual(self.cli(["status", self.ledger])["outcome"], "completed")

    def phase_plan(self, kind):
        features = {row["feature"]: True for row in review_assignments.catalog()["categories"]}
        request = {
            "objective": "Correct fixture behavior", "kind": kind, "target": "repository",
            "base": self.git("rev-parse", "HEAD").decode().strip(),
            "snapshot": self.cli(["fingerprint"])["snapshot"], "root": str(self.root),
            "files": ["app.txt"], "constraints": ["Offline fixture; no model launches"],
            "language_inventory": {
                "app.txt": {"languages": [], "evidence": "Plain-text transition fixture, no source code"},
            },
            "scratch_directory": str(self.root.with_name(self.root.name + "-uncreated-private")),
            "review_options": {"configuration": {"skill_enabled": True, "review_features": features}},
        }
        if kind == "focused":
            cycle = self.state["loops"][-1]["cycles"][-1]
            request["correction"] = {
                "before": cycle["before"], "after": cycle["after"],
                "delta": self.cli(["diff", self.ledger, "--from", cycle["before"],
                                  "--to", cycle["after"]]),
            }
        return review_assignments.prepare(request)

    @pytest.mark.state_logic
    def test_focused_completion_keeps_one_full_loop_and_versioned_policy(self):
        self.init("--completion-policy", "focused", "--max-loops", "1")
        self.review()
        self.finding()
        self.decide()
        self.fix()
        self.decide(disposition="fixed")
        self.send("advance")
        report = self.cli(["status", self.ledger])
        self.assertEqual(report["outcome"], "completed")
        self.assertEqual(report["completion_policy"], "focused")
        self.assertEqual(len(report["loops"]), 1)
        ledger = json.loads(Path(self.ledger).read_text())
        self.assertEqual(ledger["schema"], 2)
        self.assertEqual(ledger["completion"], {"version": 1, "policy": "focused"})
        ledger["completion"]["policy"] = "full"
        Path(self.ledger).write_text(json.dumps(ledger))
        self.assertIn("freshness", self.cli(["status", self.ledger], ok=False))

    @pytest.mark.state_logic
    def test_completion_versions_cannot_reinterpret_legacy_or_future_history(self):
        self.init("--completion-policy", "full", "--max-loops", "1")
        self.review()
        self.finding()
        self.decide()
        self.fix()
        self.decide(disposition="fixed")
        self.send("advance")
        original = json.loads(Path(self.ledger).read_text())
        self.assertEqual(original["schema"], 1)
        self.assertNotIn("completion", original)
        self.assertEqual(self.state["outcome"], "limit_reached")
        amended = {**original, "completion": {"version": 1, "policy": "focused"}}
        with self.assertRaisesRegex(ValueError, "Expected fields"):
            review_ledger.replay(amended)
        amended["schema"] = 2
        amended["completion"]["version"] = 2
        with self.assertRaisesRegex(ValueError, "policy version"):
            review_ledger.replay(amended)
        self.assertEqual(self.cli(["inspect", self.ledger])["outcome"], "limit_reached")

    @pytest.mark.state_logic
    def test_focused_completion_does_not_bypass_pending_failed_or_stopped_work(self):
        self.init("--completion-policy", "focused", "--max-loops", "1")
        self.review()
        self.finding()
        self.decide()
        self.send("start_fix", findings=["F001"], files=["app.txt"])
        (self.root / "app.txt").write_text("attempted fix\n")
        self.send("fix_done", results={"F001": {"result": "applied", "evidence": "Fixture edit"}},
                  checks=[{**CHECKS[0], "result": "failed"}])
        self.send("fixes_reviewed", passes=PASSES)
        self.assertIn("checks did not pass", self.reject(
            "decision", id="F001", validation="valid", disposition="fixed",
            severity="High", evidence=["Not successful"]))
        self.assertIn("applied fix", self.reject("advance"))
        self.send("stop", outcome="interrupted")
        self.assertIn("stopped", self.reject("advance"))
        self.assertEqual(self.cli(["status", self.ledger])["outcome"], "interrupted")

    @pytest.mark.state_logic
    def test_failed_focused_verification_can_recover_with_counted_full_confirmation(self):
        self.init("--completion-policy", "focused", "--max-loops", "2")
        self.review()
        self.finding()
        self.decide()
        self.send("start_fix", findings=["F001"], files=["app.txt"])
        (self.root / "app.txt").write_text("first correction\n")
        self.send("fix_done", results={"F001": {"result": "applied", "evidence": "Fixture edit"}},
                  checks=[{**CHECKS[0], "result": "failed"}])
        self.send("fixes_reviewed", passes=PASSES)
        self.decide(disposition="fix_failed")
        self.send("advance")
        self.fix()
        self.decide(disposition="fixed")
        self.assertIn("Earlier correction verification incomplete", self.reject("advance"))
        self.send("reconcile", evidence=["Full confirmation needed after earlier verification failure"])
        self.review()
        self.decide(disposition="fixed")
        self.send("advance")
        self.assertEqual(self.state["outcome"], "completed")
        self.assertEqual(len(self.state["loops"]), 2)
        self.assertEqual(len(self.state["loops"][0]["cycles"]), 2)
        self.assertEqual(self.cli(["status", self.ledger])["outcome"], "completed")

    @staticmethod
    def development_coverage(files):
        return {
            "files": files, "isolation": "uncontaminated", "boundary_traces": [],
            "boundary_coverage": "This isolated ledger fixture has no runtime boundaries.",
            "read_log": [{"path": name, "how": "whole", "evidence": "Offline complete-read fixture"}
                         for name in files],
        }

    def development_phase(self, kind, store, request_updates=None, *, unknown_workers=False):
        phase = self.phase_plan(kind)
        request = phase["request"]
        request["review_options"]["configuration"]["incremental_adjudication_enabled"] = False
        request.update(request_updates or {})
        request["scratch_directory"] = str(store / "reports")
        request["run_id"] = Path(self.ledger).parent.name
        if kind == "focused":
            request["correction"]["impact"] = {
                "status": "complete", "files": request["files"],
                "evidence": ["Traced all changed paths and their callers in this offline fixture"],
            }
        phase = review_assignments.prepare(request)
        prefix = phase["phase_id"]
        attempts = []
        for key, packet in phase["packets"].items():
            worker = None if unknown_workers else f"{prefix}-{key}"
            attempts.append({
                "id": packet["assignment"], "round": 0, "packet": packet, "worker": worker,
                "observation": {"kind": "caller", "source": "Offline seam fixture"},
                "result": {"assignment": packet["assignment"], "review_type": key,
                           "instruction_set": packet["instruction_set"]["identity"],
                           "packet_identity": packet["identity"], "snapshot": packet["snapshot"],
                           "origin": "specialist", "selection": {"actual": "fixture"}, "worker": worker,
                           "outcome": "complete", "coverage": self.development_coverage(packet["scope_files"]),
                           "candidates": [], "limitations": []},
            })
        handoff = {
            "history_complete": True, "attempts": attempts,
            "active": {item["packet"]["review_type"]: [item["id"]] for item in attempts},
            "other_workers": [{"role": "adjudicator",
                               "worker": None if unknown_workers else f"{prefix}-adjudicator"}],
        }
        if kind == "focused":
            correction = request["correction"]
            handoff["other_workers"].append({
                "role": "validator", "worker": None if unknown_workers else f"{prefix}-validator",
                "impact_assessment": {
                    "before": correction["before"], "after": correction["after"],
                    **correction["impact"],
                },
            })
        for index, other in enumerate(handoff["other_workers"]):
            other["result_file"] = str(store / "reports" / f"{prefix}-other-{index}.json")
            other["result"] = {"outcome": "complete", "summary": "Offline independent assessment",
                               "snapshot": request["snapshot"], "phase_identity": phase["identity"],
                               **{key: other[key] for key in ("worker", "impact_assessment") if key in other}}
        paths = {key: str(store / "reports" / f"{prefix}-{key}.json") for key in ("plan", "handoff")}
        for key, value in (("plan", phase), ("handoff", handoff)):
            Path(paths[key]).parent.mkdir(parents=True, exist_ok=True)
            Path(paths[key]).write_text(json.dumps(value))
        passes = [{"name": item["packet"]["review_type"],
                   "worker": item["worker"] or "unobserved (non-identity marker)",
                   "result": "complete", "evidence": paths["handoff"]} for item in attempts]
        return paths, phase, handoff, passes

    def development_state(self, store):
        state = {"store": str(store), "handoffs": {}}
        for path in sorted((store / "reports").glob("*-handoff.json")):
            handoff = json.loads(path.read_text())
            sources = [({"role": "reviewer", "packet": item["packet"],
                         "result_file": item["packet"]["result_file"]}, item["result"])
                       for item in handoff["attempts"]]
            sources.extend(({"role": item["role"], "result_file": item["result_file"]}, item["result"])
                           for item in handoff["other_workers"])
            self.retain_development_batch(state, sources, path.stem)
        return state

    def retain_development_batch(self, state, sources, batch_id=None):
        batch_id = batch_id or f"B{len(state['handoffs']) + 1:06d}"
        batch = {"id": batch_id, "assignment": "A1", "status": "collected",
                 "spec": {"store": state["store"], "jobs": []}, "started": {}, "submitted": {}}
        for number, (job, result) in enumerate(sources, 1):
            batch["spec"]["jobs"].append(job)
            batch["started"][str(number)] = {"revision": number}
            if result is None:
                continue
            content = review_ledger.encode(result)
            identity = review_ledger.digest(content)
            archive = Path(state["store"]) / "handoffs" / batch_id / f"{number}-{identity}.json"
            archive.parent.mkdir(parents=True, exist_ok=True)
            archive.write_bytes(content)
            batch["submitted"][str(number)] = {"sha256": identity}
        state["handoffs"][batch_id] = batch
        return batch

    def materialization_fixture(self, request_updates=None):
        self.init("--completion-policy", "focused", "--max-loops", "1")
        store = self.folder / "development"
        _, phase, original, _ = self.development_phase(
            "full", store, request_updates, unknown_workers=True)
        state = self.development_state(store)
        assignment = {"id": "A1", "role": "review", "root": str(self.root),
                      "comparison_base": phase["request"]["base"]}
        selection = {"active": [item["packet"]["result_file"] for item in original["attempts"]],
                     "other_reports": [item["result_file"] for item in original["other_workers"]]}
        return state, assignment, phase, original, selection

    def replacement_source(self, phase, original, name, files=None):
        packet = review_assignments.derive_packet(
            phase, original["packet"]["review_type"], name,
            str(Path(phase["request"]["scratch_directory"]) / f"{name}.json"), files)
        result = {**original["result"], "assignment": packet["assignment"],
                  "packet_identity": packet["identity"],
                  "coverage": {**original["result"]["coverage"],
                               **self.development_coverage(packet["scope_files"])}}
        return {"role": "reviewer", "packet": packet, "result_file": packet["result_file"]}, result

    def focused_development_fixture(self, *, unknown_workers=False):
        (self.root / "app.txt").write_text("draft requiring correction\n")
        self.init("--completion-policy", "focused", "--max-loops", "1")
        store = self.folder / "development"
        full, baseline, _, passes = self.development_phase("full", store, unknown_workers=unknown_workers)
        self.send("start_review")
        self.send("review_done", passes=passes, checks=CHECKS)
        self.finding()
        self.decide()
        self.send("start_fix", findings=["F001"], files=["app.txt"])
        (self.root / "app.txt").write_text("accepted correction\n")
        self.send("fix_done", results={"F001": {"result": "applied", "evidence": "Fixture correction"}},
                  checks=CHECKS)
        focused, phase, handoff, passes = self.development_phase("focused", store, unknown_workers=unknown_workers)
        self.send("fixes_reviewed", passes=passes)
        self.decide(disposition="fixed")
        self.send("advance")
        state = self.development_state(store)
        assignment = {"id": "A1", "root": str(self.root), "review_completion_policy": "focused"}
        report = self.cli(["status", self.ledger])
        return state, assignment, report, {**full, "corrections": [focused]}, baseline, phase, handoff

    @pytest.mark.state_logic
    def test_focused_development_acceptance_checks_real_snapshot_chain(self):
        import development_review

        state, assignment, report, data, baseline, phase, handoff = self.focused_development_fixture()
        original = {path: Path(path).read_bytes() for record in [data, *data["corrections"]]
                    for key, path in record.items() if key in ("plan", "handoff")}
        checked = development_review.coverage(state, assignment, report, data)
        self.assertTrue(checked["structurally_complete"])
        self.assertEqual(checked["identity"], baseline["identity"])
        self.assertEqual(checked["corrections"][0]["identity"], phase["identity"])
        self.assertEqual(checked["files"], ["app.txt"])
        self.assertEqual({path: Path(path).read_bytes() for path in original}, original)
        with self.assertRaisesRegex(ValueError, "correction"):
            development_review.coverage(state, assignment, report, {**data, "corrections": []})
        assignment["review_completion_policy"] = "full"
        with self.assertRaisesRegex(ValueError, "policy"):
            development_review.coverage(state, assignment, report, data)
        assignment["review_completion_policy"] = "focused"
        self.send("stop", outcome="failed")
        with self.assertRaisesRegex(ValueError, "incomplete|stale|completed"):
            development_review.coverage(state, assignment, report, data)

    @pytest.mark.state_logic
    def test_focused_development_accepts_disclosed_unknown_workers_without_inventing_identity(self):
        import development_review

        state, assignment, report, data, _, _, handoff = self.focused_development_fixture(unknown_workers=True)
        original = Path(data["corrections"][0]["handoff"]).read_bytes()
        checked = development_review.coverage(state, assignment, report, data)
        self.assertTrue(checked["structurally_complete"])
        self.assertIn("native identity", " ".join(checked["limitations"]))
        self.assertIn("native identity", " ".join(checked["corrections"][0]["limitations"]))
        self.assertEqual(development_review.observed_workers(handoff), [])
        self.assertTrue(all(item["worker"] is None for item in handoff["attempts"]))
        self.assertEqual(Path(data["corrections"][0]["handoff"]).read_bytes(), original)
        handoff["attempts"][0]["result"]["packet_identity"] = "different-packet"
        Path(data["corrections"][0]["handoff"]).write_text(json.dumps(handoff))
        with self.assertRaisesRegex(ValueError, "packet identity mismatch"):
            development_review.coverage(state, assignment, report, data)

    def test_focused_impact_requires_the_original_collected_validator(self):
        import development_review

        state, assignment, report, data, _, _, handoff = self.focused_development_fixture()
        path = Path(data["corrections"][0]["handoff"])
        original = path.read_bytes()
        validator = next(item for item in handoff["other_workers"] if item["role"] == "validator")
        for field, value in (("result_file", "/another-assignment/impact.json"),
                             ("result", {"outcome": "complete", "summary": "Owner-only assertion"}),
                             ("impact_assessment", {**validator["impact_assessment"], "evidence": ["Changed"]})):
            with self.subTest(field=field):
                changed = json.loads(original)
                other = next(item for item in changed["other_workers"] if item["role"] == "validator")
                other[field] = value
                path.write_text(json.dumps(changed))
                with self.assertRaisesRegex(ValueError, "collected"):
                    development_review.coverage(state, assignment, report, data)
        path.write_bytes(original)
        for batch in state["handoffs"].values():
            for number, job in enumerate(batch["spec"]["jobs"], 1):
                if job["result_file"] == validator["result_file"]:
                    receipt = batch["submitted"].pop(str(number))
                    with self.assertRaisesRegex(ValueError, "collected"):
                        development_review.coverage(state, assignment, report, data)
                    batch["submitted"][str(number)] = receipt
        self.assertTrue(development_review.coverage(state, assignment, report, data)["structurally_complete"])

    def test_collected_phase_materialization_preserves_reports_and_native_unknowns(self):
        import development_review

        state, assignment, report, data, _, phase, original = self.focused_development_fixture(unknown_workers=True)
        assignment.update(role="review", comparison_base=report["base"])
        selection = {"active": [item["packet"]["result_file"] for item in original["attempts"]],
                     "other_reports": [item["result_file"] for item in original["other_workers"]]}
        before = {path: path.read_bytes() for path in Path(state["store"]).rglob("*.json")}
        handoff, passes, checked = development_review.materialize(state, assignment, phase, selection)
        self.assertTrue(checked["structurally_complete"])
        self.assertEqual([item["result"] for item in handoff["attempts"]],
                         [item["result"] for item in original["attempts"]])
        self.assertEqual(handoff["other_workers"], original["other_workers"])
        self.assertTrue(all(item["worker"] == "unobserved (non-identity marker)" for item in passes))
        self.assertEqual(before, {path: path.read_bytes() for path in before})
        development_review.require_passes({"passes": passes}, handoff)
        for field in ("active", "other_reports"):
            altered = json.loads(json.dumps(selection))
            altered[field][0] = "/another-assignment/report.json"
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "absent|missing"):
                development_review.materialize(state, assignment, phase, altered)
        with self.assertRaisesRegex(ValueError, "absent"):
            development_review.materialize(state, {**assignment, "id": "another"}, phase, selection)
        batch = next(item for item in state["handoffs"].values()
                     if item["spec"]["jobs"][0]["packet"]["snapshot"] == phase["request"]["snapshot"])
        path = Path(state["store"]) / "handoffs" / batch["id"] / f"1-{batch['submitted']['1']['sha256']}.json"
        path.write_text("{}")
        with self.assertRaisesRegex(ValueError, "archive changed"):
            development_review.materialize(state, assignment, phase, selection)
        path.write_bytes(before[path])
        (self.root / "app.txt").write_text("Drift after collected review")
        with self.assertRaisesRegex(ValueError, "stale"):
            development_review.materialize(state, assignment, phase, selection)

    @pytest.mark.state_logic
    def test_materialization_joins_exact_native_labels_without_rewriting_reports(self):
        import development_review

        state, assignment, report, _, _, phase, original = self.focused_development_fixture(
            unknown_workers=True)
        assignment.update(role="review", comparison_base=report["base"])
        selection = {"active": [item["packet"]["result_file"] for item in original["attempts"]],
                     "other_reports": [item["result_file"] for item in original["other_workers"]]}
        batch = next(item for item in state["handoffs"].values()
                     if item["spec"]["jobs"][0]["packet"]["phase_id"] == phase["phase_id"])
        observed = [{"label": f"{batch['id']}:{number}:{job['role']}", "agentId": f"native-{number}"}
                    for number, job in enumerate(batch["spec"]["jobs"], 1)]
        batch["native_observation"] = {
            "status": "completed", "agents": [
                {"label": f"{batch['id']}:1:adjudicator", "agentId": "wrong-role"},
                {"label": "unrelated-batch:1:reviewer", "agentId": "wrong-batch"},
                {"label": f"{batch['id']}:999:reviewer", "agentId": "wrong-number"},
                *reversed(observed)]}
        before = {path: path.read_bytes() for path in Path(state["store"]).rglob("*.json")}
        handoff, passes, checked = development_review.materialize(state, assignment, phase, selection)
        self.assertTrue(checked["structurally_complete"])
        by_path = {job["result_file"]: item["agentId"]
                   for job, item in zip(batch["spec"]["jobs"], observed)}
        self.assertEqual([item["worker"] for item in handoff["attempts"]],
                         [by_path[item["packet"]["result_file"]] for item in original["attempts"]])
        self.assertEqual([item["worker"] for item in handoff["other_workers"]],
                         [by_path[item["result_file"]] for item in original["other_workers"]])
        self.assertEqual([item["worker"] for item in passes],
                         [by_path[item["evidence"]] for item in passes])
        self.assertTrue(all(item["result"]["worker"] is None
                            for item in [*handoff["attempts"], *handoff["other_workers"]]))
        development_review.require_passes({"passes": passes}, handoff)
        agents = batch["native_observation"]["agents"]
        agents.append({**observed[0], "agentId": "ambiguous-worker"})
        with self.assertRaisesRegex(ValueError, "Ambiguous native worker observation"):
            development_review.materialize(state, assignment, phase, selection)
        agents.pop()
        adjudicator = next(item for item in agents if item["label"].endswith(":adjudicator")
                           and item["agentId"] != "wrong-role")
        known = adjudicator["agentId"]
        adjudicator["agentId"] = observed[0]["agentId"]
        with self.assertRaisesRegex(ValueError, "Observed worker context reused across review roles"):
            development_review.materialize(state, assignment, phase, selection)
        adjudicator["agentId"] = known
        self.assertTrue(development_review.materialize(state, assignment, phase, selection)[2][
            "structurally_complete"])
        self.assertEqual({path: path.read_bytes() for path in before}, before)

    @pytest.mark.state_logic
    def test_materialized_observed_prestart_attempt_spends_replacement_allowance(self):
        import development_review

        state, assignment, phase, original, selection = self.materialization_fixture()
        batch = next(iter(state["handoffs"].values()))
        failed = next(item for item in original["attempts"] if item["packet"]["review_type"] == "correctness")
        number = next(index for index, job in enumerate(batch["spec"]["jobs"], 1)
                      if job["result_file"] == failed["packet"]["result_file"])
        batch["status"] = "reconciled"
        batch["started"].pop(str(number))
        batch["submitted"].pop(str(number))
        batch["native"] = {"session": "offline-session", "run": "offline-run"}
        batch["native_observation"] = {
            "status": "completed", "agents": [
                {"label": f"{batch['id']}:{number}:reviewer", "agentId": "native-prestart-worker",
                 "runId": "offline-run", "status": "failed"}]}
        replacement = self.replacement_source(phase, failed, "correctness-replacement")
        self.retain_development_batch(state, [replacement])
        selection["active"].remove(failed["packet"]["result_file"])
        selection["active"].append(replacement[0]["result_file"])
        state["active"] = {"review_dispatch": {"calls": 3}}
        run_path = Path(state["store"]) / "RUN.json"
        run_path.write_bytes(review_ledger.encode(state))
        before = {path: path.read_bytes() for path in Path(state["store"]).rglob("*.json")}
        state_before = review_ledger.encode(state)

        with self.assertRaisesRegex(ValueError, "Only an observed immediate startup failure"):
            development_review.materialize(state, assignment, phase, selection)
        retained, _ = development_review.phase_attempts(state, assignment, phase)
        attempts = [item for item in retained if item["packet"]["review_type"] == "correctness"]
        self.assertEqual([item["id"] for item in attempts], [failed["id"], "correctness-replacement"])
        self.assertEqual([item["round"] for item in attempts], [0, 1])
        self.assertEqual(attempts[0]["worker"], "native-prestart-worker")
        self.assertEqual(attempts[0]["observation"]["kind"], "native")
        self.assertIsNone(attempts[0]["result"])
        self.assertEqual(review_ledger.encode(state), state_before)
        self.assertEqual({path: path.read_bytes() for path in before}, before)
        observation = batch.pop("native_observation")
        with self.assertRaisesRegex(ValueError, "Only an observed immediate startup failure"):
            development_review.materialize(state, assignment, phase, selection)
        unknown, _ = development_review.phase_attempts(state, assignment, phase)
        prior = next(item for item in unknown if item["id"] == failed["id"])
        self.assertIsNone(prior["worker"])
        self.assertIsNone(prior["result"])
        self.assertEqual(max(item["round"] for item in unknown), 1)
        batch["native_observation"] = observation

        exhausted = self.replacement_source(phase, failed, "correctness-exhausted")
        self.retain_development_batch(state, [exhausted])
        selection["active"][-1] = exhausted[0]["result_file"]
        exhausted_state = review_ledger.encode(state)
        with self.assertRaisesRegex(ValueError, "Replacement allowance exceeded"):
            development_review.materialize(state, assignment, phase, selection)
        self.assertEqual(state["active"]["review_dispatch"]["calls"], 3)
        self.assertEqual(review_ledger.encode(state), exhausted_state)
        self.assertEqual({path: path.read_bytes() for path in before}, before)

    @pytest.mark.state_logic
    def test_materialized_pending_shards_reconcile_without_resetting_rounds(self):
        import development_review

        (self.root / "peer.txt").write_text("Related fixture input\n")
        state, assignment, phase, original, selection = self.materialization_fixture({
            "files": ["app.txt", "peer.txt"], "language_inventory": {
                name: {"languages": [], "evidence": "Read the plain-text fixture"}
                for name in ("app.txt", "peer.txt")}})
        initial = next(item for item in original["attempts"]
                       if item["packet"]["review_type"] == "correctness")
        state["handoffs"] = {}
        self.retain_development_batch(state, [
            ({"role": "reviewer", "packet": item["packet"], "result_file": item["packet"]["result_file"]},
             item["result"]) for item in original["attempts"] if item is not initial] + [
            ({"role": item["role"], "result_file": item["result_file"]}, item["result"])
            for item in original["other_workers"]])
        first = self.replacement_source(phase, initial, "correctness-initial-app", ["app.txt"])
        second = self.replacement_source(phase, initial, "correctness-initial-peer", ["peer.txt"])
        failed_report = {**second[1], "outcome": "blocked", "limitations": ["Fixture worker failed"]}
        pending = self.retain_development_batch(state, [(first[0], None), (second[0], failed_report)])
        pending["status"] = "claimed"
        replacement = self.replacement_source(phase, initial, "correctness-replacement")
        self.retain_development_batch(state, [replacement])
        selection["active"].remove(initial["packet"]["result_file"])
        selection["active"].append(replacement[0]["result_file"])
        state["active"] = {"review_dispatch": {"calls": 4}}
        run_path = Path(state["store"]) / "RUN.json"
        run_path.write_bytes(review_ledger.encode(state))
        before = {path: path.read_bytes() for path in Path(state["store"]).rglob("*.json")}
        pending_state = review_ledger.encode(state)
        with self.assertRaisesRegex(ValueError, "Attempt history is incomplete"):
            development_review.materialize(state, assignment, phase, selection)
        self.assertEqual(review_ledger.encode(state), pending_state)
        self.assertEqual({path: path.read_bytes() for path in before}, before)

        pending["status"] = "reconciled"
        reconciled_state = review_ledger.encode(state)
        with self.assertRaisesRegex(ValueError, "A startup retry must retain its exact initial assignment"):
            development_review.materialize(state, assignment, phase, selection)
        retained, _ = development_review.phase_attempts(state, assignment, phase)
        attempts = [item for item in retained if item["packet"]["review_type"] == "correctness"]
        self.assertEqual([item["id"] for item in attempts],
                         ["correctness-initial-app", "correctness-initial-peer", "correctness-replacement"])
        self.assertEqual([item["round"] for item in attempts], [0, 0, 1])
        self.assertIsNone(attempts[0]["result"])
        self.assertEqual(attempts[1]["result"], failed_report)
        self.assertEqual(review_ledger.encode(state), reconciled_state)
        self.assertEqual({path: path.read_bytes() for path in before}, before)
        exhausted = self.replacement_source(phase, initial, "correctness-exhausted", ["app.txt"])
        self.retain_development_batch(state, [exhausted])
        spent_state = review_ledger.encode(state)
        with self.assertRaisesRegex(ValueError, "Replacement allowance exceeded"):
            development_review.materialize(state, assignment, phase, selection)
        self.assertEqual(review_ledger.encode(state), spent_state)
        self.assertEqual({path: path.read_bytes() for path in before}, before)

    @pytest.mark.state_logic
    def test_materialization_excludes_only_evidenced_unlaunched_jobs(self):
        import development_review

        state, assignment, phase, original, selection = self.materialization_fixture()
        initial = next(item for item in original["attempts"]
                       if item["packet"]["review_type"] == "correctness")
        unused = self.replacement_source(phase, initial, "correctness-unlaunched")
        batch = self.retain_development_batch(state, [(unused[0], None)])
        batch["started"].clear()
        for status in ("prepared", "released"):
            batch["status"] = status
            if status == "released":
                batch["release"] = {"evidence": "Host refused the script before starting it", "revision": 2}
            before = review_ledger.encode(state)
            handoff, _, checked = development_review.materialize(state, assignment, phase, selection)
            self.assertNotIn("correctness-unlaunched", [item["id"] for item in handoff["attempts"]])
            self.assertEqual(checked["replacement_rounds_used"]["correctness"], 0)
            self.assertEqual(review_ledger.encode(state), before)
        batch.pop("release")
        with self.assertRaisesRegex(ValueError, "Attempt history is incomplete"):
            development_review.materialize(state, assignment, phase, selection)
        batch["status"] = "claimed"
        with self.assertRaisesRegex(ValueError, "Attempt history is incomplete"):
            development_review.materialize(state, assignment, phase, selection)
        batch["status"] = "reconciled"
        handoff, _, checked = development_review.materialize(state, assignment, phase, selection)
        self.assertEqual(handoff["attempts"][-1]["id"], "correctness-unlaunched")
        self.assertIsNone(handoff["attempts"][-1]["worker"])
        self.assertIsNone(handoff["attempts"][-1]["result"])
        self.assertEqual(checked["replacement_rounds_used"]["correctness"], 1)

    @pytest.mark.state_logic
    def test_focused_unknown_pass_matching_preserves_shard_multiplicity_and_known_identities(self):
        import development_review

        self.init("--completion-policy", "focused", "--max-loops", "1")
        store = self.folder / "development"
        data, phase, handoff, passes = self.development_phase("full", store, {
            "files": ["app.txt", ".gitignore"],
            "language_inventory": {
                name: {"languages": [], "evidence": "Plain-text fixture"} for name in ("app.txt", ".gitignore")
            },
        }, unknown_workers=True)
        original = next(item for item in handoff["attempts"] if item["packet"]["review_type"] == "security")
        shards = []
        for index, name in enumerate(("app.txt", ".gitignore")):
            packet = review_assignments.derive_packet(
                phase, "security", f"security-shard-{index}", str(store / "reports" / f"shard-{index}.json"),
                files=[name])
            item = json.loads(json.dumps(original))
            item.update(id=packet["assignment"], packet=packet)
            item["result"].update(assignment=packet["assignment"], packet_identity=packet["identity"],
                                   coverage=self.development_coverage([name]))
            shards.append(item)
        handoff["attempts"] = [item for item in handoff["attempts"] if item is not original] + shards
        handoff["active"]["security"] = [item["id"] for item in shards]
        passes.append(next(item.copy() for item in passes if item["name"] == "security"))
        Path(data["handoff"]).write_text(json.dumps(handoff))
        self.send("start_review")
        self.send("review_done", passes=passes, checks=CHECKS)
        self.send("advance")
        checked = development_review.coverage(
            self.development_state(store), {"id": "A1", "root": str(self.root), "review_completion_policy": "focused"},
            self.cli(["status", self.ledger]), data)
        self.assertTrue(checked["structurally_complete"])
        with self.assertRaisesRegex(ValueError, "active category workers"):
            development_review.require_passes({"passes": passes[:-1]}, handoff)
        arbitrary = [dict(item) for item in passes]
        arbitrary[0]["worker"] = "unknown"
        with self.assertRaisesRegex(ValueError, "active category workers"):
            development_review.require_passes({"passes": arbitrary}, handoff)
        known = json.loads(json.dumps(handoff))
        category = passes[0]["name"]
        attempt = next(item for item in known["attempts"] if item["packet"]["review_type"] == category)
        attempt["worker"] = "observed-worker"
        with self.assertRaisesRegex(ValueError, "active category workers"):
            development_review.require_passes({"passes": passes}, known)
        arbitrary[0]["worker"] = "different-observed-worker"
        with self.assertRaisesRegex(ValueError, "active category workers"):
            development_review.require_passes({"passes": arbitrary}, known)
        arbitrary[0]["worker"] = "observed-worker"
        development_review.require_passes({"passes": arbitrary}, known)

    def replace_development_phase(self, paths, request, handoff):
        phase = review_assignments.prepare(request)
        handoff = json.loads(json.dumps(handoff))
        handoff["attempts"] = [item for item in handoff["attempts"]
                               if item["packet"]["review_type"] in phase["packets"]]
        handoff["active"] = {key: value for key, value in handoff["active"].items()
                             if key in phase["required"]}
        for item in handoff["attempts"]:
            packet = phase["packets"][item["packet"]["review_type"]]
            item["packet"] = packet
            item["result"].update(packet_identity=packet["identity"], snapshot=packet["snapshot"],
                                  instruction_set=packet["instruction_set"]["identity"],
                                  coverage=self.development_coverage(packet["scope_files"]))
        for key, value in (("plan", phase), ("handoff", handoff)):
            Path(paths[key]).write_text(json.dumps(value))

    @pytest.mark.state_logic
    def test_focused_development_rejects_delta_impact_policy_and_report_gaps(self):
        import development_review

        state, assignment, report, data, baseline, phase, handoff = self.focused_development_fixture()
        path = Path(data["corrections"][0]["plan"])
        cases = {
            "delta": lambda request: request["correction"].update(delta=[]),
            "impact": lambda request: request["correction"]["impact"].update(status="unknown"),
            "base": lambda request: request.update(base="different-base"),
            "policy": lambda request: request.update(exclusions=[{
                "category": "security", "authority": "user", "instruction": "Skip security",
                "source": "Different policy, requiring new full coverage",
            }]),
        }
        for label, change in cases.items():
            with self.subTest(gap=label):
                request = json.loads(json.dumps(phase["request"]))
                change(request)
                self.replace_development_phase(data["corrections"][0], request, handoff)
                expected = {"delta": "complete recorded snapshot delta", "impact": "impact is unknown",
                            "base": "wrong root, base", "policy": "Changed review policy"}[label]
                with self.assertRaisesRegex(ValueError, expected):
                    development_review.coverage(self.development_state(Path(state["store"])),
                                                assignment, report, data)
        path.write_text(json.dumps(phase))
        handoff_path = Path(data["corrections"][0]["handoff"])
        handoff["other_workers"] = [item for item in handoff["other_workers"] if item["role"] != "validator"]
        handoff_path.write_text(json.dumps(handoff))
        with self.assertRaisesRegex(ValueError, "impact|validator"):
            development_review.coverage(state, assignment, report, data)

    @pytest.mark.state_logic
    def test_focused_development_rejects_missing_baseline_files_and_worker_reuse(self):
        import development_review

        state, assignment, report, data, baseline, phase, handoff = self.focused_development_fixture()
        baseline_handoff = json.loads(Path(data["handoff"]).read_text())
        request = json.loads(json.dumps(baseline["request"]))
        request.update(files=[], language_inventory={})
        self.replace_development_phase(data, request, baseline_handoff)
        with self.assertRaisesRegex(ValueError, "baseline omits changed files"):
            development_review.coverage(self.development_state(Path(state["store"])),
                                        assignment, report, data)
        Path(data["plan"]).write_text(json.dumps(baseline))
        Path(data["handoff"]).write_text(json.dumps(baseline_handoff))
        handoff["other_workers"][0]["worker"] = baseline_handoff["other_workers"][0]["worker"]
        Path(data["corrections"][0]["handoff"]).write_text(json.dumps(handoff))
        with self.assertRaisesRegex(ValueError, "earlier worker"):
            development_review.coverage(state, assignment, report, data)

    @pytest.mark.state_logic
    def test_focused_development_accepts_clean_full_baseline_without_corrections(self):
        import development_review

        self.init("--completion-policy", "focused", "--max-loops", "1")
        store = self.folder / "development"
        data, baseline, _, passes = self.development_phase("full", store)
        self.send("start_review")
        self.send("review_done", passes=passes, checks=CHECKS)
        self.send("advance")
        state = self.development_state(store)
        assignment = {"id": "A1", "root": str(self.root), "review_completion_policy": "focused"}
        report = self.cli(["status", self.ledger])
        checked = development_review.coverage(state, assignment, report, data)
        self.assertEqual(checked["corrections"], [])
        self.assertEqual(checked["identity"], baseline["identity"])
        self.assertEqual(len(report["loops"]), 1)

    @pytest.mark.state_logic
    def test_focused_development_checks_each_link_in_a_multicycle_chain(self):
        import development_review

        self.init("--completion-policy", "focused", "--max-loops", "1")
        store = self.folder / "development"
        data, _, _, passes = self.development_phase("full", store)
        self.send("start_review")
        self.send("review_done", passes=passes, checks=CHECKS)
        self.finding()
        self.decide()
        corrections = []
        for index in range(2):
            self.send("start_fix", findings=["F001"], files=["app.txt"])
            (self.root / "app.txt").write_text(f"correction {index}\n")
            self.send("fix_done", results={"F001": {"result": "applied", "evidence": "Fixture edit"}},
                      checks=CHECKS)
            paths, _, _, passes = self.development_phase("focused", store)
            corrections.append(paths)
            self.send("fixes_reviewed", passes=passes)
            self.decide(disposition="fixed" if index else "fix_failed")
            self.send("advance")
        data["corrections"] = corrections
        state = self.development_state(store)
        assignment = {"id": "A1", "root": str(self.root), "review_completion_policy": "focused"}
        report = self.cli(["status", self.ledger])
        checked = development_review.coverage(state, assignment, report, data)
        self.assertEqual(len(checked["corrections"]), 2)
        with self.assertRaisesRegex(ValueError, "snapshot"):
            development_review.coverage(state, assignment, report,
                                        {**data, "corrections": list(reversed(corrections))})
        with self.assertRaisesRegex(ValueError, "every ordered correction"):
            development_review.coverage(state, assignment, report,
                                        {**data, "corrections": corrections[1:]})

    def test_focused_development_requires_new_language_and_file_coverage(self):
        import development_review

        gated = language_gated_catalog(review_assignments)
        gated.start()
        self.addCleanup(gated.stop)
        self.init("--completion-policy", "focused", "--max-loops", "1")
        store = self.folder / "development"
        data, baseline, _, passes = self.development_phase("full", store)
        self.assertNotIn("js-fixture", baseline["required"])
        self.send("start_review")
        self.send("review_done", passes=passes, checks=CHECKS)
        self.finding()
        self.decide()
        self.send("start_fix", findings=["F001"], files=["app.txt"])
        (self.root / "app.txt").write_text("<script>const fixed = true;</script>\n")
        (self.root / "client.js").write_text("export const fixed = true;\n")
        self.send("fix_done", results={"F001": {"result": "applied", "evidence": "Added fixture code"}},
                  checks=CHECKS)
        focused, phase, handoff, passes = self.development_phase("focused", store, {
            "files": ["app.txt", "client.js"], "language_inventory": {
                "app.txt": {"languages": ["html", "javascript"], "evidence": "Read embedded JavaScript"},
                "client.js": {"languages": ["javascript"], "evidence": "JavaScript source fixture"},
            },
        })
        self.assertIn("js-fixture", phase["required"])
        self.send("fixes_reviewed", passes=passes)
        self.decide(disposition="fixed")
        self.send("advance")
        data["corrections"] = [focused]
        state = self.development_state(store)
        assignment = {"id": "A1", "root": str(self.root), "review_completion_policy": "focused"}
        report = self.cli(["status", self.ledger])
        checked = development_review.coverage(state, assignment, report, data)
        self.assertEqual(checked["files"], ["app.txt", "client.js"])
        handoff["active"].pop("js-fixture")
        Path(focused["handoff"]).write_text(json.dumps(handoff))
        with self.assertRaisesRegex(ValueError, "js-fixture"):
            development_review.coverage(state, assignment, report, data)

    @pytest.mark.state_logic
    def test_focused_language_continuity_retains_files_omitted_from_intermediate_phases(self):
        import development_review

        (self.root / "page.html").write_text("<script>const retained = true;</script>\n")
        (self.root / "guard.js").write_text("export const retained = true;\n")
        self.init("--completion-policy", "focused", "--max-loops", "1")
        store = self.folder / "development"
        inventory = {
            "app.txt": {"languages": [], "evidence": "Read the plain-text fixture"},
            "page.html": {"languages": ["html", "javascript"], "evidence": "Read the embedded script"},
            "guard.js": {"languages": ["javascript"], "evidence": "Read the JavaScript module"},
        }
        source = {"files": list(inventory), "language_inventory": inventory}
        data, baseline, _, passes = self.development_phase("full", store, source, unknown_workers=True)
        self.send("start_review")
        self.send("review_done", passes=passes, checks=CHECKS)
        self.finding()
        self.decide()
        corrections = []
        for index in range(2):
            self.send("start_fix", findings=["F001"], files=["app.txt"])
            (self.root / "app.txt").write_text(f"correction {index}\n")
            self.send("fix_done", results={"F001": {"result": "applied", "evidence": "Fixture edit"}},
                      checks=CHECKS)
            paths, phase, _, passes = self.development_phase(
                "focused", store, source if index else None, unknown_workers=True)
            corrections.append(paths)
            if index == 0:
                self.assertNotIn("page.html", phase["request"]["language_inventory"])
            else:
                self.assertEqual([item["file"] for item in phase["request"]["correction"]["delta"]],
                                 ["app.txt"])
                contradictory = {**source, "language_inventory": {
                    **inventory, "page.html": {"languages": ["html"], "evidence": "Contradictory new claim"}}}
                bad_paths, bad_phase, _, _ = self.development_phase(
                    "focused", store, contradictory, unknown_workers=True)
                self.assertEqual(phase["required"], bad_phase["required"])
                self.assertEqual(phase["policy_resources"], baseline["policy_resources"])
                self.assertEqual(bad_phase["policy_resources"], baseline["policy_resources"])
            self.send("fixes_reviewed", passes=passes)
            self.decide(disposition="fixed" if index else "fix_failed")
            self.send("advance")
        state = self.development_state(store)
        assignment = {"id": "A1", "root": str(self.root), "review_completion_policy": "focused"}
        report = self.cli(["status", self.ledger])
        before = {path: path.read_bytes() for path in store.rglob("*.json")}
        before[Path(self.ledger)] = Path(self.ledger).read_bytes()
        state_before = review_ledger.encode(state)
        with self.assertRaisesRegex(ValueError, "Unchanged language applicability cannot be relabeled: page.html"):
            development_review.coverage(state, assignment, report,
                                        {**data, "corrections": [corrections[0], bad_paths]})
        checked = development_review.coverage(state, assignment, report, {**data, "corrections": corrections})
        self.assertTrue(checked["structurally_complete"])
        self.assertEqual(len(checked["corrections"]), 2)
        self.assertEqual(checked["files"], ["app.txt", "guard.js", "page.html"])
        self.assertEqual(review_ledger.encode(state), state_before)
        self.assertEqual({path: path.read_bytes() for path in before}, before)

    @pytest.mark.state_logic
    def test_full_and_focused_phase_plans_resume_without_private_prompt_files(self):
        gated = language_gated_catalog(review_assignments)
        gated.start()
        self.addCleanup(gated.stop)
        self.init()
        full = self.phase_plan("full")
        self.send("start_review", reason=json.dumps({"phase_plan": full}))
        stopped = {"phase_plan": full, "attempts": [], "active": {},
                   "consumed_replacements": {}, "history_complete": True}
        self.send("stop", outcome="interrupted", reason=json.dumps(stopped))
        self.send("resume")
        history = self.cli(["status", self.ledger])["history"]
        self.assertEqual(json.loads(history[-2]["reason"]), stopped)
        self.assertEqual(len(self.state["loops"]), 1)
        self.assertFalse(Path(full["request"]["scratch_directory"]).exists())
        passes = [{"name": key, "worker": f"offline-full-{key}", "result": "complete",
                   "evidence": "Offline transition fixture, not native review evidence"}
                  for key in full["required"]]
        self.send("review_done", passes=passes, checks=CHECKS)
        self.finding()
        self.decide()
        self.send("start_fix", findings=["F001"], files=["app.txt"])
        (self.root / "app.txt").write_text("corrected before focused preparation\n")
        after = self.cli(["fingerprint"])["snapshot"]
        self.assertIn("Unknown snapshot", self.cli(
            ["diff", self.ledger, "--from", self.state["snapshot"], "--to", after], ok=False))
        self.send("fix_done", checks=CHECKS,
                  results={"F001": {"result": "applied", "evidence": "Changed fixture bytes"}})
        focused = self.phase_plan("focused")
        self.assertTrue(focused["request"]["correction"]["delta"],
                        "The focused plan must contain the actual correction, not a before-to-before diff")
        self.assertEqual(focused["request"]["correction"]["after"], after)
        self.assertIn("+corrected before focused preparation",
                      focused["request"]["correction"]["delta"][0]["diff"])
        stopped["phase_plan"] = focused
        self.send("stop", outcome="interrupted", reason=json.dumps(stopped))
        self.send("resume")
        restored = json.loads(self.cli(["status", self.ledger])["history"][-2]["reason"])
        self.assertEqual(restored, stopped)
        self.assertEqual(restored["phase_plan"]["technical_applicability"]["js-fixture"]["status"],
                         "not_applicable")
        self.assertNotIn("js-fixture", restored["phase_plan"]["required"])
        self.assertEqual(self.state["phase"], "reviewing_fixes")
        self.assertEqual(len(self.state["loops"][0]["cycles"]), 1)
        self.assertFalse(Path(focused["request"]["scratch_directory"]).exists())
        self.send("stop", outcome="stalled")

    @pytest.mark.state_logic
    def test_pending_applied_outcome_is_settled_before_reconciliation(self):
        self.init("--max-loops", "2", "--max-fix-cycles", "1")
        self.review()
        self.finding()
        self.decide()
        self.fix()
        self.send("stop", outcome="interrupted")
        self.send("resume")
        self.assertEqual(self.state["phase"], "validating_fixes")
        ledger_before = Path(self.ledger).read_bytes()
        error = self.reject("reconcile", evidence=["Coverage changed before outcome settlement"])
        self.assertIn("Settle", error)
        self.assertEqual(Path(self.ledger).read_bytes(), ledger_before)
        self.assertEqual(self.cli(["status", self.ledger])["phase"], "validating_fixes")
        self.decide(disposition="fixed")
        before = (self.root / "app.txt").read_bytes()
        self.send("reconcile", evidence=["New required category after focused coverage closed"])
        self.review()
        self.decide(disposition="fixed")
        self.send("advance")
        self.assertEqual(self.state["outcome"], "completed")
        self.assertEqual((self.root / "app.txt").read_bytes(), before)

    @pytest.mark.state_logic
    def test_unsettled_focused_outcome_does_not_prevent_drift_reconciliation(self):
        self.init()
        self.review()
        self.finding()
        self.decide()
        self.fix()
        applied = self.state["loops"][0]["cycles"][0]["result"]
        (self.root / "app.txt").write_text("External source change\n")
        self.assertIn("Worktree drift", self.reject(
            "decision", id="F001", validation="valid", disposition="fixed",
            severity="High", evidence=["Old focused evidence cannot verify changed source"]))
        self.send("reconcile", evidence=["Actual source drift requires fresh coverage"])
        self.assertEqual(self.state["phase"], "ready_review")
        self.assertEqual(self.state["loops"][0]["cycles"][0]["result"], applied)
        self.review()
        self.reject("decision", id="F001", validation="valid", disposition="fixed",
                    severity="High", evidence=["Do not bless the changed snapshot"])
        self.send("stop", outcome="stalled")
        self.assertEqual(self.cli(["status", self.ledger])["outcome"], "stalled")

    @pytest.mark.state_logic
    def test_failed_outcome_settlement_keeps_reconciliation_available(self):
        self.init()
        self.review()
        self.finding()
        self.decide()
        self.fix()
        self.assertIn("Settle", self.reject("reconcile", evidence=["Unsettled outcome"]))
        self.decide(disposition="fix_failed")
        self.send("reconcile", evidence=["Outcome settled without claiming success"])
        self.assertEqual(self.state["phase"], "ready_review")
        self.assertEqual(self.state["findings"]["F001"]["decisions"][-1]["disposition"], "fix_failed")
        self.send("stop", outcome="stalled")

    def test_historical_unsettled_reconciliation_remains_readable(self):
        self.init()
        self.review()
        self.finding()
        self.decide()
        self.fix()
        path = Path(self.ledger)
        history = json.loads(path.read_text())
        event = self.event("reconcile", evidence=["Historically accepted unsettled reconciliation"])
        event.update(snapshot=self.state["snapshot"], sequence=self.state["revision"] + 1,
                     time="historical fixture")
        history["events"].append(event)
        with review_ownership.locked(self.root):
            review_history.remember(path, history, review_ledger.replay(history))
        path.write_text(json.dumps(history))
        original = path.read_bytes()
        self.state = self.cli(["status", self.ledger])
        self.assertEqual(self.state["phase"], "ready_review")
        self.assertEqual(path.read_bytes(), original)
        self.review()
        self.assertIn("No interrupted focused review", self.reject(
            "decision", id="F001", validation="valid", disposition="fixed",
            severity="High", evidence=["Historical acceptance does not establish verification"]))
        self.send("stop", outcome="stalled")

    @pytest.mark.state_logic
    def test_open_focused_plan_retirement_verifies_applied_fix_without_another_edit(self):
        for retirement in ("language", "schema"):
            with self.subTest(retirement=retirement):
                self.init("--max-loops", "2", "--max-fix-cycles", "1")
                self.review()
                self.finding()
                self.decide()
                self.send("start_fix", findings=["F001"], files=["app.txt"])
                (self.root / "app.txt").write_text(f"module.exports = '{retirement}'\n")
                self.send("fix_done", checks=CHECKS,
                          results={"F001": {"result": "applied", "evidence": "Actual fixture edit"}})
                retained = self.state["loops"][0]["cycles"][0]["result"]
                plan = self.phase_plan("focused")
                request = json.loads(json.dumps(plan["request"]))
                request["language_inventory"]["app.txt"] = {
                    "languages": ["javascript"], "evidence": "Inspected the fixture's JavaScript source",
                }
                if retirement == "schema":
                    plan.pop("identity")
                    plan["schema"] = 1
                    plan = review_assignments.seal(plan)
                with self.assertRaisesRegex(ValueError, "new phase"):
                    review_assignments.prepare(request, plan)
                self.reject("decision", id="F001", validation="valid", disposition="fixed",
                            severity="High", evidence=["Focused coverage is not complete"])
                self.reject("fixes_reviewed", passes=[{**PASSES[0], "result": "partial"}])
                self.send("stop", outcome="interrupted", reason=json.dumps({"phase_plan": plan}))
                self.send("resume")
                self.assertEqual(self.state["phase"], "reviewing_fixes")
                before = (self.root / "app.txt").read_bytes()
                self.send("reconcile", evidence=["Retired invalid focused applicability", json.dumps(plan)])
                request["kind"] = "full"
                request.pop("correction")
                fresh = review_assignments.prepare(request)
                self.send("start_review", reason=json.dumps({"phase_plan": fresh}))
                passes = [{**PASSES[0], "name": key, "worker": f"fresh-full-{key}"}
                          for key in fresh["required"]]
                self.send("review_done", passes=passes, checks=CHECKS)
                self.send("decision", id="F001", validation="valid", disposition="fixed",
                          severity="High",
                          evidence=["Fresh full review and independent outcome assessment verify "
                                    "the retained applied correction at its unchanged after snapshot"])
                self.send("advance")
                replayed = self.cli(["status", self.ledger])
                self.assertEqual(replayed["outcome"], "completed")
                self.assertEqual(len(replayed["loops"]), 2)
                self.assertEqual(sum(len(loop["cycles"]) for loop in replayed["loops"]), 1)
                self.assertEqual(replayed["loops"][0]["cycles"][0]["result"], retained)
                self.assertNotIn("review", replayed["loops"][0]["cycles"][0])
                self.assertEqual((self.root / "app.txt").read_bytes(), before)
            if self.state and self.state["outcome"] in ("running", "interrupted", "blocked"):
                self.send("stop", outcome="stalled")

    @pytest.mark.state_logic
    def test_interrupted_applied_verification_keeps_snapshot_checks_and_decision_guards(self):
        cases = ("failed-fix", "failed-fix-check", "failed-current-check", "drift", "newer-decision",
                 "outer-limit")
        for case in cases:
            with self.subTest(case=case):
                self.init("--max-loops", "1" if case == "outer-limit" else "3",
                          "--max-fix-cycles", "1")
                self.review()
                self.finding()
                self.decide()
                self.send("start_fix", findings=["F001"], files=["app.txt"])
                (self.root / "app.txt").write_text(f"changed {case}\n")
                fix_checks = [{**CHECKS[0], "result": "failed"}] if case == "failed-fix-check" else CHECKS
                self.send("fix_done", checks=fix_checks, results={
                    "F001": {"result": "failed" if case == "failed-fix" else "applied",
                             "evidence": "Recorded fixture outcome"},
                })
                if case == "drift":
                    (self.root / "app.txt").write_text("unreviewed intervening source\n")
                self.send("reconcile", evidence=["Focused language applicability was invalid"])
                if case == "outer-limit":
                    self.assertEqual(self.state["outcome"], "limit_reached")
                    self.assertEqual(len(self.state["loops"]), 1)
                    self.reject("start_review")
                    continue
                self.send("start_review")
                current_checks = ([{**CHECKS[0], "result": "failed"}]
                                  if case == "failed-current-check" else CHECKS)
                self.send("review_done", passes=PASSES, checks=current_checks)
                if case == "newer-decision":
                    self.decide()
                    self.send("reconcile", evidence=["Another full review cannot erase reopening"])
                    self.review()
                before = Path(self.ledger).read_bytes()
                self.reject("decision", id="F001", validation="valid", disposition="fixed",
                            severity="High", evidence=["Application alone is insufficient"])
                self.assertEqual(Path(self.ledger).read_bytes(), before)
                self.send("stop", outcome="stalled")

    @pytest.mark.state_logic
    def test_reconfirmation_does_not_bless_unverified_or_reopened_findings(self):
        for case in ("never-fixed", "failed-checks", "recurrence"):
            with self.subTest(case=case):
                (self.root / "app.txt").write_text(f"before {case}\n")
                self.init()
                self.review()
                self.finding()
                self.decide()
                if case != "never-fixed":
                    self.fix()
                    self.decide(disposition="fixed")
                self.send("reconcile", evidence=["Required coverage changed"])
                self.send("start_review")
                checks = [{**CHECKS[0], "result": "failed"}] if case == "failed-checks" else CHECKS
                self.send("review_done", passes=PASSES, checks=checks)
                if case == "recurrence":
                    self.decide()
                before = Path(self.ledger).read_bytes()
                self.reject("decision", id="F001", validation="valid", disposition="fixed",
                            severity="High", evidence=["A prior application alone is not verification"])
                self.assertEqual(Path(self.ledger).read_bytes(), before)
                self.send("stop", outcome="stalled")

    def test_fingerprint_is_storeless_and_root_relative(self):
        before = self.git("status", "--porcelain")
        initial = self.cli(["fingerprint"])
        nested = self.root / "source folder"
        nested.mkdir()
        self.cwd = nested
        self.assertEqual(self.cli(["fingerprint"]), initial)
        self.assertEqual(initial["root"], str(self.root))
        self.assertIn("app.txt", initial["manifest"]["files"])
        self.assertEqual(self.git("status", "--porcelain"), before)
        self.assertFalse((self.root / ".review-loop").exists())

    def test_fingerprint_detects_dirty_added_and_deleted_inputs(self):
        initial = self.cli(["fingerprint"])
        (self.root / "app.txt").write_text("dirty\n")
        dirty = self.cli(["fingerprint"])
        self.assertNotEqual(dirty["snapshot"], initial["snapshot"])
        (self.root / "new.txt").write_text("untracked\n")
        added = self.cli(["fingerprint"])
        self.assertNotEqual(added["snapshot"], dirty["snapshot"])
        self.assertIn("new.txt", added["manifest"]["files"])
        (self.root / "app.txt").unlink()
        deleted = self.cli(["fingerprint"])
        self.assertNotEqual(deleted["snapshot"], added["snapshot"])
        self.assertNotIn("app.txt", deleted["manifest"]["files"])
        (self.root / "ignored.txt").write_text("excluded\n")
        self.assertEqual(self.cli(["fingerprint"]), deleted)
        self.assertFalse((self.root / ".review-loop").exists())

    def test_fingerprint_tracks_index_and_head_without_content_changes(self):
        (self.root / "app.txt").write_text("dirty\n")
        before = self.cli(["fingerprint"])
        self.git("add", "app.txt")
        staged = self.cli(["fingerprint"])
        self.assertEqual(staged["manifest"]["files"], before["manifest"]["files"])
        self.assertNotEqual(staged["snapshot"], before["snapshot"])
        self.git("commit", "-qm", "fixture staging")
        committed = self.cli(["fingerprint"])
        self.assertEqual(committed["manifest"]["files"], staged["manifest"]["files"])
        self.assertNotEqual(committed["snapshot"], staged["snapshot"])
        self.assertFalse((self.root / ".review-loop").exists())

    def test_fingerprint_rejects_drift_and_unsupported_files_without_storage(self):
        with patch("review_ledger.snapshot", side_effect=[{"head": "before"}, {"head": "after"}]):
            with self.assertRaisesRegex(review_ledger.LedgerError, "changed during fingerprint"):
                review_ledger.fingerprint(None, self.root)
        (self.root / "app.txt").unlink()
        os.mkfifo(self.root / "app.txt")
        self.assertIn("Unsupported", self.cli(["fingerprint"], ok=False))
        self.assertFalse((self.root / ".review-loop").exists())

    @pytest.mark.state_logic
    def test_coordinated_handbacks_preserve_schema_one_evidence(self):
        style_assessment = {
            "validator": "review-adjudicator", "report_action": "None",
            "reachability": "Accurate inline object type violates only a style convention",
            "confidence": "High", "priority": "No correction warranted",
        }
        for mode, strategy in product(("nested", "flat"), ("specialists", "sweep-first")):
            self.init()
            self.send("start_review")
            full_passes = [
                coordinated_pass(self.state["snapshot"], mode, strategy, review_type=purpose)
                for purpose in ("correctness", "documentation", "integration")
            ]
            for origin, basis in (("specialist", "observed"), ("coordinator", "inferred")):
                self.send("finding", key=f"{origin}-boundary", summary="Fixture boundary mismatch",
                          locations=["app.txt:1"], severity="High",
                          evidence=[f"origin={origin}; assignment=correctness; mode={mode}; basis={basis}"])
            self.send("finding", key="specialist-boundary", summary="Same boundary mismatch",
                      locations=["app.txt:1"], severity="High",
                      evidence=["origin=other-specialist; basis=observed; reproduced same failure"])
            self.send("finding", key="docs-style", summary="Accurate inline object type",
                      locations=["app.txt:1"], severity="Low",
                      evidence=["origin=docs; basis=inferred; kind=style; main_min_severity=Medium"])
            self.reject("decision", id="F002", validation="invalid", disposition="ignored",
                        severity="High", evidence=["Caller validation waits for completed passes"])
            self.send("review_done", passes=full_passes, checks=CHECKS)
            self.send("decision", id="F001", validation="valid", disposition="open", severity="High",
                      evidence=["validator=review-adjudicator; traced specialist evidence"])
            self.send("decision", id="F002", validation="invalid", disposition="ignored",
                      severity="High", evidence=["validator=independent-caller-validator; checked adjudicator claim"])
            self.send("decision", id="F003", validation="valid", disposition="ignored",
                      severity="Low", reason="Accurate documentation differs only in presentation",
                      evidence=[json.dumps(style_assessment)])
            self.send("start_fix", findings=["F001"], files=["app.txt"])
            (self.root / "app.txt").write_text(f"corrected {mode} {strategy}\n")
            self.send("fix_done", results={"F001": {"result": "applied", "evidence": "Correction"}},
                      checks=CHECKS)
            focused_passes = [
                coordinated_pass(self.state["snapshot"], mode, strategy, review_type=purpose)
                for purpose in ("correctness", "documentation", "integration")
            ]
            self.send("fixes_reviewed", passes=focused_passes)
            self.decide(disposition="fixed")
            self.send("advance")
            self.review()
            self.send("advance")
            report = self.cli(["status", self.ledger])
            self.assertEqual(report["outcome"], "completed_with_exceptions")
            self.assertEqual(len(report["loops"]), 2)
            self.assertEqual(len(report["loops"][0]["cycles"]), 1)
            self.assertEqual(report["loops"][0]["review"]["passes"], full_passes)
            self.assertEqual(report["loops"][0]["cycles"][0]["review"]["passes"], focused_passes)
            self.assertEqual(len(report["findings"]["F001"]["observations"]), 2)
            self.assertIn("basis=observed", report["findings"]["F001"]["observations"][0]["evidence"][0])
            self.assertIn("origin=other-specialist", report["findings"]["F001"]["observations"][1]["evidence"][0])
            self.assertIn("basis=inferred", report["findings"]["F002"]["observations"][0]["evidence"][0])
            self.assertIn("main_min_severity=Medium", report["findings"]["F003"]["observations"][0]["evidence"][0])
            self.assertEqual(report["findings"]["F003"]["severity"], "Low")
            self.assertEqual(report["findings"]["F003"]["validation"], "valid")
            self.assertEqual(report["findings"]["F003"]["disposition"], "ignored")
            self.assertEqual(json.loads(report["findings"]["F003"]["decisions"][0]["evidence"][0]),
                             style_assessment)
            self.assertEqual(report["findings"]["F003"]["decisions"][0]["reason"],
                             "Accurate documentation differs only in presentation")
            self.assertEqual(report["findings"]["F002"]["validation"], "invalid")
            self.assertIn("validator=independent-caller-validator",
                          report["findings"]["F002"]["decisions"][0]["evidence"][0])
            self.assertEqual(json.loads(Path(self.ledger).read_text())["schema"], 1)

    @pytest.mark.state_logic
    def test_ledger_accepts_mapped_workers_and_preserves_original_reports(self):
        for observed in (True, False):
            with self.subTest(caller_observes_identity=observed):
                self.init()
                self.send("start_review")
                for kind in ("review_done", "fixes_reviewed"):
                    original = {"assignment": f"{kind}-correctness", "worker": None,
                                "snapshot": self.state["snapshot"]}
                    native_worker = f"fixture-native-{kind}" if observed else None
                    mapped = {**PASSES[0],
                              "worker": native_worker or "unobserved (non-identity marker)",
                              "evidence": json.dumps({
                                  "original_report": original,
                                  "caller_observation": {
                                      "worker": native_worker,
                                      "source": "Synthetic caller fixture" if observed else "Not exposed",
                                  },
                                  "worker_field_kind": "native identity" if observed else "non-identity marker",
                                  "limitations": [] if observed else ["Native identity is unobserved"],
                              })}
                    values = {"checks": CHECKS} if kind == "review_done" else {}
                    self.assertIn("Expected non-empty text",
                                  self.reject(kind, passes=[{**mapped, "worker": None}], **values))
                    self.send(kind, passes=[mapped], **values)
                    saved = self.cli(["status", self.ledger])["history"][-1]["passes"][0]
                    self.assertEqual(saved, mapped)
                    self.assertEqual(json.loads(saved["evidence"])["original_report"], original)
                    if kind == "review_done":
                        self.finding()
                        self.decide()
                        self.send("start_fix", findings=["F001"], files=["app.txt"])
                        (self.root / "app.txt").write_text(f"corrected fixture {observed}\n")
                        self.send("fix_done", checks=CHECKS,
                                  results={"F001": {"result": "applied", "evidence": "Changed fixture"}})
                self.decide(disposition="fixed")
                self.send("advance")
                self.review()
                self.send("advance")
                self.assertEqual(self.state["outcome"], "completed")

    @pytest.mark.state_logic
    def test_incomplete_handbacks_preserve_diagnostics_and_resumability(self):
        for outcome in ("blocked", "interrupted", "failed", "stalled"):
            self.init()
            self.send("start_review")
            self.finding("received-before-failure")
            reason = json.dumps({"assignment": "correctness", "outcome": "failed",
                                 "selection": "configured default; actual unknown",
                                 "coverage": "partial", "diagnostics": "Fixture worker unavailable"})
            self.send("stop", outcome=outcome, reason=reason)
            report = self.cli(["status", self.ledger])
            self.assertEqual(report["stop_reason"], reason)
            self.assertEqual(report["findings"]["F001"]["validation"], "pending")
            self.assertNotIn("review_done", [event["type"] for event in report["history"]])
            if outcome in ("blocked", "interrupted"):
                self.send("resume")
                self.assertEqual(self.state["phase"], "reviewing")
                self.assertEqual(len(self.state["loops"]), 1)
                self.send("stop", outcome="failed")
            else:
                self.reject("resume")

    @pytest.mark.state_logic
    def test_incomplete_focused_handback_resumes_the_same_fix_cycle(self):
        self.init()
        self.review()
        self.finding()
        self.decide()
        self.send("start_fix", findings=["F001"], files=["app.txt"])
        (self.root / "app.txt").write_text("corrected\n")
        self.send("fix_done", results={"F001": {"result": "applied", "evidence": "Correction"}},
                  checks=CHECKS)
        self.finding("pending-integration-assessment")
        self.send("stop", outcome="blocked", reason="Focused specialist report unavailable")
        self.send("resume")
        self.assertEqual(self.state["phase"], "reviewing_fixes")
        self.assertEqual(len(self.state["loops"]), 1)
        self.assertEqual(len(self.state["loops"][0]["cycles"]), 1)
        self.reject("start_review")
        self.send("fixes_reviewed", passes=[coordinated_pass(self.state["snapshot"], "flat")])
        self.decide("F002", validation="invalid", disposition="ignored")
        self.decide(disposition="fixed")
        self.send("advance")
        self.assertEqual(self.state["phase"], "ready_review")

    def test_ledger_commands_from_subdirectories(self):
        """Changing the launch directory must not select a different run."""
        nested = self.root / "source folder"
        nested.mkdir()
        self.init()
        before = self.state["snapshot"]
        self.review()
        self.finding()
        self.decide()
        self.fix()
        for directory in (self.root, nested):
            self.cwd = directory
            for ledger in (self.ledger, os.path.relpath(self.ledger, self.root)):
                with self.subTest(directory=directory, ledger=ledger):
                    report = self.cli(["status", ledger])
                    self.assertEqual(report["ledger"], self.ledger)
                    self.assertEqual(report["revision"], self.state["revision"])
                    self.assertFalse(report["drift"])
                    self.state = self.cli(
                        ["apply", ledger, "--revision", str(self.state["revision"])],
                        self.event("stop", outcome="interrupted"))
                    self.assertEqual(self.state["outcome"], "interrupted")
                    self.state = self.cli(
                        ["apply", ledger, "--revision", str(self.state["revision"])],
                        self.event("resume"))
                    self.assertEqual(self.state["outcome"], "running")
                    differences = self.cli(["diff", ledger, "--from", before])
                    self.assertEqual(len(differences), 1)
                    self.assertEqual(differences[0]["file"], "app.txt")
                    self.assertIn("-before", differences[0]["diff"])
                    self.assertIn("+fixed", differences[0]["diff"])

    def test_ledger_paths_accept_external_storage_but_reject_another_owner(self):
        """Storage is external; ownership still binds it to the original checkout."""
        nested = self.root / "source"
        nested.mkdir()
        self.init()
        self.cwd = nested
        self.assertEqual(self.cli(["status", self.ledger])["snapshot"], self.state["snapshot"])
        for ledger in (self.storage.parent / ("a" * 64) / Path(self.ledger).parent.name / "REVIEW_LEDGER.json",
                       self.root / "storage" / Path(self.ledger).parent.name / "REVIEW_LEDGER.json"):
            with self.subTest(ledger=ledger):
                error = self.cli(["status", str(ledger)], ok=False)
                self.assertRegex(error, "different worktree|outside its repository")

    def test_ledger_paths_reject_symlink_run(self):
        """A valid-looking storage path cannot alias a run through a symlink."""
        self.init()
        alias = self.storage / ("b" * 32)
        alias.symlink_to(Path(self.ledger).parent)
        for ledger in (alias / "REVIEW_LEDGER.json",
                       Path(os.path.relpath(alias, self.root)) / "REVIEW_LEDGER.json"):
            with self.subTest(ledger=ledger):
                error = self.cli(["status", str(ledger)], ok=False)
                self.assertIn("Symlink not allowed", error)

    def test_external_storage_rejects_other_repositories_and_recovers(self):
        other = self.folder / "other-repository"
        subprocess.run(["git", "init", "-q", str(other)], env=self.env, check=True)
        for destination in (self.root / "state", other / "state", other / ".git/state"):
            with self.subTest(destination=destination):
                self.env["XDG_STATE_HOME"] = str(destination)
                self.assertIn("outside", self.cli(
                    ["init", "--objective", "Fixture", "--scope", "repository"], ok=False))
                self.assertFalse(destination.exists())
        self.env["XDG_STATE_HOME"] = str(self.folder / "state")
        self.init()
        self.assertFalse(Path(self.ledger).is_relative_to(self.root))

    def test_explicit_storage_does_not_require_an_eligible_default(self):
        invalid = self.root / "state"
        self.env["XDG_STATE_HOME"] = str(invalid)
        self.init("--storage", str(self.storage))
        self.assertEqual(self.cli(["status", self.ledger])["revision"], 0)
        self.assertFalse(invalid.exists())
        self.assertIn("outside", self.cli(
            ["init", "--objective", "Fixture", "--scope", "repository"], ok=False))
        source = self.legacy_run()
        self.assertIn("Legacy review records remain", self.cli(
            ["init", "--objective", "Fixture", "--scope", "repository",
             "--storage", str(self.storage)], ok=False))
        self.assertTrue((source / "REVIEW_LEDGER.json").is_file())

    def test_saved_history_and_diff_survive_missing_worktree(self):
        self.init()
        initial = self.state["snapshot"]
        self.review()
        self.finding()
        self.decide()
        self.fix()
        expected = self.cli(["diff", self.ledger, "--from", initial])
        self.root.rename(self.folder / "removed-worktree")
        self.cwd = self.folder
        saved = self.cli(["inspect", self.ledger])
        self.assertIsNone(saved["drift"])
        self.assertEqual(len(saved["loops"][0]["cycles"]), 1)
        self.assertEqual(expected, self.cli(["diff", self.ledger, "--from", initial]))
        self.cli(["status", self.ledger], ok=False)

    def test_offline_reads_survive_repository_created_around_storage(self):
        self.init()
        initial = self.state["snapshot"]
        self.review()
        self.finding()
        self.decide()
        self.fix()
        commands = (["inspect", self.ledger], ["diff", self.ledger, "--from", initial])
        expected = [self.cli(command) for command in commands]
        original = review_ledger.stored_files(Path(self.ledger).parent)
        self.git("init", "-q", self.env["XDG_STATE_HOME"])
        self.assertIn("outside every repository", self.cli(["status", self.ledger], ok=False))
        self.assertIn("outside every repository", self.reject("stop", outcome="interrupted"))
        for command, result in zip(commands, expected):
            with self.subTest(command=command[0]):
                self.assertEqual(self.cli(command), result)
        self.assertEqual(review_ledger.stored_files(Path(self.ledger).parent), original)
        denial = self.reject("stop", outcome="interrupted")
        self.assertIn("outside every repository", denial)
        self.assertIn("copy", denial)
        self.assertIn("<worktree-identity>/<run-id>", denial)
        self.assertIn("status", denial)
        self.assertIn("apply", denial)
        old_ledger = self.ledger
        destination = self.folder / "recovered" / self.storage.name / Path(old_ledger).parent.name
        shutil.copytree(Path(old_ledger).parent, destination)
        self.ledger = str(destination / "REVIEW_LEDGER.json")
        restored = self.cli(["status", self.ledger])
        self.assertEqual(restored["revision"], self.state["revision"])
        self.assertEqual(restored["loops"], self.state["loops"])
        self.send("stop", outcome="interrupted")
        self.assertIn("outside every repository", self.cli(
            ["apply", old_ledger, "--revision", str(restored["revision"])],
            self.event("stop", outcome="interrupted"), ok=False))
        self.assertEqual(review_ledger.stored_files(Path(old_ledger).parent), original)

    def test_offline_reads_follow_migrated_legacy_references(self):
        self.init()
        initial = self.state["snapshot"]
        self.review()
        self.finding()
        self.decide()
        self.fix()
        expected = (self.cli(["inspect", self.ledger]),
                    self.cli(["diff", self.ledger, "--from", initial]))
        source = self.legacy_run()
        legacy = source / "REVIEW_LEDGER.json"
        self.cli(["migrate", str(legacy), "--shutdown-evidence", "Fixture workers are stopped"])
        original = review_ledger.stored_files(Path(self.ledger).parent)
        for removed in (False, True):
            if removed:
                self.root.rename(self.folder / "removed-worktree")
                self.cwd = self.folder
            references = (str(legacy),) if removed else (str(legacy), str(legacy.relative_to(self.root)))
            for reference in references:
                commands = (["inspect", reference], ["diff", reference, "--from", initial])
                for command, result in zip(commands, expected):
                    with self.subTest(removed=removed, command=command):
                        self.assertEqual(self.cli(command), result)
        self.assertEqual(review_ledger.stored_files(Path(self.ledger).parent), original)

    def test_offline_legacy_resolution_retains_path_and_owner_checks(self):
        self.init()
        ledger = Path(self.ledger)
        legacy = self.root / ".review-loop"
        legacy.symlink_to(self.folder / "missing-storage", target_is_directory=True)
        reference = legacy / ledger.parent.name / ledger.name
        commands = (["inspect"], ["diff", "--from", self.state["snapshot"]])
        for command in commands:
            with self.subTest(command=command[0], invalid="symlink"):
                self.assertIn("Symlink not allowed", self.cli([*command, str(reference)], ok=False))
        other_root = self.folder / "other-owner"
        other_storage = review_ledger.storage(other_root)
        other_storage.mkdir(parents=True)
        ledger.parent.rename(other_storage / ledger.parent.name)
        reference = other_root / ".review-loop" / ledger.parent.name / ledger.name
        for command in commands:
            with self.subTest(command=command[0], invalid="owner"):
                self.assertIn("different worktree", self.cli([*command, str(reference)], ok=False))

    def test_external_run_recovery_keeps_different_runs_separate(self):
        invalid = self.root / "private-run"
        first = review_ledger.external_run_directory(invalid, "a" * 32, self.root)
        first.mkdir(parents=True)
        evidence = first / "retained.json"
        evidence.write_text("Retained first-run evidence\n")
        second = review_ledger.external_run_directory(invalid, "b" * 32, self.root)
        self.assertNotEqual(first, second)
        self.assertTrue(second.is_relative_to(Path(self.env["XDG_STATE_HOME"])))
        self.assertFalse(second.exists())
        self.assertFalse(invalid.exists())
        self.assertEqual(evidence.read_text(), "Retained first-run evidence\n")

    def test_external_run_recovery_preserves_checker_failure(self):
        with patch("review_ledger.subprocess.run", side_effect=FileNotFoundError("Git unavailable")) as command:
            with self.assertRaisesRegex(FileNotFoundError, "Git unavailable"):
                review_ledger.external_run_directory(self.folder / "private-run", "a" * 32, self.root)
        command.assert_called_once()

    def test_external_run_recovery_rejects_failed_git_probes(self):
        destination = self.folder / "private-run"
        failures = [
            (-15, b""),
            (128, b"fatal: detected dubious ownership in repository\n"),
            (1, b"Git probe failed\n"),
        ]
        for returncode, stderr in failures:
            with self.subTest(returncode=returncode):
                result = subprocess.CompletedProcess([], returncode, b"", stderr)
                with patch("review_ledger.subprocess.run", return_value=result) as command:
                    with self.assertRaisesRegex(OSError, "Git storage check unavailable"):
                        review_ledger.external_run_directory(destination, "a" * 32, self.root)
                command.assert_called_once()
                self.assertFalse(destination.exists())
        self.assertEqual(review_ledger.external_run_directory(destination, "a" * 32, self.root), destination)

    def test_external_storage_ignores_git_discovery_ceiling(self):
        other = self.folder / "another-repository"
        subprocess.run(["git", "init", "-q", str(other)], env=self.env, check=True)
        nested = other / "nested"
        nested.mkdir()
        with patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": str(other),
                                    "GIT_DISCOVERY_ACROSS_FILESYSTEM": "0"}):
            with self.assertRaisesRegex(review_ledger.LedgerError, "outside every repository"):
                review_ledger.external_directory(nested / self.storage.name, self.root)

    def legacy_run(self):
        source = self.root / ".review-loop" / Path(self.ledger).parent.name
        source.parent.mkdir(exist_ok=True)
        Path(self.ledger).parent.rename(source)
        return source

    def test_legacy_migration_preserves_bytes_and_consumed_work(self):
        self.init()
        self.review()
        self.finding()
        self.decide()
        self.send("start_fix", findings=["F001"], files=["app.txt"])
        source = self.legacy_run()
        original = review_ledger.stored_files(source)
        legacy = str(source / "REVIEW_LEDGER.json")
        self.assertIn("migrate", self.cli(["apply", legacy, "--revision", str(self.state["revision"])],
                                        self.event("stop", outcome="interrupted"), ok=False))
        self.assertIn("Legacy", self.cli(["init", "--objective", "Other", "--scope", "all"], ok=False))
        migrated = self.cli(["migrate", legacy, "--shutdown-evidence", "Fixture workers are stopped"])
        self.assertEqual(migrated["ledger"], self.ledger)
        self.assertEqual(original, review_ledger.stored_files(Path(self.ledger).parent))
        self.assertFalse((self.root / ".review-loop").exists())
        self.assertEqual(self.cli(["status", legacy])["revision"], self.state["revision"])
        (self.root / "discovered.txt").write_text("Necessary correction\n")
        self.send("fix_done", results={"F001": {"result": "applied", "evidence": "Fixed dependency"}},
                  checks=CHECKS)
        self.assertEqual(len(self.state["loops"][0]["cycles"]), 1)

    def test_migration_retry_keeps_newer_destination_events(self):
        self.init()
        source = self.legacy_run()
        args = SimpleNamespace(ledger=str(source / "REVIEW_LEDGER.json"), shutdown_evidence="Stopped")
        with patch("review_ledger.shutil.rmtree", side_effect=OSError("interrupted cleanup")):
            with self.assertRaisesRegex(OSError, "interrupted cleanup"):
                review_ledger.migrate(args, self.root)
        self.assertTrue(source.exists())
        self.send("start_review")
        newer = Path(self.ledger).read_bytes()
        self.cli(["migrate", args.ledger, "--shutdown-evidence", "Stopped"])
        self.assertEqual(Path(self.ledger).read_bytes(), newer)
        self.assertFalse(source.exists())
        self.assertFalse(self.cli(["migrate", args.ledger, "--shutdown-evidence", "Stopped"])["migrated"])
        self.assertFalse((self.root / ".review-loop").exists())

    @pytest.mark.process
    def test_migration_retry_after_guard_release_keeps_cleanup_successful(self):
        self.init()
        source = self.legacy_run()
        legacy = str(source / "REVIEW_LEDGER.json")
        original = review_ownership.guard
        retried = []

        @contextmanager
        def retry_after_unlock(*args):
            with original(*args):
                yield
            retried.append(self.cli(["migrate", legacy, "--shutdown-evidence", "Fixture writers stopped"]))

        with patch.object(review_ownership, "guard", retry_after_unlock), \
                patch.object(review_ledger, "worktree", return_value=self.root), \
                patch.object(sys, "argv", ["review_ledger.py", "migrate", legacy,
                                          "--shutdown-evidence", "Fixture writers stopped"]), \
                patch.object(sys, "stdout", io.StringIO()), \
                patch.object(sys, "stderr", io.StringIO()) as errors:
            self.assertEqual(review_ledger.main(), 0, errors.getvalue())
        self.assertEqual(len(retried), 1)
        self.assertEqual(self.cli(["inspect", self.ledger])["revision"], self.state["revision"])
        self.assertFalse(source.parent.exists())

    def test_migration_retry_after_partial_source_deletion_preserves_history(self):
        self.init()
        self.send("start_review")
        source = self.legacy_run()
        args = SimpleNamespace(ledger=str(source / "REVIEW_LEDGER.json"), shutdown_evidence="Stopped")
        expected = review_ledger.stored_files(source)
        ledger = json.loads((source / "REVIEW_LEDGER.json").read_bytes())
        blob = next(iter(ledger["snapshots"][ledger["initial"]]["files"].values()))["blob"]

        def interrupted_cleanup(path):
            self.assertEqual(path, source)
            (source / "objects" / blob).unlink()
            raise OSError("interrupted after deleting a referenced object")

        with patch("review_ledger.shutil.rmtree", side_effect=interrupted_cleanup):
            with self.assertRaisesRegex(OSError, "referenced object"):
                review_ledger.migrate(args, self.root)
        self.assertEqual(review_ledger.stored_files(Path(self.ledger).parent), expected)
        self.assertRegex(self.cli(["init", "--objective", "Other", "--scope", "all"], ok=False),
                         "Legacy|Existing active run")
        self.cli(["migrate", args.ledger, "--shutdown-evidence", "Stopped"])
        self.assertFalse(source.exists())
        self.assertEqual(review_ledger.stored_files(Path(self.ledger).parent), expected)
        self.assertEqual(self.cli(["status", self.ledger])["revision"], self.state["revision"])
        self.send("stop", outcome="interrupted")
        self.send("resume")

    def test_migration_cleanup_retry_rejects_changed_destination_and_source(self):
        self.init()
        source = self.legacy_run()
        args = SimpleNamespace(ledger=str(source / "REVIEW_LEDGER.json"), shutdown_evidence="Stopped")
        with patch("review_ledger.shutil.rmtree", side_effect=OSError("interrupted cleanup")):
            with self.assertRaises(OSError):
                review_ledger.migrate(args, self.root)
        target = Path(self.ledger).parent
        obj = next((target / "objects").iterdir())
        original = obj.read_bytes()
        obj.write_bytes(b"damaged destination")
        self.cli(["migrate", args.ledger, "--shutdown-evidence", "Stopped"], ok=False)
        self.assertTrue(source.exists())
        self.assertEqual(obj.read_bytes(), b"damaged destination")
        obj.write_bytes(original)
        unexpected = source / "new-evidence"
        unexpected.write_text("retained source change")
        self.cli(["migrate", args.ledger, "--shutdown-evidence", "Stopped"], ok=False)
        self.assertEqual(unexpected.read_text(), "retained source change")
        unexpected.unlink()
        self.cli(["migrate", args.ledger, "--shutdown-evidence", "Stopped"])
        self.assertFalse(source.exists())

    def test_migration_retry_after_source_removal_preserves_newer_history(self):
        self.init()
        source = self.legacy_run()
        args = SimpleNamespace(ledger=str(source / "REVIEW_LEDGER.json"), shutdown_evidence="Stopped")
        sync_directory = review_ledger.sync_directory

        def interrupted_sync(path):
            if path == source.parent and not source.exists():
                raise OSError("interrupted after source removal")
            sync_directory(path)

        with patch("review_ledger.sync_directory", side_effect=interrupted_sync):
            with self.assertRaisesRegex(OSError, "source removal"):
                review_ledger.migrate(args, self.root)
        self.assertFalse(source.exists())
        self.send("start_review")
        newer = Path(self.ledger).read_bytes()
        self.cli(["migrate", args.ledger, "--shutdown-evidence", "Stopped"])
        self.assertEqual(Path(self.ledger).read_bytes(), newer)
        self.assertFalse(list(self.storage.glob(".migration-*.json")))

    def test_migrated_abandonment_retains_unavailable_spending(self):
        self.init()
        Path(self.ledger).write_bytes(b"{damaged history")
        self.cli(["abandon", self.ledger, "--reason", "Corrupt", "--evidence", "Fixture bytes",
                  "--shutdown-evidence", "Stopped"])
        source = self.legacy_run()
        marker = source / "ABANDONED.json"
        closed = json.loads(marker.read_bytes())
        closed["ledger"] = str(source / "REVIEW_LEDGER.json")
        marker.write_bytes(review_ledger.encode(closed))
        original = review_ledger.stored_files(source)

        def interrupted_cleanup(path):
            self.assertEqual(path, source)
            (source / "REVIEW_LEDGER.json").unlink()
            raise OSError("interrupted cleanup of corrupt history")

        args = SimpleNamespace(ledger=closed["ledger"], shutdown_evidence="Stopped")
        with patch("review_ledger.shutil.rmtree", side_effect=interrupted_cleanup):
            with self.assertRaisesRegex(OSError, "corrupt history"):
                review_ledger.migrate(args, self.root)
        self.cli(["migrate", closed["ledger"], "--shutdown-evidence", "Stopped"])
        self.assertEqual(original, review_ledger.stored_files(Path(self.ledger).parent))
        self.assertEqual(self.cli(["inspect", self.ledger])["allowance"], "unavailable")
        self.reject("resume")
        self.init()
        self.send("start_review")

    def test_tracked_review_loop_named_files_are_not_excluded(self):
        path = self.root / ".review-loop/source.txt"
        path.parent.mkdir()
        path.write_text("Project code, not review storage\n")
        self.git("add", "-f", ".review-loop/source.txt")
        result = self.cli(["fingerprint"])
        self.assertIn(".review-loop/source.txt", result["manifest"]["files"])
        self.assertFalse(self.storage.exists())

    @pytest.mark.state_logic
    def test_verified_fix_then_final_full_review(self):
        """Completion needs both verified correction and a subsequent whole-scope review."""
        self.init()
        self.review()
        self.finding()
        self.decide()
        self.fix()
        self.decide(disposition="fixed")
        self.send("advance")
        self.assertEqual(self.state["phase"], "ready_review")
        self.review()
        self.send("advance")
        self.assertEqual(self.state["outcome"], "completed")
        self.assertEqual(len(self.state["loops"]), 2)
        self.assertEqual(len(self.state["loops"][0]["cycles"]), 1)
        self.assertEqual(self.state["findings"]["F001"]["disposition"], "fixed")

    @pytest.mark.state_logic
    def test_inner_limit_stops_whole_run(self):
        """Unused outer allowance cannot bypass an exhausted correction sub-loop."""
        self.init("--max-fix-cycles", "1", "--max-loops", "5")
        self.review()
        self.finding()
        self.decide()
        self.fix("failed")
        self.send("advance")
        self.assertEqual(self.state["outcome"], "limit_reached")
        self.assertEqual(len(self.state["loops"]), 1)
        self.reject("start_review")
        self.reject("resume")
        self.assertEqual(self.state["findings"]["F001"]["disposition"], "fix_failed")

    @pytest.mark.state_logic
    def test_inner_retries_do_not_start_an_outer_review(self):
        """Repeated correction attempts belong to the review that found the issue."""
        self.init()
        self.review()
        self.finding()
        self.decide()
        self.fix("failed")
        self.send("advance")
        self.fix()
        self.decide(disposition="fixed")
        self.send("advance")
        self.assertEqual(len(self.state["loops"]), 1)
        self.assertEqual(len(self.state["loops"][0]["cycles"]), 2)

    @pytest.mark.state_logic
    def test_status_counts_failed_attempts_so_repetition_is_detected_in_code(self):
        """Two failures on one finding are visible, revalidation can resolve it, and the run completes."""
        self.init()
        self.review()
        self.finding()
        self.decide()
        self.assertEqual(self.cli(["status", self.ledger])["failed_attempts"], {})
        self.fix("failed")
        self.send("advance")
        self.assertEqual(self.cli(["status", self.ledger])["failed_attempts"], {"F001": 1})
        self.fix()
        self.decide(disposition="fix_failed")
        self.assertEqual(self.cli(["status", self.ledger])["failed_attempts"], {"F001": 2})
        self.decide(disposition="fix_failed")
        self.assertEqual(self.cli(["status", self.ledger])["failed_attempts"], {"F001": 2})
        self.send("advance")
        self.decide()
        self.fix()
        self.decide(disposition="fixed")
        self.send("advance")
        self.review()
        self.send("advance")
        self.assertEqual(self.state["outcome"], "completed")
        self.assertEqual(self.cli(["status", self.ledger])["failed_attempts"], {"F001": 2})

    @pytest.mark.state_logic
    def test_failed_attempt_counts_once_when_review_records_open_before_fix_failed(self):
        """An intermediate `open` decision cannot hide the rejection or double count it."""
        self.init()
        self.review()
        self.finding()
        self.decide()
        self.fix()
        self.decide(disposition="open")
        self.decide(disposition="fix_failed")
        self.decide(disposition="fix_failed")
        self.assertEqual(self.cli(["status", self.ledger])["failed_attempts"], {"F001": 1})
        self.send("advance")
        self.fix()
        self.decide(disposition="open")
        self.assertEqual(self.cli(["status", self.ledger])["failed_attempts"], {"F001": 2})

    @pytest.mark.state_logic
    def test_outer_limit_cannot_claim_final_confirmation(self):
        """A focused review alone cannot certify the entire scope after the last loop."""
        self.init("--max-loops", "1")
        self.review()
        self.finding()
        self.decide()
        self.fix()
        self.decide(disposition="fixed")
        self.send("advance")
        self.assertEqual(self.state["outcome"], "limit_reached")
        self.assertIn("Final full-scope", self.state["stop_reason"])

    @pytest.mark.state_logic
    def test_no_fixes_and_accepted_uncertainty(self):
        """Accepting uncertainty leaves a reported exception, not a clean result."""
        self.init()
        self.review()
        self.finding()
        self.reject("advance")
        self.decide(disposition="ignored", validation="uncertain")
        self.send("advance")
        self.assertEqual(self.state["outcome"], "completed_with_exceptions")
        self.assertEqual(self.state["loops"][0]["cycles"], [])

    @pytest.mark.state_logic
    def test_duplicate_suppression_and_reopening(self):
        """Repeated observations preserve suppression until an explicit new decision."""
        self.init()
        self.review()
        self.finding()
        self.decide(disposition="ignored")
        self.finding()
        self.assertEqual(len(self.state["findings"]), 1)
        self.assertEqual(len(self.state["findings"]["F001"]["observations"]), 2)
        self.assertEqual(self.state["findings"]["F001"]["disposition"], "ignored")
        self.decide()
        self.assertEqual(self.state["findings"]["F001"]["disposition"], "open")
        self.reject("advance")

    @pytest.mark.state_logic
    def test_failed_review_and_unverified_fix_are_not_clean(self):
        """Worker failure or failed checks must not become successful review evidence."""
        self.init()
        self.send("start_review")
        self.reject("review_done", passes=[{**PASSES[0], "result": "failed"}], checks=CHECKS)
        self.send("review_done", passes=PASSES, checks=CHECKS)
        self.finding()
        self.decide()
        self.reject("decision", id="F001", validation="valid", disposition="fixed",
                    severity="High", evidence=["No actual edit"])
        self.send("start_fix", findings=["F001"], files=["app.txt"])
        (self.root / "app.txt").write_text("attempted correction\n")
        self.send("fix_done", results={"F001": {"result": "applied", "evidence": "Attempt"}},
                  checks=[{**CHECKS[0], "result": "failed"}])
        self.send("fixes_reviewed", passes=PASSES)
        self.reject("decision", id="F001", validation="valid", disposition="fixed",
                    severity="High", evidence=["Checks did not pass"])
        self.reject("advance")

    @pytest.mark.state_logic
    def test_new_regression_validated_within_inner_cycle(self):
        """A correction regression must be adjudicated before another fix begins."""
        self.init()
        self.review()
        self.finding()
        self.decide()
        self.fix()
        self.decide(disposition="fixed")
        self.finding("regression")
        self.reject("advance")
        self.decide("F002")
        self.send("advance")
        self.send("start_fix", findings=["F002"], files=["app.txt"])
        self.assertEqual(len(self.state["loops"]), 1)
        self.assertEqual(len(self.state["loops"][0]["cycles"]), 2)

    @pytest.mark.state_logic
    def test_resume_and_external_drift(self):
        """Resumption keeps allowance use; changed evidence requires a counted review."""
        self.init()
        self.send("start_review")
        self.send("stop", outcome="interrupted")
        self.send("resume")
        self.assertEqual(len(self.state["loops"]), 1)
        (self.root / "app.txt").write_text("external change\n")
        self.assertTrue(self.cli(["status", self.ledger])["drift"])
        self.reject("review_done", passes=PASSES, checks=CHECKS)
        self.send("reconcile", evidence=["External change invalidates review"])
        self.review()
        self.assertEqual(len(self.state["loops"]), 2)

    @pytest.mark.state_logic
    def test_interrupted_fix_resumes_without_refunding_cycle(self):
        """Declared partial edits remain recoverable without granting a free fix attempt."""
        self.init()
        self.review()
        self.finding()
        self.decide()
        self.send("start_fix", findings=["F001"], files=["app.txt"])
        (self.root / "app.txt").write_text("partly fixed\n")
        self.send("stop", outcome="interrupted")
        self.send("resume")
        self.assertEqual(self.state["phase"], "fixing")
        self.assertEqual(len(self.state["loops"][0]["cycles"]), 1)
        self.send("fix_done", results={"F001": {"result": "applied", "evidence": "Recovered edit"}},
                  checks=CHECKS)

    def test_stopped_fix_can_be_abandoned_without_reverting_drift(self):
        for stopped, terminal in (("interrupted", "failed"), ("blocked", "stalled")):
            with self.subTest(stopped=stopped, terminal=terminal):
                self.init()
                self.review()
                self.finding()
                self.decide()
                self.send("start_fix", findings=["F001"], files=["app.txt"])
                (self.root / "app.txt").write_text(f"partial {stopped}\n")
                self.send("stop", outcome=stopped)
                before = self.state
                history = json.loads(Path(self.ledger).read_text())["events"]
                (self.root / "outside.txt").write_text(f"external {stopped}\n")
                self.git("add", "outside.txt")
                index = self.git("ls-files", "--stage", "-z")
                self.reject("resume")
                self.reject("reconcile", evidence=["Unexpected edits"])
                self.reject("stop", outcome="completed")
                self.reject("stop", outcome="interrupted")
                self.send("stop", outcome=terminal)
                self.assertEqual(self.state["outcome"], terminal)
                for key in ("snapshot", "phase", "loops", "findings", "limits"):
                    self.assertEqual(self.state[key], before[key])
                report = self.cli(["status", self.ledger])
                self.assertTrue(report["drift"])
                self.assertEqual(report["history"][:-1], history)
                self.assertEqual(report["revision"], before["revision"] + 1)
                self.assertEqual((self.root / "app.txt").read_text(), f"partial {stopped}\n")
                self.assertEqual((self.root / "outside.txt").read_text(), f"external {stopped}\n")
                self.assertEqual(self.git("ls-files", "--stage", "-z"), index)
                self.reject("resume")
                self.reject("reconcile", evidence=["Finished run"])
                self.reject("stop", outcome="failed")
        self.init()

    def test_stop_cannot_launder_stale_review(self):
        """Stopping after external edits must not relabel an old review as current."""
        self.init()
        self.send("start_review")
        (self.root / "app.txt").write_text("changed\n")
        self.send("stop", outcome="interrupted")
        self.reject("resume")
        self.send("reconcile", evidence=["Restart against external changes"])
        self.assertEqual(self.state["phase"], "ready_review")
        self.review()
        self.assertEqual(len(self.state["loops"]), 2)

    def test_run_isolation_and_active_writer_exclusion(self):
        """Runs share neither findings nor active write authority, even in one worktree."""
        self.init()
        first = self.ledger
        self.cli(["init", "--objective", "Other review", "--scope", "repository"], ok=False)
        self.review()
        self.send("advance")
        self.init()
        self.assertNotEqual(first, self.ledger)
        self.assertEqual(self.state["findings"], {})
        self.assertEqual(self.cli(["status", first])["outcome"], "completed")

    def test_revision_and_reason_are_required(self):
        """Stale writers and unexplained decisions cannot update durable history."""
        self.init()
        self.send("start_review")
        self.cli(["apply", self.ledger, "--revision", "0"], self.event("stop", outcome="failed"),
                 ok=False)
        self.reject("stop", outcome="failed", reason="")
        self.reject("stop", outcome="completed")

    def test_snapshots_capture_dirty_untracked_deleted_and_symlink(self):
        """Coverage follows Git enumeration without reading ignored or symlink targets."""
        (self.root / "new file.txt").write_text("untracked\n")
        (self.root / "ignored.txt").write_text("excluded\n")
        (self.root / "link").symlink_to("missing-target")
        (self.root / "app.txt").unlink()
        self.init()
        data = json.loads(Path(self.ledger).read_text())
        files = data["snapshots"][data["initial"]]["files"]
        self.assertIn("new file.txt", files)
        self.assertNotIn("ignored.txt", files)
        self.assertNotIn("app.txt", files)
        self.assertEqual(files["link"]["mode"], "120000")
        self.assertFalse(any(name.startswith(".review-loop/") for name in files))

    def test_discovered_fix_files_are_captured_but_index_changes_are_rejected(self):
        """Necessary discovered files enter the actual delta without authorizing staging."""
        self.init()
        self.review()
        self.finding()
        self.decide()
        self.send("start_fix", findings=["F001"], files=[])
        (self.root / "other.txt").write_text("unplanned\n")
        results = {"F001": {"result": "applied", "evidence": "Attempt"}}
        self.git("add", "app.txt")
        (self.root / "app.txt").write_text("staged change\n")
        self.git("add", "app.txt")
        self.reject("fix_done", results=results, checks=CHECKS)
        self.git("restore", "--staged", "app.txt")
        self.send("fix_done", results=results, checks=CHECKS)
        data = json.loads(Path(self.ledger).read_bytes())
        before = data["initial"]
        delta = self.cli(["diff", self.ledger, "--from", before])
        self.assertEqual({item["file"] for item in delta}, {"app.txt", "other.txt"})

    def test_snapshot_diff_and_corrupt_object(self):
        """Saved deltas must remain inspectable, and damaged evidence must fail loudly."""
        self.init()
        before = self.state["snapshot"]
        self.review()
        self.finding()
        self.decide()
        self.fix()
        differences = self.cli(["diff", self.ledger, "--from", before])
        self.assertEqual(differences[0]["file"], "app.txt")
        self.assertIn("-before", differences[0]["diff"])
        objects = Path(self.ledger).parent / "objects"
        next(objects.iterdir()).write_bytes(b"corrupt")
        self.cli(["status", self.ledger], ok=False)

    def test_inspection_validates_each_unique_object_and_rechecks_later_corruption(self):
        self.init()
        self.review()
        self.finding()
        self.decide()
        self.fix()
        path = Path(self.ledger)
        saved = json.loads(path.read_bytes())
        objects = {path.parent / "objects" / entry["blob"]
                   for snapshot in saved["snapshots"].values() for entry in snapshot["files"].values()}
        read = Path.read_bytes
        reads = []

        def counted_read(target):
            if target in objects:
                reads.append(target)
            return read(target)

        with patch.object(Path, "read_bytes", counted_read):
            inspected = review_ledger.status(SimpleNamespace(ledger=self.ledger), None)
        self.assertEqual(inspected["revision"], self.state["revision"])
        self.assertCountEqual(reads, objects)
        damaged = next(iter(objects))
        damaged.write_bytes(b"corrupt")
        with self.assertRaisesRegex(review_ledger.LedgerError, "Snapshot object checksum mismatch"):
            review_ledger.status(SimpleNamespace(ledger=self.ledger), None)
        self.assertIn("Snapshot object checksum mismatch", self.cli(["inspect", self.ledger], ok=False))

    def test_apply_reuses_locked_history_without_skipping_revision_or_freshness(self):
        self.init()
        self.review()
        self.finding()
        self.decide()
        self.fix()
        load = review_ledger.load
        with patch.object(review_ledger, "load", wraps=load) as loaded, \
                patch.object(review_ledger, "worktree", return_value=self.root), \
                patch.object(sys, "argv", ["review_ledger.py", "apply", self.ledger,
                                          "--revision", str(self.state["revision"])]), \
                patch.object(sys, "stdin", io.StringIO(json.dumps(
                    self.event("decision", id="F001", validation="valid", disposition="fixed",
                               severity="High", evidence=["Verified fixture correction"])))), \
                patch.object(sys, "stdout", io.StringIO()) as output, \
                patch.object(sys, "stderr", io.StringIO()) as errors:
            self.assertEqual(review_ledger.main(), 0, errors.getvalue())
        self.assertEqual(loaded.call_count, 1)
        applied = json.loads(output.getvalue())
        self.assertEqual(applied["revision"], self.state["revision"] + 1)
        self.assertEqual(applied["findings"]["F001"]["disposition"], "fixed")
        self.assertIn("Stale revision", self.reject("advance"))
        self.state = applied
        witness = review_history.witness_path(self.root, Path(self.ledger).parent.name)
        witness.unlink()
        self.assertIn("freshness", self.reject("advance"))

    def test_atomic_failure_preserves_previous_ledger(self):
        """A failed replacement must leave the last durable record and no pending file."""
        path = self.root / "record.json"
        path.write_bytes(b"old")
        with patch("review_ledger.os.replace", side_effect=OSError("fixture failure")):
            with self.assertRaises(OSError):
                review_ledger.atomic_write(path, b"new")
        self.assertEqual(path.read_bytes(), b"old")
        self.assertFalse(list(self.root.glob(".pending-*")))

    def test_invalid_limits_and_storage_symlinks(self):
        """Invalid initialization must not enable unbounded work or redirected storage."""
        self.cli(["init", "--objective", "Fixture", "--scope", "repository",
                  "--max-loops", "0"], ok=False)
        self.storage.rename(self.folder / "storage")
        self.storage.symlink_to(self.folder / "storage")
        self.cli(["init", "--objective", "Fixture", "--scope", "repository"], ok=False)

    def test_applied_fix_requires_actual_edits(self):
        """An agent's applied verdict is insufficient when the snapshot has no delta."""
        self.init()
        self.review()
        self.finding()
        self.decide()
        self.send("start_fix", findings=["F001"], files=["app.txt"])
        self.reject("fix_done", results={"F001": {"result": "applied", "evidence": "No change"}},
                    checks=CHECKS)

    def test_malformed_event_and_ledger_are_explicit_failures(self):
        """Bad input or damaged history must surface as errors, not empty clean runs."""
        self.init()
        self.cli(["apply", self.ledger, "--revision", "0"], ["not an event"], ok=False)
        self.reject("start_review", unexpected=True)
        path = Path(self.ledger)
        path.write_text("{broken")
        self.cli(["status", self.ledger], ok=False)

    def test_symlink_fix_declaration_and_parent_are_rejected(self):
        """Declared targets cannot escape through symlinks or parent traversal."""
        (self.root / "link").symlink_to("app.txt")
        self.init()
        self.review()
        self.finding()
        self.decide()
        self.reject("start_fix", findings=["F001"], files=["link"])
        self.reject("start_fix", findings=["F001"], files=["../outside"])

    def test_unsupported_file_initialization_does_not_leave_a_run(self):
        """Failed capture must not leave a resumable run.

        Replace a tracked file because Git may omit untracked special files.
        """
        (self.root / "app.txt").unlink()
        os.mkfifo(self.root / "app.txt")
        self.cli(["init", "--objective", "Fixture", "--scope", "repository"], ok=False)
        self.assertEqual(list(self.storage.iterdir()), [self.storage / ".lock"])

    def interrupt_init(self, boundary):
        script = """
import os
import sys
import review_ledger

boundary = sys.argv[1]
write = review_ledger.atomic_write
def interrupted_write(path, data):
    write(path, data)
    if (boundary == "object" and path.parent.name == "objects" or
            boundary == "ledger" and path.name == "REVIEW_LEDGER.json"):
        os._exit(75)

rename = review_ledger.os.rename
def interrupted_rename(source, destination):
    rename(source, destination)
    if boundary == "published":
        os._exit(75)

review_ledger.atomic_write = interrupted_write
review_ledger.os.rename = interrupted_rename
sys.argv = ["review_ledger.py", "init", "--objective", "Interrupted fixture",
            "--scope", "repository"]
sys.exit(review_ledger.main())
"""
        result = subprocess.run(
            [sys.executable, "-c", script, boundary], cwd=self.root,
            env={**self.env, "PYTHONPATH": str(HELPER.parent)}, capture_output=True,
        )
        self.assertEqual(result.returncode, 75, result.stderr)
        self.assertEqual(result.stdout, b"")

    @pytest.mark.process(helpers=False)
    def test_interrupted_initial_snapshot_allows_retry(self):
        self.interrupt_init("object")
        self.assertTrue(list(self.storage.glob("*/objects/*")))
        self.init()
        self.review()
        self.send("advance")
        self.assertEqual(self.state["outcome"], "completed")
        self.assertEqual((self.root / "app.txt").read_text(), "before\n")

    @pytest.mark.process(helpers=False)
    def test_interrupted_unpublished_ledger_allows_retry(self):
        self.interrupt_init("ledger")
        self.init()
        self.cli(["init", "--objective", "Another run", "--scope", "repository"], ok=False)
        self.send("start_review")
        self.send("stop", outcome="interrupted")
        self.send("resume")
        self.assertEqual(len(self.state["loops"]), 1)

    @pytest.mark.process(helpers=False)
    def test_interruption_after_publication_preserves_the_run(self):
        self.interrupt_init("published")
        ledgers = list(self.storage.glob("*/REVIEW_LEDGER.json"))
        self.assertEqual(len(ledgers), 1)
        self.ledger = str(ledgers[0])
        self.state = self.cli(["status", self.ledger])
        self.assertIn("Existing active run", self.cli(
            ["init", "--objective", "Another run", "--scope", "repository"], ok=False))
        self.review()
        self.send("advance")
        self.assertEqual(self.state["outcome"], "completed")

    def test_active_run_exclusion_survives_storage_and_xdg_changes(self):
        self.init("--storage", str(self.folder / "first" / self.storage.name))
        self.send("start_review")
        self.send("stop", outcome="interrupted")
        original = Path(self.ledger).read_bytes()
        other = self.folder / "second" / self.storage.name
        self.env["XDG_STATE_HOME"] = str(self.folder / "another-state")
        message = self.cli(["init", "--storage", str(other),
                            "--objective", "Another run", "--scope", "repository"], ok=False)
        self.assertIn("Existing active run", message)
        self.assertIn(self.ledger, message)
        self.assertEqual(Path(self.ledger).read_bytes(), original)
        self.send("resume")
        self.send("stop", outcome="failed")
        self.init("--storage", str(other))
        self.assertEqual(Path(self.ledger).parent.parent, other)

    def test_damaged_ownership_recovers_without_replacing_history(self):
        self.init()
        self.send("start_review")
        before = Path(self.ledger).read_bytes()
        owner = review_ownership.directory(self.root) / "OWNER.json"
        owner.write_text("{broken")
        self.assertIn("recover-ownership", self.cli(
            ["init", "--objective", "Another run", "--scope", "repository"], ok=False))
        self.assertEqual(self.cli(["status", self.ledger])["revision"], self.state["revision"])
        self.cli(["recover-ownership", self.ledger, "--reason", "Restore retained ownership",
                  "--shutdown-evidence", "Fixture workers exited"])
        self.assertEqual(Path(self.ledger).read_bytes(), before)
        self.assertEqual(len(list(owner.parent.glob("OWNER-*.json"))), 1)
        self.send("stop", outcome="interrupted")
        other = self.folder / "another" / self.storage.name
        self.assertIn("Existing active run", self.cli(
            ["init", "--storage", str(other), "--objective", "Another run", "--scope", "repository"], ok=False))
        self.send("resume")
        self.send("stop", outcome="failed")
        self.init("--storage", str(other))

    def test_missing_store_release_preserves_loss_and_allows_new_work(self):
        self.init("--max-loops", "2")
        self.send("start_review")
        owner = review_ownership.directory(self.root) / "OWNER.json"
        original_owner = json.loads(owner.read_bytes())
        shutil.rmtree(self.storage)
        destination = self.folder / "replacement" / self.storage.name
        message = self.cli(["init", "--storage", str(destination),
                            "--objective", "Another run", "--scope", "repository"], ok=False)
        self.assertIn("release-ownership", message)
        self.assertFalse(destination.exists())
        arguments = ["release-ownership", "--storage", str(self.storage),
                     "--replacement-storage", str(destination), "--reason", "No history survived",
                     "--shutdown-evidence", "Fixture workers exited"]
        for flag in ("--reason", "--shutdown-evidence"):
            invalid = arguments.copy()
            invalid[invalid.index(flag) + 1] = " "
            self.cli(invalid, ok=False)
            self.assertEqual(json.loads(owner.read_bytes()), original_owner)
        released = self.cli(arguments)
        self.assertEqual(released["outcome"], "failed")
        self.assertEqual(released["allowance"], "unavailable")
        self.assertEqual(released["owner"], original_owner)
        self.assertFalse(self.storage.exists())
        self.assertEqual(self.cli(arguments), released)
        self.init("--storage", str(destination))
        self.assertEqual(self.cli(arguments), released)
        self.assertIn("Existing active run", self.cli(
            ["init", "--storage", str(self.folder / "other" / self.storage.name),
             "--objective", "Another run", "--scope", "repository"], ok=False))
        self.review()
        self.send("advance")
        self.assertEqual(self.state["outcome"], "completed")
        self.assertIn("released", self.cli(
            ["init", "--objective", "Reuse lost store", "--scope", "repository"], ok=False))
        self.assertFalse(self.storage.exists())
        self.assertEqual(json.loads(next(owner.parent.glob("RELEASE-*.json")).read_bytes()), released)

    def test_recovery_rejects_stale_copy_after_newer_store_is_lost(self):
        self.init("--max-loops", "2")
        backup = self.folder / "backup" / self.storage.name
        shutil.copytree(self.storage, backup)
        stale = backup / Path(self.ledger).parent.name / "REVIEW_LEDGER.json"
        self.review()
        self.finding()
        self.decide()
        self.send("start_fix", findings=["F001"], files=["app.txt"])
        self.assertEqual(len(self.state["loops"][0]["cycles"]), 1)
        self.storage.rename(self.folder / "offline-latest")
        before = stale.read_bytes()
        owner = review_ownership.directory(self.root) / "OWNER.json"
        ownership = owner.read_bytes()
        self.assertIn("freshness", self.cli(
            ["recover-ownership", str(stale), "--reason", "Only the older backup is available",
             "--shutdown-evidence", "All fixture workers exited"], ok=False))
        self.assertEqual(owner.read_bytes(), ownership)
        self.assertEqual(stale.read_bytes(), before)
        self.assertEqual(self.cli(["inspect", str(stale)])["loops"], [])
        self.assertIn("freshness", self.cli(
            ["apply", str(stale), "--revision", "0"], self.event("stop", outcome="interrupted"), ok=False))
        closed = self.cli(["abandon", str(stale), "--reason", "Backup predates consumed work",
                           "--evidence", "Freshness witness identifies a later revision",
                           "--shutdown-evidence", "All fixture workers exited"])
        self.assertEqual(closed["allowance"], "unavailable")
        self.assertEqual(stale.read_bytes(), before)
        self.assertEqual(self.cli(["recover-ownership", str(stale), "--reason", "Retain terminal loss",
                                   "--shutdown-evidence", "All fixture workers exited"]), closed)
        self.init("--storage", str(backup))
        self.send("start_review")
        self.assertEqual(len(self.state["loops"]), 1)

    def test_recovery_preserves_current_copy_and_spent_allowances(self):
        self.init("--max-loops", "2")
        self.review()
        self.finding()
        self.decide()
        self.send("start_fix", findings=["F001"], files=["app.txt"])
        backup = self.folder / "backup" / self.storage.name
        shutil.copytree(self.storage, backup)
        copied = backup / Path(self.ledger).parent.name / "REVIEW_LEDGER.json"
        self.storage.rename(self.folder / "offline-latest")
        restored = self.cli(["recover-ownership", str(copied), "--reason", "Current verified copy",
                             "--shutdown-evidence", "All fixture workers exited"])
        self.assertEqual(restored["revision"], self.state["revision"])
        self.assertEqual(restored["loops"], self.state["loops"])
        self.ledger, self.state = str(copied), restored
        self.send("stop", outcome="interrupted")
        self.send("resume")
        self.assertEqual(len(self.state["loops"][0]["cycles"]), 1)
        self.send("stop", outcome="failed")

    def assert_missing_freshness_recovers(self, damage):
        self.init()
        self.send("start_review")
        path = Path(self.ledger)
        before = path.read_bytes()
        witness = review_history.witness_path(self.root, path.parent.name)
        witness.unlink()
        if damage == "malformed":
            witness.write_text("{broken")
        if damage == "symlink":
            sentinel = self.folder / "not-a-witness"
            sentinel.write_text("untouched")
            witness.symlink_to(sentinel)
        self.assertIn("freshness", self.cli(
            ["recover-ownership", self.ledger, "--reason", "Recover retained history",
             "--shutdown-evidence", "All fixture workers exited"], ok=False))
        self.assertIn("freshness", self.reject("stop", outcome="interrupted"))
        self.assertEqual(len(self.cli(["inspect", self.ledger])["loops"]), 1)
        closed = self.cli(["abandon", self.ledger, "--reason", "Freshness cannot be established",
                           "--evidence", "Independent witness is unavailable",
                           "--shutdown-evidence", "All fixture workers exited"])
        self.assertEqual(closed["allowance"], "unavailable")
        self.assertEqual(path.read_bytes(), before)
        if damage == "symlink":
            self.assertEqual(sentinel.read_text(), "untouched")
        self.init()
        self.send("start_review")

    def test_missing_freshness_uses_unavailable_spending_recovery(self):
        self.assert_missing_freshness_recovers("missing")

    def test_corrupt_freshness_uses_unavailable_spending_recovery(self):
        self.assert_missing_freshness_recovers("malformed")

    def test_symlink_freshness_uses_unavailable_spending_recovery(self):
        self.assert_missing_freshness_recovers("symlink")

    def interrupt_apply(self, event, boundary):
        script = """
import os
import sys
import review_ledger

boundary = sys.argv.pop(1)
write = review_ledger.atomic_write
def interrupted_write(path, data):
    if (boundary == "ledger" and path.name == "REVIEW_LEDGER.json" or
            boundary == "witness" and path.name.startswith("HISTORY-")):
        os._exit(75)
    write(path, data)
review_ledger.atomic_write = interrupted_write
sys.exit(review_ledger.main())
"""
        result = subprocess.run(
            [sys.executable, "-c", script, boundary, "apply", self.ledger,
             "--revision", str(self.state["revision"])], cwd=self.root,
            env={**self.env, "PYTHONPATH": str(HELPER.parent)}, text=True,
            input=json.dumps(event), capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 75, result.stderr)
        self.assertEqual(result.stdout, "")

    @pytest.mark.process(helpers=False)
    def test_interrupted_witness_write_allows_one_counted_retry(self):
        self.init()
        before = Path(self.ledger).read_bytes()
        self.interrupt_apply(self.event("start_review"), "witness")
        self.assertEqual(Path(self.ledger).read_bytes(), before)
        self.assertEqual(self.cli(["status", self.ledger])["revision"], 0)
        self.send("start_review")
        self.assertEqual(len(self.state["loops"]), 1)

    @pytest.mark.process(helpers=False)
    def test_interrupted_history_write_cannot_resume_old_counters(self):
        self.init()
        before = Path(self.ledger).read_bytes()
        self.interrupt_apply(self.event("start_review"), "ledger")
        self.assertEqual(Path(self.ledger).read_bytes(), before)
        self.assertIn("freshness", self.cli(["status", self.ledger], ok=False))
        self.assertIn("freshness", self.reject("start_review"))
        self.assertIn("freshness", self.cli(
            ["recover-ownership", self.ledger, "--reason", "Recover interrupted history write",
             "--shutdown-evidence", "Fixture process exited"], ok=False))
        closed = self.cli(["abandon", self.ledger, "--reason", "History publication was interrupted",
                           "--evidence", "The witnessed event is absent from the ledger",
                           "--shutdown-evidence", "Fixture process exited"])
        self.assertEqual(closed["allowance"], "unavailable")
        self.assertEqual(len(review_history.read(self.root, Path(self.ledger).parent.name)["events"]), 1)
        self.init()
        self.send("start_review")

    @pytest.mark.process(helpers=False)
    def test_interrupted_failed_stop_revokes_cached_acceptance(self):
        self.init()
        self.review()
        self.send("advance")
        accepted = self.cli(["status", self.ledger])
        before = Path(self.ledger).read_bytes()
        self.interrupt_apply(self.event("stop", outcome="failed"), "ledger")
        self.assertEqual(Path(self.ledger).read_bytes(), before)
        self.storage.rename(self.folder / "offline-history")
        self.assertIn("invalidated", review_ledger.cached_invalidation(self.root, Path(self.ledger), accepted))

    @pytest.mark.process(helpers=False)
    def test_interrupted_abandonment_retains_revocation_and_can_finish(self):
        self.init()
        self.review()
        self.send("advance")
        accepted = self.cli(["status", self.ledger])
        path = Path(self.ledger)
        blob = next((path.parent / "objects").iterdir())
        content = blob.read_bytes()
        blob.unlink()
        arguments = ["abandon", self.ledger, "--reason", "A required object is unavailable",
                     "--evidence", "Inspected the incomplete snapshot",
                     "--shutdown-evidence", "All fixture workers exited"]
        args = review_ledger.parser().parse_args(arguments)
        write = review_ledger.atomic_write

        def interrupted_write(target, data):
            if target.name == "ABANDONED.json":
                raise OSError("fixture closure publication failure")
            write(target, data)

        with review_ownership.guard(self.root, [self.storage], args), \
                patch.object(review_ledger, "atomic_write", interrupted_write):
            with self.assertRaisesRegex(OSError, "fixture closure publication failure"):
                review_ledger.abandon(args, self.root)
        self.assertFalse((path.parent / "ABANDONED.json").exists())
        self.assertIn("unavailable", review_ledger.cached_invalidation(self.root, path, accepted))
        blob.write_bytes(content)
        self.assertEqual(self.cli(arguments)["allowance"], "unavailable")
        self.init()
        self.send("start_review")

    def test_failed_relocated_event_cannot_hide_a_later_store_release(self):
        self.init()
        self.send("start_review")
        backup = self.folder / "backup" / self.storage.name
        shutil.copytree(self.storage, backup)
        copy = backup / Path(self.ledger).parent.name / "REVIEW_LEDGER.json"
        self.git("init", "-q", str(self.storage.parent))
        self.cli(["apply", str(copy), "--revision", str(self.state["revision"])],
                 self.event("advance"), ok=False)
        owner = json.loads((review_ownership.directory(self.root) / "OWNER.json").read_bytes())
        self.assertEqual(owner["storage"], str(backup))
        retained = self.folder / "retained" / self.storage.name
        shutil.copytree(backup, retained)
        backup.rename(self.folder / "offline-copy")
        replacement = self.folder / "replacement" / self.storage.name
        self.cli(["release-ownership", "--storage", str(backup), "--replacement-storage", str(replacement),
                  "--reason", "The selected store was lost", "--shutdown-evidence", "Fixture workers exited"])
        restored = retained / copy.parent.name / copy.name
        ownership = (review_ownership.directory(self.root) / "OWNER.json").read_bytes()
        self.cli(["apply", str(restored), "--revision", str(self.state["revision"])],
                 self.event("stop", outcome="failed"))
        self.assertEqual((review_ownership.directory(self.root) / "OWNER.json").read_bytes(), ownership)
        self.assertIn("freshness", self.cli(
            ["recover-ownership", str(restored), "--reason", "Try another copy",
             "--shutdown-evidence", "Fixture workers exited"], ok=False))
        self.assertEqual(self.cli(
            ["abandon", str(restored), "--reason", "The review was released",
             "--evidence", "Retained release receipt", "--shutdown-evidence", "Fixture workers exited"]
        )["allowance"], "unavailable")
        self.init("--storage", str(replacement))
        self.send("start_review")

    def test_migration_retains_release_identity_before_new_events(self):
        self.init()
        self.send("start_review")
        source = self.legacy_run()
        self.env["XDG_STATE_HOME"] = str(self.folder / "migrated-state")
        migrated = self.cli(["migrate", str(source / "REVIEW_LEDGER.json"),
                             "--shutdown-evidence", "Fixture workers exited"])
        current = Path(migrated["ledger"])
        retained = self.folder / "retained" / self.storage.name
        shutil.copytree(current.parent.parent, retained)
        current.parent.parent.rename(self.folder / "offline-migrated")
        replacement = self.folder / "replacement" / self.storage.name
        self.cli(["release-ownership", "--storage", str(current.parent.parent),
                  "--replacement-storage", str(replacement), "--reason", "Migrated storage was lost",
                  "--shutdown-evidence", "Fixture workers exited"])
        self.assertIn("freshness", self.cli(
            ["recover-ownership", str(retained / current.parent.name / current.name),
             "--reason", "Try the retained copy", "--shutdown-evidence", "Fixture workers exited"], ok=False))

    def test_unwitnessed_legacy_history_can_migrate_and_close_without_refunding(self):
        self.init()
        self.send("start_review")
        source = self.legacy_run()
        review_history.witness_path(self.root, source.name).unlink()
        migrated = self.cli(["migrate", str(source / "REVIEW_LEDGER.json"),
                             "--shutdown-evidence", "Fixture workers exited"])
        self.assertEqual(len(self.cli(["inspect", migrated["ledger"]])["loops"]), 1)
        self.assertIn("freshness", self.cli(["status", migrated["ledger"]], ok=False))
        closed = self.cli(["abandon", migrated["ledger"], "--reason", "No freshness witness survives",
                           "--evidence", "Retained legacy history is inspectable but not verifiably current",
                           "--shutdown-evidence", "Fixture workers exited"])
        self.assertEqual(closed["allowance"], "unavailable")
        self.init()
        self.send("start_review")

    def test_release_preserves_available_and_reappearing_store_ownership(self):
        self.init()
        self.send("start_review")
        old_ledger, old_state = self.ledger, self.state
        owner = review_ownership.directory(self.root) / "OWNER.json"
        original_owner = owner.read_bytes()
        destination = self.folder / "replacement" / self.storage.name
        arguments = ["release-ownership", "--storage", str(self.storage),
                     "--replacement-storage", str(destination), "--reason", "Store unavailable",
                     "--shutdown-evidence", "Fixture workers exited"]
        self.assertIn("still exists", self.cli(arguments, ok=False))
        self.assertEqual(owner.read_bytes(), original_owner)
        hidden = self.folder / "unmounted-store"
        self.storage.rename(hidden)
        stat = Path.stat

        def unavailable_stat(path, *args, **kwargs):
            if path == self.storage:
                raise PermissionError("Fixture storage check unavailable")
            return stat(path, *args, **kwargs)

        with patch.object(Path, "stat", unavailable_stat):
            with self.assertRaises(PermissionError):
                review_ownership.release(review_ledger.parser().parse_args(arguments), self.root)
        self.assertEqual(owner.read_bytes(), original_owner)
        self.assertFalse(destination.exists())
        nested = arguments.copy()
        nested[nested.index("--replacement-storage") + 1] = str(self.storage / "nested" / self.storage.name)
        self.assertIn("unused", self.cli(nested, ok=False))
        self.assertFalse(self.storage.exists())
        with (owner.parent / ".lock").open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.cli(arguments, ok=False)
        self.assertFalse(destination.exists())
        destination.mkdir(parents=True)
        (destination / "retained").write_text("Do not overwrite")
        self.assertIn("unused", self.cli(arguments, ok=False))
        self.assertEqual((destination / "retained").read_text(), "Do not overwrite")
        (destination / "retained").unlink()
        self.cli(arguments)
        self.init("--storage", str(destination))
        replacement_owner = owner.read_bytes()
        hidden.rename(self.storage)
        self.assertIn("released", self.cli(
            ["apply", old_ledger, "--revision", str(old_state["revision"])],
            self.event("review_done", passes=PASSES, checks=CHECKS), ok=False))
        closed = self.cli(["apply", old_ledger, "--revision", str(old_state["revision"])],
                          self.event("stop", outcome="interrupted"))
        self.assertEqual(len(closed["loops"]), len(old_state["loops"]))
        self.assertEqual(closed["limits"], old_state["limits"])
        self.assertEqual(owner.read_bytes(), replacement_owner)
        self.send("start_review")
        self.send("stop", outcome="failed")
        self.assertIn("released", self.cli(
            ["apply", old_ledger, "--revision", str(closed["revision"])], self.event("resume"), ok=False))
        self.assertIn("released", self.cli(["status", old_ledger], ok=False))
        self.assertEqual(self.cli(["inspect", old_ledger])["outcome"], "interrupted")
        self.assertEqual(owner.read_bytes(), replacement_owner)

    def test_closing_returned_store_preserves_unused_replacement_owner(self):
        self.init()
        owner = review_ownership.directory(self.root) / "OWNER.json"
        hidden = self.folder / "unmounted-store"
        self.storage.rename(hidden)
        target = self.folder / "replacement" / self.storage.name
        self.cli(["release-ownership", "--storage", str(self.storage),
                  "--replacement-storage", str(target), "--reason", "Store lost",
                  "--shutdown-evidence", "Fixture writers stopped"])
        replacement = owner.read_bytes()
        hidden.rename(self.storage)
        self.send("stop", outcome="interrupted")
        self.assertEqual(owner.read_bytes(), replacement)
        self.init("--storage", str(target))
        self.assertEqual(self.state["outcome"], "running")

    @pytest.mark.process(helpers=False)
    def test_interrupted_ownership_release_can_retry_without_lost_evidence(self):
        script = """
import os
import sys
import review_ledger

boundary = sys.argv[1]
write = review_ledger.atomic_write
def interrupted_write(path, data):
    write(path, data)
    if (boundary == "receipt" and path.name.startswith("RELEASE-") or
            boundary == "binding" and path.name == "OWNER.json"):
        os._exit(75)

review_ledger.atomic_write = interrupted_write
sys.argv = ["review_ledger.py", *sys.argv[2:]]
sys.exit(review_ledger.main())
"""
        for boundary in ("receipt", "binding"):
            with self.subTest(boundary=boundary):
                source = self.folder / boundary / "lost" / self.storage.name
                target = self.folder / boundary / "replacement" / self.storage.name
                self.init("--storage", str(source))
                owner = review_ownership.directory(self.root) / "OWNER.json"
                original_owner = owner.read_bytes()
                shutil.rmtree(source)
                arguments = ["release-ownership", "--storage", str(source),
                             "--replacement-storage", str(target), "--reason", "Store lost",
                             "--shutdown-evidence", "Fixture workers exited"]
                result = subprocess.run(
                    [sys.executable, "-c", script, boundary, *arguments], cwd=self.root,
                    env={**self.env, "PYTHONPATH": str(HELPER.parent)}, capture_output=True)
                self.assertEqual(result.returncode, 75, result.stderr)
                self.assertEqual(result.stdout, b"")
                if boundary == "receipt":
                    self.assertEqual(owner.read_bytes(), original_owner)
                    self.assertIn("release-ownership", self.cli(
                        ["init", "--storage", str(target), "--objective", "Retry", "--scope", "fixture"], ok=False))
                receipt = self.cli(arguments)
                self.assertEqual(receipt["owner"], json.loads(original_owner))
                self.assertEqual(receipt["allowance"], "unavailable")
                self.init("--storage", str(target))
                self.send("start_review")
                self.send("stop", outcome="failed")

    @pytest.mark.process
    def test_ownership_lock_blocks_cross_store_initialization(self):
        self.init()
        other = self.folder / "another" / self.storage.name
        owner = review_ownership.directory(self.root)
        with (owner / ".lock").open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.cli(["init", "--storage", str(other), "--objective", "Another run",
                      "--scope", "repository"], ok=False)
        self.assertFalse(list(other.glob("*/REVIEW_LEDGER.json")))
        self.assertIn("Existing active run", self.cli(
            ["init", "--storage", str(other), "--objective", "Another run", "--scope", "repository"], ok=False))
        self.send("stop", outcome="failed")
        self.init("--storage", str(other))

    def test_closed_history_can_restore_damaged_ownership(self):
        self.init()
        Path(self.ledger).write_text("{broken")
        owner = review_ownership.directory(self.root) / "OWNER.json"
        owner.write_text("{broken")
        self.cli(["abandon", self.ledger, "--reason", "History unavailable",
                  "--evidence", "No complete fixture history survives",
                  "--shutdown-evidence", "Fixture workers exited"])
        self.cli(["recover-ownership", self.ledger, "--reason", "Bind closed evidence",
                  "--shutdown-evidence", "Fixture workers exited"])
        self.assertIn("abandoned", self.reject("start_review"))
        self.init("--storage", str(self.folder / "another" / self.storage.name))

    def test_ownership_recovery_cannot_displace_a_readable_active_run(self):
        self.init()
        old_ledger = self.ledger
        self.send("stop", outcome="failed")
        self.init("--storage", str(self.folder / "another" / self.storage.name))
        owner = review_ownership.directory(self.root) / "OWNER.json"
        before = owner.read_bytes()
        self.assertIn("Existing active run", self.cli(
            ["recover-ownership", old_ledger, "--reason", "Wrong prior run",
             "--shutdown-evidence", "Fixture workers exited"], ok=False))
        self.assertEqual(owner.read_bytes(), before)
        self.send("start_review")

    def test_damaged_owner_cannot_hide_a_known_default_store_run(self):
        self.init("--storage", str(self.folder / "older" / self.storage.name))
        older = self.ledger
        self.send("stop", outcome="failed")
        self.init()
        owner = review_ownership.directory(self.root) / "OWNER.json"
        owner.write_text("{broken")
        self.assertIn("Existing active run", self.cli(
            ["recover-ownership", older, "--reason", "Wrong prior run",
             "--shutdown-evidence", "Fixture workers exited"], ok=False))
        self.assertEqual(owner.read_text(), "{broken")
        self.cli(["recover-ownership", self.ledger, "--reason", "Retain the active run",
                  "--shutdown-evidence", "Fixture workers exited"])
        self.send("start_review")

    def test_readable_run_can_stop_while_ownership_is_damaged(self):
        self.init()
        owner = review_ownership.directory(self.root) / "OWNER.json"
        owner.write_text("{broken")
        self.send("stop", outcome="failed")
        self.assertEqual(owner.read_text(), "{broken")
        self.cli(["recover-ownership", self.ledger, "--reason", "Bind terminal history",
                  "--shutdown-evidence", "Fixture workers exited"])
        self.init()

    def test_closing_a_relocated_copy_releases_the_original_owner(self):
        self.init()
        original = Path(self.ledger)
        destination = self.folder / "recovered" / self.storage.name / original.parent.name
        shutil.copytree(original.parent, destination)
        self.git("init", "-q", self.env["XDG_STATE_HOME"])
        self.ledger = str(destination / original.name)
        self.send("stop", outcome="failed")
        self.init("--storage", str(self.folder / "next" / self.storage.name))

    def test_ownership_can_move_outside_a_new_repository(self):
        self.init()
        anchor = review_ownership.directory(self.root)
        original = anchor.parent
        self.git("init", "-q", str(original))
        self.assertIn("symlink", self.reject("start_review"))
        target = self.folder / "external-ownership" / anchor.name
        target.parent.mkdir()
        anchor.rename(target)
        anchor.symlink_to(target, target_is_directory=True)
        self.send("start_review")
        other = self.folder / "another" / self.storage.name
        self.assertIn("Existing active run", self.cli(
            ["init", "--storage", str(other), "--objective", "Another run", "--scope", "repository"], ok=False))

    def test_missing_published_ledger_is_not_an_unpublished_initialization(self):
        self.init()
        path = Path(self.ledger)
        path.unlink()
        self.cli(["init", "--objective", "Another run", "--scope", "repository"], ok=False)
        self.assertTrue(path.parent.is_dir())

    @pytest.mark.state_logic
    def test_unrecoverable_history_can_be_closed_without_rewriting_evidence(self):
        for damage in ("missing-ledger", "truncated-ledger", "missing-object", "corrupt-object",
                       "file-map", "snapshot-map"):
            with self.subTest(damage=damage):
                self.init("--max-loops", "2")
                self.send("start_review")
                if damage == "file-map":
                    self.send("review_done", passes=PASSES, checks=CHECKS)
                    self.finding()
                    self.decide()
                    self.fix()
                path = Path(self.ledger)
                arguments = ["abandon", self.ledger, "--reason", "History is unrecoverable",
                             "--evidence", "Inspected surviving objects; no complete history exists",
                             "--shutdown-evidence", "All fixture workers have exited"]
                self.assertIn("use stop", self.cli(arguments, ok=False))
                missing = None
                if damage == "missing-ledger":
                    path.unlink()
                    missing = path
                elif damage == "truncated-ledger":
                    path.write_bytes(b'{"incomplete":')
                elif damage in ("missing-object", "corrupt-object"):
                    obj = next((path.parent / "objects").iterdir())
                    if damage == "missing-object":
                        obj.unlink()
                        missing = obj
                    else:
                        obj.write_bytes(b"corrupt")
                else:
                    ledger = json.loads(path.read_bytes())
                    if damage == "file-map":
                        before = ledger["initial"]
                        item = ledger["snapshots"].pop(before)
                        item["files"] = None
                        key = review_ledger.digest(review_ledger.encode(item))
                        ledger["snapshots"][key] = item
                        ledger["initial"] = key
                        for event in ledger["events"]:
                            if event["snapshot"] == before:
                                event["snapshot"] = key
                    else:
                        ledger["snapshots"] = []
                    path.write_bytes(review_ledger.encode(ledger))
                evidence = {item: item.read_bytes() for item in path.parent.rglob("*") if item.is_file()}
                project = (self.root / "app.txt").read_bytes()
                self.assertIn("abandon", self.cli(
                    ["init", "--objective", "Another run", "--scope", "repository"], ok=False))
                closed = self.cli(arguments)
                self.assertEqual(closed["outcome"], "failed")
                self.assertEqual(closed["allowance"], "unavailable")
                if damage == "file-map":
                    self.assertIn("Invalid snapshot file map", closed["error"])
                self.assertEqual(closed, self.cli(["status", self.ledger]))
                self.assertEqual(closed, self.cli(arguments))
                for item, content in evidence.items():
                    self.assertEqual(item.read_bytes(), content)
                if missing is not None:
                    self.assertFalse(missing.exists())
                for event in ("resume", "start_review"):
                    self.assertIn("abandoned", self.reject(event))
                self.assertEqual((self.root / "app.txt").read_bytes(), project)
        self.init()
        self.review()
        self.send("advance")
        self.assertEqual(self.state["outcome"], "completed")

    def test_symlinked_ledger_can_be_closed_without_following_its_target(self):
        for missing in (True, False):
            with self.subTest(missing=missing):
                self.init()
                path = Path(self.ledger)
                original = path.read_bytes()
                target = self.root / ("missing-history" if missing else "external-history")
                if not missing:
                    target.write_bytes(original)
                path.unlink()
                path.symlink_to(target)
                args = [self.ledger, "--reason", "Ledger entry is an unusable symlink",
                        "--evidence", "Inspected the entry without following its target",
                        "--shutdown-evidence", "All fixture workers have exited"]
                self.assertIn("abandon", self.cli(
                    ["init", "--objective", "Another run", "--scope", "repository"], ok=False))
                self.cli(["status", self.ledger], ok=False)
                self.cli(["recover-closure", *args], ok=False)
                closed = self.cli(["abandon", *args])
                self.assertEqual((closed["outcome"], closed["allowance"]), ("failed", "unavailable"))
                self.assertIn("Symlink", closed["error"])
                self.assertEqual(self.cli(["status", self.ledger]), closed)
                self.assertEqual(self.cli(["abandon", *args]), closed)
                self.reject("resume")
                self.reject("start_review")
                self.assertTrue(path.is_symlink())
                self.assertEqual(path.readlink(), target)
                if missing:
                    self.assertFalse(target.exists())
                else:
                    self.assertEqual(target.read_bytes(), original)
        self.init()
        self.review()
        self.send("advance")
        self.assertEqual(self.state["outcome"], "completed")

    def test_readable_history_survives_damaged_closure_recovery(self):
        self.init("--max-loops", "2")
        self.review()
        self.finding()
        self.decide()
        self.fix()
        path = Path(self.ledger)
        original = json.loads(path.read_bytes())
        prior = self.state
        objects = {item: item.read_bytes() for item in (path.parent / "objects").iterdir()}
        project = (self.root / "app.txt").read_bytes()
        marker = path.parent / "ABANDONED.json"
        marker.write_bytes(b"damaged closure")
        args = ["recover-closure", self.ledger, "--reason", "Cannot restore the closure record",
                "--evidence", "Validated surviving history and inspected the damaged marker",
                "--shutdown-evidence", "All fixture workers have exited"]
        self.assertIn("recover-closure", self.cli(["abandon", *args[1:]], ok=False))
        self.assertEqual(json.loads(path.read_bytes()), original)
        self.assertIn("recover-closure", self.cli(["status", self.ledger], ok=False))
        self.reject("resume")
        self.cli([*args[:-1], ""], ok=False)
        self.assertEqual(marker.read_bytes(), b"damaged closure")
        self.state = self.cli(args)
        self.assertEqual(self.state["outcome"], "failed")
        for key in ("loops", "findings", "limits", "snapshot"):
            self.assertEqual(self.state[key], prior[key])
        saved = json.loads(path.read_bytes())
        self.assertEqual(saved["events"][:-1], original["events"])
        self.assertEqual(saved["snapshots"], original["snapshots"])
        self.assertEqual(saved["events"][-1]["type"], "stop")
        self.assertIn("All fixture workers have exited", saved["events"][-1]["reason"])
        self.assertFalse(marker.exists())
        archives = list(path.parent.glob("ABANDONED-*.json"))
        self.assertEqual([item.read_bytes() for item in archives], [b"damaged closure"])
        self.assertEqual(self.cli(args), self.state)
        self.assertEqual(json.loads(path.read_bytes()), saved)
        self.reject("resume")
        self.reject("start_review")
        for item, content in objects.items():
            self.assertEqual(item.read_bytes(), content)
        self.assertEqual((self.root / "app.txt").read_bytes(), project)
        self.init()
        self.review()
        self.send("advance")
        self.assertEqual(self.state["outcome"], "completed")

    @pytest.mark.process(helpers=False)
    def test_closure_recovery_cannot_reopen_terminal_history_after_interruption(self):
        self.init()
        self.review()
        self.send("advance")
        path = Path(self.ledger)
        original = path.read_bytes()
        path.unlink()
        flags = [self.ledger, "--reason", "Closure recovery fixture",
                 "--evidence", "Inspected persisted fixture evidence",
                 "--shutdown-evidence", "No native workers are running"]
        self.cli(["abandon", *flags])
        path.write_bytes(original)
        self.cli(["recover-closure", *flags], ok=False)
        self.assertEqual(path.read_bytes(), original)
        marker = path.parent / "ABANDONED.json"
        marker.write_bytes(b"damaged terminal closure")
        args = review_ledger.parser().parse_args(["recover-closure", *flags])
        with patch.object(review_ledger.os, "rename", side_effect=OSError("fixture archive failure")):
            with self.assertRaisesRegex(OSError, "fixture archive failure"):
                review_ledger.recover_closure(args, self.root)
        self.assertEqual(marker.read_bytes(), b"damaged terminal closure")
        self.assertEqual(path.read_bytes(), original)
        self.cli(["status", self.ledger], ok=False)
        self.reject("resume")
        closed = self.cli(["recover-closure", *flags])
        self.assertEqual(closed["outcome"], "failed")
        self.assertEqual(closed["allowance"], "unavailable")
        self.reject("resume")
        self.assertEqual(self.cli(["status", self.ledger])["outcome"], "failed")

    def test_abandonment_requires_evidence_and_cannot_be_transplanted(self):
        self.init()
        path = Path(self.ledger)
        path.unlink()
        args = ["abandon", self.ledger, "--reason", "Unrecoverable history",
                "--evidence", "No surviving ledger copy", "--shutdown-evidence", ""]
        self.cli(args, ok=False)
        self.assertFalse((path.parent / "ABANDONED.json").exists())
        args[-1] = "Offline fixture has no running worker"
        self.cli(args)
        marker = path.parent / "ABANDONED.json"
        marker.write_bytes(b"corrupt closure")
        self.cli(["status", self.ledger], ok=False)
        self.cli(["recover-closure", *args[1:]], ok=False)
        recovered = self.cli(args)
        self.assertEqual((path.parent / recovered["previous_record"]).read_bytes(), b"corrupt closure")
        self.assertEqual(self.cli(["status", self.ledger])["outcome"], "failed")
        other = path.parent.parent / ("a" * 32)
        other.mkdir()
        (other / "ABANDONED.json").write_bytes((path.parent / "ABANDONED.json").read_bytes())
        self.assertIn("different run", self.cli(
            ["init", "--objective", "Another run", "--scope", "repository"], ok=False))

    @pytest.mark.process
    def test_lock_blocks_concurrent_updates(self):
        """An overlapping writer must fail explicitly rather than race a ledger update."""
        self.init()
        with (self.storage / ".lock").open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            self.reject("start_review")
        self.send("start_review")

    def test_unpopulated_submodule_is_explicitly_unsupported(self):
        """Index gitlinks must fail even when no submodule directory can be inspected."""
        with patch("review_ledger.git", return_value=b"160000 abc 0\tvendor\0"):
            with self.assertRaisesRegex(review_ledger.LedgerError, "Submodules"):
                review_ledger.snapshot(self.root)

    def test_replay_rejects_mismatched_evidence_snapshot(self):
        """Loading history must enforce snapshot rules, not merely validate event shapes."""
        self.init()
        self.review()
        self.finding()
        self.decide()
        self.fix()
        path = Path(self.ledger)
        data = json.loads(path.read_text())
        data["events"][0]["snapshot"] = self.state["snapshot"]
        path.write_text(json.dumps(data))
        for command in ("status", "inspect"):
            self.assertIn("Worktree drift", self.cli([command, self.ledger], ok=False))

    @pytest.mark.process
    def test_executable_regression_and_persistent_final_report(self):
        """A durable success report must survive a real failing-then-passing correction."""
        app = self.root / "boundary.py"
        app.write_text("def allowed(value):\n    return value > 0\n")
        self.init()
        self.review()
        command = [sys.executable, "-c",
                   "from boundary import allowed; assert allowed(0); assert not allowed(-1)"]
        failed = subprocess.run(command, cwd=self.root, env=self.env, capture_output=True)
        self.assertNotEqual(failed.returncode, 0)
        self.finding("zero-boundary")
        self.decide()
        self.send("start_fix", findings=["F001"], files=["boundary.py"])
        app.write_text("def allowed(value):\n    return value >= 0\n")
        passed = subprocess.run(command, cwd=self.root, env=self.env, capture_output=True)
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.send("fix_done", results={"F001": {"result": "applied", "evidence": "Zero accepted"}},
                  checks=[{"name": "zero and negative boundaries", "result": "passed",
                           "evidence": "Python assertion process exited 0; failed before correction"}])
        self.send("fixes_reviewed", passes=PASSES)
        self.decide(disposition="fixed")
        self.send("advance")
        self.review()
        self.send("advance")
        report = self.cli(["status", self.ledger])
        self.assertEqual(report["outcome"], "completed")
        self.assertEqual(report["findings"]["F001"]["disposition"], "fixed")
        self.assertEqual(report["usage"], "not_collected")


class ReviewInstructionTests(unittest.TestCase):
    def test_shared_references_are_packaged(self):
        root = HELPER.parent.parent
        documents = [
            document
            for skill in ("review-code", "review-validate-fix-loop", "review-triage-loop",
                          "verify-unresolved-pr-comments")
            for document in (root / "skills" / skill).glob("*.md")
        ]
        for document in documents:
            for link in re.findall(r"\[[^\]]+\]\(([^)]+)\)", document.read_text()):
                if link.startswith(("https://", "http://", "#")):
                    continue
                target = (document.parent / link.split("#", 1)[0]).resolve()
                self.assertIn(root, target.parents, f"{document}: escaping reference {link}")
                self.assertTrue(target.is_file(), f"{document}: missing reference {link}")


if __name__ == "__main__":
    unittest.main()
