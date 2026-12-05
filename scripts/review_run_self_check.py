"""Offline lifecycle fixtures; no native model invocations."""

import copy
from datetime import datetime, timedelta, timezone
import fcntl
import io
import json
import multiprocessing
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
from uuid import uuid4

import pytest

import review_assignments
import review_run as run
import review_timing


def hold_lock(path, connection):
    with path.open("rb") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        connection.send("locked")
        connection.recv()


class RunFixture(unittest.TestCase):
    def setUp(self):
        self.home = Path(f".review-run-tests-{uuid4().hex}").absolute()
        self.home.mkdir()
        self.addCleanup(shutil.rmtree, self.home)
        self.root, self.private = self.home / "target", self.home / "private"
        self.root.mkdir()
        self.private.mkdir()
        features = {row["feature"]: row["id"] in ("correctness", "security")
                    for row in review_assignments.catalog()["categories"]}
        self.plan = review_assignments.prepare({
            "objective": "Offline lifecycle fixture", "kind": "full", "target": "repository",
            "base": "base", "snapshot": "snapshot", "root": str(self.root),
            "files": ["app.py"],
            "language_inventory": {"app.py": {"languages": ["python"], "evidence": "Fixture source"}},
            "constraints": ["Offline; no model launches"], "scratch_directory": str(self.private),
            "review_options": {"configuration": {
                "skill_enabled": True, "review_features": features,
                "incremental_adjudication_enabled": False}},
        })
        self.log = self.private / "run.jsonl"
        self.counter = 0
        self.started = datetime.now(timezone.utc) - timedelta(minutes=1)
        run.init(self.log, self.plan, "fixture", started=self.native_time(0))

    def native_time(self, seconds):
        return {"at": (self.started + timedelta(seconds=seconds)).isoformat(),
                "source": "Offline native timestamp fixture, not host validation", "kind": "native"}

    def event(self, kind, **data):
        self.counter += 1
        event = {"id": f"event-{self.counter}", "type": kind, "data": data}
        return run.record(self.log, event)

    def reserve(self, key, *, role="category-reviewer", category=None, retry_of=None, required=True):
        if key in self.plan["packets"]:
            packet = self.plan["packets"][key]
            category, key, filename = key, packet["assignment"], packet["result_file"]
        else:
            filename = str(self.private / f"{key}.json")
        return self.event("reserve", assignment=key, role=role, category=category,
                          retry_of=retry_of, result_file=filename, required=required)

    def register(self, key):
        return self.event("register", assignment=key, worker="native-" + key,
                          source="Offline native registration fixture")

    def evidence(self, name, content=None):
        path = self.private / (name + ".json")
        path.write_text(json.dumps(content or {"fixture": name}))
        return str(path)

    def terminal(self, key, *, status="completed", startup=False, work=None):
        return self.event(
            "terminal", assignment=key, status=status, source="Offline native terminal fixture",
            native_at=self.native_time(20), evidence_file=self.evidence("notice-" + key),
            failure_kind="startup" if startup else ("runtime" if status == "failed" else None),
            work_started=False if startup else work)

    def result(self, key, *, outcome="complete", output=True, finalized=True):
        row = run.load(self.log)["assignments"][key]
        filename = row["result_file"] if output else None
        if filename:
            Path(filename).write_text(json.dumps({"fixture_result": key, "outcome": outcome}))
        return self.event("result", assignment=key, outcome=outcome, output_file=filename,
                          finalized=finalized, source="Coordinator checked the offline output fixture")

    def complete(self, key):
        self.register(key)
        self.terminal(key)
        return self.result(key)

    def fail(self, key, *, startup=True, partial=False):
        self.register(key)
        self.terminal(key, status="failed", startup=startup)
        return self.result(key, outcome="failed", output=partial, finalized=False)

    def initial_successes(self):
        for category in self.plan["packets"]:
            self.reserve(category)
            self.complete(category + "-initial")

    def verify(self, outcome="complete"):
        return self.event("verification", outcome=outcome,
                          assembly_file=self.evidence("assembly"),
                          checks_file=self.evidence("checks"),
                          source="Offline code assembly and check outputs")

    def finish(self, outcome="complete"):
        self.verify("complete" if outcome == "complete" else "incomplete")
        self.event("posting", outcome="skipped", receipt_file=None, source="Posting not requested")
        return run.finalize(self.log, "closed", outcome)

    def capacity_roster(self):
        request = copy.deepcopy(self.plan["request"])
        request["files"] = ["a.py", "b.py"]
        request["language_inventory"] = {
            name: {"languages": ["python"], "evidence": "Offline capacity fixture"}
            for name in request["files"]}
        self.plan = review_assignments.prepare(request)
        self.log = self.private / "sharded-run.jsonl"
        return [self.plan["packets"]["correctness"], *(
            review_assignments.derive_packet(
                self.plan, "security", f"security-{name}", str(self.private / f"security-{name}.json"),
                [f"{name}.py"]) for name in ("a", "b"))]


