#!/usr/bin/env python3
"""Check category records offline; these fixtures never launch model workers."""

import copy
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import development_handoff
import development_jobs
import development_run
import development_review
import review_assignments as assignments
import review_progress
import review_findings
import review_premises
import review_assembly
import review_comments
import report_json
import writing_guidance
from self_check_support import language_gated_catalog, run_main


HELPER = Path(__file__).with_name("review_assignments.py")


class ReviewAssignmentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve()
        self.root = self.home / "project"
        self.root.mkdir()
        self.scratch = self.home / "private"
        self.scratch.mkdir()
        self.gated = language_gated_catalog(assignments)
        self.gated.start()
        self.addCleanup(self.gated.stop)
        features = {row["feature"]: True for row in assignments.catalog()["categories"]}
        self.request = {
            "objective": "Exercise bounded review records", "kind": "full",
            "target": "repository", "base": "fixture-base", "snapshot": "fixture-snapshot",
            "root": str(self.root), "files": ["producer.py", "consumer.py"],
            "language_inventory": {
                name: {"languages": ["python"], "evidence": "Offline Python source fixture"}
                for name in ("producer.py", "consumer.py")
            },
            "constraints": ["Read-only target; no model launches"],
            "scratch_directory": str(self.scratch),
            "review_options": {"configuration": {"skill_enabled": True, "review_features": features,
                                                  "incremental_adjudication_enabled": False}},
        }

    def attempt(self, packet, number=0, outcome="complete"):
        return {
            "id": packet["assignment"], "round": number, "packet": packet,
            "worker": f"fixture-{packet['assignment']}",
            "observation": {"kind": "caller", "source": "Offline fixture, not a native launch"},
            "result": {
                "assignment": packet["assignment"], "review_type": packet["review_type"],
                "instruction_set": packet["instruction_set"]["identity"],
                "packet_identity": packet["identity"], "snapshot": packet["snapshot"],
                "origin": "specialist", "selection": {"actual": "unknown"},
                "worker": f"fixture-{packet['assignment']}", "outcome": outcome,
                "coverage": {"files": packet["scope_files"], "isolation": "uncontaminated",
                             "boundary_traces": [],
                             "boundary_coverage": "This offline fixture has no runtime boundary claims.",
                             "read_log": [{"path": name, "how": "whole", "evidence": "Offline full-read fixture"}
                                          for name in packet["scope_files"]]},
                "candidates": [], "limitations": [],
            },
        }

    def handoff(self, plan):
        attempts = [self.attempt(packet) for packet in plan["packets"].values()]
        return {"history_complete": True, "attempts": attempts,
                "active": {item["packet"]["review_type"]: [item["id"]] for item in attempts},
                "other_workers": [{"role": "adjudicator", "worker": "fixture-adjudicator"}]}

    def claim_sources_fixture(self, report, paths=None):
        report["coverage"]["claim_sources"] = [
            {"key": item["key"], "paths": list(paths or report["coverage"]["files"]),
             "status": "complete", "reason": "Offline fixture traces the producer and consumer"}
            for item in report["candidates"]]

    def packet(self, plan, name, files=None):
        return assignments.derive_packet(plan, "security", name, str(self.scratch / f"{name}.json"), files)

    def startup_failure(self, attempt):
        attempt["result"] = None
        attempt["observation"] = {"kind": "native", "source": "Offline native startup-failure fixture",
                                  "failure_stage": "startup", "review_started": False}

    def test_progress_survives_context_loss_without_repeating_reads_or_losing_candidates(self):
        import review_work

        for name in self.request["files"]:
            (self.root / name).write_text("first\nsecond\nthird\n")
        packet = assignments.prepare(self.request)["packets"]["correctness"]
        candidate = {"key": "COR1", "evidence": "Retained draft, not yet a final candidate"}
        review_work.checkpoint(packet, {
            "reads": [{"path": "producer.py", "start": 1, "end": 2, "evidence": "view:1-2"}],
            "candidates": [candidate], "notes": ["Trace the consumer before deciding."]})
        resumed = review_work.status(json.loads(json.dumps(packet)))
        self.assertEqual(resumed["pending"]["producer.py"], [[3, 3]])
        self.assertEqual(resumed["pending"]["consumer.py"], [[1, 3]])
        self.assertEqual(resumed["candidates"], [candidate])
        self.assertEqual(resumed["read_log"], [])
        review_work.checkpoint(packet, {"reads": [
            {"path": "producer.py", "start": 3, "end": 3, "evidence": "view:3"},
            {"path": "consumer.py", "start": 1, "end": 3, "evidence": "view:1-3"}]})
        resumed = review_work.status(packet)
        self.assertEqual(resumed["pending"], {})
        self.assertEqual({row["path"] for row in resumed["read_log"]}, set(self.request["files"]))
        self.assertEqual(resumed["candidates"], [candidate])
        self.assertFalse(Path(packet["result_file"]).exists())

    def test_progress_keeps_incomplete_reads_out_of_final_complete_report(self):
        import review_work

        for name in self.request["files"]:
            (self.root / name).write_text("first\nsecond\n")
        packet = assignments.prepare(self.request)["packets"]["correctness"]
        draft = self.attempt(packet)["result"]
        draft["coverage"]["read_log"] = []
        with self.assertRaisesRegex(ValueError, "Missing whole-file"):
            review_work.write_report(packet, draft)
        self.assertFalse(Path(packet["result_file"]).exists())
        review_work.checkpoint(packet, {"reads": [
            {"path": name, "start": 1, "end": 2, "evidence": "Actual complete fixture read"}
            for name in self.request["files"]]})
        report = review_work.write_report(packet, draft)
        self.assertTrue(assignments.check_result(packet, report)["structurally_complete"])
        self.assertEqual(json.loads(Path(packet["result_file"]).read_text()), report)
        (self.root / "producer.py").write_text("changed\n")
        self.assertIn("changed", review_work.status(packet)["unavailable"]["producer.py"])
        with self.assertRaisesRegex(ValueError, "Missing whole-file"):
            review_work.write_report(packet, draft)
        self.assertEqual(json.loads(Path(packet["result_file"]).read_text()), report)

    def test_progress_handles_overlaps_empty_files_and_atomic_write_failure(self):
        import review_work

        (self.root / "producer.py").write_text("a\nb\nc\n")
        (self.root / "consumer.py").write_text("")
        packet = assignments.prepare(self.request)["packets"]["correctness"]
        review_work.checkpoint(packet, {"reads": [
            {"path": "producer.py", "start": 2, "end": 3, "evidence": "second chunk"},
            {"path": "producer.py", "start": 1, "end": 2, "evidence": "first chunk"},
            {"path": "consumer.py", "start": 0, "end": 0, "evidence": "Verified empty file"}]})
        self.assertFalse(review_work.status(packet)["pending"])
        before = Path(packet["progress_file"]).read_bytes()
        with self.assertRaisesRegex(ValueError, "actual returned line range"):
            review_work.checkpoint(packet, {"reads": [
                {"path": "producer.py", "start": 1, "end": 1000, "evidence": "Truncated request"}]})
        with patch("review_work.os.replace", side_effect=OSError("Write unavailable")), self.assertRaises(OSError):
            review_work.checkpoint(packet, {"notes": ["Do not lose prior state on failure"]})
        self.assertEqual(Path(packet["progress_file"]).read_bytes(), before)
        self.assertEqual(list(self.scratch.glob("*.progress.json.*")), [])
        (self.root / "consumer.py").unlink()
        progress = review_work.status(packet)
        self.assertIn("consumer.py", progress["unavailable"])
        draft = self.attempt(packet, outcome="partial")["result"]
        draft["limitations"] = ["consumer.py became unavailable"]
        report = review_work.write_report(packet, draft)
        self.assertEqual(report["outcome"], "partial")
        self.assertEqual(report["coverage"]["read_log"][-1]["how"], "unreadable")

    def test_progress_is_assignment_private_and_independently_optional(self):
        import review_work

        for name in self.request["files"]:
            (self.root / name).write_text("source\n")
        plan = assignments.prepare(self.request)
        packet = plan["packets"]["security"]
        shard = self.packet(plan, "security-shard", ["producer.py"])
        self.assertNotEqual(packet["progress_file"], shard["progress_file"])
        review_work.checkpoint(packet, {"notes": ["Original worker only"]})
        self.assertEqual(review_work.status(shard)["notes"], [])
        self.request["review_options"]["configuration"]["work_progress_enabled"] = False
        disabled = assignments.prepare(self.request)["packets"]["security"]
        self.assertIsNone(disabled["progress_file"])
        with self.assertRaisesRegex(ValueError, "disabled"):
            review_work.status(disabled)
        escaped = {**packet, "progress_file": str(self.root / "forbidden.json")}
        escaped = assignments.seal({key: value for key, value in escaped.items() if key != "identity"})
        with self.assertRaisesRegex(ValueError, "private"):
            review_work.status(escaped)
        self.assertFalse((self.root / "forbidden.json").exists())

    def test_caller_worklist_survives_compaction_and_prevents_premature_completion(self):
        import review_work

        for name in [*self.request["files"], "native.py"]:
            (self.root / name).write_text("source\n")
        packet = assignments.prepare(self.request)["packets"]["documentation"]
        review_work.checkpoint(packet, {"callers": ["typo.py"], "reads": [
            {"path": name, "start": 1, "end": 1, "evidence": "Inspected source"}
            for name in self.request["files"]]})
        self.assertIn("typo.py", review_work.status(packet)["unavailable"])
        exclusion = {"path": "typo.py", "reason": "Corrected the filename against the native producer import"}
        review_work.checkpoint(packet, {"callers": ["native.py"], "caller_exclusions": [exclusion]})
        resumed = review_work.status(json.loads(json.dumps(packet)))
        self.assertEqual(resumed["pending"], {"native.py": [[1, 1]]})
        draft = self.attempt(packet)["result"]
        with self.assertRaisesRegex(ValueError, "Missing whole-file reads: native.py"):
            review_work.write_report(packet, draft)
        self.assertFalse(Path(packet["result_file"]).exists())
        review_work.checkpoint(packet, {"reads": [
            {"path": "native.py", "start": 1, "end": 1, "evidence": "Inspected actual native producer"}]})
        report = review_work.write_report(packet, draft)
        self.assertEqual(report["coverage"]["caller_files"], ["native.py"])
        self.assertEqual(report["coverage"]["caller_exclusions"], [exclusion])
        self.assertTrue(assignments.check_result(packet, report)["structurally_complete"])
        report["coverage"]["read_log"] = [
            row for row in report["coverage"]["read_log"] if row["path"] != "native.py"]
        with self.assertRaisesRegex(ValueError, "Missing whole-file reads: native.py"):
            assignments.check_result(packet, report)
        review_work.checkpoint(packet, {"callers": ["producer.py"], "caller_exclusions": [
            {"path": "producer.py", "reason": "Fixture tries to waive an owned-file read"}]})
        (self.root / "producer.py").write_text("changed source\n")
        with self.assertRaisesRegex(ValueError, "Missing whole-file reads: producer.py"):
            review_work.write_report(packet, draft)

    def test_progress_cli_uses_stdin_and_recovers_unchanged_external_caller_evidence(self):
        import review_work

        for name in self.request["files"]:
            (self.root / name).write_text("source\n")
        caller = self.home / "allowed-caller.py"
        caller.write_text("unchanged caller\n")
        packet = assignments.prepare(self.request)["packets"]["correctness"]
        path = self.scratch / "packet.json"
        path.write_text(json.dumps(packet))
        update = {"reads": [{"path": str(caller), "start": 1, "end": 1,
                             "evidence": "Actual read of an explicitly allowed unchanged caller"}],
                  "candidates": [{"key": "retained", "evidence": "PRIVATE-DRAFT-" * 1000}]}
        stdin = SimpleNamespace(buffer=io.BytesIO(json.dumps(update).encode()))
        with patch("review_work.sys.stdin", stdin), patch("sys.stdout", new_callable=io.StringIO) as output:
            self.assertEqual(review_work.main(["checkpoint", str(path), "--input", "-"]), 0)
        receipt = json.loads(output.getvalue())
        self.assertEqual(receipt["read_count"], 1)
        self.assertEqual(receipt["progress_file"], packet["progress_file"])
        self.assertNotIn("read_log", receipt)
        self.assertNotIn("PRIVATE-DRAFT-", output.getvalue())
        saved = Path(packet["progress_file"]).read_bytes()
        for item in packet, {"packet": packet}:
            path.write_text(json.dumps(item))
            with patch("sys.stdout", new_callable=io.StringIO) as restored:
                self.assertEqual(review_work.main(["status", str(path)]), 0)
            self.assertEqual(json.loads(restored.getvalue())["candidates"], update["candidates"])
        self.assertEqual(Path(packet["progress_file"]).read_bytes(), saved)

    def test_assessment_launches_share_principles_not_category_instructions(self):
        plan = assignments.prepare(self.request)
        principles = plan["policy_resources"]["PRINCIPLES.md"]
        for packet in plan["packets"].values():
            self.assertEqual(packet["instruction_set"]["sources"][0], principles)
            self.assertIn(plan["policy_resources"]["IO.md"], packet["instruction_set"]["sources"])
        inputs = [str(self.scratch / "source-report.json")]
        attempt = self.attempt(plan["packets"]["correctness"])
        Path(inputs[0]).write_text(json.dumps(attempt["result"]))
        for role in ("report-adjudicator", "finding-validator", "merge-adjudicator"):
            with self.subTest(role=role):
                packet = assignments.assessment_packet(
                    plan, role, role, str(self.scratch / f"{role}-result.json"), inputs,
                    attempt=attempt if role == "report-adjudicator" else None)
                self.assertEqual(packet["instruction_set"]["sources"][0], principles)
                self.assertIn(plan["policy_resources"]["IO.md"], packet["instruction_set"]["sources"])
                self.assertFalse(any("/categories/" in item["source"]
                                     for item in packet["instruction_set"]["sources"]))
                path = self.scratch / f"{role}-packet.json"
                path.write_text(json.dumps(packet))
                prompt = assignments.launch_prompt(str(path), role)
                marker = json.loads(prompt.splitlines()[0].split("=", 1)[1])
                self.assertEqual(marker, {"packet": str(path), "role": role})
                with self.assertRaisesRegex(ValueError, "role differs"):
                    assignments.launch_prompt(str(path), "category-reviewer")
                with self.assertRaisesRegex(ValueError, "private progress"):
                    assignments.assessment_packet(
                        plan, role, role, str(self.scratch / f"{role}-result.json"),
                        [plan["packets"]["correctness"]["progress_file"]])
        with self.assertRaisesRegex(ValueError, "inside private"):
            assignments.assessment_packet(plan, "finding-validator", "escape",
                                          str(self.root / "result.json"), inputs)

    def test_every_category_receives_whole_inventory_without_sibling_instructions(self):
        self.request["files"].append("client.js")
        self.request["language_inventory"]["client.js"] = {
            "languages": ["javascript"], "evidence": "Offline JavaScript source fixture",
        }
        plan = assignments.prepare(self.request)
        self.assertEqual(set(plan["packets"]), set(plan["registry"]))
        for key, packet in plan["packets"].items():
            self.assertEqual(packet["candidate_files"], self.request["files"])
            self.assertEqual(packet["scope_files"], self.request["files"])
            sources = packet["instruction_set"]["sources"]
            self.assertEqual(sources[0], plan["policy_resources"]["PRINCIPLES.md"])
            domain_paths = [source["source"] for source in sources if "/categories/" in source["source"]]
            self.assertEqual(domain_paths, [str(assignments.RESOURCES / plan["registry"][key]["source"])])
            policy_paths = [source["source"] for source in sources if "/assessment/" in source["source"]]
            expected = ["assessment/COMMON.md", *plan["registry"][key]["assessment"]]
            self.assertEqual(policy_paths, [str(assignments.RESOURCES / name) for name in expected])
            self.assertNotIn("skill_roles", json.dumps(packet))
        result = assignments.check(plan, self.handoff(plan))
        self.assertTrue(result["structurally_complete"], result)
        self.assertIn("do not prove", result["evidence_limit"])

    def test_run_identity_survives_packets_and_cannot_be_reassigned(self):
        self.request["run_id"] = "a" * 32
        plan = assignments.prepare(self.request)
        self.assertTrue(all(packet["run_id"] == self.request["run_id"] for packet in plan["packets"].values()))
        revised = assignments.prepare(self.request, plan)
        self.assertEqual(revised["packets"], plan["packets"])
        changed = {**self.request, "run_id": "b" * 32}
        with self.assertRaisesRegex(ValueError, "run identity"):
            assignments.prepare(changed, plan)
        handoff = self.handoff(plan)
        self.assertTrue(assignments.check(plan, handoff)["structurally_complete"])
        handoff["attempts"][0]["result"]["run_id"] = "b" * 32
        self.assertFalse(assignments.check(plan, handoff)["structurally_complete"])

    def test_project_requirements_override_only_within_one_registered_purpose(self):
        source = {"category": "unit-tests", "source": ".github/instructions/testing.md",
                  "source_identity": "original-file-id", "content": "API tests belong in apps/api/test",
                  "applicability": "apps/api/**", "exceptions": ["Use the API-specific test layout"]}
        self.request["project_sources"] = [source]
        self.request["project_categories"] = [{
            "id": "project:localization", "title": "Localization",
            "source": ".github/instructions/localization.md", "source_identity": "source-id",
            "content": "All displayed messages use the translation catalog.",
            "applicability": "apps/web/**", "exceptions": [],
        }]
        plan = assignments.prepare(self.request)
        self.assertIn("project:localization", plan["packets"])
        for key, packet in plan["packets"].items():
            self.assertEqual(source["content"] in json.dumps(packet), key == "unit-tests")
        self.assertIn("declared scope", plan["packets"]["unit-tests"]["instruction_set"]["precedence"])
        self.assertTrue(assignments.check(plan, self.handoff(plan))["structurally_complete"])
        self.request["project_sources"][0]["category"] = "not-registered"
        with self.assertRaisesRegex(ValueError, "unregistered"):
            assignments.prepare(self.request)

    def test_writing_standards_reuse_frozen_sources_and_resolve_discovered_languages(self):
        self.request["project_sources"] = [{
            "category": "unit-tests", "source": "testing.md", "source_identity": "approved-source",
            "content": "Use unittest fixtures.", "applicability": "**/*.py", "exceptions": [],
        }]
        phase = assignments.prepare(self.request)
        settings = {"enabled": True, "disabled_skills": [], "review_features": {}}
        inputs = {"root": str(self.root), "phase": phase}
        with patch.object(assignments, "resource", side_effect=AssertionError("Must use frozen sources")):
            bundle = writing_guidance.prepare(inputs, settings)
        self.assertNotIn("js-fixture", bundle["standards"])
        self.assertEqual(bundle["standards"]["unit-tests"]["project_sources"],
                         phase["packets"]["unit-tests"]["instruction_set"]["project_sources"])
        for key, standard in bundle["standards"].items():
            self.assertEqual(standard["sources"], phase["registry"][key]["sources"])
        context = {"files": ["view.component"], "language_inventory": {
            "view.component": {"languages": ["html", "javascript"], "evidence": "Inspected embedded script"},
        }}
        expanded = writing_guidance.prepare({**inputs, "context": context}, settings)
        self.assertEqual(expanded["standards"]["js-fixture"]["sources"], phase["registry"]["js-fixture"]["sources"])
        context["language_inventory"]["view.component"]["languages"] = ["typescript"]
        self.assertNotIn("js-fixture", writing_guidance.prepare({**inputs, "context": context}, settings)["standards"])
        settings["disabled_skills"] = ["skill:comments"]
        opted_out = writing_guidance.prepare(inputs, settings)
        self.assertNotIn("comments", opted_out["standards"])
        self.assertIn("comments", phase["required"])
        with self.assertRaisesRegex(ValueError, "cannot replace its frozen project standards"):
            writing_guidance.prepare({**inputs, "context": {**context, "project_sources": []}}, settings)

    def test_ambient_instructions_are_ignored_without_invalidating_coverage(self):
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        coverage = handoff["attempts"][0]["result"]["coverage"]
        coverage.update(isolation="unknown", ambient_sources=["CLAUDE.md", ".claude/rules/testing.md"],
                        context_conflicts=[])
        result = assignments.check(plan, handoff)
        self.assertTrue(result["structurally_complete"], result)
        self.assertTrue(any("excluded from the review ruleset" in item for item in result["limitations"]))
        coverage["isolation"] = "contaminated"
        result = assignments.check(plan, handoff)
        self.assertFalse(result["structurally_complete"], result)
        coverage.update(isolation="unknown", context_conflicts=["Received a sibling review report"])
        result = assignments.check(plan, handoff)
        self.assertFalse(result["structurally_complete"], result)
        self.assertIn("Known context conflicts", json.dumps(result))
        coverage["isolation"] = "contaminated"
        self.assertFalse(assignments.check(plan, handoff)["structurally_complete"])
        coverage.update(isolation="uncontaminated", context_conflicts=[])
        self.assertTrue(assignments.check(plan, handoff)["structurally_complete"])

    def test_project_reference_reads_recover_through_adjudication_without_replacement(self):
        source = ".github/instructions/swr.instructions.md"
        path = self.root / source
        path.parent.mkdir(parents=True)
        path.write_text("Project SWR-specific guidance.")
        self.request["project_categories"] = [{
            "id": "project:swr", "title": "SWR", "source": source,
            "source_identity": assignments.digest(path.read_text()), "content": path.read_text(),
            "applicability": "**/*", "exceptions": [],
        }]
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        affected = [attempt for attempt in handoff["attempts"]
                    if attempt["packet"]["review_type"] in ("design-coherence", "documentation")]
        for attempt in affected:
            attempt["result"]["coverage"]["reference_sources"] = [source]
        self.assertTrue(assignments.check(plan, handoff)["structurally_complete"])
        corrections = []
        originals = {}
        for attempt in affected:
            result = attempt["result"]
            result["outcome"] = "partial"
            result["coverage"].update(isolation="contaminated", reference_sources=[source],
                                      context_conflicts=["Opened the plan's SWR reference as evidence"])
            originals[attempt["id"]] = copy.deepcopy(result)
            corrections.append({
                "attempt": attempt["id"], "packet_identity": attempt["packet"]["identity"],
                "result_identity": assignments.digest(result), "kind": "evidence-read-only",
                "sources": [source], "assigned_ruleset_only": True, "otherwise_complete": True,
                "evidence": ["The complete original report traces every applicable file; "
                             "the only claimed breach is reading the plan reference, not applying SWR rules."],
            })
        self.assertFalse(assignments.check(plan, handoff)["structurally_complete"])
        handoff["other_workers"][0]["isolation_assessments"] = corrections
        result = assignments.check(plan, handoff)
        self.assertTrue(result["structurally_complete"], result)
        self.assertTrue(any("read-only isolation classification" in item for item in result["limitations"]))
        self.assertEqual(set(result["replacement_rounds_used"].values()), {0})
        for attempt in handoff["attempts"]:
            if attempt["id"] in originals:
                self.assertEqual(attempt["result"], originals[attempt["id"]])
        for field, value in (("result_identity", "stale"), ("packet_identity", "wrong-packet"),
                             ("assigned_ruleset_only", False), ("otherwise_complete", False),
                             ("evidence", [])):
            with self.subTest(field=field):
                broken = copy.deepcopy(handoff)
                broken["other_workers"][0]["isolation_assessments"][0][field] = value
                self.assertFalse(assignments.check(plan, broken)["structurally_complete"])
        reused = copy.deepcopy(handoff)
        reused["other_workers"][0]["worker"] = handoff["attempts"][0]["worker"]
        self.assertFalse(assignments.check(plan, reused)["structurally_complete"])
        for defect in ("failed", "missing-files", "malformed"):
            with self.subTest(defect=defect):
                broken = copy.deepcopy(handoff)
                assessment = broken["other_workers"][0]["isolation_assessments"][0]
                report = next(item["result"] for item in broken["attempts"]
                              if item["id"] == assessment["attempt"])
                if defect == "failed":
                    report["outcome"] = "failed"
                else:
                    report["coverage"] = (None if defect == "malformed" else
                                          {**report["coverage"], "files": []})
                assessment["result_identity"] = assignments.digest(report)
                self.assertFalse(assignments.check(plan, broken)["structurally_complete"])
        wrong_role = copy.deepcopy(handoff)
        wrong_role["other_workers"][0]["role"] = "validator"
        with self.assertRaisesRegex(ValueError, "Only the separate adjudicator"):
            assignments.check(plan, wrong_role)
        for attempt, assessment in zip(affected, corrections):
            category = attempt["packet"]["review_type"]
            packet = assignments.derive_packet(
                plan, category, category + "-replacement", str(self.scratch / (category + "-replacement.json")))
            replacement = self.attempt(packet, number=1, outcome="partial")
            replacement["result"]["coverage"] = copy.deepcopy(attempt["result"]["coverage"])
            handoff["attempts"].append(replacement)
            handoff["active"][category] = [replacement["id"]]
            assessment.update(attempt=replacement["id"], packet_identity=packet["identity"],
                              result_identity=assignments.digest(replacement["result"]))
        result = assignments.check(plan, handoff)
        self.assertFalse(result["structurally_complete"], result)
        self.assertIn("immediate startup", " ".join(result["errors"]))
        self.assertEqual(result["replacement_rounds_used"]["design-coherence"], plan["replacement_rounds"])
        self.assertEqual(result["replacement_rounds_used"]["documentation"], plan["replacement_rounds"])

    def test_focused_delta_and_history_remain_bound_to_their_scope_and_category(self):
        self.request["kind"] = "focused"
        with self.assertRaisesRegex(ValueError, "focused request needs"):
            assignments.prepare(self.request)
        delta = {"before": "before-fix", "after": self.request["snapshot"],
                 "delta": [{"file": "producer.py", "diff": "complete fixture correction"}]}
        self.request["correction"] = delta
        self.request["category_context"] = {
            "security": {"history": ["security-history-marker"], "settled_decisions": []},
        }
        plan = assignments.prepare(self.request)
        for key, packet in plan["packets"].items():
            self.assertEqual(packet["correction"], delta)
            self.assertEqual("security-history-marker" in json.dumps(packet), key == "security")
        self.request["correction"]["after"] = "wrong-snapshot"
        self.assertEqual(plan["packets"]["security"]["correction"]["after"], "fixture-snapshot")
        with self.assertRaisesRegex(ValueError, "snapshot mismatch"):
            assignments.prepare(self.request)

    def test_focused_impact_evidence_is_frozen_without_claiming_unknown_coverage(self):
        self.request.update(kind="focused", correction={
            "before": "prior-snapshot", "after": self.request["snapshot"], "delta": [],
            "impact": {"status": "complete", "files": self.request["files"],
                       "evidence": ["Traced changed contract and affected consumers"]},
        })
        plan = assignments.prepare(self.request)
        for packet in plan["packets"].values():
            self.assertEqual(packet["correction"]["impact"], self.request["correction"]["impact"])
        self.request["correction"]["impact"]["status"] = "unknown"
        with self.assertRaisesRegex(ValueError, "Changed correction"):
            assignments.prepare(self.request, plan)
        unknown = assignments.prepare(self.request)
        self.assertEqual(unknown["request"]["correction"]["impact"]["status"], "unknown")
        self.request["correction"]["impact"]["files"] = ["producer.py"]
        with self.assertRaisesRegex(ValueError, "candidate inventory"):
            assignments.prepare(self.request)

    def test_user_exclusions_and_review_settings_remain_independent_of_language(self):
        self.request["review_options"]["configuration"]["review_features"]["review-security"] = False
        self.request["exclusions"] = [{"category": "comments", "authority": "user",
                                      "instruction": "Do not review comments", "source": "User turn 1"}]
        plan = assignments.prepare(self.request)
        self.assertNotIn("security", plan["packets"])
        self.assertNotIn("comments", plan["packets"])
        self.assertIn("documentation", plan["packets"])
        self.request["exclusions"][0]["authority"] = "predicted-not-applicable"
        with self.assertRaisesRegex(ValueError, "user-supplied"):
            assignments.prepare(self.request)
        self.request["exclusions"][0]["authority"] = "user"
        self.request["exclusions"][0]["source"] = ""
        with self.assertRaisesRegex(ValueError, "provenance"):
            assignments.prepare(self.request)
        self.request["exclusions"] = []
        self.request.pop("language_inventory")
        self.request["review_options"]["configuration"]["review_features"]["review-js-fixture"] = False
        plan = assignments.prepare(self.request)
        self.assertNotIn("js-fixture", plan["packets"])
        self.assertTrue(assignments.check(plan, self.handoff(plan))["structurally_complete"])

    def test_core_depth_keeps_its_categories_and_drops_the_rest_with_user_provenance(self):
        core = ["correctness", "integration", "security", "test-coverage"]
        self.request["project_categories"] = [{
            "id": "project:mongo", "title": "Mongo", "source": "/guide.md", "source_identity": "guide-1",
            "content": "Use the repository's query helpers.", "applicability": "Mongo access",
            "exceptions": []}]
        options = {"depth": "core", "option_sources": {"depth": "invocation"}}
        self.assertEqual(assignments.depth_exclusions({"depth": "full"}, ["project:mongo"]), [])
        implied = assignments.depth_exclusions(options, ["project:mongo"])
        self.assertTrue(all(item["authority"] == "user" and item["depth"] == "core" for item in implied))
        self.assertEqual({item["category"] for item in implied},
                         {row["id"] for row in assignments.catalog()["categories"]} - set(core) - {"solo"}
                         | {"project:mongo"})
        self.request["exclusions"] = implied
        plan = assignments.prepare(self.request)
        self.assertEqual(set(plan["packets"]), set(core))
        self.assertNotIn("project:mongo", plan["packets"])
        self.assertTrue(assignments.check(plan, self.handoff(plan))["structurally_complete"])

    def test_solo_depth_runs_one_combined_reviewer_and_no_other_depth_runs_it(self):
        self.request["project_categories"] = [{
            "id": "project:mongo", "title": "Mongo", "source": "/guide.md", "source_identity": "guide-1",
            "content": "Use the repository's query helpers.", "applicability": "Mongo access",
            "exceptions": []}]
        self.assertNotIn("solo", assignments.prepare(self.request)["packets"])
        self.request["review_options"].update(depth="core", option_sources={"depth": "invocation"})
        self.request["exclusions"] = assignments.depth_exclusions(self.request["review_options"], ["project:mongo"])
        self.assertNotIn("solo", {item["category"] for item in self.request["exclusions"]})
        self.assertNotIn("solo", assignments.prepare(self.request)["packets"])
        self.request["review_options"]["depth"] = "solo"
        implied = assignments.depth_exclusions(self.request["review_options"], ["project:mongo"])
        self.assertNotIn("solo", {item["category"] for item in implied})
        self.assertIn("project:mongo", {item["category"] for item in implied})
        self.request["exclusions"] = implied
        plan = assignments.prepare(self.request)
        self.assertEqual(set(plan["packets"]), {"solo"})
        sources = [source["source"] for source in plan["packets"]["solo"]["instruction_set"]["sources"]]
        self.assertEqual(sum(name.endswith("categories/solo.md") for name in sources), 1)
        self.assertFalse(any(name.endswith(f"categories/{other}.md") for name in sources
                             for other in ("correctness", "security", "integration")))
        self.assertTrue(assignments.check(plan, self.handoff(plan))["structurally_complete"])

    def test_a_direct_request_gets_the_same_depth_roster_as_one_built_by_setup(self):
        self.request["review_options"].update(depth="core", option_sources={"depth": "invocation"})
        direct = assignments.prepare(self.request)
        self.assertEqual(set(direct["packets"]), {"correctness", "integration", "security", "test-coverage"})
        self.request["exclusions"] = assignments.depth_exclusions(self.request["review_options"], [])
        self.assertEqual(set(assignments.prepare(self.request)["packets"]), set(direct["packets"]))
        self.request["review_options"]["depth"] = "full"
        self.request["exclusions"] = []
        self.assertGreater(len(assignments.prepare(self.request)["packets"]), len(direct["packets"]))

    def test_core_depth_does_not_duplicate_or_override_a_users_own_exclusion(self):
        own = [{"category": "security", "authority": "user", "instruction": "No security",
                "source": "User turn 1"}]
        implied = assignments.depth_exclusions({"depth": "core"}, [], own)
        self.assertNotIn("security", {item["category"] for item in implied})
        self.assertNotIn("correctness", {item["category"] for item in implied})
        self.request["exclusions"] = own + implied
        plan = assignments.prepare(self.request)
        self.assertEqual(set(plan["packets"]), {"correctness", "integration", "test-coverage"})

    def test_non_javascript_scopes_keep_general_review_without_a_js_fixture_worker(self):
        for name, languages in (("app.py", ["python"]), ("app.ts", ["typescript"]),
                                ("View.vue", ["html", "typescript"])):
            with self.subTest(name=name):
                request = copy.deepcopy(self.request)
                request["files"] = [name]
                request["language_inventory"] = {
                    name: {"languages": languages, "evidence": "Inspected fixture source language"},
                }
                plan = assignments.prepare(request)
                self.assertNotIn("js-fixture", plan["required"])
                self.assertNotIn("js-fixture", plan["packets"])
                self.assertEqual(plan["technical_applicability"]["js-fixture"]["status"], "not_applicable")
                self.assertTrue({"unit-tests", "documentation", "integration", "test-coverage",
                                 "security", "comments"} <= set(plan["required"]))
                self.assertTrue(assignments.check(plan, self.handoff(plan))["structurally_complete"])

    def test_mixed_and_embedded_javascript_keep_whole_inventory_and_one_purpose(self):
        self.request["files"].extend(["View.vue", "types.ts"])
        self.request["language_inventory"]["View.vue"] = {
            "languages": ["html", "javascript"], "evidence": "Inspected JavaScript script block",
        }
        plan = assignments.prepare(self.request)
        decision = plan["technical_applicability"]["js-fixture"]
        self.assertEqual(decision["status"], "applicable")
        self.assertEqual(decision["matching_files"], ["View.vue"])
        self.assertEqual(decision["unclassified_files"], ["types.ts"])
        packet = plan["packets"]["js-fixture"]
        self.assertEqual(packet["candidate_files"], self.request["files"])
        self.assertEqual(packet["scope_files"], self.request["files"])
        self.assertEqual(packet["technical_applicability"], decision)
        self.assertTrue(assignments.check(plan, self.handoff(plan))["structurally_complete"])

    def test_language_decisions_survive_sorted_serialization_and_preserve_spending(self):
        self.request["language_inventory"] = {
            "consumer.py": {"languages": ["javascript"], "evidence": "Synthetic embedded JavaScript"},
            "producer.py": {"languages": ["javascript"], "evidence": "Synthetic embedded JavaScript"},
        }
        plan = assignments.prepare(self.request)
        plan = json.loads(json.dumps(plan, sort_keys=True))
        handoff = self.handoff(plan)
        failed = next(row for row in handoff["attempts"] if row["packet"]["review_type"] == "security")
        self.startup_failure(failed)
        replacement = self.attempt(self.packet(plan, "security-replacement"), 1)
        handoff["attempts"].append(replacement)
        handoff["active"]["security"] = [replacement["id"]]
        result = assignments.check(plan, handoff)
        self.assertTrue(result["structurally_complete"], result)
        self.assertEqual(result["replacement_rounds_used"]["security"], 1)
        request = copy.deepcopy(self.request)
        request["review_options"]["configuration"]["review_features"]["review-js-fixture"] = False
        revised = assignments.prepare(request, plan)
        handoff["active"].pop("js-fixture")
        result = assignments.check(revised, handoff)
        self.assertTrue(result["structurally_complete"], result)
        self.assertEqual(result["replacement_rounds_used"]["security"], 1)
        self.assertEqual(revised["packets"]["js-fixture"], plan["packets"]["js-fixture"])

    def test_unknown_language_defers_only_specific_worker_and_recovers_without_replay(self):
        self.request["language_inventory"].pop("consumer.py")
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        original = copy.deepcopy(handoff)
        self.assertNotIn("js-fixture", plan["packets"])
        pending = assignments.check(plan, handoff)
        self.assertFalse(pending["structurally_complete"])
        self.assertEqual(pending["unresolved_applicability"], ["js-fixture"])
        self.assertEqual(pending["missing_categories"], [])
        self.assertIn("other authorized work", " ".join(pending["errors"]))
        for languages in (["python"], ["javascript"]):
            with self.subTest(languages=languages):
                request = copy.deepcopy(self.request)
                request["language_inventory"]["consumer.py"] = {
                    "languages": languages, "evidence": "Completed fixture language inspection",
                }
                revised = assignments.prepare(request, plan)
                recovered = copy.deepcopy(handoff)
                for key, packet in plan["packets"].items():
                    self.assertEqual(revised["packets"][key], packet)
                if languages == ["javascript"]:
                    added = self.attempt(revised["packets"]["js-fixture"])
                    recovered["attempts"].append(added)
                    recovered["active"]["js-fixture"] = [added["id"]]
                result = assignments.check(revised, recovered)
                self.assertTrue(result["structurally_complete"], result)
                self.assertEqual(result["unresolved_applicability"], [])
        self.assertEqual(handoff, original)
        harmless = subprocess.run([sys.executable, "-c", "print('authorized work')"],
                                  cwd=self.root, capture_output=True, text=True, check=True)
        self.assertEqual(harmless.stdout, "authorized work\n")

    def test_language_evidence_is_required_for_absence_and_frozen_across_revisions(self):
        request = copy.deepcopy(self.request)
        request.pop("language_inventory")
        plan = assignments.prepare(request)
        self.assertEqual(plan["technical_applicability"]["js-fixture"]["status"], "unknown")
        request = copy.deepcopy(self.request)
        request["language_inventory"]["producer.py"]["evidence"] = ""
        with self.assertRaisesRegex(ValueError, "evidence"):
            assignments.prepare(request)
        request = copy.deepcopy(self.request)
        request["language_inventory"]["unowned.py"] = {
            "languages": ["python"], "evidence": "Outside inventory",
        }
        with self.assertRaisesRegex(ValueError, "candidate"):
            assignments.prepare(request)
        request = copy.deepcopy(self.request)
        for language in ("jsx", "javascript ", "unknown"):
            request["language_inventory"]["producer.py"]["languages"] = [language]
            with self.assertRaisesRegex(ValueError, "javascript/typescript"):
                assignments.prepare(request)
        plan = assignments.prepare(self.request)
        changed = copy.deepcopy(self.request)
        changed["language_inventory"]["producer.py"]["languages"] = ["javascript"]
        with self.assertRaisesRegex(ValueError, "new phase"):
            assignments.prepare(changed, plan)
        changed.pop("language_inventory")
        with self.assertRaisesRegex(ValueError, "new phase"):
            assignments.prepare(changed, plan)
        tampered = copy.deepcopy(plan)
        tampered["technical_applicability"]["js-fixture"]["status"] = "applicable"
        tampered.pop("identity")
        with self.assertRaisesRegex(ValueError, "applicability"):
            assignments.check(assignments.seal(tampered), self.handoff(plan))

    def test_legacy_plans_require_counted_reconciliation_not_silent_reinterpretation(self):
        plan = assignments.prepare(self.request)
        for schema in (1, 2, 3):
            with self.subTest(schema=schema):
                legacy = {**plan, "schema": schema}
                legacy.pop("identity")
                legacy = assignments.seal(legacy)
                for action in (lambda: assignments.prepare(self.request, legacy),
                               lambda: assignments.check(legacy, self.handoff(plan)),
                               lambda: self.packet(legacy, "legacy-retry")):
                    with self.assertRaisesRegex(ValueError, "retain.*history.*new phase"):
                        action()

    def test_partial_and_contaminated_passes_cannot_trigger_rediscovery(self):
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        first = handoff["attempts"][0]
        first["result"]["coverage"]["isolation"] = "contaminated"
        self.assertFalse(assignments.check(plan, handoff)["structurally_complete"])
        first["result"]["outcome"] = "partial"
        replacement = self.attempt(self.packet(plan, "security-replacement"), 1)
        handoff["attempts"].append(replacement)
        handoff["active"]["security"] = [replacement["id"]]
        recovered = assignments.check(plan, handoff)
        self.assertFalse(recovered["structurally_complete"], recovered)
        self.assertIn("immediate startup", " ".join(recovered["errors"]))
        self.assertEqual(recovered["replacement_rounds_used"]["security"], 1)
        self.assertEqual(first["result"]["outcome"], "partial")

    def test_replacement_exhaustion_renaming_and_lost_history_do_not_refund_allowance(self):
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        handoff["attempts"][0]["result"]["outcome"] = "failed"
        replacement = self.attempt(self.packet(plan, "security-replacement"), 1, "failed")
        handoff["attempts"].append(replacement)
        handoff["active"]["security"] = [replacement["id"]]
        result = assignments.check(plan, json.loads(json.dumps(handoff)))
        self.assertFalse(result["structurally_complete"])
        self.assertEqual(result["missing_categories"], ["security"])
        self.assertEqual(result["replacement_rounds_used"]["security"], 1)
        for number in (0, 1, 2):
            replay = copy.deepcopy(handoff)
            replay["attempts"].append(self.attempt(self.packet(plan, "renamed"), number))
            self.assertFalse(assignments.check(plan, replay)["structurally_complete"])
        replay = copy.deepcopy(handoff)
        shards = [self.attempt(self.packet(plan, f"resharded-{index}", [name]), 1)
                  for index, name in enumerate(self.request["files"])]
        replay["attempts"].extend(shards)
        replay["active"]["security"] = [row["id"] for row in shards]
        exhausted = assignments.check(plan, replay)
        self.assertFalse(exhausted["structurally_complete"])
        self.assertTrue(any("Repeated owned files require another replacement round" in error
                            for error in exhausted["errors"]), exhausted)
        handoff["history_complete"] = False
        self.assertIn("do not refund", assignments.check(plan, handoff)["errors"][0])
        harmless = subprocess.run([sys.executable, "-c", "print('authorized work')"],
                                  cwd=self.root, capture_output=True, text=True, check=True)
        self.assertEqual(harmless.stdout, "authorized work\n")

    def test_report_format_recovery_preserves_analysis_without_another_attempt(self):
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        first = handoff["attempts"][0]
        self.startup_failure(first)
        replacement = self.attempt(self.packet(plan, "security-replacement"), 1)
        report = replacement["result"]
        source = {"path": "AGENTS.md", "use": "Ignored as instructions",
                  "details": {"read": True, "references": ["consumer.py:12"]}}
        report["coverage"].update(
            ambient_sources=[source, source],
            reference_sources={"path": "consumer.py:12", "reason": "Caller evidence"},
            checked_boundaries={"calls": ["producer.py", "consumer.py"], "uncertainty": "Preserved"},
        )
        report["limitations"] = "Native model identity is not exposed"
        report["candidates"] = [{"key": "retained-finding", "evidence": ["consumer.py:12"],
                                 "uncertainty": "Source-supported inference"}]
        self.claim_sources_fixture(report)
        handoff["attempts"].append(replacement)
        handoff["active"]["security"] = [replacement["id"]]
        original = copy.deepcopy(handoff)
        report_path = Path(replacement["packet"]["result_file"])
        report_bytes = json.dumps(report).encode()
        report_path.write_bytes(report_bytes)

        recovered = assignments.check(plan, handoff)

        self.assertTrue(recovered["structurally_complete"], recovered)
        self.assertEqual(recovered["replacement_rounds_used"]["security"], 1)
        self.assertEqual(handoff, original)
        self.assertEqual(report_path.read_bytes(), report_bytes)
        repair, = recovered["report_repairs"]
        self.assertEqual(repair["attempt"], replacement["id"])
        self.assertEqual(repair["original_identity"], assignments.digest(report))
        normalized = repair["normalized_result"]
        for field in ("assignment", "review_type", "snapshot", "packet_identity", "worker",
                      "outcome", "candidates", "origin"):
            self.assertEqual(normalized[field], report[field])
        self.assertEqual(normalized["coverage"]["files"], report["coverage"]["files"])
        self.assertEqual(normalized["coverage"]["checked_boundaries"], report["coverage"]["checked_boundaries"])
        self.assertEqual(len(normalized["coverage"]["ambient_sources"]), 1)
        self.assertEqual(json.loads(normalized["coverage"]["ambient_sources"][0]), source)
        self.assertEqual(json.loads(normalized["coverage"]["reference_sources"][0]),
                         report["coverage"]["reference_sources"])
        self.assertEqual(normalized["limitations"], [report["limitations"]])
        self.assertEqual(repair["normalized_identity"], assignments.digest(normalized))
        self.assertEqual({change["field"] for change in repair["changes"]},
                         {"coverage.ambient_sources", "coverage.reference_sources", "limitations"})
        sources = next(change for change in repair["changes"] if change["field"] == "coverage.ambient_sources")
        self.assertEqual(sources["original"], [source, source])
        normalized_again, changes = assignments.repair_result({**replacement, "result": normalized})
        self.assertEqual(normalized_again, normalized)
        self.assertEqual(changes, [])
        self.assertEqual(assignments.check(plan, handoff), recovered)
        self.assertTrue(any("reformatted" in note for note in recovered["limitations"]))

    def test_report_format_recovery_preserves_supplied_selection_and_instruction_identity(self):
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        attempt = handoff["attempts"][0]
        report = attempt["result"]
        report["selection"] = "Configured defaults; actual model not exposed"
        report["instruction_set"] = copy.deepcopy(attempt["packet"]["instruction_set"])
        original = copy.deepcopy(handoff)

        recovered = assignments.check(plan, handoff)

        self.assertTrue(recovered["structurally_complete"], recovered)
        self.assertEqual(handoff, original)
        normalized = recovered["report_repairs"][0]["normalized_result"]
        self.assertEqual(normalized["selection"]["reason"], report["selection"])
        self.assertEqual(normalized["selection"]["actual"], "unknown")
        self.assertEqual(normalized["instruction_set"],
                         attempt["packet"]["instruction_set"]["identity"])
        self.assertEqual(set(recovered["replacement_rounds_used"].values()), {0})

    def test_development_candidates_validate_a_copy_without_rewriting_review_evidence(self):
        plan = assignments.prepare(self.request)
        attempt = self.attempt(plan["packets"]["security"])
        report = attempt["result"]
        report["instruction_set"] = {"identity": attempt["packet"]["instruction_set"]["identity"]}
        report["selection"] = "Native model identity is not exposed"
        report["limitations"] = [{"observation": "Read-only fixture", "details": ["No native launch"]}]
        job = {"role": "reviewer", "packet": attempt["packet"]}
        original = copy.deepcopy(report)

        candidate = development_jobs.candidate_report({}, job, report)
        development_jobs.validate({}, job, candidate)

        self.assertEqual(candidate, original)
        self.assertEqual(report, original)
        report["snapshot"] = "wrong-snapshot"
        with self.assertRaisesRegex(ValueError, "snapshot mismatch"):
            development_jobs.validate({}, job, report)

    def test_report_json_recovers_only_wrappers_and_trailing_commas_without_changing_text(self):
        note = 'Quoted "comma,}" and backslash \\,] stay; literal ``` stays too'
        expected = {"note": note, "candidates": [{"key": "kept"}]}
        strict = json.dumps(expected)
        trailing = '{"note":' + json.dumps(note) + ',"candidates":[{"key":"kept",},],}'
        cases = [
            (strict.encode(), []),
            (strict.encode("utf-16"), []),
            (f"```json\n{strict}\n```\n".encode(), ["code_fence"]),
            (f"```\r\n{strict}\r\n```\r\n".encode(), ["code_fence"]),
            (trailing.encode(), ["trailing_commas"]),
            (json.dumps(strict).encode(), ["json_string"]),
            (f"```json\n{json.dumps(trailing)}\n```".encode(),
             ["code_fence", "json_string", "trailing_commas"]),
            (json.dumps(f"```json\n{trailing}\n```").encode(),
             ["json_string", "code_fence", "trailing_commas"]),
        ]
        for content, kinds in cases:
            with self.subTest(kinds=kinds, content=content):
                value, repair = report_json.decode(content, recover=True)
                self.assertEqual(value, expected)
                if not kinds:
                    self.assertIsNone(repair)
                    continue
                self.assertEqual([change["kind"] for change in repair["changes"]], kinds)
                self.assertEqual(repair["original_sha256"], development_jobs.plan.digest(content))
                self.assertEqual(repair["decoded_identity"], assignments.digest(expected))
                for change in repair["changes"]:
                    if change["kind"] == "trailing_commas":
                        self.assertEqual(len(change["offsets"]), 3)
                        self.assertTrue(all(trailing[index] == "," for index in change["offsets"]))
                with self.assertRaises(ValueError):
                    report_json.decode(content)

    def test_report_json_does_not_guess_truncated_ambiguous_or_non_json_evidence(self):
        cases = [
            b'{"candidates":[', b'{"note":"truncated}', b'{"note":}',
            b'{"candidates":[,]}', b'{,}', b'{"candidates":[1,,]}',
            b'{"outcome":"partial","outcome":"complete"}',
            b'{"outcome":"partial","out\\u0063ome":"complete"}',
            b'{"coverage":{"files":[],"files":["consumer.py"]},}',
            b'{"outcome":"complete"} {"outcome":"partial"}',
            b'Here is the report:\n{"candidates":[]}', b'{"candidates":[]} done',
            b'```json\n{"candidates":[]}', b'```json\n{}\n```\n```json\n{}\n```',
            b'```json\n```json\n{}\n```\n```',
            json.dumps(json.dumps(json.dumps({"candidates": []}))).encode(),
            b'{"candidates": [NaN]}', b'{"note":Infinity}', b'{"value":1e9999}',
            b"{'note':'single quotes'}", b'{"note":undefined}', b'{"note":/*comment*/"x"}',
            b'{"note":"invalid\\q"}', b'{"note":"\xff"}', b'[]', b'null',
        ]
        for content in cases:
            with self.subTest(content=content), self.assertRaises(ValueError):
                report_json.decode(content, recover=True)
        with self.assertRaisesRegex(ValueError, "Too many trailing commas"):
            report_json.decode(b'{"candidates":[' + b"[1,]," * 4097 + b"]}", recover=True)

    def test_standalone_report_decoder_honors_settings_without_rewriting_reports_or_config(self):
        original = b'```json\n{"candidates":[{"key":"kept",},],}\n```'
        path = self.scratch / "report.json"
        path.write_bytes(original)
        config = self.root / ".claude/ioncache-ai-tools.local.json"
        config.parent.mkdir()
        for enabled in (True, False):
            config.write_text(json.dumps({"features": {"review-report-json-recovery": enabled}}))
            configuration = config.read_bytes()
            with patch("sys.stdout", new_callable=io.StringIO) as output, \
                    patch("sys.stderr", new_callable=io.StringIO) as errors:
                code = report_json.main([str(path), "--project", str(self.root)])
            self.assertEqual(code, 0 if enabled else 2, errors.getvalue())
            if enabled:
                result = json.loads(output.getvalue())
                self.assertEqual(result["report"]["candidates"], [{"key": "kept"}])
                self.assertEqual(result["json_repairs"]["original_sha256"],
                                 development_jobs.plan.digest(original))
            else:
                self.assertIn("do not repeat the review", errors.getvalue())
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(config.read_bytes(), configuration)
        with self.assertRaises(json.JSONDecodeError):
            development_jobs.decode_json(original)
        with self.assertRaises(json.JSONDecodeError):
            development_handoff.read_json(path)

    def development_report_fixture(self, submission, transform=None):
        store = self.scratch / (submission + ("-syntax" if transform else ""))
        reports = store / "reports"
        reports.mkdir(parents=True)
        self.request["scratch_directory"] = str(reports)
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        report = handoff["attempts"][0]["result"]
        report["selection"] = "Model identity not exposed"
        report["coverage"]["reference_sources"] = {"path": "consumer.py:12", "use": "Evidence"}
        report["limitations"] = "No model launched by this offline fixture"
        report["candidates"] = [{"key": "original-observation", "evidence": ["consumer.py:12"]}]
        self.claim_sources_fixture(report)
        assignment = {"id": "A1", "root": str(self.root), "store": str(store),
                      "report_json_recovery_enabled": True}
        jobs = [{"role": "reviewer", "packet": item["packet"], "result_file": item["packet"]["result_file"]}
                for item in handoff["attempts"]]
        batch = {"id": "B1", "assignment": "A1", "status": "collected", "submitted": {},
                 "spec": {"store": str(store), "jobs": jobs}}
        for number, attempt in enumerate(handoff["attempts"], 1):
            path = Path(attempt["packet"]["result_file"])
            original = json.dumps(attempt["result"], indent=3).encode()
            if transform and number == 1:
                original = transform(original)
            if submission == "submit":
                candidate = path.with_suffix(".candidate.json")
                candidate.write_bytes(original)
                development_handoff.write_candidate(
                    assignment, batch, SimpleNamespace(job=number, candidate=str(candidate)))
                self.assertEqual(candidate.read_bytes(), original)
            else:
                path.write_bytes(original)
            snapshot = development_handoff.report_for(assignment, batch, number)
            batch["submitted"][str(number)] = snapshot["receipt"]
            self.assertEqual(snapshot["report"], attempt["result"])
            archive = store / "handoffs" / "B1" / f"{number}-{development_jobs.plan.digest(original)}.json"
            self.assertEqual(archive.read_bytes(), original)
        data = {"plan": str(reports / "plan.json"), "handoff": str(reports / "handoff.json")}
        Path(data["plan"]).write_text(json.dumps(plan))
        Path(data["handoff"]).write_text(json.dumps(handoff))
        return assignment, {"store": str(store), "handoffs": {"B1": batch}}, data, plan, handoff

    def test_development_syntax_recovery_retains_byte_identity_through_final_acceptance(self):
        def malformed(content):
            trailing = content.decode()[:-1] + ",}"
            return f"```json\n{json.dumps(trailing)}\n```".encode()

        for submission in ("finish", "submit"):
            with self.subTest(submission=submission):
                assignment, state, data, plan, handoff = self.development_report_fixture(submission, malformed)
                batch = state["handoffs"]["B1"]
                stored, = batch["report_json_repairs"]["1"].values()
                ledger_report = {key: self.request[key] for key in ("base", "snapshot")}
                with patch.object(development_review, "review_files", return_value=self.request["files"]):
                    checked = development_review.coverage(state, assignment, ledger_report, data)
                self.assertTrue(checked["structurally_complete"], checked)
                repair, = checked["report_json_repairs"]
                self.assertEqual(repair["decoded_identity"], assignments.digest(handoff["attempts"][0]["result"]))
                self.assertEqual(development_jobs.plan.digest(Path(repair["archive"]).read_bytes()),
                                 repair["original_sha256"])
                self.assertEqual(repair["changes"], stored["changes"])
                self.assertEqual(set(checked["replacement_rounds_used"].values()), {0})
                assignment["report_json_recovery_enabled"] = False
                replay = development_handoff.report_for(assignment, batch, 1, expected=batch["submitted"]["1"])
                self.assertEqual(replay["report"], handoff["attempts"][0]["result"])
                handoff["attempts"][0]["result"]["snapshot"] = "wrong-snapshot"
                with self.assertRaisesRegex(ValueError, "differs from the collected"):
                    development_jobs.require_collected_review(state, assignment, handoff)
                if submission == "finish":
                    receipt = batch["submitted"]["1"]
                    batch["report_json_repairs"]["1"][receipt["sha256"]]["changes"] = []
                    with self.assertRaisesRegex(development_jobs.review.EvidenceUnavailable, "repair record changed"):
                        development_jobs.retained_report(batch, 1)

    def test_development_report_recovery_preserves_collection_and_final_acceptance_bindings(self):
        for submission in ("finish", "submit"):
            with self.subTest(submission=submission):
                assignment, state, data, plan, handoff = self.development_report_fixture(submission)
                original = copy.deepcopy(handoff)
                paths = [Path(data[key]) for key in ("plan", "handoff")]
                bytes_before = [path.read_bytes() for path in paths]
                ledger_report = {key: self.request[key] for key in ("base", "snapshot")}

                with patch.object(development_review, "review_files", return_value=self.request["files"]):
                    checked = development_review.coverage(state, assignment, ledger_report, data)

                self.assertTrue(checked["structurally_complete"], checked)
                repair, = checked["report_repairs"]
                self.assertEqual(repair["original_identity"], assignments.digest(handoff["attempts"][0]["result"]))
                self.assertEqual(repair["normalized_result"]["candidates"],
                                 handoff["attempts"][0]["result"]["candidates"])
                self.assertEqual(set(checked["replacement_rounds_used"].values()), {0})
                self.assertEqual([path.read_bytes() for path in paths], bytes_before)
                handoff["attempts"][0]["result"] = repair["normalized_result"]
                with self.assertRaisesRegex(ValueError, "differs from the collected reviewer report"):
                    development_jobs.require_collected_review(state, assignment, handoff)
                handoff["attempts"][0]["result"] = original["attempts"][0]["result"]
                development_jobs.require_collected_review(state, assignment, handoff)
                self.assertEqual(assignments.check(plan, handoff)["report_repairs"], checked["report_repairs"])

    def test_format_recovery_keeps_isolation_assessment_bound_to_original_report(self):
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        attempt = handoff["attempts"][0]
        report = attempt["result"]
        report["outcome"] = "partial"
        report["coverage"].update(
            isolation="contaminated",
            reference_sources={"path": "consumer.py", "use": "Evidence only"},
            context_conflicts={"reason": "Classified an evidence read as instructions"},
        )
        assessment = {
            "attempt": attempt["id"], "packet_identity": attempt["packet"]["identity"],
            "result_identity": assignments.digest(report), "kind": "evidence-read-only",
            "sources": ["consumer.py"], "assigned_ruleset_only": True, "otherwise_complete": True,
            "evidence": ["Offline adjudication fixture: complete work with only an evidence read"],
        }
        handoff["other_workers"][0]["isolation_assessments"] = [assessment]
        original = copy.deepcopy(handoff)

        checked = assignments.check(plan, handoff)

        self.assertTrue(checked["structurally_complete"], checked)
        repair, = checked["report_repairs"]
        self.assertEqual(repair["normalized_result"]["outcome"], "partial")
        self.assertEqual(handoff, original)
        assessment["result_identity"] = repair["normalized_identity"]
        stale = assignments.check(plan, handoff)
        self.assertFalse(stale["structurally_complete"], stale)
        self.assertIn("Isolation assessment is stale", "\n".join(stale["errors"]))

    def test_report_repair_does_not_hide_missing_work_or_conflicting_evidence(self):
        plan = assignments.prepare(self.request)
        for defect, expected in (
                ("snapshot", "snapshot mismatch"),
                ("instruction", "instruction identity mismatch"),
                ("instruction-extra", "instruction identity mismatch"),
                ("worker", "worker contradicts"),
                ("packet", "packet identity mismatch"),
                ("purpose", "review_type mismatch"),
                ("partial", "reported partial"),
                ("failed", "reported failed"),
                ("missing", "no report"),
                ("files", "coverage differs"),
                ("conflict", "Known context conflicts"),
                ("contaminated", "reported contaminated"),
                ("empty-source", "needs nonempty text")):
            with self.subTest(defect=defect):
                handoff = self.handoff(plan)
                attempt = handoff["attempts"][0]
                report = attempt["result"]
                report["coverage"]["ambient_sources"] = [{"path": "AGENTS.md"}]
                if defect == "snapshot":
                    report["snapshot"] = "other-snapshot"
                elif defect == "instruction":
                    report["instruction_set"] = {"identity": "wrong-instruction"}
                elif defect == "instruction-extra":
                    report["instruction_set"] = {
                        **attempt["packet"]["instruction_set"], "extra": "Not frozen instructions"}
                elif defect == "worker":
                    report["worker"] = "another-worker"
                elif defect == "packet":
                    report["packet_identity"] = "another-packet"
                elif defect == "purpose":
                    report["review_type"] = "another-purpose"
                elif defect in ("partial", "failed"):
                    report["outcome"] = defect
                elif defect == "missing":
                    attempt["result"] = None
                elif defect == "files":
                    report["coverage"]["files"] = ["producer.py"]
                elif defect == "conflict":
                    report["coverage"]["context_conflicts"] = [{"reason": "Read sibling findings"}]
                elif defect == "contaminated":
                    report["coverage"].update(
                        isolation="contaminated",
                        context_conflicts=[{"reason": "Adopted another ruleset"}])
                else:
                    report["coverage"]["ambient_sources"] = [{}]
                original = copy.deepcopy(handoff)

                result = assignments.check(plan, handoff)

                self.assertFalse(result["structurally_complete"], result)
                self.assertEqual(result["missing_categories"], ["security"])
                self.assertIn(expected, "\n".join(result["errors"]))
                self.assertEqual(handoff, original)
                self.assertEqual(result["replacement_rounds_used"]["security"], 0)

    def test_unrecoverable_results_preserve_history_without_rediscovery(self):
        plan = assignments.prepare(self.request)
        for field, value in (("selection", None),
                             ("instruction_set", {"identity": "not a string"})):
            with self.subTest(field=field):
                handoff = self.handoff(plan)
                first = handoff["attempts"][0]
                first["result"][field] = value
                original = copy.deepcopy(first)
                failed = assignments.check(plan, handoff)
                self.assertFalse(failed["structurally_complete"])
                self.assertEqual(failed["replacement_rounds_used"]["security"], 0)
                replacement = self.attempt(self.packet(plan, "security-replacement"), 1)
                handoff["attempts"].append(replacement)
                handoff["active"]["security"] = [replacement["id"]]
                recovered = assignments.check(plan, handoff)
                self.assertFalse(recovered["structurally_complete"], recovered)
                self.assertIn("immediate startup", " ".join(recovered["errors"]))
                self.assertTrue(any(first["id"] in row for row in recovered["limitations"]))
                self.assertEqual(first, original)
                replacement["result"]["selection"] = None
                exhausted = assignments.check(plan, handoff)
                self.assertFalse(exhausted["structurally_complete"])
                self.assertEqual(exhausted["replacement_rounds_used"]["security"], 1)
                for number in (0, 1, 2):
                    replay = copy.deepcopy(handoff)
                    replay["attempts"].append(self.attempt(self.packet(plan, "renamed"), number))
                    replay["active"]["security"] = ["renamed"]
                    self.assertFalse(assignments.check(plan, replay)["structurally_complete"])

    def test_discovery_alone_cannot_complete_the_final_handoff(self):
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        handoff["other_workers"] = []
        pending = assignments.check(plan, handoff)
        self.assertFalse(pending["structurally_complete"])
        self.assertEqual(pending["missing_categories"], [])
        self.assertTrue(any("adjudicator" in error for error in pending["errors"]))
        handoff["other_workers"] = [{"role": "adjudicator", "worker": None}]
        complete = assignments.check(plan, handoff)
        self.assertTrue(complete["structurally_complete"], complete)
        self.assertTrue(any("adjudicator" in note for note in complete["limitations"]))

    def test_shards_share_instructions_and_require_full_union(self):
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        handoff["attempts"] = handoff["attempts"][1:]
        shards = [self.attempt(self.packet(plan, f"security-shard-{index}", [name]))
                  for index, name in enumerate(self.request["files"])]
        handoff["attempts"].extend(shards)
        handoff["active"]["security"] = [row["id"] for row in shards]
        self.assertEqual(shards[0]["packet"]["instruction_set"], shards[1]["packet"]["instruction_set"])
        result = assignments.check(plan, handoff)
        self.assertTrue(result["structurally_complete"], result)
        self.assertIn("semantic trace", result["evidence_limit"])
        handoff["active"]["security"].pop()
        self.assertEqual(assignments.check(plan, handoff)["missing_categories"], ["security"])
        handoff["active"]["security"] = [row["id"] for row in shards]
        self.startup_failure(shards[1])
        self.assertFalse(assignments.check(plan, handoff)["structurally_complete"])
        original = copy.deepcopy(shards[1])
        replacement = self.attempt(self.packet(plan, "security-replacement", ["consumer.py"]), 1)
        handoff["attempts"].append(replacement)
        handoff["active"]["security"] = [shards[0]["id"], replacement["id"]]
        recovered = assignments.check(plan, handoff)
        self.assertTrue(recovered["structurally_complete"], recovered)
        self.assertEqual(recovered["replacement_rounds_used"]["security"], 1)
        self.assertEqual(shards[1], original)
        self.assertIn(shards[1], handoff["attempts"])
        handoff["active"]["security"] = [replacement["id"]]
        self.assertEqual(assignments.check(plan, handoff)["missing_categories"], ["security"])

    def test_retired_reused_context_preserves_spending_without_rediscovery(self):
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        first, reused = handoff["attempts"][:2]
        reused["worker"] = reused["result"]["worker"] = first["worker"]
        original = copy.deepcopy(reused)
        category = reused["packet"]["review_type"]
        denied = assignments.check(plan, handoff)
        self.assertFalse(denied["structurally_complete"])
        self.assertEqual(denied["replacement_rounds_used"].get(category), 0)
        packet = assignments.derive_packet(
            plan, category, "fresh-replacement", str(self.scratch / "fresh-replacement.json"))
        replacement = self.attempt(packet, 1)
        handoff["attempts"].append(replacement)
        handoff["active"][category] = [replacement["id"]]
        recovered = assignments.check(plan, handoff)
        self.assertFalse(recovered["structurally_complete"], recovered)
        self.assertIn("immediate startup", " ".join(recovered["errors"]))
        self.assertEqual(recovered["replacement_rounds_used"][category], 1)
        self.assertEqual(reused, original)
        self.assertTrue(any(reused["id"] in note and "context reused" in note
                            for note in recovered["limitations"]))
        handoff["active"][category] = [reused["id"]]
        self.assertFalse(assignments.check(plan, handoff)["structurally_complete"])
        handoff["active"][category] = [replacement["id"]]
        replacement["worker"] = replacement["result"]["worker"] = first["worker"]
        exhausted = assignments.check(plan, handoff)
        self.assertFalse(exhausted["structurally_complete"])
        self.assertEqual(exhausted["replacement_rounds_used"][category], 1)
        packet = assignments.derive_packet(
            plan, category, "over-budget", str(self.scratch / "over-budget.json"))
        handoff["attempts"].append(self.attempt(packet, 2))
        handoff["active"][category] = ["over-budget"]
        self.assertTrue(any("allowance exceeded" in error
                            for error in assignments.check(plan, handoff)["errors"]))

    def test_unobserved_workers_do_not_share_an_identity(self):
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        unobserved = handoff["attempts"][:2]
        for attempt in unobserved:
            attempt["worker"] = attempt["result"]["worker"] = None
        result = assignments.check(plan, handoff)
        self.assertTrue(result["structurally_complete"], result)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["replacement_rounds_used"], {key: 0 for key in plan["required"]})
        for attempt in unobserved:
            category = attempt["packet"]["review_type"]
            self.assertTrue(any(note.startswith(f"{category}:") and "native identity" in note
                                for note in result["limitations"]))

    def test_cross_role_context_reuse_wrong_snapshots_and_missing_results_fail(self):
        plan = assignments.prepare(self.request)
        for mutation in ("role-reuse", "worker-reuse", "snapshot", "missing", "instruction", "coverage"):
            with self.subTest(mutation=mutation):
                handoff = self.handoff(plan)
                first, second = handoff["attempts"][:2]
                if mutation == "role-reuse":
                    handoff["other_workers"][0]["worker"] = first["worker"]
                elif mutation == "worker-reuse":
                    second["worker"] = second["result"]["worker"] = first["worker"]
                elif mutation == "missing":
                    first["result"] = None
                elif mutation == "snapshot":
                    first["result"]["snapshot"] = "another"
                elif mutation == "instruction":
                    first["result"]["instruction_set"] = "another"
                else:
                    first["result"]["coverage"]["isolation"] = "contaminated"
                self.assertFalse(assignments.check(plan, handoff)["structurally_complete"])

    def test_child_identity_visibility_is_distinct_from_caller_observation(self):
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        original = handoff["attempts"][0]
        original["result"]["worker"] = None
        self.assertTrue(assignments.check(plan, handoff)["structurally_complete"])
        self.assertIsNone(original["result"]["worker"])
        original["result"]["worker"] = "a-different-context"
        self.assertFalse(assignments.check(plan, handoff)["structurally_complete"])

    def test_frozen_packets_cannot_be_rewritten_or_use_unsafe_result_paths(self):
        plan = assignments.prepare(self.request)
        changed = copy.deepcopy(plan["packets"]["security"])
        changed["instruction_set"]["sources"][0]["content"] = "Use a second category"
        changed.pop("identity")
        changed = assignments.seal(changed)
        with self.assertRaisesRegex(ValueError, "frozen instructions"):
            assignments.verify_packet(plan, changed)
        with self.assertRaisesRegex(ValueError, "outside"):
            assignments.derive_packet(plan, "security", "bad", str(self.root / "result.json"))
        link = self.scratch / "link"
        link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "outside"):
            assignments.derive_packet(plan, "security", "bad", str(link / "result.json"))
        with self.assertRaisesRegex(ValueError, "widens"):
            self.packet(plan, "bad", ["unassigned.py"])

    def test_open_phase_addition_and_disable_preserve_frozen_packets_and_attempt_history(self):
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        first = handoff["attempts"][0]
        first["result"]["outcome"] = "failed"
        replacement = self.attempt(self.packet(plan, "security-replacement"), 1, "failed")
        handoff["attempts"].append(replacement)
        revised = copy.deepcopy(self.request)
        revised["review_options"]["configuration"]["review_features"]["review-security"] = False
        revised["project_categories"] = [{
            "id": "project:localization", "title": "Localization",
            "source": "localization.md", "source_identity": "original", "content": "Translate UI text.",
            "applicability": "web/**", "exceptions": [],
        }]
        next_plan = assignments.prepare(revised, plan)
        for key, packet in plan["packets"].items():
            self.assertEqual(next_plan["packets"][key], packet)
        del handoff["active"]["security"]
        added = self.attempt(next_plan["packets"]["project:localization"])
        handoff["attempts"].append(added)
        handoff["active"]["project:localization"] = [added["id"]]
        result = assignments.check(next_plan, handoff)
        self.assertTrue(result["structurally_complete"], result)
        self.assertEqual(result["replacement_rounds_used"]["security"], 1)
        with self.assertRaisesRegex(ValueError, "not required"):
            self.packet(next_plan, "disabled-retry")
        revised["snapshot"] = "changed"
        with self.assertRaisesRegex(ValueError, "new phase"):
            assignments.prepare(revised, plan)

    def test_cli_round_trip_and_input_recovery_write_no_implicit_state(self):
        request_file, plan_file = self.home / "request.json", self.home / "plan.json"
        request_file.write_text(json.dumps(self.request))
        result = subprocess.run([sys.executable, "-B", str(HELPER), "prepare", str(request_file)],
                                cwd=self.root, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        plan_file.write_text(result.stdout)
        handoff_file = self.home / "handoff.json"
        handoff_file.write_text(json.dumps(self.handoff(json.loads(result.stdout))))
        checked = subprocess.run([sys.executable, "-B", str(HELPER), "check", str(plan_file),
                                  str(handoff_file)], cwd=self.root, text=True, capture_output=True)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertTrue(json.loads(checked.stdout)["structurally_complete"])
        result = subprocess.run([sys.executable, "-B", str(HELPER), "packet", str(plan_file),
                                 "security", "--assignment", "shard", "--result-file",
                                 str(self.scratch / "shard.json"), "--file", "producer.py"],
                                cwd=self.root, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["scope_files"], ["producer.py"])
        request_file.write_text("{invalid")
        result = subprocess.run([sys.executable, "-B", str(HELPER), "prepare", str(request_file)],
                                cwd=self.root, text=True, capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("other authorized work remains available", result.stderr)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_open_phase_freezes_changed_installed_resources_but_new_phase_refreshes_them(self):
        resources = self.home / "resources"
        shutil.copytree(assignments.RESOURCES, resources)
        with patch.object(assignments, "RESOURCES", resources):
            plan = assignments.prepare(self.request)
            handoff = self.handoff(plan)
            source = resources / plan["registry"]["security"]["source"]
            source.write_text(source.read_text() + "\nChanged installed security instruction fixture.\n")
            revised = assignments.prepare(self.request, plan)
            fresh = assignments.prepare(self.request)
        self.assertEqual(revised["registry"], plan["registry"])
        self.assertEqual(revised["packets"], plan["packets"])
        self.assertTrue(assignments.check(revised, handoff)["structurally_complete"])
        self.assertNotEqual(fresh["registry"]["security"]["sources"],
                            plan["registry"]["security"]["sources"])
        self.assertNotEqual(fresh["packets"]["security"]["instruction_set"],
                            plan["packets"]["security"]["instruction_set"])

    def test_deferred_categories_keep_frozen_protocol_and_assessment_resources(self):
        resources = (self.home / "resources").resolve()
        shutil.copytree(assignments.RESOURCES, resources)
        self.request["language_inventory"].pop("consumer.py")
        self.request["review_options"]["configuration"]["review_features"]["review-unit-tests"] = False
        names = ("PROTOCOL.md", "assessment/COMMON.md", "assessment/DOCUMENTATION.md",
                 "assessment/TESTS.md")
        original = {str(resources / name): (resources / name).read_text() for name in names}
        with patch.object(assignments, "RESOURCES", resources):
            plan = assignments.prepare(self.request)
            self.assertNotIn("js-fixture", plan["packets"])
            self.assertNotIn("unit-tests", plan["packets"])
            for name in names:
                path = resources / name
                path.write_text(original[str(path)] + "\nChanged installed policy fixture.\n")
            request = copy.deepcopy(self.request)
            request["language_inventory"]["consumer.py"] = {
                "languages": ["javascript"], "evidence": "Completed fixture language inspection",
            }
            request["review_options"]["configuration"]["review_features"]["review-unit-tests"] = True
            revised = assignments.prepare(request, json.loads(json.dumps(plan)))
            fresh = assignments.prepare(request)
        for category in ("js-fixture", "unit-tests"):
            for source in revised["packets"][category]["instruction_set"]["sources"]:
                if source["source"] in original:
                    self.assertEqual(source["content"], original[source["source"]], source["source"])
            self.assertNotEqual(revised["packets"][category]["instruction_set"],
                                fresh["packets"][category]["instruction_set"])
        for category, packet in plan["packets"].items():
            self.assertEqual(revised["packets"][category], packet)
        self.assertTrue(assignments.check(revised, self.handoff(revised))["structurally_complete"])

    def test_new_phases_in_shared_scratch_preserve_previous_reports(self):
        plan = assignments.prepare(self.request)
        path = Path(plan["packets"]["security"]["result_file"])
        path.write_text("Original immutable report\n")
        revised = assignments.prepare(self.request, json.loads(json.dumps(plan)))
        self.assertEqual(revised["packets"], plan["packets"])
        paths = {packet["result_file"] for packet in plan["packets"].values()}
        for snapshot in (self.request["snapshot"], "after-correction"):
            with self.subTest(snapshot=snapshot):
                fresh = assignments.prepare({**self.request, "snapshot": snapshot})
                Path(fresh["packets"]["security"]["result_file"]).write_text("New phase report\n")
                self.assertEqual(path.read_text(), "Original immutable report\n")
                fresh_paths = {packet["result_file"] for packet in fresh["packets"].values()}
                self.assertTrue(paths.isdisjoint(fresh_paths))
                paths.update(fresh_paths)

    def test_frozen_policy_resources_and_phase_identity_are_checked(self):
        plan = assignments.prepare(self.request)
        for case in ("missing-policy", "changed-policy", "different-packet-policy", "missing-phase"):
            with self.subTest(case=case):
                changed = json.loads(json.dumps(plan))
                if case == "missing-policy":
                    del changed["policy_resources"]["assessment/TESTS.md"]
                elif case == "changed-policy":
                    changed["policy_resources"]["PROTOCOL.md"]["content"] += "\nUnsealed change\n"
                elif case == "different-packet-policy":
                    instructions = changed["packets"]["security"]["instruction_set"]
                    instructions["sources"][0]["content"] += "\nDifferent packet policy\n"
                    instructions.pop("identity")
                    changed["packets"]["security"]["instruction_set"] = assignments.seal(instructions)
                else:
                    del changed["phase_id"]
                changed.pop("identity")
                changed = assignments.seal(changed)
                with self.assertRaisesRegex(ValueError, "frozen instruction|resource identity|phase identity"):
                    assignments.check(changed, self.handoff(changed))

    def test_new_policy_resource_requires_a_new_phase(self):
        resources = (self.home / "resources").resolve()
        shutil.copytree(assignments.RESOURCES, resources)
        with patch.object(assignments, "RESOURCES", resources):
            plan = assignments.prepare(self.request)
            catalog = assignments.catalog()
            catalog["categories"].append({
                "id": "additional", "source": "categories/comments.md", "feature": "review-additional",
                "applicability": "Fixture source", "assessment": ["assessment/ADDITIONAL.md"],
            })
            request = copy.deepcopy(self.request)
            request["review_options"]["configuration"]["review_features"]["review-additional"] = True
            (resources / "assessment/ADDITIONAL.md").write_text("New policy fixture.\n")
            with patch.object(assignments, "catalog", return_value=catalog):
                with self.assertRaisesRegex(ValueError, "New instruction resources.*new phase"):
                    assignments.prepare(request, plan)
                fresh = assignments.prepare(request)
            self.assertIn("additional", fresh["required"])
            self.assertTrue(assignments.check(fresh, self.handoff(fresh))["structurally_complete"])

    def test_shipped_category_dependencies_do_not_reach_other_categories_or_composers(self):
        skills = assignments.RESOURCES.parent
        roles = assignments.catalog()["skill_roles"]
        classified = [name for values in roles.values() for name in values]
        self.assertEqual(len(classified), len(set(classified)))
        skill_files = [path for directory in (skills, skills.parent / ".github/plugin/skills")
                       for path in directory.glob("*/SKILL.md")]
        self.assertEqual(len(classified), len(skill_files))
        self.assertEqual(set(classified), {path.parent.name for path in skill_files})
        links = re.compile(r"\[[^]]*\]\(([^)#]+\.md)(?:#[^)]*)?\)")
        for name in roles["category"]:
            allowed = {(skills / name / "SKILL.md").resolve(),
                       (assignments.RESOURCES / "categories" / f"{name}.md").resolve()}
            for path in allowed:
                for target in links.findall(path.read_text()):
                    if "://" not in target:
                        self.assertIn((path.parent / target).resolve(), allowed, str(path))
        for path in (assignments.RESOURCES / "categories").glob("*.md"):
            for target in links.findall(path.read_text()):
                if "://" not in target:
                    self.assertEqual((path.parent / target).resolve(), path.resolve(),
                                     f"{path} loads a composer or another category")

    def test_assessment_consumers_resolve_policy_modules_and_controls_cover_the_registry(self):
        self.gated.stop()  # this test checks the shipped catalog, not the language-gated fixture
        root = assignments.RESOURCES.parent.parent
        consumers = ["review-code/CONTRACTS.md", "review-validate-fix-loop/WORKFLOW.md",
                     "review-triage-loop/WORKFLOW.md", "verify-unresolved-pr-comments/SKILL.md"]
        for name in consumers:
            self.assertIn("ASSESSMENT.md", (root / "skills" / name).read_text())
        for name in ("COMMON", "DOCUMENTATION", "TESTS"):
            self.assertIn(f"assessment/{name}.md", (assignments.RESOURCES / "ASSESSMENT.md").read_text())
            self.assertTrue((assignments.RESOURCES / "assessment" / f"{name}.md").is_file())
        corpus = json.loads((root / "scripts" / "fixtures" / "review_quality.json").read_text())
        self.assertFalse(any(case["split"] == "held-out" for case in corpus["cases"]))
        controls = corpus["category_controls"]
        defaults = json.loads((root / "config" / "defaults.json").read_text())["features"]
        self.assertLessEqual({row["feature"] for row in assignments.catalog()["categories"]},
                             defaults.keys())
        self.assertEqual({row["category"] for row in controls},
                         {row["id"] for row in assignments.catalog()["categories"]})
        self.assertEqual(len(controls), len({row["category"] for row in controls}))
        for row in controls:
            for polarity in ("positive", "negative"):
                self.assertTrue(row[polarity]["files"])
                self.assertTrue(row[polarity]["reference"])
            self.assertTrue(row["positive"]["expected"])
            self.assertEqual(row["negative"]["expected"], [])

    def test_native_test_controls_distinguish_mock_assertions_from_real_regression_protection(self):
        root = assignments.RESOURCES.parent.parent
        corpus = json.loads((root / "scripts/fixtures/review_quality.json").read_text())
        controls = {row["id"]: row for row in corpus["stack_applicability_controls"]}
        runners = [
            ("native-python-tests", "amounts.py",
             [sys.executable, "-B", "-m", "unittest", "-q", "test_amounts"]),
            ("native-node-tests", "amounts.js", ["node", "--test", "amounts.test.js"]),
        ]
        for key, source, command in runners:
            for polarity in ("positive", "negative"):
                with self.subTest(control=key, polarity=polarity):
                    directory = self.home / key / polarity
                    directory.mkdir(parents=True)
                    for name, content in controls[key][polarity]["files"].items():
                        (directory / name).write_text(content)
                    original = subprocess.run(command, cwd=directory, text=True,
                                              capture_output=True, timeout=30)
                    self.assertEqual(original.returncode, 0, original.stdout + original.stderr)
                    path = directory / source
                    content = path.read_text()
                    mutated = content.replace("* 100", "* 10")
                    self.assertNotEqual(content, mutated)
                    path.write_text(mutated)
                    regression = subprocess.run(command, cwd=directory, text=True,
                                                capture_output=True, timeout=30)
                    self.assertEqual(regression.returncode == 0, polarity == "positive",
                                     regression.stdout + regression.stderr)

    def report_assessment(self, attempt):
        return {"attempt": attempt["id"], "worker": "assessment-" + attempt["id"],
                "packet_identity": attempt["packet"]["identity"],
                "result_identity": assignments.digest(attempt["result"]), "coverage": "complete",
                "assessments": [{"key": candidate["key"], "validation": "valid",
                                 "evidence": ["Offline candidate assessment fixture"]}
                                for candidate in attempt["result"]["candidates"]],
                "evidence": ["Offline assessment of complete coverage"]}

    def test_assessment_binding_uses_native_producer_without_rewriting_leaf_evidence(self):
        plan = assignments.prepare(self.request)
        attempt = self.attempt(plan["packets"]["correctness"])
        Path(attempt["packet"]["result_file"]).write_text(json.dumps(attempt["result"]))
        packet = assignments.assessment_packet(
            plan, "report-adjudicator", "assess-correctness",
            str(self.scratch / "assessment.json"), [attempt["packet"]["result_file"]],
            attempt=attempt)
        draft = self.report_assessment(attempt)
        draft["worker"] = attempt["worker"]
        draft["extension"] = {"private_evidence": ["Retain unfamiliar substantive fields"]}
        original = copy.deepcopy(draft)
        bound = review_progress.bind_assessment(packet, attempt, draft, "native-adjudicator")
        self.assertEqual(bound["worker"], "native-adjudicator")
        self.assertEqual(bound["source_assessment"]["reported_worker"], attempt["worker"])
        self.assertEqual(bound["source_assessment"]["result_identity"], assignments.digest(original))
        self.assertEqual(bound["extension"], original["extension"])
        self.assertEqual(bound["assessments"], original["assessments"])
        self.assertEqual(draft, original)
        self.assertTrue(review_progress.checked_assessment(bound, attempt))
        with self.assertRaisesRegex(ValueError, "reused"):
            review_progress.bind_assessment(packet, attempt, draft, attempt["worker"])
        changed = copy.deepcopy(attempt)
        changed["result"]["limitations"].append("Changed after assignment")
        with self.assertRaisesRegex(ValueError, "binding"):
            review_progress.bind_assessment(packet, changed, draft, "native-adjudicator")

    def test_assessment_inputs_preserve_supported_json_encodings(self):
        plan = assignments.prepare(self.request)
        attempt = self.attempt(plan["packets"]["correctness"])
        for encoding in ("utf-16", "utf-32"):
            for kind, value in (("report", attempt["result"]), ("attempt", attempt)):
                with self.subTest(encoding=encoding, kind=kind):
                    path = self.scratch / f"{kind}-{encoding}.json"
                    original = json.dumps(value).encode(encoding)
                    path.write_bytes(original)
                    packet = assignments.assessment_packet(
                        plan, "report-adjudicator", "assess-correctness",
                        str(self.scratch / "assessment.json"), [str(path)], attempt=attempt)
                    self.assertEqual(packet["report_input"]["kind"], kind)
                    self.assertEqual(packet["report_input"]["result_identity"], assignments.digest(attempt["result"]))
                    self.assertEqual(path.read_bytes(), original)

    def test_assessment_binding_cli_preserves_originals_and_unknown_identity(self):
        plan = assignments.prepare(self.request)
        attempt = self.attempt(plan["packets"]["privacy"])
        Path(attempt["packet"]["result_file"]).write_text(json.dumps(attempt["result"]))
        packet = assignments.assessment_packet(
            plan, "report-adjudicator", "assess-privacy", str(self.scratch / "assessment.json"),
            [attempt["packet"]["result_file"]], attempt=attempt)
        draft = {"coverage": "complete", "evidence": ["Assessed original report"], "assessments": []}
        paths = [self.scratch / name for name in ("packet.json", "attempt.json", "assessment.json")]
        for path, value in zip(paths, (packet, attempt, draft)):
            path.write_text(json.dumps(value))
        before = [path.read_bytes() for path in paths]
        result = run_main(assignments, ["bind-assessment", *map(str, paths), "--unknown-worker"], cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        bound = json.loads(result.stdout)
        self.assertIsNone(bound["worker"])
        self.assertEqual(bound["attempt"], attempt["id"])
        self.assertEqual(bound["packet_identity"], attempt["packet"]["identity"])
        self.assertTrue(review_progress.checked_assessment(bound, attempt))
        self.assertEqual([path.read_bytes() for path in paths], before)

    def test_claim_sources_close_before_submission_in_the_original_worker(self):
        import review_work

        for name in (*self.request["files"], "runtime.py", "planning.md"):
            (self.root / name).write_text("source\n")
        packet = assignments.prepare(self.request)["packets"]["correctness"]
        draft = self.attempt(packet)["result"]
        draft["candidates"] = [{"key": "envelope"}]
        draft["coverage"]["rejected_hypotheses"] = [
            {"key": "budget", "reason": "Positive manifest limits were assumed sufficient"}]
        owned_reads = [{"path": name, "start": 1, "end": 1, "evidence": "Actual source read"}
                       for name in self.request["files"]]
        review_work.checkpoint(packet, {"reads": owned_reads})
        with self.assertRaisesRegex(ValueError, "Unaccounted claim sources"):
            review_work.write_report(packet, draft)
        claims = [
            {"key": "envelope", "paths": ["producer.py", "consumer.py", "runtime.py"],
             "status": "open", "reason": "Trace the wrapper that supplies the actual native envelope"},
            {"key": "budget", "paths": ["producer.py", "planning.md"], "status": "open",
             "reason": "Check the planning producer, not only the positive-limit validator"},
        ]
        rejected = draft["coverage"].pop("rejected_hypotheses")
        review_work.checkpoint(packet, {"claim_sources": claims, "rejected_hypotheses": rejected})
        resumed = review_work.status(json.loads(json.dumps(packet)))
        self.assertEqual(set(resumed["pending"]), {"runtime.py", "planning.md"})
        self.assertEqual(resumed["open_claims"], ["envelope", "budget"])
        self.assertEqual(resumed["rejected_hypotheses"], rejected)
        with self.assertRaisesRegex(ValueError, "Unfinished claim sources"):
            review_work.write_report(packet, draft)
        for claim in claims:
            claim["status"] = "complete"
        review_work.checkpoint(packet, {"claim_sources": claims})
        with self.assertRaisesRegex(ValueError, "Missing whole-file reads"):
            review_work.write_report(packet, draft)
        self.assertFalse(Path(packet["result_file"]).exists())
        review_work.checkpoint(packet, {"reads": [
            {"path": name, "start": 1, "end": 1, "evidence": "Read the actual supporting source"}
            for name in ("runtime.py", "planning.md")]})
        report = review_work.write_report(packet, draft)
        self.assertTrue(assignments.check_result(packet, report)["structurally_complete"])
        development_jobs.validate({}, {"role": "reviewer", "packet": packet}, report)
        self.assertEqual(report["candidates"], draft["candidates"])
        self.assertEqual(report["coverage"]["rejected_hypotheses"], rejected)
        self.assertEqual(report["coverage"]["claim_sources"], claims)

    def test_open_claims_remain_partial_and_caller_exclusions_do_not_waive_claim_sources(self):
        import review_work

        for name in self.request["files"]:
            (self.root / name).write_text("source\n")
        packet = assignments.prepare(self.request)["packets"]["performance"]
        draft = self.attempt(packet, outcome="partial")["result"]
        draft["candidates"] = [{"key": "budget"}]
        claim = {"key": "budget", "paths": [], "status": "open",
                 "reason": "The planning producer is not identified yet"}
        review_work.checkpoint(packet, {"claim_sources": [claim], "reads": [
            {"path": name, "start": 1, "end": 1, "evidence": "Actual source read"}
            for name in self.request["files"]]})
        partial = review_work.write_report(packet, draft)
        self.assertEqual(partial["outcome"], "partial")
        self.assertEqual(partial["coverage"]["claim_sources"], [claim])
        development_jobs.validate({}, {"role": "reviewer", "packet": packet}, partial)
        claim.update(paths=["planning.md"], status="complete", reason="Located the documented planning producer")
        review_work.checkpoint(packet, {"callers": ["planning.md"], "claim_sources": [claim],
                                       "caller_exclusions": [{"path": "planning.md",
                                                              "reason": "Mistaken exclusion fixture"}]})
        self.assertIn("planning.md", review_work.status(packet)["unavailable"])
        draft["outcome"] = "complete"
        with self.assertRaisesRegex(ValueError, "Missing whole-file reads: planning.md"):
            review_work.write_report(packet, draft)
        self.assertEqual(json.loads(Path(packet["result_file"]).read_text()), partial)
        (self.root / "planning.md").write_text("actual requirement\n")
        review_work.checkpoint(packet, {"reads": [
            {"path": "planning.md", "start": 1, "end": 1, "evidence": "Actual requirement read"}]})
        self.assertEqual(review_work.write_report(packet, draft)["outcome"], "complete")

    def test_resumed_phases_keep_legacy_claim_and_assessment_contracts(self):
        plan = assignments.prepare(self.request)
        old = copy.deepcopy(plan)
        old["read_contract"] = 1
        old.pop("assessment_contract")
        for category, packet in old["packets"].items():
            old["packets"][category] = assignments.seal({
                key: value for key, value in packet.items() if key not in ("identity", "claim_sources_required")})
        old = assignments.seal({key: value for key, value in old.items() if key != "identity"})
        resumed = assignments.prepare(self.request, old)
        self.assertEqual(resumed["packets"], old["packets"])
        attempt = self.attempt(resumed["packets"]["correctness"])
        attempt["result"]["candidates"] = [{"key": "legacy-evidence"}]
        self.assertTrue(assignments.check_report(resumed, attempt)["structurally_complete"])
        assessment = assignments.assessment_packet(
            resumed, "report-adjudicator", "legacy", str(self.scratch / "legacy.json"),
            [attempt["packet"]["result_file"]])
        self.assertNotIn("assessment_binding", assessment)
        fresh = self.attempt(plan["packets"]["correctness"])
        fresh["result"]["candidates"] = [{"key": "new-evidence"}]
        with self.assertRaisesRegex(ValueError, "Unaccounted claim sources"):
            assignments.check_report(plan, fresh)
        with self.assertRaisesRegex(ValueError, "Supply --attempt"):
            assignments.assessment_packet(
                plan, "report-adjudicator", "new", str(self.scratch / "new.json"),
                [fresh["packet"]["result_file"]])

    def test_claim_source_opt_out_is_frozen_and_keeps_existing_read_requirements(self):
        plan = assignments.prepare(self.request)
        disabled = copy.deepcopy(self.request)
        disabled["review_options"]["configuration"]["claim_sources_enabled"] = False
        with self.assertRaisesRegex(ValueError, "claim-source contract requires a new phase"):
            assignments.prepare(disabled, plan)
        opted_out = assignments.prepare(disabled)
        attempt = self.attempt(opted_out["packets"]["correctness"])
        attempt["result"]["candidates"] = [{"key": "source-supported-claim"}]
        self.assertTrue(assignments.check_report(opted_out, attempt)["structurally_complete"])
        self.assertIsNotNone(attempt["packet"]["progress_file"])
        attempt["result"]["coverage"]["read_log"].pop()
        with self.assertRaisesRegex(ValueError, "Missing whole-file reads"):
            assignments.check_report(opted_out, attempt)

    def test_claim_reclassification_survives_resume_and_retains_reopened_findings(self):
        import review_work

        for name in self.request["files"]:
            (self.root / name).write_text("source\n")
        for boundary in ("checkpoint", "report"):
            with self.subTest(boundary=boundary):
                packet = assignments.prepare(self.request)["packets"]["correctness"]
                candidate = {"key": "reconsidered", "severity": "High",
                             "evidence": "Actual caller confirms the original concern"}
                rejected = {"key": candidate["key"], "reason": "Initial caller trace appeared safe"}
                review_work.checkpoint(packet, {
                    "reads": [{"path": name, "start": 1, "end": 1, "evidence": "Complete source read"}
                              for name in self.request["files"]],
                    "candidates": [candidate],
                    "claim_sources": [{"key": candidate["key"], "paths": self.request["files"],
                                       "status": "complete", "reason": "Traced the actual caller"}],
                })
                draft = self.attempt(packet)["result"]
                if boundary == "checkpoint":
                    review_work.checkpoint(packet, {"rejected_hypotheses": [rejected]})
                    resumed = review_work.status(json.loads(json.dumps(packet)))
                    self.assertEqual(resumed["candidates"], [])
                    self.assertEqual(resumed["rejected_hypotheses"], [rejected])
                else:
                    draft["coverage"]["rejected_hypotheses"] = [rejected]
                report = review_work.write_report(packet, draft)
                self.assertEqual(report["candidates"], [])
                self.assertEqual(report["coverage"]["rejected_hypotheses"], [rejected])

                review_work.checkpoint(packet, {"rejected_hypotheses": [rejected]})
                draft["coverage"].pop("rejected_hypotheses", None)
                if boundary == "checkpoint":
                    review_work.checkpoint(packet, {"candidates": [candidate]})
                else:
                    draft["candidates"] = [candidate]
                report = review_work.write_report(packet, draft)
                self.assertEqual(report["candidates"], [candidate])
                self.assertEqual(report["coverage"].get("rejected_hypotheses", []), [])
                self.assertTrue(assignments.check_result(packet, report)["structurally_complete"])

    def test_claim_reclassification_rejects_ambiguous_updates_without_losing_state(self):
        import review_work

        for name in self.request["files"]:
            (self.root / name).write_text("source\n")
        packet = assignments.prepare(self.request)["packets"]["correctness"]
        review_work.checkpoint(packet, {"notes": ["Retain the original investigation"]})
        before = Path(packet["progress_file"]).read_bytes()
        ambiguous = {"candidates": [{"key": "same-claim"}],
                     "rejected_hypotheses": [{"key": "same-claim", "reason": "Conflicting classification"}]}
        with self.assertRaisesRegex(ValueError, "one classification"):
            review_work.checkpoint(packet, ambiguous)
        self.assertEqual(Path(packet["progress_file"]).read_bytes(), before)
        draft = self.attempt(packet)["result"]
        draft["candidates"] = ambiguous["candidates"]
        draft["coverage"]["rejected_hypotheses"] = ambiguous["rejected_hypotheses"]
        with self.assertRaisesRegex(ValueError, "one classification"):
            review_work.write_report(packet, draft)
        self.assertFalse(Path(packet["result_file"]).exists())

    def adjudication_fixture(self, plan, handoff):
        reports = [self.report_assessment(attempt) for attempt in handoff["attempts"]]
        merge = {
            "worker": "merge-worker", "snapshot": plan["request"]["snapshot"], "plan_identity": plan["identity"],
            "report_identities": [assignments.digest(item) for item in reports],
            "evidence": ["Offline merge fixture"], "outcome": "complete",
        }
        handoff["other_workers"] = [{"role": "adjudicator", "worker": item["worker"]}
                                    for item in [*reports, merge]]
        return {"reports": reports, "merge": merge}

    def test_report_adjudication_starts_before_last_discovery_and_merge_waits(self):
        self.request["review_options"]["configuration"]["incremental_adjudication_enabled"] = True
        plan = assignments.prepare(self.request)
        final = self.handoff(plan)
        completed = self.adjudication_fixture(plan, final)
        partial = copy.deepcopy(final)
        first = partial["attempts"][0]
        for attempt in partial["attempts"][1:]:
            attempt["result"] = None
        state = {"reports": [], "merge": None}
        progress = review_progress.progress(plan, partial, state)
        self.assertEqual(progress["ready"], [first["id"]])
        self.assertFalse(progress["merge_ready"])
        state["reports"].append(self.report_assessment(first))
        self.assertEqual(review_progress.progress(plan, partial, state)["ready"], [])
        self.assertFalse(assignments.check(plan, final)["structurally_complete"])
        state["reports"] = completed["reports"]
        self.assertTrue(review_progress.progress(plan, final, state)["merge_ready"])
        state["merge"] = completed["merge"]
        self.assertTrue(assignments.check(plan, final, state)["structurally_complete"])
        for change in ("identity", "worker", "coverage"):
            broken = copy.deepcopy(state)
            if change == "identity":
                broken["reports"][0]["result_identity"] = "stale"
            elif change == "worker":
                broken["reports"][0]["worker"] = first["worker"]
            else:
                broken["reports"][0]["coverage"] = "incomplete"
                broken["merge"]["report_identities"] = [
                    assignments.digest(item) for item in broken["reports"]]
                self.assertFalse(review_progress.progress(plan, final, broken)["merge_ready"])
            self.assertFalse(assignments.check(plan, final, broken)["structurally_complete"], change)
        revised = copy.deepcopy(final)
        revised["attempts"][0]["result"]["limitations"].append("New evidence")
        self.assertFalse(assignments.check(plan, revised, state)["structurally_complete"])
        recovered = self.adjudication_fixture(plan, revised)
        self.assertTrue(assignments.check(plan, revised, recovered)["structurally_complete"])
        self.assertEqual(recovered["reports"][1:], state["reports"][1:])
        self.assertEqual(set(assignments.check(plan, revised, recovered)["replacement_rounds_used"].values()), {0})

    def continuation_fixture(self):
        import review_coverage

        self.request["review_options"]["configuration"].update(
            incremental_adjudication_enabled=True, report_assembly_enabled=True,
            partial_consolidation_enabled=True, coverage_recovery_enabled=True)
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        parent = next(row for row in handoff["attempts"] if row["packet"]["review_type"] == "integration")
        parent["result"]["outcome"] = "partial"
        parent["result"]["candidates"] = [{"key": "original", "origin": "specialist"}]
        parent["result"]["coverage"]["claim_sources"] = [
            {"key": "original", "paths": [], "status": "open", "reason": "Consumer still needs tracing"}]
        parent["result"]["coverage"]["rejected_hypotheses"] = [
            {"key": "rejected", "reason": "The suspected caller mismatch was refuted"}]
        assessment = self.report_assessment(parent)
        assessment.update(coverage="incomplete", coverage_gaps=[
            {"id": "trace", "description": "Finish the original producer/consumer trace",
             "files": ["producer.py", "consumer.py"]}])
        supplement = self.attempt(review_coverage.packet(
            plan, parent, assessment, "integration-coverage", str(self.scratch / "coverage.json"),
            same_reviewer=True))
        supplement["worker"] = supplement["result"]["worker"] = parent["worker"]
        supplement["result"]["coverage"].update(
            resolved_gaps=["trace"], read_log=copy.deepcopy(parent["result"]["coverage"]["read_log"]),
            parent_completion={
                "claim_sources": [{"key": key, "paths": ["producer.py", "consumer.py"],
                                   "status": "complete", "reason": "Traced the original claim's endpoints"}
                                  for key in ("original", "rejected")],
                "boundary_coverage": "Completed the original boundary inventory",
                "boundary_traces": [{"boundary": "original delivery", "producer": "producer.py",
                                     "consumer": "consumer.py", "via": [],
                                     "candidate_keys": ["original", "rejected"],
                                     "evidence": "Followed the value from producer through consumer"}],
            })
        return plan, handoff, parent, assessment, supplement

    def test_continuation_closes_original_claims_and_boundaries_without_repeating_findings(self):
        plan, handoff, parent, assessment, supplement = self.continuation_fixture()
        original = copy.deepcopy(parent)
        invalid_parent = copy.deepcopy(parent)
        invalid_parent["result"]["coverage"]["parent_completion"] = {"boundary_coverage": "Not a continuation"}
        with self.assertRaisesRegex(ValueError, "only to a same-reviewer"):
            assignments.check_report(plan, invalid_parent)
        for defect in (None, "claim_sources", "boundary_traces", "read_log", "unrelated-claim", "open-claim",
                       "unread-parent-source", "unrelated-boundary-claim"):
            with self.subTest(defect=defect):
                continuation = copy.deepcopy(supplement)
                coverage = continuation["result"]["coverage"]
                if defect in ("claim_sources", "boundary_traces"):
                    del coverage["parent_completion"][defect]
                elif defect == "read_log":
                    coverage["read_log"].pop()
                elif defect == "unrelated-claim":
                    coverage["parent_completion"]["claim_sources"][0]["key"] = "not-original"
                elif defect == "open-claim":
                    coverage["parent_completion"]["claim_sources"][0]["status"] = "open"
                elif defect == "unread-parent-source":
                    coverage["parent_completion"]["claim_sources"][0]["paths"].append("unread.py")
                elif defect == "unrelated-boundary-claim":
                    coverage["parent_completion"]["boundary_traces"][0]["candidate_keys"].append("unknown")
                current = copy.deepcopy(handoff)
                current["attempts"].append(continuation)
                current["active"]["integration"].append(continuation["id"])
                reports = [assessment if row["id"] == parent["id"] else self.report_assessment(row)
                           for row in current["attempts"]]
                current["other_workers"] = [{"role": "adjudicator", "worker": row["worker"]}
                                            for row in reports]
                progress = review_progress.progress(plan, current, {"reports": reports, "merge": None})
                self.assertEqual(progress["coverage_complete"], defect is None, progress)
                if defect != "read_log":
                    # A supplement failing its own read check is rejected by dispatch before progress sees it.
                    # Insufficient combined evidence must stay a visible gap, never block the merge.
                    self.assertEqual(progress["errors"], [], progress)
                    self.assertTrue(progress["merge_ready"], progress)
                    self.assertEqual(parent["id"] in progress["incomplete_attempts"], defect is not None, progress)
                    self.assertEqual(any("did not complete original coverage" in row
                                         for row in progress["limitations"]), defect is not None, progress)
                    self.assertEqual(bool(progress["coverage_shortfalls"].get(parent["id"])),
                                     defect is not None, progress)
                    if defect == "unread-parent-source":
                        gap = review_assembly.prepare(plan, current, reports)["coverage"]["gaps"][0]
                        self.assertEqual(gap["attempt"], parent["id"])
                        self.assertTrue(any("unread.py" in row for row in gap["evidence"]), gap)
                self.assertEqual(parent, original)
                self.assertEqual(continuation["result"]["candidates"], [])

    def test_parent_boundary_shape_can_be_corrected_before_native_submission_finishes(self):
        import review_correction

        _, _, parent, _, supplement = self.continuation_fixture()
        packet, report = supplement["packet"], supplement["result"]
        packet_file = self.scratch / "coverage-packet.json"
        packet_file.write_text(json.dumps(packet))
        job = {"role": "category-reviewer", "session": parent["worker"],
               "assignment": packet["assignment"], "result_file": packet["result_file"],
               "report_correction": {
                   "packet": str(packet_file), "packet_identity": packet["identity"],
                   "json_recovery": True, "format_recovery": True, "coverage_recovery": True, "limit": 2}}
        trace = report["coverage"]["parent_completion"]["boundary_traces"][0]
        invalid = [None, {}, *({**trace, field: value} for field, value in (
            ("boundary", ""), ("producer", None), ("consumer", 42), ("via", [""]),
            ("candidate_keys", [""]), ("evidence", "")))]
        for index, entry in enumerate(invalid):
            with self.subTest(entry=entry):
                directory = self.scratch / f"correction-{index}"
                directory.mkdir()
                correction = review_correction.Correction(directory, job)
                draft = copy.deepcopy(report)
                draft["coverage"]["parent_completion"]["boundary_traces"] = [entry]
                Path(packet["result_file"]).write_text(json.dumps(draft))
                checked = correction.submission()
                self.assertEqual(checked["status"], "invalid")
                prompt = correction.followup(checked)
                self.assertIn("Continue this same assignment", prompt)
                self.assertIn(packet["result_file"], prompt)
                Path(packet["result_file"]).write_text(json.dumps(report))
                checked = correction.submission()
                self.assertEqual(checked["status"], "valid", checked)
                self.assertIsNone(correction.followup(checked))
                self.assertEqual(json.loads((directory / "submission-0.original").read_bytes()), draft)

    def test_parent_bound_supplement_and_sibling_startup_retry_preserve_rounds_and_merge(self):
        import review_coverage

        self.request["review_options"]["configuration"].update(
            incremental_adjudication_enabled=True, report_assembly_enabled=True,
            partial_consolidation_enabled=True, coverage_recovery_enabled=True)
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        others = [row for row in handoff["attempts"] if row["packet"]["review_type"] != "security"]
        parent = self.attempt(self.packet(plan, "security-a", ["producer.py"]))
        failed = self.attempt(self.packet(plan, "security-b", ["consumer.py"]))
        self.startup_failure(failed)
        retry = self.attempt(self.packet(plan, "security-b-retry", ["consumer.py"]), number=1)
        assessment = self.report_assessment(parent)
        assessment.update(coverage="incomplete", coverage_gaps=[
            {"id": "producer", "description": "Trace the producer's boundary.", "files": ["producer.py"]}])
        supplement = self.attempt(review_coverage.packet(
            plan, parent, assessment, "security-a-coverage", str(self.scratch / "coverage.json"),
            same_reviewer=True))
        supplement["worker"] = parent["worker"]
        supplement["result"]["worker"] = parent["worker"]
        supplement["result"]["coverage"].update(
            resolved_gaps=["producer"], read_log=copy.deepcopy(parent["result"]["coverage"]["read_log"]))
        handoff["active"]["security"] = [parent["id"], retry["id"], supplement["id"]]
        reports = [self.report_assessment(row) for row in [*others, retry, supplement]] + [assessment]
        handoff["other_workers"] = [{"role": "adjudicator", "worker": row["worker"]} for row in reports]
        handoff["other_workers"].append({"role": "adjudicator", "worker": "merge-worker"})
        for last in ([retry, supplement], [supplement, retry]):
            with self.subTest(order=[row["id"] for row in last]):
                handoff["attempts"] = [*others, parent, failed, *last]
                state = {"reports": reports, "merge": None}
                progress = review_progress.progress(plan, handoff, state)
                self.assertTrue(progress["merge_ready"], progress)
                self.assertTrue(progress["coverage_complete"], progress)
                manifest = review_assembly.prepare(plan, handoff, reports)
                judgment = {"schema": 1, "input_identity": manifest["identity"], "worker": "merge-worker",
                            "outcome": "complete", "summary": "All retained source work reconciled",
                            "evidence": ["Offline assessment and merge"], "decisions": []}
                state["merge"] = review_assembly.assemble(manifest, judgment)["merge"]
                checked = assignments.check(plan, handoff, state)
                self.assertTrue(checked["structurally_complete"], checked)
                self.assertEqual(checked["replacement_rounds_used"]["security"], 1)
                duplicate = self.attempt(review_coverage.packet(
                    plan, parent, assessment, "second-coverage", str(self.scratch / "second-coverage.json")))
                changed = copy.deepcopy(handoff)
                changed["attempts"].append(duplicate)
                self.assertFalse(assignments.check(plan, changed, state)["structurally_complete"])
        self.assertIsNone(failed["result"])
        self.assertEqual(assessment["coverage"], "incomplete")

    def test_contaminated_replacement_keeps_full_scope_findings_and_independent_assessment(self):
        import review_coverage

        self.request["review_options"]["configuration"].update(
            incremental_adjudication_enabled=True, report_assembly_enabled=True,
            partial_consolidation_enabled=True, coverage_recovery_enabled=True,
            contaminated_category_recovery_enabled=True)
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        parent = handoff["attempts"][0]
        parent["result"].update(outcome="partial", candidates=[{"key": "retained-finding"}])
        self.claim_sources_fixture(parent["result"])
        parent["result"]["coverage"].update(
            isolation="contaminated", context_conflicts=["Applied another category's standards"])
        reports = [self.report_assessment(item) for item in handoff["attempts"]]
        reports[0].update(coverage="incomplete", contamination_confirmed={
            "sources": ["Original context conflict"], "evidence": ["Adopted conflicting standards"]})
        original = copy.deepcopy(parent)
        packet = review_coverage.replacement_packet(
            plan, parent, reports[0], "replacement", str(self.scratch / "replacement.json"))
        self.assertEqual(packet["scope_files"], plan["request"]["files"])
        replacement = self.attempt(packet, number=1)
        replacement["result"]["candidates"] = [{"key": "new-finding"}]
        self.claim_sources_fixture(replacement["result"])
        handoff["attempts"].append(replacement)
        handoff["active"][packet["review_type"]].append(replacement["id"])
        reports.append(self.report_assessment(replacement))
        handoff["other_workers"] = [{"role": "adjudicator", "worker": row["worker"]} for row in reports]
        state = {"reports": reports, "merge": None}
        status = review_progress.progress(plan, handoff, state)
        self.assertTrue(status["coverage_complete"], status)
        self.assertTrue(status["merge_ready"], status)
        self.assertEqual(status["coverage_resolutions"][0]["kind"], "category-replacement")
        manifest = review_assembly.prepare(plan, handoff, reports)
        self.assertEqual({tuple(row["ref"].values()) for row in manifest["records"]},
                         {(parent["id"], "retained-finding"), (replacement["id"], "new-finding")})
        self.assertEqual(parent, original)
        self.assertIsNone(review_coverage.descriptor(plan, parent, reports[0]))
        for defect in ("missing-assessment", "stale-assessment", "pending", "reused-worker", "changed-snapshot"):
            with self.subTest(defect=defect):
                changed, assessment = copy.deepcopy(handoff), copy.deepcopy(state)
                if defect == "missing-assessment":
                    assessment["reports"].pop()
                elif defect == "stale-assessment":
                    assessment["reports"][-1]["result_identity"] = "stale"
                elif defect == "pending":
                    assessment["reports"][-1]["assessments"][0]["validation"] = "pending"
                elif defect == "reused-worker":
                    changed["attempts"][-1]["worker"] = parent["worker"]
                else:
                    changed["attempts"][-1]["packet"]["snapshot"] = "changed"
                self.assertFalse(assignments.check(plan, changed, assessment)["structurally_complete"])
        with self.assertRaisesRegex(ValueError, "original frozen packet"):
            review_coverage.replacement_packet(
                plan, replacement, reports[-1], "recursive", str(self.scratch / "recursive.json"))
        duplicate = self.attempt(review_coverage.replacement_packet(
            plan, parent, reports[0], "second", str(self.scratch / "second.json")), number=1)
        handoff["attempts"].append(duplicate)
        checked = assignments.check(plan, handoff, state)
        self.assertIn("Only one contaminated-category replacement", " ".join(checked["errors"]))
        self.assertEqual(checked["replacement_rounds_used"][packet["review_type"]], 1)

    def test_contaminated_replacement_requires_confirmation_capacity_and_enabled_frozen_contract(self):
        import review_coverage

        options = self.request["review_options"]["configuration"]
        options.update(incremental_adjudication_enabled=True, report_assembly_enabled=True,
                       partial_consolidation_enabled=True, coverage_recovery_enabled=True,
                       contaminated_category_recovery_enabled=True)
        for defect in ("opt-out", "legacy", "no-rounds", "ambient-only", "unconfirmed", "stale"):
            with self.subTest(defect=defect):
                request = copy.deepcopy(self.request)
                if defect == "opt-out":
                    request["review_options"]["configuration"]["contaminated_category_recovery_enabled"] = False
                elif defect == "legacy":
                    request["review_options"]["configuration"].pop("contaminated_category_recovery_enabled")
                elif defect == "no-rounds":
                    request["replacement_rounds"] = 0
                plan = assignments.prepare(request)
                parent = self.attempt(plan["packets"]["security"], outcome="partial")
                parent["result"]["coverage"].update(
                    isolation="contaminated", context_conflicts=["Adopted a sibling purpose"])
                report = self.report_assessment(parent)
                report.update(coverage="incomplete", contamination_confirmed={
                    "sources": ["Conflicting standards"], "evidence": ["Adopted sibling rules"]})
                if defect == "ambient-only":
                    parent["result"]["coverage"]["context_conflicts"] = []
                    report["result_identity"] = assignments.digest(parent["result"])
                elif defect == "unconfirmed":
                    report.pop("contamination_confirmed")
                elif defect == "stale":
                    report["result_identity"] = "old"
                with self.assertRaises(ValueError):
                    review_coverage.replacement_packet(
                        plan, parent, report, "replacement", str(self.scratch / "replacement.json"))

    def test_incremental_validation_rejects_missing_candidates_and_reused_contexts(self):
        self.request["review_options"]["configuration"]["incremental_adjudication_enabled"] = True
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        handoff["attempts"][0]["result"]["candidates"] = [{"key": "must-assess"}]
        self.claim_sources_fixture(handoff["attempts"][0]["result"])
        state = self.adjudication_fixture(plan, handoff)
        self.assertTrue(assignments.check(plan, handoff, state)["structurally_complete"])
        for defect in ("omitted", "extra", "pending", "coverage", "merge-reuse", "unregistered", "evidence-changed"):
            with self.subTest(defect=defect):
                broken = copy.deepcopy(state)
                first = broken["reports"][0]
                if defect == "omitted":
                    first["assessments"] = []
                elif defect == "extra":
                    first["assessments"][0]["key"] = "not-discovered"
                elif defect == "pending":
                    first["assessments"][0]["validation"] = "pending"
                elif defect == "coverage":
                    first["coverage"] = "incomplete"
                elif defect == "merge-reuse":
                    broken["merge"]["worker"] = first["worker"]
                elif defect == "unregistered":
                    first["worker"] = "not-in-observed-workers"
                else:
                    first["evidence"].append("Changed assessment needs a new merge")
                if defect != "evidence-changed":
                    broken["merge"]["report_identities"] = [
                        assignments.digest(item) for item in broken["reports"]]
                progress = review_progress.progress(plan, handoff, broken)
                if defect in ("omitted", "extra"):
                    self.assertIn("Assessment omits or adds candidate keys", progress["errors"])
                elif defect in ("pending", "coverage"):
                    self.assertFalse(progress["merge_ready"])
                self.assertFalse(assignments.check(plan, handoff, broken)["structurally_complete"])
        malformed = copy.deepcopy(handoff)
        malformed["attempts"][0]["result"]["coverage"]["read_log"].pop()
        progress = review_progress.progress(plan, malformed, {"reports": [], "merge": None})
        self.assertNotIn(malformed["attempts"][0]["id"], progress["ready"])
        self.assertEqual(len(progress["ready"]), len(malformed["attempts"]) - 1)
        self.assertFalse(progress["merge_ready"])
        self.assertIn("Missing whole-file reads", json.dumps(progress["errors"]))

    def test_coordinator_cannot_supply_adjudicator_provenance_and_recovery_keeps_reviewers(self):
        self.request["review_options"]["configuration"]["incremental_adjudication_enabled"] = True
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        adjudication = self.adjudication_fixture(plan, handoff)
        original = copy.deepcopy(handoff["attempts"])
        for worker in handoff["other_workers"]:
            worker["role"] = "coordinator"
        rejected = assignments.check(plan, handoff, adjudication)
        self.assertFalse(rejected["structurally_complete"])
        self.assertIn("separately completed adjudicator", json.dumps(rejected["errors"]))
        for worker in handoff["other_workers"]:
            worker["role"] = "adjudicator"
        self.assertTrue(assignments.check(plan, handoff, adjudication)["structurally_complete"])
        self.assertEqual(handoff["attempts"], original)

    def test_incremental_development_acceptance_keeps_original_reports_and_assessment_evidence(self):
        self.request["review_options"]["configuration"]["incremental_adjudication_enabled"] = True
        assignment, state, data, plan, handoff = self.development_report_fixture("finish")
        evidence = self.adjudication_fixture(plan, handoff)
        Path(data["handoff"]).write_text(json.dumps(handoff))
        data["adjudication"] = str(Path(data["plan"]).with_name("adjudication.json"))
        Path(data["adjudication"]).write_text(json.dumps(evidence))
        report = {key: self.request[key] for key in ("base", "snapshot")}
        with patch.object(development_run.review_acceptance, "review_files", return_value=self.request["files"]):
            accepted = development_run.review_coverage(state, assignment, report, data)
            self.assertEqual(accepted["adjudication_evidence"]["records"], evidence)
            self.assertEqual(accepted["adjudication_evidence"]["identity"], assignments.digest(evidence))
            self.assertTrue(accepted["report_repairs"])
            original = copy.deepcopy(evidence)
            evidence["reports"][0]["result_identity"] = "not-the-collected-report"
            Path(data["adjudication"]).write_text(json.dumps(evidence))
            with self.assertRaisesRegex(ValueError, "incomplete"):
                development_run.review_coverage(state, assignment, report, data)
            self.assertEqual(accepted["adjudication_evidence"]["records"], original)

    def assembly_fixture(self, *, partial=False):
        self.request["review_options"]["configuration"].update(
            incremental_adjudication_enabled=True, report_assembly_enabled=True,
            partial_consolidation_enabled=partial)
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        for attempt in handoff["attempts"][:3]:
            attempt["result"]["candidates"] = [{"key": attempt["id"], "origin": "specialist"}]
            self.claim_sources_fixture(attempt["result"])
        state = self.adjudication_fixture(plan, handoff)
        state["merge"] = None
        for report in state["reports"]:
            for item in report["assessments"]:
                item.update(
                    validator=report["worker"], disposition="open", severity="Medium",
                    reachability="Normal caller", confidence="High", priority="Fix before release",
                    report_action="Act", reason="Verified against source", material=True,
                    title="Preserve the caller contract", summary="The producer omits a required value.",
                    next_step="Return the required value.", basis="inferred", priority_level="P2",
                    introduced=True, done_when="Exercise the normal caller.", locations=["producer.py:1"],
                    sensitive=False, public=None, related_keys=[],
                    sources=[{"attempt": report["attempt"], "key": item["key"]}],
                    extra_evidence={"native": ["Preserve this unrecognized extension"]})
        manifest = review_assembly.prepare(plan, handoff, state["reports"])
        judgment = {"schema": 1, "input_identity": manifest["identity"], "worker": "merge-worker",
                    "outcome": "complete", "summary": "Offline final judgment, not a native review",
                    "evidence": ["Checked all source assessments"],
                    "decisions": [{"record": row["ref"], "reason": "Assessment stands"}
                                  for row in manifest["records"]]}
        return plan, handoff, state, manifest, judgment

    def test_incomplete_coverage_consolidates_without_acceptance_posting_or_rediscovery(self):
        plan, handoff, state, _, judgment = self.assembly_fixture(partial=True)
        original = copy.deepcopy(handoff["attempts"])
        report = state["reports"][0]
        report.update(coverage="incomplete", evidence=["Missing supporting caller native.py"])
        progress = review_progress.progress(plan, handoff, state)
        self.assertTrue(progress["merge_ready"], progress)
        self.assertFalse(progress["coverage_complete"])
        posting = {"base": plan["request"]["base"], "reviewed_commit": "c" * 40,
                   "merge_base": "b" * 40, "prior_threads": []}
        manifest = review_assembly.prepare(plan, handoff, state["reports"], posting=posting)
        self.assertEqual(manifest["coverage"]["incomplete_attempts"], [report["attempt"]])
        judgment["input_identity"] = manifest["identity"]
        output = review_assembly.assemble(manifest, judgment)
        self.assertEqual(output["outcome"], "incomplete")
        state["merge"] = output["merge"]
        checked = assignments.check(plan, handoff, state)
        self.assertFalse(checked["structurally_complete"])
        self.assertTrue(checked["adjudication"]["consolidated"])
        self.assertIn("coverage remains incomplete", " ".join(checked["errors"]))
        output["attempts"] = handoff["attempts"]
        rendered = review_assembly.render(output)
        self.assertIn("Review outcome: incomplete", rendered)
        self.assertIn("Missing supporting caller native.py", rendered)
        self.assertIn("The producer omits a required value.", rendered)
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            review_assembly.post_input(output, {})
        self.assertEqual(handoff["attempts"], original)
        for name, value in (("plan", plan), ("handoff", handoff), ("adjudication", state),
                            ("judgment", judgment), ("posting", posting)):
            (self.scratch / f"{name}.json").write_text(json.dumps(value))
        args = [str(self.scratch / f"{name}.json") for name in ("plan", "handoff", "adjudication")]
        posting_args = ["--posting", str(self.scratch / "posting.json")]
        prepared = run_main(review_assembly, ["prepare", *args, *posting_args], cwd=self.root)
        self.assertEqual(prepared.returncode, 0, prepared.stderr)
        assembled = run_main(review_assembly, ["assemble", *args, str(self.scratch / "judgment.json"), *posting_args],
                             cwd=self.root)
        self.assertEqual(assembled.returncode, 0, assembled.stderr)
        final = json.loads(assembled.stdout)
        self.assertEqual(final["outcome"], "incomplete")
        self.assertEqual(final["attempts"], original)
        self.assertTrue(final["ids"])
        complete_check = run_main(assignments, [
            "check", args[0], args[1], "--adjudication", args[2]], cwd=self.root)
        self.assertEqual(complete_check.returncode, 1)
        self.assertTrue(json.loads(complete_check.stdout)["adjudication"]["consolidated"])
        state["merge"]["outcome"] = "complete"
        self.assertFalse(review_progress.progress(plan, handoff, state)["consolidated"])
        state["merge"] = None
        report["assessments"][0]["validation"] = "pending"
        self.assertFalse(review_progress.progress(plan, handoff, state)["merge_ready"])
        with self.assertRaisesRegex(ValueError, "assessments"):
            review_assembly.prepare(plan, handoff, state["reports"])

    def test_incomplete_final_judgment_does_not_claim_missing_original_coverage(self):
        plan, handoff, state, manifest, judgment = self.assembly_fixture(partial=True)
        judgment["outcome"] = "incomplete"
        judgment["decisions"][0]["changes"] = {
            "validation": "pending", "report_action": "None", "reason": "New conflicting claim evidence"}
        state["merge"] = review_assembly.assemble(manifest, judgment)["merge"]
        checked = assignments.check(plan, handoff, state)
        self.assertFalse(checked["structurally_complete"])
        self.assertTrue(checked["adjudication"]["consolidated"])
        self.assertTrue(checked["adjudication"]["coverage_complete"])
        self.assertIn("claim-validation gaps", " ".join(checked["errors"]))
        self.assertNotIn("coverage remains incomplete", " ".join(checked["errors"]))

    def test_incomplete_judgment_retains_findings_without_requiring_publication_fields(self):
        plan, handoff, state, _, judgment = self.assembly_fixture(partial=True)
        manifest = review_assembly.prepare(plan, handoff, state["reports"], posting={"base": "fixture"})
        judgment.update(input_identity=manifest["identity"], outcome="incomplete")
        value = review_assembly.consolidate(plan, handoff, state, judgment, posting=manifest["posting"])
        self.assertEqual(value["outcome"], "incomplete")
        self.assertTrue(value["ids"])
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            review_assembly.post_input(value, {})

    def test_partial_consolidation_opt_out_is_frozen_and_preserves_complete_reviews(self):
        plan, handoff, state, manifest, judgment = self.assembly_fixture(partial=True)
        state["merge"] = review_assembly.assemble(manifest, judgment)["merge"]
        self.assertTrue(assignments.check(plan, handoff, state)["structurally_complete"])
        changed = copy.deepcopy(self.request)
        changed["review_options"]["configuration"]["partial_consolidation_enabled"] = False
        with self.assertRaisesRegex(ValueError, "requires a new phase"):
            assignments.prepare(changed, plan)
        plan, handoff, state, _, _ = self.assembly_fixture()
        state["reports"][0]["coverage"] = "incomplete"
        self.assertFalse(review_progress.progress(plan, handoff, state)["merge_ready"])
        with self.assertRaisesRegex(ValueError, "unfinished"):
            review_assembly.prepare(plan, handoff, state["reports"])

    def test_assembly_preserves_observed_location_variants_and_ranges(self):
        plan, handoff, state, _, judgment = self.assembly_fixture()
        item = next(report["assessments"][0] for report in state["reports"] if report["assessments"])
        for location in (
            {"file": "producer.py", "start": 4, "end": 8},
            {"file": "producer.py", "start_line": 4, "end_line": 8},
            {"path": "producer.py", "start": 4, "end": 8},
            {"path": "producer.py", "line": 4, "end_line": 8},
            "producer.py:4-8",
        ):
            with self.subTest(location=location):
                item["locations"] = [location]
                manifest = review_assembly.prepare(plan, handoff, state["reports"])
                judgment["input_identity"] = manifest["identity"]
                output = review_assembly.assemble(manifest, judgment)
                output["attempts"] = handoff["attempts"]
                rendered = review_assembly.render(output)
                self.assertIn("| producer.py:4-8 |", rendered)
                self.assertIn("- Locations: producer.py:4-8", rendered)
                self.assertNotIn("unknown", rendered)
                self.assertEqual(item["locations"], [location])

    def test_assembly_requires_repair_for_missing_or_conflicting_location_evidence(self):
        plan, handoff, state, _, judgment = self.assembly_fixture()
        item = next(report["assessments"][0] for report in state["reports"] if report["assessments"])
        for location in (
            {"start": 4},
            {"path": "", "start": 4},
            {"path": "one.py", "file": "other.py"},
            {"path": "one.py", "start": 4, "end": 2},
            {"path": "one.py", "start": True},
            {"path": "one.py", "start": 4, "start_line": 5},
        ):
            with self.subTest(location=location), self.assertRaisesRegex(ValueError, "location"):
                item["locations"] = [location]
                manifest = review_assembly.prepare(plan, handoff, state["reports"])
                judgment["input_identity"] = manifest["identity"]
                review_assembly.assemble(manifest, judgment)
        item["locations"] = [{"path": "one.py", "start_line": 4, "end_line": 8}]
        manifest = review_assembly.prepare(plan, handoff, state["reports"])
        judgment["input_identity"] = manifest["identity"]
        self.assertEqual(review_assembly.assemble(manifest, judgment)["outcome"], "complete")

    def test_assembly_copies_records_and_applies_only_explicit_judgments(self):
        plan, handoff, state, manifest, judgment = self.assembly_fixture()
        originals = copy.deepcopy((handoff, state, manifest, judgment))
        first, second, third = judgment["decisions"]
        second["changes"] = {"severity": "High", "priority_level": "P1",
                             "reason": "Normal callers lose required data"}
        first["related"] = [third["record"]]
        output = review_assembly.assemble(manifest, judgment)
        self.assertEqual(output["assessments"][2], manifest["records"][2]["assessment"])
        expected = {**manifest["records"][1]["assessment"], **second["changes"]}
        self.assertEqual(output["assessments"][1], expected)
        self.assertEqual(output["assessments"][0]["related_keys"], [third["record"]["key"]])
        self.assertEqual((handoff, state, manifest), originals[:3])
        state["merge"] = output["merge"]
        self.assertTrue(assignments.check(plan, handoff, state)["structurally_complete"])
        state["merge"]["assembly"]["assessments"][1]["summary"] = "Unjudged rewrite"
        self.assertFalse(assignments.check(plan, handoff, state)["structurally_complete"])
        state["merge"] = review_assembly.assemble(manifest, judgment)["merge"]
        self.assertTrue(assignments.check(plan, handoff, state)["structurally_complete"])
        changed = copy.deepcopy(state)
        changed["reports"][0]["evidence"].append("Later evidence")
        self.assertFalse(assignments.check(plan, handoff, changed)["structurally_complete"])

    def test_assembly_duplicates_retain_originals_and_provenance_without_rewriting_evidence(self):
        plan, handoff, state, manifest, judgment = self.assembly_fixture()
        first, second, third = judgment["decisions"]
        second["duplicate_of"] = first["record"]
        first["changes"] = {"key": "canonical-contract"}
        third["related"] = [second["record"]]
        before = copy.deepcopy(manifest)
        output = review_assembly.assemble(manifest, judgment)
        canonical, duplicate, related = output["assessments"]
        self.assertEqual(canonical["sources"], [first["record"], second["record"]])
        self.assertEqual(canonical["evidence"], manifest["records"][0]["assessment"]["evidence"])
        self.assertEqual(duplicate["duplicate_of"], "canonical-contract")
        self.assertEqual(duplicate["report_action"], "None")
        self.assertEqual(related["related_keys"], ["canonical-contract"])
        self.assertEqual(manifest, before)
        numbered = review_findings.assign(handoff["attempts"], output["assessments"])
        self.assertEqual(len(numbered["findings"]), 2)
        reversed_input = review_assembly.prepare(plan, handoff, list(reversed(state["reports"])))
        self.assertEqual(reversed_input, manifest)
        judgment["decisions"].reverse()
        reordered = review_assembly.assemble(manifest, judgment)
        self.assertEqual(reordered["assessments"], output["assessments"])
        self.assertEqual(reordered["merge"]["assembly"]["judgment"], judgment)

    def test_assembly_rejects_omissions_stale_decisions_and_invented_relationships(self):
        _, _, _, manifest, judgment = self.assembly_fixture()
        cases = {
            "omission": lambda value: value["decisions"].pop(),
            "repeated": lambda value: value["decisions"].append(copy.deepcopy(value["decisions"][0])),
            "stale": lambda value: value.update(input_identity="stale"),
            "unknown": lambda value: value["decisions"][0]["record"].update(key="invented"),
            "self": lambda value: value["decisions"][0].update(duplicate_of=value["decisions"][0]["record"]),
            "provenance": lambda value: value["decisions"][0].update(changes={"sources": []}),
            "unexplained": lambda value: value["decisions"][0].update(changes={"severity": "High"}),
            "invalid": lambda value: value["decisions"][0].update(
                changes={"severity": "Extreme", "reason": "Not a supported judgment"}),
            "immaterial-action": lambda value: value["decisions"][0].update(
                changes={"material": False, "reason": "Only stylistic"}),
            "missing-posting": lambda value: value["decisions"][0].update(changes={"title": ""}),
            "related-rejection": lambda value: (
                value["decisions"][0].update(related=[value["decisions"][1]["record"]]),
                value["decisions"][1].update(changes={"validation": "invalid", "report_action": "None",
                                                    "reason": "Refuted against the caller contract"})),
        }
        for name, mutate in cases.items():
            with self.subTest(defect=name):
                broken = copy.deepcopy(judgment)
                mutate(broken)
                with self.assertRaises(ValueError):
                    review_assembly.assemble(manifest, broken)
        cycle = copy.deepcopy(judgment)
        cycle["decisions"][0]["duplicate_of"] = cycle["decisions"][1]["record"]
        cycle["decisions"][1]["duplicate_of"] = cycle["decisions"][0]["record"]
        with self.assertRaisesRegex(ValueError, "chain or cycle"):
            review_assembly.assemble(manifest, cycle)
        pending = copy.deepcopy(judgment)
        pending["decisions"][0]["changes"] = {
            "validation": "pending", "report_action": "None", "reason": "Needs independent evidence"}
        with self.assertRaisesRegex(ValueError, "Pending"):
            review_assembly.assemble(manifest, pending)
        pending["outcome"] = "incomplete"
        self.assertEqual(review_assembly.assemble(manifest, pending)["outcome"], "incomplete")

    def test_assembly_cli_renders_and_builds_post_input_without_model_rewrites(self):
        plan, handoff, state, manifest, judgment = self.assembly_fixture()
        context = {"base": plan["request"]["base"], "merge_base": "b" * 40,
                   "reviewed_commit": "c" * 40, "prior_threads": []}
        for name, value in (("plan", plan), ("handoff", handoff), ("adjudication", state),
                            ("judgment", judgment), ("context", context)):
            (self.scratch / (name + ".json")).write_text(json.dumps(value))
        args = [str(self.scratch / (name + ".json")) for name in ("plan", "handoff", "adjudication")]
        prepared = run_main(review_assembly, ["prepare", *args], cwd=self.root)
        self.assertEqual(prepared.returncode, 0, prepared.stderr)
        self.assertEqual(json.loads(prepared.stdout), manifest)
        assembled = run_main(review_assembly, ["assemble", *args, str(self.scratch / "judgment.json")],
                             cwd=self.root)
        self.assertEqual(assembled.returncode, 0, assembled.stderr)
        path = self.scratch / "assembled.json"
        path.write_text(assembled.stdout)
        malformed = self.scratch / "malformed-handback.json"
        for document in ([], {"merge": None}, {"merge": {"assembly": {}}}):
            malformed.write_text(json.dumps(document))
            rejected = run_main(review_assembly, ["report", str(malformed)], cwd=self.root)
            self.assertEqual(rejected.returncode, 2)
            self.assertEqual(rejected.stdout, "")
            self.assertIn("Retain originals", rejected.stderr)
        rendered = run_main(review_assembly, ["report", str(path)], cwd=self.root)
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        self.assertIn("The producer omits a required value.", rendered.stdout)
        self.assertIn("Reportable: 3", rendered.stdout)
        self.assertIn("No additional assessed unresolved material findings", rendered.stdout)
        self.assertEqual(json.loads(assembled.stdout)["attempts"], handoff["attempts"])
        extracted = run_main(review_assembly, ["adjudication", str(path)], cwd=self.root)
        self.assertEqual(extracted.returncode, 0, extracted.stderr)
        retained = json.loads(extracted.stdout)
        self.assertEqual(retained["reports"], state["reports"])
        self.assertTrue(assignments.check(plan, handoff, retained)["structurally_complete"])
        self.assertEqual(json.loads(assembled.stdout)["request"], plan["request"])
        original_decisions = copy.deepcopy(judgment)
        judgment["decisions"].pop()
        (self.scratch / "judgment.json").write_text(json.dumps(judgment))
        rejected = run_main(review_assembly, ["assemble", *args, str(self.scratch / "judgment.json")],
                            cwd=self.root)
        self.assertEqual(rejected.returncode, 2)
        self.assertEqual(rejected.stdout, "")
        self.assertIn("correct only affected decisions", rejected.stderr)
        judgment = original_decisions
        (self.scratch / "judgment.json").write_text(json.dumps(judgment))
        recovered = run_main(review_assembly, ["assemble", *args, str(self.scratch / "judgment.json")],
                             cwd=self.root)
        self.assertEqual(recovered.returncode, 0, recovered.stderr)
        self.assertEqual(recovered.stdout, assembled.stdout)
        with self.assertRaisesRegex(ValueError, "Posting context"):
            review_assembly.post_input(json.loads(assembled.stdout), context)
        posting = review_assembly.prepare(plan, handoff, state["reports"], posting=context)
        judgment["input_identity"] = posting["identity"]
        with self.assertRaisesRegex(ValueError, "Missing posting"):
            review_assembly.assemble(posting, judgment)
        for decision in judgment["decisions"]:
            decision["changes"] = {"anchor": None, "suggestion": None, "prior_thread": None,
                                   "effort": "quick", "fix_steps": "Return the required value."}
        judgment["decisions"][0]["changes"]["title"] = "Handle EOF\nwithout losing data"
        with self.assertRaisesRegex(ValueError, "title must be one line"):
            review_assembly.assemble(posting, judgment)
        judgment["decisions"][0]["changes"].pop("title")
        output = review_assembly.assemble(posting, judgment)
        output.update(attempts=handoff["attempts"], phase_id=plan["phase_id"], post_sensitive="private")
        post = review_assembly.post_input(output, context)
        self.assertEqual(len(post["findings"]), 3)
        self.assertTrue(all(item["priority"] == "P2" for item in post["findings"]))
        self.assertEqual(post["findings"][0]["summary"], manifest["records"][0]["assessment"]["summary"])
        with patch.object(review_comments, "api", side_effect=AssertionError("No publication during assembly")):
            bundle = review_comments.build(post, {**context, "visibility": "PRIVATE"}, "", lambda _: [], [])
        self.assertEqual(len(bundle["outside_diff"]), 3)
        self.assertIn(post["findings"][0]["summary"], bundle["payload"]["body"])

    def test_assembly_keeps_known_and_rejected_findings_without_inventing_optional_fields(self):
        plan, handoff, state, _, _ = self.assembly_fixture()
        records = [item for report in state["reports"] for item in report["assessments"]]
        records[0].update(validation="invalid", report_action="None", material=False)
        for field in ("title", "summary", "next_step", "done_when", "public", "priority_level",
                      "introduced", "sensitive", "locations", "basis"):
            records[0].pop(field)
        records[1].update(report_action="None", next_step=None, disposition="ignored", severity="Low",
                          title="Deferred compatibility issue", reason="Deferral does not resolve this issue")
        records[1].pop("public")
        records[2].update(validation="uncertain", report_action="Investigate")
        manifest = review_assembly.prepare(plan, handoff, state["reports"])
        judgment = {"schema": 1, "input_identity": manifest["identity"], "worker": "merge-worker",
                    "outcome": "complete", "summary": "Retain uncertainty", "evidence": ["Offline evidence"],
                    "decisions": [{"record": row["ref"], "reason": "Keep assessment"}
                                  for row in manifest["records"]]}
        assembled = review_assembly.assemble(manifest, judgment)
        rendered = review_assembly.render({**assembled, "attempts": handoff["attempts"]}, minimum="High")
        self.assertIn("Deferred compatibility issue", rendered)
        self.assertIn(records[1]["reason"], rendered)
        self.assertIn("Counted-only observations: 1", rendered)
        self.assertIn("below display threshold: 1", rendered)
        self.assertIn("(uncertain)", review_assembly.render({**assembled, "attempts": handoff["attempts"]}))
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            review_assembly.post_input({"outcome": "incomplete", "assessments": [],
                                       "merge": {"outcome": "incomplete", "assembly": {"assessments": []}}}, {})
        records[2]["public"] = {"title": "Old clearance", "summary": "Old summary",
                                "reason": "Reviewed for disclosure", "locations": []}
        manifest = review_assembly.prepare(plan, handoff, state["reports"])
        row = next(row for row in manifest["records"] if row["assessment"]["validation"] == "uncertain")
        judgment["input_identity"] = manifest["identity"]
        decision = next(item for item in judgment["decisions"] if item["record"] == row["ref"])
        decision["changes"] = {"summary": "Corrected summary"}
        with self.assertRaisesRegex(ValueError, "renewed public"):
            review_assembly.assemble(manifest, judgment)
        decision["changes"]["public"] = None
        self.assertEqual(review_assembly.assemble(manifest, judgment)["outcome"], "complete")

    def test_development_acceptance_rechecks_assembled_report_decisions(self):
        self.request["review_options"]["configuration"].update(
            incremental_adjudication_enabled=True, report_assembly_enabled=True)
        assignment, state, data, plan, handoff = self.development_report_fixture("finish")
        evidence = self.adjudication_fixture(plan, handoff)
        item = evidence["reports"][0]["assessments"][0]
        item.update(validation="invalid", disposition="ignored", severity="Low", reachability="Not reachable",
                    confidence="High", priority="None", report_action="None",
                    reason="Refuted by source", material=False)
        assessments = {"id": "B2", "assignment": assignment["id"], "status": "collected", "submitted": {},
                       "spec": {"store": assignment["store"], "jobs": []}}
        for number, (attempt, draft) in enumerate(zip(handoff["attempts"], evidence["reports"]), 1):
            path = Path(data["plan"]).with_name(f"assessment-{number}.json")
            packet = assignments.assessment_packet(
                plan, "report-adjudicator", f"assessment-{number}", str(path),
                [attempt["packet"]["result_file"]], attempt=attempt)
            draft = {**draft, "outcome": "complete", "summary": "Original candidate and coverage assessed"}
            path.write_text(json.dumps(draft))
            assessments["spec"]["jobs"].append({
                "role": "adjudicator", "packet": packet, "result_file": str(path)})
            assessments["submitted"][str(number)] = development_handoff.report_for(
                assignment, assessments, number)["receipt"]
            evidence["reports"][number - 1] = review_progress.bind_assessment(
                packet, attempt, draft, draft["worker"])
        state["handoffs"]["B2"] = assessments
        manifest = review_assembly.prepare(plan, handoff, evidence["reports"])
        manifest_path = Path(data["plan"]).with_name("merge-input.json")
        manifest_path.write_text(json.dumps(manifest))
        judgment = {"schema": 1, "input_identity": manifest["identity"], "worker": "merge-worker",
                    "outcome": "complete", "summary": "No material findings", "evidence": ["Fixture judgment"],
                    "decisions": [{"record": row["ref"], "reason": "Keep rejection"}
                                  for row in manifest["records"]]}
        judgment_path = Path(data["plan"]).with_name("judgment.json")
        judgment_path.write_text(json.dumps(judgment))
        packet = assignments.assessment_packet(
            plan, "merge-adjudicator", "merge", str(judgment_path), [str(manifest_path)])
        batch = {"id": "B3", "assignment": assignment["id"], "status": "collected", "submitted": {},
                 "spec": {"store": assignment["store"], "jobs": [
                     {"role": "adjudicator", "packet": packet, "result_file": str(judgment_path)}]}}
        batch["submitted"]["1"] = development_handoff.report_for(assignment, batch, 1)["receipt"]
        state["handoffs"]["B3"] = batch
        evidence["merge"] = review_assembly.assemble(manifest, judgment)["merge"]
        Path(data["handoff"]).write_text(json.dumps(handoff))
        data["adjudication"] = str(Path(data["plan"]).with_name("adjudication.json"))
        Path(data["adjudication"]).write_text(json.dumps(evidence))
        report = {key: self.request[key] for key in ("base", "snapshot")}
        with patch.object(development_run.review_acceptance, "review_files", return_value=self.request["files"]):
            accepted = development_run.review_coverage(state, assignment, report, data)
            self.assertEqual(accepted["adjudication_evidence"]["records"], evidence)
            evidence["merge"]["assembly"]["assessments"][0]["reason"] = "Unjudged replacement"
            Path(data["adjudication"]).write_text(json.dumps(evidence))
            with self.assertRaisesRegex(ValueError, "incomplete"):
                development_run.review_coverage(state, assignment, report, data)

    def test_assembly_frozen_opt_out_clean_reviews_and_supplemental_validation(self):
        plan, handoff, state, manifest, judgment = self.assembly_fixture()
        revised = copy.deepcopy(self.request)
        revised["review_options"]["configuration"]["report_assembly_enabled"] = False
        with self.assertRaisesRegex(ValueError, "requires a new phase"):
            assignments.prepare(revised, plan)
        opted_out = assignments.prepare(revised)
        legacy_handoff = self.handoff(opted_out)
        legacy = self.adjudication_fixture(opted_out, legacy_handoff)
        self.assertTrue(assignments.check(opted_out, legacy_handoff, legacy)["structurally_complete"])
        with self.assertRaisesRegex(ValueError, "not enabled"):
            review_assembly.prepare(opted_out, legacy_handoff, legacy["reports"])
        empty_handoff = self.handoff(plan)
        empty = self.adjudication_fixture(plan, empty_handoff)
        clean = review_assembly.prepare(plan, empty_handoff, empty["reports"])
        clean_judge = {**judgment, "input_identity": clean["identity"], "decisions": []}
        output = review_assembly.assemble(clean, clean_judge)
        empty["merge"] = output["merge"]
        self.assertTrue(assignments.check(plan, empty_handoff, empty)["structurally_complete"])
        packet = self.packet(plan, "validated-new-finding")
        attempt = self.attempt(packet)
        attempt["result"]["candidates"] = [{"key": "new-key", "origin": "specialist"}]
        self.claim_sources_fixture(attempt["result"])
        assessment = self.report_assessment(attempt)
        assessment["worker"] = attempt["worker"]
        assessment["assessments"][0] = {**copy.deepcopy(manifest["records"][0]["assessment"]), "key": "new-key"}
        extra = [{"attempt": attempt, "assessment": assessment}]
        with self.assertRaisesRegex(ValueError, "separately observed"):
            review_assembly.prepare(plan, handoff, state["reports"], supplemental=extra)
        handoff["other_workers"].append({"role": "validator", "worker": attempt["worker"]})
        amended = review_assembly.prepare(plan, handoff, state["reports"], supplemental=extra)
        decisions = [{"record": row["ref"], "reason": "Independently verified"}
                     for row in amended["records"]]
        updated = {**judgment, "input_identity": amended["identity"], "decisions": decisions}
        output = review_assembly.assemble(amended, updated)
        output["merge"]["assembly"]["supplemental"] = extra
        state["merge"] = output["merge"]
        self.assertTrue(assignments.check(plan, handoff, state)["structurally_complete"])
        updated["worker"] = attempt["worker"]
        with self.assertRaisesRegex(ValueError, "separate observed"):
            review_assembly.assemble(amended, updated)

    def test_default_packets_disable_execution_and_preserve_explicit_check_choices(self):
        for choice in (None, "targeted", "source"):
            with self.subTest(checks=choice):
                request = copy.deepcopy(self.request)
                if choice is not None:
                    request["review_options"]["checks"] = choice
                plan = assignments.prepare(request)
                self.assertTrue(all(packet["checks"] == (choice or "source")
                                    for packet in plan["packets"].values()))
                packet = assignments.assessment_packet(
                    plan, "merge-adjudicator", "merge", str(self.scratch / "merge.json"),
                    [str(self.scratch / "assessments.json")])
                self.assertEqual(packet["checks"], choice or "source")

    def test_check_policy_opt_out_and_topology_remain_frozen(self):
        self.request["review_options"]["effective_checks"] = "targeted"
        self.request["review_options"]["configuration"]["targeted_checks_enabled"] = False
        plan = assignments.prepare(self.request)
        self.assertTrue(all(packet["checks"] == "source" for packet in plan["packets"].values()))
        self.assertTrue(assignments.check(plan, self.handoff(plan))["structurally_complete"])
        for field in ("targeted_checks_enabled", "incremental_adjudication_enabled"):
            changed = copy.deepcopy(self.request)
            changed["review_options"]["configuration"][field] = True
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "requires a new phase"):
                assignments.prepare(changed, plan)

    def test_whole_file_records_are_required_even_for_non_applicability(self):
        plan = assignments.prepare(self.request)
        attempt = self.attempt(plan["packets"]["security"])
        attempt["result"]["coverage"]["applicability"] = "No trust boundary changes"
        original = copy.deepcopy(attempt)
        attempt["result"]["coverage"]["read_log"].pop()
        with self.assertRaisesRegex(ValueError, "Missing whole-file reads"):
            assignments.check_report(plan, attempt)
        attempt["result"]["coverage"]["read_log"] = original["result"]["coverage"]["read_log"]
        self.assertTrue(assignments.check_report(plan, attempt)["structurally_complete"])
        attempt["result"]["coverage"]["read_log"][0]["how"] = "grep"
        with self.assertRaisesRegex(ValueError, "whole or unreadable"):
            assignments.check_report(plan, attempt)
        attempt["result"]["coverage"]["read_log"][0]["how"] = "unreadable"
        attempt["result"]["outcome"] = "partial"
        self.assertFalse(assignments.check_report(plan, attempt)["structurally_complete"])
        self.assertEqual(attempt["round"], 0)

    def test_assessment_packet_accepts_coverage_gaps_but_not_invalid_source_identity(self):
        self.request["review_options"]["configuration"]["incremental_adjudication_enabled"] = True
        plan = assignments.prepare(self.request)
        attempt = self.attempt(plan["packets"]["security"])
        attempt["result"]["coverage"]["read_log"].pop()
        original = copy.deepcopy(attempt)
        (self.scratch / "attempt.json").write_text(json.dumps(attempt))
        packet = assignments.assessment_packet(
            plan, "report-adjudicator", "assess-gap", str(self.scratch / "assessment.json"),
            [str(self.scratch / "attempt.json")], attempt=attempt)
        self.assertEqual(packet["assessment_binding"], review_progress.assessment_binding(attempt))
        self.assertEqual(attempt, original)
        with self.assertRaisesRegex(ValueError, "Missing whole-file reads"):
            assignments.check_report(plan, attempt)
        attempt["result"]["packet_identity"] = "wrong"
        with self.assertRaisesRegex(ValueError, "packet identity mismatch"):
            assignments.assessment_packet(
                plan, "report-adjudicator", "assess-gap", str(self.scratch / "assessment.json"),
                [str(self.scratch / "attempt.json")], attempt=attempt)

    def test_boundary_preflight_requires_unchanged_producer_before_assessment(self):
        self.request["review_options"]["configuration"]["incremental_adjudication_enabled"] = True
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        attempt = next(item for item in handoff["attempts"] if item["packet"]["review_type"] == "integration")
        result = attempt["result"]
        result["candidates"] = [{"key": "transport-envelope", "origin": "specialist"}]
        self.claim_sources_fixture(result, ["producer.py", "consumer.py", "runtime/launch.js"])
        result["coverage"].update(
            boundary_coverage="Trace the actual native envelope, not just the intermediate helper output.",
            boundary_traces=[{
                "boundary": "Native report transport", "producer": "runtime/launch.js",
                "consumer": "consumer.py", "via": ["producer.py"],
                "candidate_keys": ["transport-envelope"],
                "evidence": "launch adds the transport envelope around producer output before consumer validation.",
            }])
        source = self.root / "runtime/launch.js"
        source.parent.mkdir()
        source.write_text("consume({outcome: 'complete', ...produce()});\n")
        original = copy.deepcopy(attempt)
        job = {"role": "reviewer", "packet": attempt["packet"]}
        with self.assertRaisesRegex(ValueError, "Missing whole-file reads: runtime/launch.js"):
            assignments.check_report(plan, attempt)
        with self.assertRaisesRegex(ValueError, "Missing whole-file reads: runtime/launch.js"):
            development_jobs.validate({}, job, result)
        progress = review_progress.progress(plan, handoff, {"reports": [], "merge": None})
        self.assertNotIn(attempt["id"], progress["ready"])
        self.assertEqual(len(progress["ready"]), len(handoff["attempts"]) - 1)
        self.assertIn("runtime/launch.js", json.dumps(progress["errors"]))
        result["coverage"]["read_log"].append({
            "path": "runtime/launch.js", "how": "whole", "evidence": source.read_text(),
        })
        self.assertTrue(assignments.check_result(attempt["packet"], result)["structurally_complete"])
        development_jobs.validate({}, job, result)
        self.assertIn(attempt["id"], review_progress.progress(
            plan, handoff, {"reports": [], "merge": None})["ready"])
        self.assertEqual(attempt["round"], 0)
        self.assertEqual(attempt["packet"], original["packet"])
        self.assertEqual(result["candidates"], original["result"]["candidates"])
        self.assertNotEqual(assignments.digest(result), assignments.digest(original["result"]))
        result["coverage"]["read_log"][-1]["how"] = "unreadable"
        result["outcome"] = "partial"
        self.assertFalse(assignments.check_result(attempt["packet"], result)["structurally_complete"])
        development_jobs.validate({}, job, result)

    def test_boundary_inventory_requires_declared_endpoints_and_claims(self):
        plan = assignments.prepare(self.request)
        attempt = self.attempt(plan["packets"]["integration"])
        report = attempt["result"]
        report["candidates"] = [{"key": "contract-gap"}]
        self.claim_sources_fixture(report)
        report["coverage"]["boundary_traces"] = [{
            "boundary": "Producer to consumer", "producer": "producer.py", "consumer": "consumer.py",
            "via": [], "candidate_keys": ["contract-gap"],
            "evidence": "Inspected the originating producer and final consumer, without an untraced wrapper.",
        }]
        self.assertTrue(assignments.check_report(plan, attempt)["structurally_complete"])
        for defect, error in (
                ("missing-traces", "boundary_traces"), ("uncovered-claim", "Untraced integration candidates"),
                ("unknown-claim", "unknown candidate"), ("missing-endpoint", "Trace consumer"),
                ("unread-intermediate", "Missing whole-file reads: wrapper.py"),
                ("missing-explanation", "boundary_coverage")):
            with self.subTest(defect=defect):
                broken = copy.deepcopy(attempt)
                coverage = broken["result"]["coverage"]
                if defect == "missing-traces":
                    del coverage["boundary_traces"]
                elif defect == "uncovered-claim":
                    coverage["boundary_traces"][0]["candidate_keys"] = []
                elif defect == "unknown-claim":
                    coverage["boundary_traces"][0]["candidate_keys"] = ["not-discovered"]
                elif defect == "missing-endpoint":
                    del coverage["boundary_traces"][0]["consumer"]
                elif defect == "unread-intermediate":
                    coverage["boundary_traces"][0]["via"] = ["wrapper.py"]
                else:
                    coverage["boundary_coverage"] = ""
                with self.assertRaisesRegex(ValueError, error):
                    assignments.check_report(plan, broken)
        report["candidates"] = []
        report["coverage"]["claim_sources"] = []
        report["coverage"].update(boundary_traces=[], boundary_coverage="No relevant runtime boundaries.")
        self.assertTrue(assignments.check_report(plan, attempt)["structurally_complete"])

    def test_result_precheck_uses_only_frozen_packet_and_does_not_write(self):
        plan = assignments.prepare(self.request)
        attempt = self.attempt(plan["packets"]["integration"])
        packet = self.scratch / "packet.json"
        result = Path(attempt["packet"]["result_file"])
        packet.write_text(json.dumps(attempt["packet"]))
        result.write_text(json.dumps(attempt["result"]))
        before = [path.read_bytes() for path in (packet, result)]
        checked = run_main(assignments, ["check-result", str(packet), str(result)], cwd=self.root)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertTrue(json.loads(checked.stdout)["structurally_complete"])
        self.assertNotIn("normalized_result", json.loads(checked.stdout))
        self.assertEqual([path.read_bytes() for path in (packet, result)], before)
        attempt["result"]["coverage"]["read_log"].pop()
        result.write_text(json.dumps(attempt["result"]))
        broken = result.read_bytes()
        checked = run_main(assignments, ["check-result", str(packet), str(result)], cwd=self.root)
        self.assertEqual(checked.returncode, 2)
        self.assertIn("Missing whole-file reads", checked.stderr)
        self.assertEqual(result.read_bytes(), broken)
        self.assertEqual(packet.read_bytes(), before[0])

    def test_existing_phase_keeps_its_frozen_boundary_read_contract(self):
        self.request["review_options"]["configuration"]["review_features"]["review-integration"] = False
        plan = assignments.prepare(self.request)
        self.assertNotIn("integration", plan["packets"])
        for category, packet in plan["packets"].items():
            plan["packets"][category] = assignments.seal({
                key: value for key, value in packet.items()
                if key not in ("identity", "boundary_traces_required")})
        plan = assignments.seal({key: value for key, value in plan.items() if key not in ("identity", "read_contract")})
        resumed = assignments.prepare(self.request, plan)
        self.assertEqual(resumed["packets"], plan["packets"])
        self.request["review_options"]["configuration"]["review_features"]["review-integration"] = True
        resumed = assignments.prepare(self.request, resumed)
        attempt = self.attempt(resumed["packets"]["integration"])
        del attempt["result"]["coverage"]["boundary_traces"]
        del attempt["result"]["coverage"]["boundary_coverage"]
        self.assertTrue(assignments.check_report(resumed, attempt)["structurally_complete"])

    def test_category_ids_survive_arrival_order_and_preserve_all_origins(self):
        plan = assignments.prepare(self.request)
        attempts = [self.attempt(plan["packets"][category]) for category in ("security", "correctness")]
        for attempt in attempts:
            attempt["result"]["candidates"] = [{"key": "same-behavior", "origin": "specialist"}]
        assessments = [{
            "key": "canonical-behavior", "validation": "valid", "material": True,
            "sources": [{"attempt": attempt["id"], "key": "same-behavior"} for attempt in attempts],
            "priority_level": "P1", "severity": "High", "related_keys": [],
        }]
        numbered = review_findings.assign(attempts, assessments)
        self.assertEqual(numbered, review_findings.assign(list(reversed(attempts)), assessments))
        retained = [{"id": "failed-inactive", "result": "Original malformed report"}, *attempts]
        self.assertEqual(numbered, review_findings.assign(retained, assessments))
        finding = numbered["findings"][0]
        self.assertEqual(finding["id"], "COR1")
        self.assertEqual(finding["categories"], ["correctness", "security"])
        self.assertFalse(review_findings.valid_id("ADJ1", "correctness"))
        self.assertNotEqual(review_findings.prefix("project:a-b"), review_findings.prefix("project:ab"))
        unknown = copy.deepcopy(assessments)
        unknown[0]["sources"][0]["key"] = "not-discovered"
        with self.assertRaisesRegex(ValueError, "unknown discovery"):
            review_findings.assign(attempts, unknown)
        stale = copy.deepcopy(attempts)
        stale[0]["result"]["packet_identity"] = "another-packet"
        with self.assertRaisesRegex(ValueError, "differs from its packet"):
            review_findings.assign(stale, assessments)

    def test_numbering_preserves_relations_and_does_not_count_merged_or_rejected_candidates(self):
        plan = assignments.prepare(self.request)
        attempt = self.attempt(plan["packets"]["security"])
        attempt["result"]["candidates"] = [{"key": key} for key in ("a", "b", "duplicate", "invalid")]
        assessments = [
            {"key": key, "sources": [{"attempt": attempt["id"], "key": key}],
             "validation": "valid", "material": True, "related_keys": related}
            for key, related in (("b", ["a"]), ("a", ["b"]))
        ]
        assessments += [{"key": "duplicate", "duplicate_of": "a"},
                        {"key": "invalid", "validation": "invalid"}]
        result = review_findings.assign([attempt], assessments)
        self.assertEqual(result["ids"], {"a": "SEC1", "b": "SEC2"})
        self.assertEqual([item["related"] for item in result["findings"]], [["SEC2"], ["SEC1"]])
        self.assertEqual(result, review_findings.assign([attempt], list(reversed(assessments))))
        assessments[0]["related_keys"] = ["duplicate", "invalid"]
        result = review_findings.assign([attempt], assessments)
        self.assertEqual(next(row for row in result["findings"] if row["key"] == "b")["related"], [])
        self.assertEqual(assessments[0]["related_keys"], ["duplicate", "invalid"])
        for related in (["unknown"], ["b"]):
            assessments[0]["related_keys"] = related
            with self.assertRaisesRegex(ValueError, "canonical issues"):
                review_findings.assign([attempt], assessments)

    def test_numbering_requires_resolved_independent_discovery_provenance(self):
        plan = assignments.prepare(self.request)
        attempt = self.attempt(plan["packets"]["correctness"])
        attempt["result"]["candidates"] = [{"key": "candidate"}]
        assessment = {"key": "issue", "validation": "valid", "material": True,
                      "sources": [{"attempt": attempt["id"], "key": "candidate"}]}
        pending = {**assessment, "validation": "pending"}
        with self.assertRaisesRegex(ValueError, "Resolve pending"):
            review_findings.assign([attempt], [pending])
        for inherited in (False, True):
            with self.subTest(inherited=inherited):
                original = copy.deepcopy(attempt)
                owner = original["result"] if inherited else original["result"]["candidates"][0]
                owner["origin"] = "coordinator"
                with self.assertRaisesRegex(ValueError, "independent category validation"):
                    review_findings.assign([original], [assessment])
                retained = copy.deepcopy(original)
                validated = self.attempt(self.packet_for_validation(plan))
                validated["result"]["candidates"] = [{"key": "validated", "origin": "specialist",
                                                      "evidence": ["Independent validation of retained candidate"]}]
                supported = {**assessment, "sources": [{"attempt": validated["id"], "key": "validated"}]}
                result = review_findings.assign([original, validated], [supported])
                self.assertEqual(result["ids"], {"issue": "COR1"})
                self.assertEqual(original, retained)

    def packet_for_validation(self, plan):
        return assignments.derive_packet(plan, "correctness", "validate-claim",
                                         str(self.scratch / "validation.json"))

    def test_startup_retry_requires_a_successful_initial_reviewer(self):
        plan = assignments.prepare(self.request)
        handoff = self.handoff(plan)
        for attempt in handoff["attempts"]:
            self.startup_failure(attempt)
        original = copy.deepcopy(handoff)
        retry = self.attempt(self.packet(plan, "security-startup-retry"), 1)
        handoff["attempts"].append(retry)
        handoff["active"]["security"] = [retry["id"]]
        rejected = assignments.check(plan, handoff)
        self.assertIn("systemic failure", " ".join(rejected["errors"]))
        self.assertFalse(rejected["structurally_complete"])
        for attempt in handoff["attempts"][1:-1]:
            attempt.update(self.attempt(attempt["packet"]))
        accepted = assignments.check(plan, handoff)
        self.assertTrue(accepted["structurally_complete"], accepted)
        self.assertEqual(handoff["attempts"][0], original["attempts"][0])
        handoff["attempts"][0]["observation"]["review_started"] = True
        self.assertFalse(assignments.check(plan, handoff)["structurally_complete"])

    def test_reused_premises_remain_scoped_and_do_not_promote_uncertainty(self):
        source = assignments.seal({
            "key": "phase-retention", "claim": "The source leaves retained phases unspecified",
            "scope": "GET schedule", "version": "documented-version", "source": "https://vendor.invalid/docs",
            "content": "The documented response includes phases.", "status": "unresolved",
            "limitations": ["Does not establish completed-phase retention"],
        })
        self.request["premises"] = [source]
        plan = assignments.prepare(self.request)
        for packet in plan["packets"].values():
            self.assertEqual(packet["premises"], [source])
        for _ in range(3):
            self.assertEqual(review_premises.lookup([source], source["key"], source["scope"],
                                                    source["version"])["status"], "unresolved")
        self.assertEqual(review_premises.lookup([source], source["key"], source["scope"], "other")["status"],
                         "missing")
        changed = copy.deepcopy(source)
        changed["claim"] = "Completed phases are always retained"
        with self.assertRaisesRegex(ValueError, "identity"):
            review_premises.validate(changed)
        with self.assertRaisesRegex(ValueError, "Conflicting premise"):
            review_premises.lookup([source, source], source["key"], source["scope"], source["version"])
        self.assertEqual(review_premises.lookup([source], source["key"], "POST schedule",
                                                source["version"])["status"], "missing")
        self.request["premises"] = []
        with self.assertRaisesRegex(ValueError, "frozen premises"):
            assignments.prepare(self.request, plan)


if __name__ == "__main__":
    unittest.main()