class ReviewRunTests(RunFixture):
    def test_finalized_run_recovers_phase_timings_from_registration_and_terminal_observations(self):
        for key, role in (("correctness", "category-reviewer"), ("security", "category-reviewer"),
                          ("setup", "report-adjudicator"), ("merge", "merge-adjudicator")):
            self.reserve(key, role=role)
            assignment = key + "-initial" if role == "category-reviewer" else key
            self.register(assignment)
            self.event("terminal", assignment=assignment, status="completed",
                       source="Observed terminal notice", native_at=None, work_started=None,
                       evidence_file=self.evidence("notice-" + assignment), failure_kind=None)
            self.result(assignment)
        self.finish()
        report = review_timing.load_report(self.log)
        self.assertTrue(report["finalization_verified"])
        self.assertEqual(report["run_outcome"], "complete")
        for name in ("setup", "adjudication", "final_merge"):
            assert report["summary"][name]["seconds"] is not None, name
            self.assertTrue(report["summary"][name]["observed"])
        self.assertIn("Posting: not run", review_timing.render(report))

    def test_torn_first_init_recovers_only_with_valid_frozen_inputs(self):
        self.log.unlink()
        tail = b'{"schema":1,"seq":0,"event":'
        self.log.write_bytes(tail)
        with self.assertRaises(ValueError):
            run.recover(self.log)
        invalid = copy.deepcopy(self.plan)
        invalid["identity"] = "changed"
        with self.assertRaises(ValueError):
            run.init(self.log, invalid, "fixture")
        self.assertEqual(self.log.read_bytes(), tail)
        state = run.init(self.log, self.plan, "fixture", started=self.native_time(0))
        self.assertEqual(state["event_count"], 1)
        self.assertEqual(state["plan"], self.plan)
        self.assertEqual(next(self.private.glob("run.jsonl.torn-*")).read_bytes(), tail)
        self.reserve("correctness")
        self.assertEqual(run.load(self.log)["event_count"], 2)
        self.log.write_bytes(b'{"invalid":"complete record"}\n')
        damaged = self.log.read_bytes()
        with self.assertRaises(ValueError):
            run.init(self.log, self.plan, "fixture")
        self.assertEqual(self.log.read_bytes(), damaged)

    def test_unreserved_initial_outputs_remain_owned_by_their_frozen_reviewer(self):
        output = self.plan["packets"]["security"]["result_file"]
        with self.assertRaisesRegex(ValueError, "initial"):
            self.event("reserve", assignment="judge", role="report-adjudicator", category="security",
                       retry_of=None, result_file=output, required=True)
        self.assertEqual(run.load(self.log)["assignments"], {})
        self.reserve("security")
        self.complete("security-initial")
        self.reserve("correctness")
        self.complete("correctness-initial")
        self.assertEqual(self.finish()["closed"]["outcome"], "complete")

    def test_terminal_rejects_reversed_native_time_but_allows_unknown_finish_time(self):
        self.reserve("security")
        self.register("security-initial")
        self.event("work-started", assignment="security-initial", source="Native start fixture",
                   native_at=self.native_time(30), evidence_file=self.evidence("start"))
        with self.assertRaisesRegex(ValueError, "ordered native timestamps"):
            self.terminal("security-initial")
        self.assertEqual(run.load(self.log)["assignments"]["security-initial"]["status"], "registered")
        self.event("terminal", assignment="security-initial", status="completed", source="Observed finish",
                   native_at=None, evidence_file=self.evidence("finish"), failure_kind=None, work_started=True)
        self.result("security-initial")

    def test_later_native_import_reconciles_only_generated_limitations(self):
        self.log.unlink()
        caller_note = "Native lifecycle unavailable for caller context; retain labelled observations."
        run.init(self.log, self.plan, "fixture", started=self.native_time(0), limitations=[caller_note])
        frozen = self.log.read_bytes()
        self.initial_successes()
        times = {"started": self.native_time(1), "finished": self.native_time(20)}
        self.event("native-lifecycle", assignments={"security-initial": times},
                   evidence_file=self.evidence("first-import"))
        self.assertTrue(any("correctness-initial" in note for note in run.load(self.log)["limitations"]))
        self.event("native-lifecycle", assignments={"correctness-initial": times},
                   evidence_file=self.evidence("second-import"))
        state = self.finish()
        self.assertEqual(state["limitations"], [caller_note])
        self.assertIn(caller_note, run.timing_document(state)["limitations"])
        self.assertTrue(self.log.read_bytes().startswith(frozen))

    def test_native_final_record_without_newline_is_imported_but_truncated_tail_is_not(self):
        import review_native

        path = self.private / "events.jsonl"
        event = {"id": "done", "type": "subagent.completed", "agentId": "worker",
                 "timestamp": self.native_time(20)["at"], "data": {"toolCallId": "call"}}
        content = json.dumps(event).encode()
        path.write_bytes(content)
        self.assertEqual(review_native.lifecycle(path, {"worker"})[0]["id"], "done")
        path.write_bytes(content[:-2])
        self.assertEqual(review_native.lifecycle(path, {"worker"}), [])

    def test_partial_native_import_does_not_mutate_hashed_initial_event(self):
        import review_native

        self.initial_successes()
        path = self.private / "events.jsonl"
        path.write_text("")
        original = self.log.read_bytes()
        imported = review_native.ingest(self.log, path)
        self.assertEqual(imported["imported"], [])
        self.assertEqual(set(imported["unavailable"]), {"correctness-initial", "security-initial"})
        retained = self.log.read_bytes()
        self.assertTrue(retained.startswith(original))
        for _ in range(2):
            state = run.load(self.log)
            self.assertIsNone(state["closed"])
            self.assertTrue(any("unavailable" in item for item in state["limitations"]))
            self.assertEqual(self.log.read_bytes(), retained)
        state = self.finish()
        self.assertEqual(state["closed"]["outcome"], "complete")
        self.assertTrue(self.log.read_bytes().startswith(original))
        self.assertTrue(any("unavailable" in item for item in state["limitations"]))

    def test_torn_append_is_archived_before_writer_recovers_without_replaying_work(self):
        before = self.log.read_bytes()
        tail = b'{"schema":1,"seq":1,"event":'
        with self.log.open("ab") as stream:
            stream.write(tail)
        with self.assertRaisesRegex(ValueError, "review_run.py recover"):
            run.load(self.log)
        with patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(run.main(["recover", str(self.log)]), 0)
        self.assertEqual(self.log.read_bytes(), before)
        with self.log.open("ab") as stream:
            stream.write(tail)
        self.reserve("correctness")
        self.assertTrue(self.log.read_bytes().startswith(before))
        self.assertEqual(len(run.load(self.log)["assignments"]), 1)
        self.assertIn(tail, [path.read_bytes() for path in self.private.glob("run.jsonl.torn-*")])
        with self.log.open("ab") as stream:
            stream.write(b'{"invalid":"complete record"}\n')
        damaged = self.log.read_bytes()
        with self.assertRaises(ValueError):
            self.reserve("security")
        self.assertEqual(self.log.read_bytes(), damaged)

    def test_native_lifecycle_import_separates_execution_from_collection(self):
        import review_native

        for category in self.plan["packets"]:
            self.reserve(category)
        self.reserve("judge", role="merge-adjudicator")
        for key in ("correctness-initial", "security-initial", "judge"):
            self.register(key)
            self.event("terminal", assignment=key, status="completed",
                       source="Delayed native completion observation", native_at=None,
                       evidence_file=self.evidence("notice-" + key), failure_kind=None, work_started=None)
            self.result(key)
        events = []
        for key, start, end in (("correctness-initial", 2, 10), ("security-initial", 3, 15),
                                ("judge", 16, 19)):
            for kind, seconds in (("started", start), ("completed", end)):
                events.append({"id": key + "-" + kind, "type": "subagent." + kind,
                               "agentId": "native-" + key, "timestamp": self.native_time(seconds)["at"],
                               "data": {"toolCallId": key, "model": "fixture-model",
                                        "firstDispatchedModel": "observed-fixture-model",
                                        "durationMs": (end - start) * 1000}})
        events.append({"type": "assistant.message", "data": {"content": "Not timing evidence"}})
        path = self.private / "native.jsonl"
        path.write_text("\n".join(json.dumps(row) for row in events) + "\n")
        review_native.ingest(self.log, path)
        before = self.log.read_bytes()
        review_native.ingest(self.log, path)
        self.assertEqual(self.log.read_bytes(), before)
        state = self.finish()
        timing = review_timing.project(run.timing_document(state), finalization_verified=True)
        workers = {row["id"]: row for row in timing["agents"]}
        self.assertEqual(workers["correctness-initial"]["elapsed_seconds"], 8)
        self.assertGreater(workers["correctness-initial"]["collection_seconds"], 0)
        self.assertEqual(workers["correctness-initial"]["started_evidence"]["kind"], "native")
        self.assertEqual(workers["correctness-initial"]["model"]["name"], "observed-fixture-model")
        self.assertEqual(timing["summary"]["setup"]["seconds"], 2)
        self.assertEqual(timing["summary"]["final_merge"]["seconds"], 3)
        self.assertEqual(state["assignments"]["correctness-initial"]["status"], "completed")

    def test_native_import_waits_for_all_workers_and_rejects_conflicting_evidence(self):
        import review_native

        self.reserve("correctness")
        self.reserve("security")
        self.register("correctness-initial")
        path = self.private / "native.jsonl"
        path.write_text("")
        with patch("review_native.lifecycle") as reader:
            with self.assertRaisesRegex(ValueError, "pending"):
                review_native.ingest(self.log, path)
            reader.assert_not_called()
        self.terminal("correctness-initial")
        self.result("correctness-initial")
        self.complete("security-initial")
        events = [
            {"id": str(index), "type": "subagent.started", "agentId": "native-correctness-initial",
             "timestamp": self.native_time(index)["at"], "data": {"toolCallId": str(index)}}
            for index in (1, 2)]
        path.write_text("\n".join(json.dumps(row) for row in events) + "\n")
        before = self.log.read_bytes()
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            review_native.ingest(self.log, path)
        self.assertEqual(self.log.read_bytes(), before)

    def test_native_import_opt_out_does_not_read_history_or_change_log(self):
        import review_native

        request = copy.deepcopy(self.plan["request"])
        request["review_options"]["configuration"]["timing_enabled"] = False
        plan = review_assignments.prepare(request)
        log = self.private / "timing-disabled.jsonl"
        run.init(log, plan, "disabled")
        before = log.read_bytes()
        with patch("review_native.lifecycle") as reader:
            self.assertFalse(review_native.ingest(log, self.private / "absent.jsonl")["enabled"])
            reader.assert_not_called()
        self.assertEqual(log.read_bytes(), before)

    def test_pinned_capacity_shards_retry_only_the_failed_original_scope(self):
        packets = self.capacity_roster()
        run.init(self.log, self.plan, "fixture", initial_packets=packets)
        self.reserve("correctness")
        self.complete("correctness-initial")
        self.reserve("security-a", category="security")
        self.complete("security-a")
        self.reserve("security-b", category="security")
        self.fail("security-b")
        with self.assertRaisesRegex(ValueError, "shard coverage"):
            self.verify()
        state = self.reserve("security-b-retry", category="security", retry_of="security-b")
        retry = state["assignments"]["security-b-retry"]
        self.assertEqual(retry["scope_files"], ["b.py"])
        expected = review_assignments.derive_packet(
            self.plan, "security", "security-b-retry", retry["result_file"], ["b.py"])
        self.assertEqual(retry["packet_identity"], expected["identity"])
        with self.assertRaisesRegex(ValueError, "Only one"):
            self.reserve("another-retry", category="security", retry_of="security-b")
        self.complete("security-b-retry")
        self.finish()
        final = run.finalized_evidence(self.log, plan_identity=self.plan["identity"])
        self.assertTrue(final["complete"])
        self.assertEqual(final["assignments"]["security-a"]["scope_files"], ["a.py"])
        self.assertEqual(final["assignments"]["security-b"]["status"], "failed")
        self.assertEqual(final["assignments"]["security-b-retry"]["scope_files"], ["b.py"])

    def test_shard_roster_is_frozen_and_resume_cannot_add_or_reshard_work(self):
        packets = self.capacity_roster()
        run.init(self.log, self.plan, "fixture", initial_packets=packets)
        self.reserve("security-a", category="security")
        self.register("security-a")
        original = self.log.read_bytes()
        resumed = run.init(self.log, self.plan, "fixture")
        self.assertEqual(set(resumed["initial"]), {"correctness-initial", "security-a", "security-b"})
        self.assertEqual(self.log.read_bytes(), original)
        with self.assertRaisesRegex(ValueError, "different inputs"):
            run.init(self.log, self.plan, "fixture", initial_packets=list(self.plan["packets"].values()))
        with self.assertRaisesRegex(ValueError, "no second roster"):
            self.reserve("late-security", category="security")
        self.assertEqual(self.log.read_bytes(), original)

    def test_initial_packets_require_valid_exact_disjoint_whole_candidate_coverage(self):
        packets = self.capacity_roster()
        overlapping = review_assignments.derive_packet(
            self.plan, "security", "security-b", str(self.private / "security-b.json"), ["a.py"])
        tampered = copy.deepcopy(packets)
        tampered[1]["constraints"] = ["Changed frozen instructions"]
        cases = (
            (packets[1:], "exactly the required"),
            (packets[:2], "whole candidate union"),
            ([*packets[:2], overlapping], "disjoint scope"),
            (tampered, "identity mismatch"),
        )
        for roster, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                run.init(self.log, self.plan, "fixture", initial_packets=roster)
            self.assertFalse(self.log.exists())

    def test_cli_accepts_initial_packet_list_and_reuses_it_on_resume(self):
        packets = self.capacity_roster()
        plan_path = self.evidence("sharded-plan", self.plan)
        roster_path = self.evidence("sharded-roster", packets)
        with patch("sys.stdout", new_callable=io.StringIO) as output:
            self.assertEqual(run.main(["init", str(self.log), "--plan", plan_path, "--run", "fixture",
                                       "--initial-packets", roster_path]), 0)
            self.assertEqual(set(json.loads(output.getvalue())["initial"]),
                             {"correctness-initial", "security-a", "security-b"})
        self.assertEqual(len(run.load(self.log)["initial"]), 3)

    def test_run_log_opt_out_returns_unavailable_without_creating_or_changing_files(self):
        request = copy.deepcopy(self.plan["request"])
        request["review_options"]["configuration"]["run_log_enabled"] = False
        disabled_plan = review_assignments.prepare(request)
        original = self.log.read_bytes()
        fresh = self.private / "disabled-run.jsonl"
        with patch.object(run, "locked", side_effect=AssertionError("Disabled logging must not open a writer")):
            for destination in (fresh, self.log):
                disabled = run.init(destination, disabled_plan, "fixture")
                self.assertFalse(disabled["enabled"])
                self.assertIsNone(disabled["seconds"])
                self.assertIn("No-rerun", disabled["reason"])
        self.assertFalse(fresh.exists())
        self.assertEqual(self.log.read_bytes(), original)
        plan_path = self.evidence("disabled-plan", disabled_plan)
        with patch("sys.stdout", new_callable=io.StringIO) as output:
            self.assertEqual(run.main(["init", str(fresh), "--plan", plan_path, "--run", "fixture"]), 0)
            self.assertFalse(json.loads(output.getvalue())["enabled"])
        self.assertFalse(fresh.exists())

    def test_startup_retry_waits_for_initial_success_and_keeps_failed_work_and_spending(self):
        self.reserve("correctness")
        self.fail("correctness-initial")
        self.event("usage", assignment="correctness-initial", source="Native usage fixture",
                   metrics={"tokens": 123, "credits": 0.2})
        with self.assertRaisesRegex(ValueError, "successful initial"):
            self.reserve("retry", category="correctness", retry_of="correctness-initial")
        self.reserve("security")
        self.complete("security-initial")
        self.reserve("retry", category="correctness", retry_of="correctness-initial")
        with self.assertRaisesRegex(ValueError, "Only one"):
            self.reserve("retry-again", category="correctness", retry_of="correctness-initial")
        self.complete("retry")
        state = self.finish()
        self.assertEqual(state["closed"]["outcome"], "complete")
        self.assertEqual(len(state["assignments"]), 3)
        failed = state["assignments"]["correctness-initial"]
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["usage"][0]["metrics"]["tokens"], 123)
        self.assertTrue(failed["terminal"]["files"]["evidence_file"]["sha256"])
        self.assertEqual(run.load(self.log)["head"], state["head"])

    def test_native_startup_evidence_is_required_not_missing_or_partial_output(self):
        self.reserve("security")
        self.complete("security-initial")
        self.reserve("correctness")
        self.fail("correctness-initial", startup=False, partial=True)
        with self.assertRaisesRegex(ValueError, "Original output exists"):
            self.reserve("retry", category="correctness", retry_of="correctness-initial")
        state = self.finish("incomplete")
        self.assertEqual(state["closed"]["outcome"], "incomplete")
        self.assertTrue(state["assignments"]["correctness-initial"]["result"]["output"])
        self.assertFalse(state["assignments"]["correctness-initial"]["result"]["finalized"])
        self.assertIn("Review outcome: incomplete", review_timing.render(review_timing.load_report(self.log)))

    def test_completed_partial_work_cannot_be_relabelled_as_a_new_initial_or_retry(self):
        self.reserve("security")
        self.complete("security-initial")
        self.reserve("correctness")
        self.register("correctness-initial")
        self.terminal("correctness-initial")
        self.result("correctness-initial", outcome="incomplete")
        with self.assertRaisesRegex(ValueError, "Original output exists"):
            self.reserve("retry", category="correctness", retry_of="correctness-initial")
        with self.assertRaisesRegex(ValueError, "no second roster"):
            self.reserve("new-phase-correctness", category="correctness")
        changed = copy.deepcopy(self.plan)
        changed["phase_id"] = uuid4().hex
        changed = review_assignments.seal({k: v for k, v in changed.items() if k != "identity"})
        with self.assertRaisesRegex(ValueError, "different inputs"):
            run.init(self.log, changed, "fixture")

    def test_all_failed_initial_cohort_stops_retry_and_still_finalizes_honest_timing(self):
        for category in self.plan["packets"]:
            self.reserve(category)
            self.fail(category + "-initial")
        state = run.load(self.log)
        self.assertTrue(state["systemic"])
        with self.assertRaisesRegex(ValueError, "All initial reviewers failed"):
            self.reserve("retry", category="correctness", retry_of="correctness-initial")
        with self.assertRaisesRegex(ValueError, "All initial reviewers failed"):
            self.reserve("new-initial", category="correctness")
        with self.assertRaisesRegex(ValueError, "Systemic"):
            self.verify()
        self.finish("systemic")
        report = review_timing.load_report(self.log)
        self.assertTrue(report["finalization_verified"])
        self.assertIn("Review outcome: systemic", review_timing.render(report))
        self.assertIn("not review completion", review_timing.render(report))

    def test_last_validator_and_judge_and_unprocessed_result_prevent_finalization(self):
        self.initial_successes()
        self.reserve("judge", role="merge-adjudicator")
        self.reserve("validator", role="finding-validator")
        self.register("judge")
        self.register("validator")
        with self.assertRaisesRegex(ValueError, "pending"):
            self.verify()
        with self.assertRaisesRegex(ValueError, "finalized"):
            review_timing.load_report(self.log)
        self.terminal("judge")
        self.result("judge")
        with self.assertRaisesRegex(ValueError, "pending"):
            self.verify()
        self.terminal("validator")
        with self.assertRaisesRegex(ValueError, "every required"):
            self.verify()
        self.result("validator")
        self.verify()
        with self.assertRaisesRegex(ValueError, "optional posting"):
            run.finalize(self.log, "close-too-early", "complete")
        self.event("posting", outcome="skipped", receipt_file=None, source="Not requested")
        state = run.finalize(self.log, "closed", "complete")
        self.assertEqual(state["closed"]["outcome"], "complete")

    def test_file_existence_never_establishes_native_completion(self):
        self.reserve("security")
        self.register("security-initial")
        with self.assertRaisesRegex(ValueError, "native terminal notification"):
            self.result("security-initial")
        with self.assertRaisesRegex(ValueError, "Original native terminal"):
            self.event("terminal", assignment="security-initial", status="failed",
                       source="Missing report is not a native failure", native_at=None,
                       evidence_file=None, failure_kind="startup", work_started=False)
        self.assertEqual(run.load(self.log)["assignments"]["security-initial"]["status"], "registered")

    def test_missing_runtime_report_does_not_supply_startup_failure_evidence(self):
        self.reserve("security")
        self.complete("security-initial")
        self.reserve("correctness")
        self.fail("correctness-initial", startup=False)
        with self.assertRaisesRegex(ValueError, "immediate-startup"):
            self.reserve("retry", category="correctness", retry_of="correctness-initial")

    def test_started_review_cannot_be_relabelled_as_immediate_startup_failure(self):
        self.reserve("security")
        self.register("security-initial")
        self.event("work-started", assignment="security-initial", source="Native work-start fixture",
                   native_at=self.native_time(5), evidence_file=self.evidence("work-start"))
        before = self.log.read_bytes()
        with self.assertRaisesRegex(ValueError, "before any review work"):
            self.terminal("security-initial", status="failed", startup=True)
        self.assertEqual(self.log.read_bytes(), before)
        self.terminal("security-initial", status="failed", work=True)
        self.result("security-initial", outcome="failed", output=False, finalized=False)
        self.reserve("correctness")
        self.complete("correctness-initial")
        with self.assertRaisesRegex(ValueError, "immediate-startup"):
            self.reserve("retry", category="security", retry_of="security-initial")

    def test_existing_partial_file_prevents_retry_even_before_result_reference(self):
        self.reserve("security")
        self.complete("security-initial")
        self.reserve("correctness")
        self.fail("correctness-initial")
        Path(self.plan["packets"]["correctness"]["result_file"]).write_text("retained partial work")
        with self.assertRaisesRegex(ValueError, "Original output exists"):
            self.reserve("retry", category="correctness", retry_of="correctness-initial")

    def test_new_claim_validation_invalidates_earlier_assembly_without_retrying_reviewers(self):
        self.initial_successes()
        self.verify()
        self.event("posting", outcome="skipped", receipt_file=None, source="Not requested")
        self.reserve("claim-check", role="finding-validator", category="security")
        self.complete("claim-check")
        with self.assertRaisesRegex(ValueError, "final assembly"):
            run.finalize(self.log, "premature-close", "complete")
        state = self.finish()
        self.assertEqual(len(state["assignments"]), 3)
        self.assertEqual(sum(row["role"] == "category-reviewer"
                             for row in state["assignments"].values()), 2)

    def test_late_native_start_and_idempotent_delivery_preserve_terminal_status(self):
        self.reserve("security")
        self.register("security-initial")
        self.terminal("security-initial", work=True)
        event = {"id": "late-start", "type": "work-started", "data": {
            "assignment": "security-initial", "source": "Late native start notification",
            "native_at": self.native_time(10), "evidence_file": self.evidence("late-start")}}
        state = run.record(self.log, event)
        before = self.log.read_bytes()
        self.assertEqual(state["assignments"]["security-initial"]["status"], "completed")
        self.assertEqual(run.record(self.log, event)["event_count"], state["event_count"])
        self.assertEqual(self.log.read_bytes(), before)
        changed = copy.deepcopy(event)
        changed["data"]["source"] = "Changed delivery"
        with self.assertRaisesRegex(ValueError, "different data"):
            run.record(self.log, changed)
        self.result("security-initial")
        self.reserve("correctness")
        self.complete("correctness-initial")
        self.finish()
        closed = self.log.read_bytes()
        run.record(self.log, event)
        self.assertEqual(self.log.read_bytes(), closed)
        with self.assertRaisesRegex(ValueError, "already finalized"):
            self.event("usage", assignment="security-initial", source="Late usage", metrics={"tokens": 5})

    def test_conflicting_late_terminal_does_not_overwrite_failure(self):
        self.reserve("security")
        self.fail("security-initial")
        before = self.log.read_bytes()
        with self.assertRaisesRegex(ValueError, "already recorded"):
            self.terminal("security-initial")
        self.assertEqual(self.log.read_bytes(), before)

    def test_resume_reuses_initial_log_and_exact_reservation_delivery(self):
        state = self.reserve("security")
        before = self.log.read_bytes()
        resumed = run.init(self.log, self.plan, "fixture")
        self.assertEqual(state["head"], resumed["head"])
        self.assertEqual(self.log.read_bytes(), before)
        with self.assertRaisesRegex(ValueError, "already reserved"):
            self.reserve("security")

    def test_final_coverage_query_requires_closed_evidence_and_the_same_frozen_plan(self):
        self.initial_successes()
        with self.assertRaisesRegex(ValueError, "not finalized"):
            run.finalized_evidence(self.log, plan_identity=self.plan["identity"])
        self.finish()
        evidence = run.finalized_evidence(self.log, plan_identity=self.plan["identity"])
        self.assertTrue(evidence["complete"])
        self.assertEqual(evidence["head"], run.load(self.log)["head"])
        self.assertEqual(set(evidence["assignments"]), {"correctness-initial", "security-initial"})
        self.assertTrue(evidence["checks"]["sha256"])
        with self.assertRaisesRegex(ValueError, "different frozen plan"):
            run.finalized_evidence(self.log, plan_identity="another-plan")

    def test_boundary_and_symlink_rejections_preserve_original_files(self):
        bad = self.root / "run.jsonl"
        with self.assertRaisesRegex(ValueError, "outside the target"):
            run.init(bad, self.plan, "bad")
        self.assertFalse(bad.exists())
        (self.private / "link").symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "outside the target"):
            run.init(self.private / "link" / "run.jsonl", self.plan, "bad")
        self.reserve("security")
        self.register("security-initial")
        outside = self.evidence("outside")
        target_file = self.root / "private-looking.json"
        target_file.write_text("target content")
        Path(outside).unlink()
        Path(outside).symlink_to(target_file)
        with self.assertRaisesRegex(ValueError, "outside the target"):
            self.event("terminal", assignment="security-initial", status="completed",
                       source="Bad reference", native_at=None, evidence_file=outside,
                       failure_kind=None, work_started=True)
        self.assertEqual(target_file.read_text(), "target content")

    def test_changed_finalized_output_and_tampered_log_are_not_verified(self):
        self.initial_successes()
        self.finish()
        output = Path(self.plan["packets"]["security"]["result_file"])
        original = output.read_bytes()
        output.write_text("changed output")
        with self.assertRaisesRegex(ValueError, "evidence changed"):
            review_timing.load_report(self.log)
        output.write_bytes(original)
        lines = self.log.read_text().splitlines()
        tampered = json.loads(lines[-1])
        tampered["event"]["data"]["outcome"] = "incomplete"
        lines[-1] = json.dumps(tampered)
        self.log.write_text("\n".join(lines) + "\n")
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            run.load(self.log)

    def test_replay_rejects_invalid_lifecycle_even_with_recomputed_hashes(self):
        self.initial_successes()
        self.finish()
        records = [json.loads(line) for line in self.log.read_text().splitlines()]
        records[1]["event"]["data"]["role"] = "timing-agent"
        previous = None
        for record in records:
            record["previous"] = previous
            record["identity"] = run.digest({key: value for key, value in record.items() if key != "identity"})
            previous = record["identity"]
        self.log.write_text("".join(json.dumps(record) + "\n" for record in records))
        with self.assertRaisesRegex(ValueError, "Invalid role"):
            run.load(self.log)

    def test_unfinished_stage_blocks_timing_close_but_not_terminal_cleanup(self):
        self.initial_successes()
        self.event("stage", id="merge", name="final_merge", action="start", source="Assembly starts")
        self.verify()
        self.event("posting", outcome="skipped", receipt_file=None, source="Not requested")
        with self.assertRaisesRegex(ValueError, "stage intervals"):
            run.finalize(self.log, "closed", "complete")
        self.event("stage", id="merge", name="final_merge", action="finish", source="Assembly finished")
        run.finalize(self.log, "closed", "complete")
        self.assertTrue(review_timing.load_report(self.log)["finalization_verified"])

    def test_malformed_json_duplicate_keys_and_truncated_append_are_rejected(self):
        for value in ('{"id":"a","id":"b"}', '{"value":NaN}', '[] trailing'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                run.decode(value)
        for data in (None, [], "not an object"):
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, "must be an object"):
                run.record(self.log, {"id": "malformed", "type": "register", "data": data})
        before = self.log.read_bytes()
        with self.log.open("ab") as stream:
            stream.write(b'{"schema":1')
        with self.assertRaisesRegex(ValueError, "Incomplete run-log append"):
            run.load(self.log)
        self.assertEqual(self.log.read_bytes(), before + b'{"schema":1')

    def test_cli_uses_existing_log_and_reports_failures_without_model_calls(self):
        with patch("sys.stdout", new_callable=io.StringIO) as output:
            self.assertEqual(run.main(["inspect", str(self.log)]), 0)
            self.assertEqual(json.loads(output.getvalue())["run"], "fixture")
        with patch("sys.stderr", new_callable=io.StringIO) as error:
            self.assertEqual(run.main(["close", str(self.log), "--event-id", "early",
                                       "--outcome", "complete"]), 2)
            self.assertIn("unrecorded assignments", error.getvalue())

    @pytest.mark.process
    def test_bounded_cross_process_lock_recovers_with_same_event(self):
        context = multiprocessing.get_context("spawn")
        parent, child = context.Pipe()
        process = context.Process(target=hold_lock, args=(self.log, child))
        delivery = {"id": "blocked", "type": "stage", "data": {
            "id": "setup", "name": "setup", "action": "start", "source": "Fixture"}}
        process.start()
        try:
            self.assertTrue(parent.poll(10), "Lock holder failed to start")
            self.assertEqual(parent.recv(), "locked")
            with self.assertRaisesRegex(ValueError, "Run log is busy"):
                run.record(self.log, delivery, timeout=0)
            parent.send("release")
            process.join(10)
            self.assertEqual(process.exitcode, 0)
            state = run.record(self.log, delivery)
            self.assertEqual(state["stages"]["setup"]["status"], "running")
        finally:
            if process.is_alive():
                process.terminate()
                process.join(10)
            parent.close()
            child.close()


if __name__ == "__main__":
    unittest.main()
