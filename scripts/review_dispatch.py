#!/usr/bin/env python3
"""Collect native review events and prepare next actions without launching workers."""

import argparse
import copy
import json
from pathlib import Path
import sys

import report_json
import review_assembly
import review_assessment
import review_compare
import review_coverage
import review_assignments as assignments
import review_ledger as storage
import review_options
import review_progress
import review_records
import review_run
import review_setup


require = assignments.require
EVENTS = {"register", "work-started", "terminal", "usage", "abandon"}
ARCHIVE_ROLES = {
    "category-reviewer": "reviewer", "report-adjudicator": "adjudicator",
    "merge-adjudicator": "adjudicator", "finding-validator": "validator", "coordinator": "coordinator",
    "publication-inspector": "validator",
}


class Dispatch:
    def __init__(self, manifest):
        self.manifest_path = Path(manifest).absolute()
        storage.external_directory(self.manifest_path.parent)
        self.manifest = review_setup.read(self.manifest_path)
        self.setup = review_setup.load(self.manifest["setup_file"])
        self.plan = review_setup.read(self.manifest["plan"])
        assignments.verify_plan(self.plan)
        require(self.plan["identity"] == self.manifest["plan_identity"], "Launch plan identity changed")
        self.private = Path(self.plan["request"]["scratch_directory"])
        require(self.private == Path(self.setup["records"]["scratch_directory"]) and
                self.manifest["records"] == self.setup["records"],
                "Manifest differs from the original setup storage")
        storage.external_directory(self.private, Path(self.plan["request"]["root"]))
        self.directory = storage.safe_path(self.private, "dispatch")
        self.config = review_options.read_configuration("review-code", self.setup["project"])
        self.log = self.manifest["run_log"]
        self.state = review_run.load(self.log) if self.log else None
        if self.state is not None:
            require(self.state["plan"] == self.plan, "Lifecycle log belongs to another plan")
        self.actions = []
        self.warnings = []
        self.pending_recoveries = set()

    def unavailable(self):
        frozen = self.plan["request"]["review_options"]["configuration"]
        if not self.config["skill_enabled"] or not self.config["dispatch_enabled"] or not frozen.get(
                "dispatch_enabled", True):
            return "Post-dispatch automation is disabled; preserve native work and use the direct protocols."
        if self.state is None or not self.config["run_log_enabled"]:
            return "Lifecycle logging is unavailable/disabled; use direct handoff helpers, never recreate the log."
        if not frozen.get("incremental_adjudication_enabled", True):
            return "This phase uses aggregate adjudication; retain its direct aggregate protocol."
        return None

    def record(self, event):
        self.state = review_run.record(self.log, event)

    def path(self, kind, key):
        return storage.safe_path(self.directory, kind + "-" + assignments.digest(key) + ".json")

    def retain(self, kind, key, value):
        path = self.path(kind, key)
        review_setup.retain(path, value)
        return str(path)

    def projection(self, kind, value):
        return self.retain(kind, value, value)

    def archive(self, row, *, result=False, provenance=None):
        if not self.manifest["records"]["enabled"]:
            return
        entry = {"role": ARCHIVE_ROLES[row["role"]], "assignment": row["assignment"],
                 "phase": self.plan["phase_id"], "worker": row["worker"], **(provenance or {})}
        if result and Path(row["result_file"]).exists():
            entry["result_file"] = row["result_file"]
        try:
            identity = storage.digest(report_json.read_bytes(entry["result_file"])) if "result_file" in entry else None
            key = {"entry": entry, "original_sha256": identity}
            receipt = self.path("archive", key)
            if receipt.exists():
                require(review_setup.read(receipt) == key, "Archive receipt changed")
                return
            recorded = review_records.record(self.manifest["records"]["directory"], entry)
            if recorded["enabled"]:
                review_setup.retain(receipt, key)
        except (OSError, ValueError, storage.LedgerError) as error:
            self.warnings.append({"assignment": row["assignment"], "archive_error": str(error),
                                  "recovery": "Retain the original and retry archive import; do not repeat review."})

    def ingest(self, event, provenance):
        review_run.validate_event(event)
        require(event["type"] in EVENTS, "Supply a native lifecycle event, not an allocation or acceptance event")
        require(isinstance(provenance, dict) and provenance.keys() <= {"observation", "harness"},
                "Provenance accepts observed model/effort and harness records only")
        review_records.observation(provenance.get("observation", {}), ("model", "effort"))
        review_records.observation(provenance.get("harness", {}), ("name", "version"))
        self.record(event)
        row = self.state["assignments"][event["data"]["assignment"]]
        self.archive(row, provenance=provenance)

    def packet(self, row):
        packet = assignments.derive_packet(
            self.plan, row["category"], row["assignment"], row["result_file"], row["scope_files"],
            recovery=row.get("coverage_recovery"))
        require(packet["identity"] == row["packet_identity"], "Reserved packet identity changed")
        return packet

    def original(self, row):
        path = review_run.private_path(row["result_file"], self.state["paths"])
        content = report_json.read_bytes(path)
        report, repairs = report_json.decode(
            content, recover=self.config["report_json_recovery_enabled"])
        return report, repairs, storage.digest(content)

    def attempt(self, row, report, repairs):
        terminal = row["terminal"]["data"] if row["terminal"] else None
        observation = {"kind": "native", "source": (
            terminal["evidence_file"] if terminal else row["registration"]["source"])}
        if terminal:
            observation.update(terminal_status=terminal["status"], source_description=terminal["source"])
            if terminal["failure_kind"] == "startup":
                observation.update(failure_stage="startup", review_started=False)
        if repairs:
            observation["json_repairs"] = repairs
        original = self.state["assignments"][row["coverage_recovery"]["attempt"]] if row.get(
            "coverage_recovery") else row
        return {"id": row["assignment"], "round": 1 if original["retry_of"] else 0,
                "packet": self.packet(row), "worker": row["worker"],
                "observation": observation, "result": report}

    def process_result(self, row, outcome, finalized, present):
        if row["result"] is not None:
            return
        self.record({
            "id": "dispatch-result-" + row["assignment"], "type": "result",
            "data": {"assignment": row["assignment"], "outcome": outcome, "finalized": finalized,
                     "output_file": row["result_file"] if present else None,
                     "source": "review_dispatch.py structural collection; not semantic acceptance"},
        })

    def recover(self, row, error):
        self.actions.append({
            "action": "recover-report", "assignment": row["assignment"], "role": row["role"],
            "result_file": row["result_file"], "error": str(error),
            "recovery": "Preserve the original and repair only its representation through PACKETS.md. "
                        "Missing evidence stays incomplete. Never rerun discovery or alter an archived result.",
        })

    def incomplete_supplement(self, row, attempt):
        if not row.get("coverage_recovery") or row["status"] != "completed" or not isinstance(
                attempt["result"], dict) or attempt["result"].get("outcome") != "complete":
            return False
        partial = {**attempt, "result": {**attempt["result"], "outcome": "partial"}}
        try:
            assignments.check_report(self.plan, partial)
        except (ValueError, KeyError, TypeError):
            return False
        progress = attempt["packet"].get("progress_file")
        if progress and Path(progress).exists():
            from review_work import status

            try:
                retained = status(attempt["packet"])
            except (OSError, ValueError, KeyError, TypeError):
                return False
            if retained["unavailable"]:
                return False
            repaired = copy.deepcopy(attempt)
            reads = {row["path"]: row for row in repaired["result"]["coverage"].get("read_log", [])}
            reads.update({row["path"]: row for row in retained["read_log"]})
            repaired["result"]["coverage"]["read_log"] = list(reads.values())
            try:
                assignments.check_report(self.plan, repaired)
            except (ValueError, KeyError, TypeError):
                pass
            else:
                return False
        return True

    def collect_rejected_supplement(self, row, receipt):
        assignments.verify_identity(receipt)
        self.verify_collection(row, receipt)
        self.process_result(row, "incomplete", False, True)
        self.archive(row, result=True)
        self.warnings.append({
            "assignment": row["assignment"], "rejected_output": row["result_file"],
            "error": receipt["error"],
            "disposition": "Supplement ended without required completion evidence; retain the rejected "
                           "output and original coverage gap, and merge the settled original findings.",
        })
        return receipt["attempt"], False

    def collect_reviewer(self, row):
        if row["terminal"] is None:
            return self.attempt(row, None, None), False
        if row.get("coverage_recovery") and row["worker"] is None and row["status"] in ("failed", "cancelled"):
            present = Path(row["result_file"]).exists()
            self.process_result(row, row["status"], False, present)
            self.archive(row, result=present)
            if present:
                self.warnings.append({
                    "assignment": row["assignment"], "result_file": row["result_file"],
                    "reason": "Retained output cannot establish continuation coverage without an observed session.",
                })
            return self.attempt(row, None, None), False
        rejected = self.path("rejected-review", row["assignment"])
        if rejected.exists():
            return self.collect_rejected_supplement(row, review_setup.read(rejected))
        receipt_path = self.path("review", row["assignment"])
        if receipt_path.exists():
            receipt = review_setup.read(receipt_path)
            assignments.verify_identity(receipt)
            self.verify_collection(row, receipt)
        else:
            attempt = None
            try:
                report, repairs, identity = self.original(row)
                attempt = self.attempt(row, report, repairs)
                check = assignments.check_report(self.plan, attempt)
                receipt = assignments.seal({"attempt": attempt, "check": check, "sha256": identity})
            except FileNotFoundError as error:
                if row["status"] in ("failed", "cancelled"):
                    self.process_result(row, row["status"], False, False)
                    return self.attempt(row, None, None), False
                self.recover(row, error)
                return self.attempt(row, None, None), False
            except (OSError, ValueError, KeyError, TypeError) as error:
                if attempt is not None and self.incomplete_supplement(row, attempt):
                    receipt = assignments.seal({"attempt": attempt, "sha256": identity, "error": str(error)})
                    review_setup.retain(rejected, receipt)
                    return self.collect_rejected_supplement(row, receipt)
                self.archive(row, result=True)
                self.recover(row, error)
                return self.attempt(row, None, None), False
            review_setup.retain(receipt_path, receipt)
        complete = receipt["check"]["structurally_complete"] and row["status"] == "completed"
        outcome = ("complete" if complete else "incomplete") if row["status"] == "completed" else row["status"]
        self.process_result(row, outcome, complete, True)
        self.archive(row, result=True)
        if row["status"] != "completed":
            self.recover(row, "Native work did not complete; retained report needs explicit partial-evidence handling")
        return receipt["attempt"], row["status"] == "completed" or bool(row.get("coverage_recovery"))

    def verify_collection(self, row, receipt):
        content = report_json.read_bytes(review_run.private_path(row["result_file"], self.state["paths"]))
        require(storage.digest(content) == receipt["sha256"],
                "Collected original changed; restore the retained bytes instead of reassessing modified output")
        require(receipt["attempt"]["worker"] == row["worker"] and
                receipt["attempt"]["packet"] == self.packet(row), "Collected assignment changed")

    def job(self, role, key, inputs, *, attempt=None, category=None):
        assignment = role + "-" + assignments.digest(key)
        descriptor = self.path("job", assignment)
        if descriptor.exists():
            job = review_setup.read(descriptor)
            assignments.verify_identity(job)
            require(job["key"] == key and job["inputs"] == inputs, "Retained assessment inputs changed")
            packet = review_setup.read(job["packet"])
            assignments.verify_identity(packet)
            require(packet["identity"] == job["packet_identity"], "Retained assessment packet changed")
        else:
            result_file = str(self.path("output", assignment))
            packet = assignments.assessment_packet(
                self.plan, role, assignment, result_file, inputs, attempt=attempt)
            packet_path = self.retain("packet", assignment, packet)
            job = assignments.seal({
                "key": key, "inputs": inputs, "assignment": assignment, "role": role,
                "category": category, "packet": packet_path, "packet_identity": packet["identity"],
                "result_file": result_file,
                "prompt": assignments.launch_prompt(packet_path, role, compact=True)})
            review_setup.retain(descriptor, job)
        self.record({
            "id": "dispatch-reserve-" + assignment, "type": "reserve",
            "data": {key: job[key] for key in ("assignment", "role", "category", "result_file")} |
                    {"retry_of": None, "required": True},
        })
        return job

    def assessment_job(self, attempt):
        packet_file = self.retain("packet", attempt["id"], attempt["packet"])
        attempt_file = self.retain("attempt", attempt["id"], attempt)
        check_file = str(self.path("review", attempt["id"]))
        return self.job("report-adjudicator", attempt["id"],
                        [packet_file, attempt_file, attempt["packet"]["result_file"], check_file],
                        attempt=attempt, category=attempt["packet"]["review_type"])

    def collect_assessment(self, job, attempt):
        row = self.state["assignments"][job["assignment"]]
        if row["terminal"] is None:
            return None
        receipt_path = self.path("assessment", job["assignment"])
        try:
            if receipt_path.exists():
                receipt = review_setup.read(receipt_path)
                assignments.verify_identity(receipt)
                content = report_json.read_bytes(row["result_file"])
                require(storage.digest(content) == receipt["sha256"], "Original assessment changed")
                bound = receipt["bound"]
                require(bound["worker"] == row["worker"] and
                        bound["source_assessment"]["packet_identity"] == job["packet_identity"],
                        "Retained assessment belongs to another native assignment")
            else:
                report, repairs, identity = self.original(row)
                bound = review_progress.bind_assessment(
                    review_setup.read(job["packet"]), attempt, report, row["worker"],
                    legacy=self.plan.get("assessment_contract", 0) == 0)
                receipt = assignments.seal({"bound": bound, "json_repairs": repairs, "sha256": identity})
                review_setup.retain(receipt_path, receipt)
            review_progress.checked_assessment(bound, attempt)
            complete = row["status"] == "completed"
            outcome = ("complete" if complete else "incomplete") if row["status"] == "completed" else row["status"]
            self.process_result(row, outcome, complete, True)
            self.archive(row, result=True)
            if row["status"] == "completed":
                return self.validate_claims(attempt, bound)
            self.recover(row, "Native assessment failed or was cancelled; preserve its partial evidence")
        except FileNotFoundError as error:
            if row["status"] in ("failed", "cancelled"):
                self.process_result(row, row["status"], False, False)
            self.recover(row, error)
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.archive(row, result=True)
            self.recover(row, error)
        return None

    def prepare_recovery(self, attempt, report):
        if not self.config.get("coverage_recovery_enabled", False) or any(
                row["validation"] == "pending" for row in report["assessments"]):
            return
        if not self.continuation_enabled():
            return
        descriptor = review_coverage.descriptor(self.plan, attempt, report, same_reviewer=True)
        if descriptor is None:
            return
        self.pending_recoveries.add(attempt["id"])
        assignment = "coverage-" + assignments.digest(attempt["id"])
        path = self.path("job", assignment)
        created = not path.exists()
        filename = str(self.path("output", assignment))
        packet = review_coverage.packet(self.plan, attempt, report, assignment, filename, same_reviewer=True)
        packet_path = self.retain("packet", assignment, packet)
        job = assignments.seal({
            "assignment": assignment, "role": "category-reviewer", "category": packet["review_type"],
            "packet": packet_path, "packet_identity": packet["identity"], "result_file": filename,
            "continue_from": attempt["id"],
            "prompt": assignments.launch_prompt(packet_path, "category-reviewer", compact=True) +
                      "\nContinue your original category assignment in this same session. "
                      "Complete only the named missing source work, retaining your original findings, "
                      "rejected hypotheses and read evidence. Do not rediscover completed work. "
                      "Put completion evidence for original claim keys in coverage.parent_completion: "
                      "claim_sources, boundary_traces and boundary_coverage use their usual shapes. "
                      "Do not copy original findings into this continuation's candidates. "
                      "The earlier report remains immutable; write only this continuation's assigned result."})
        review_setup.retain(path, job)
        self.record({
            "id": "dispatch-reserve-" + assignment, "type": "reserve",
            "data": {key: job[key] for key in ("assignment", "role", "category", "result_file")} |
                    {"required": True, "retry_of": None, "coverage_recovery": descriptor},
        })
        self.pending_recoveries.discard(attempt["id"])
        self.launch_action(job, created=created)

    def continuation_enabled(self):
        return all(config.get("native_continuation_enabled", False) for config in (
            self.config, self.plan["request"]["review_options"]["configuration"]))

    def validate_claims(self, attempt, report):
        pending = [row["key"] for row in report["assessments"] if row["validation"] == "pending"]
        if not pending:
            return report
        subset = copy.deepcopy(attempt)
        subset["result"]["candidates"] = [
            row for row in subset["result"]["candidates"] if row["key"] in pending]
        original_job = review_setup.read(
            self.path("job", "report-adjudicator-" + assignments.digest(attempt["id"])))
        inputs = {
            "attempt": subset, "assessment": report, "keys": pending,
            "contract": (
                "Validate only the named pending claims independently against source. Return coverage, evidence "
                "and decisions using the decision contract below, one per named key. Do not review the category "
                "again or change other assessments. Unavailable evidence may remain pending. The controller "
                "preserves the original report coverage and binds your actual native identity."),
            "decision_contract": review_setup.read(original_job["packet"])[
                "instruction_set"]["output_contract"],
        }
        source = self.retain("validation-input", report, inputs)
        key = {"attempt": attempt["id"], "assessment": assignments.digest(report)}
        assignment = "finding-validator-" + assignments.digest(key)
        created = not self.path("job", assignment).exists()
        job = self.job("finding-validator", key, [source], category=attempt["packet"]["review_type"])
        self.launch_action(job, created=created)
        row = self.state["assignments"][job["assignment"]]
        if row["terminal"] is None:
            return report
        try:
            if row["status"] != "completed":
                self.process_result(row, row["status"], False, Path(row["result_file"]).exists())
                return report
            draft, repairs, identity = self.original(row)
            expanded = review_assessment.expand(subset, draft) if self.plan.get("decision_contract") == 1 else draft
            review_progress.checked_assessment(
                {**expanded, **review_progress.assessment_binding(subset)}, subset, require_coverage=False)
            judgments = {item["key"]: item for item in expanded["assessments"]}
            settled = all(item["validation"] != "pending" for item in judgments.values())
            bound = {**copy.deepcopy(report), "assessments": [
                judgments.get(item["key"], item) for item in report["assessments"]],
                "claim_validation": {"worker": row["worker"], "packet_identity": job["packet_identity"],
                                     "original_assessment": assignments.digest(report),
                                     "assessment": report,
                                     "result_identity": identity, "json_repairs": repairs}}
            receipt = self.retain("validation", bound, bound)
            self.process_result(row, "complete" if settled else "incomplete", settled, True)
            self.archive(row, result=True)
            return review_setup.read(receipt)
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.recover(row, error)
            return report

    def launch_action(self, job, *, created):
        row = self.state["assignments"][job["assignment"]]
        if row["status"] == "reserved":
            self.actions.append({
                **{key: job[key] for key in ("assignment", "role", "category", "packet", "result_file", "prompt")},
                **({"continue_from": job["continue_from"]} if "continue_from" in job else {}),
                "action": "launch-native" if created else "reconcile-native",
                "selection_role": ("reviewer" if job["role"] == "category-reviewer" else
                                   "validator" if job["role"] == "finding-validator" else "lead"),
                "recovery": "Use native dispatch only. A retained reservation is not permission to relaunch.",
            })

    def project_handoff(self, attempts, reports):
        active = {}
        for attempt in attempts:
            row = self.state["assignments"][attempt["id"]]
            if row.get("coverage_recovery") and self.path("rejected-review", row["assignment"]).exists():
                continue
            if row.get("coverage_recovery") and row["status"] in ("failed", "cancelled") and (
                    attempt["result"] is None):
                continue
            assessment = self.state["assignments"].get("report-adjudicator-" + assignments.digest(attempt["id"]))
            if row.get("coverage_recovery") and assessment is not None and assessment["status"] in (
                    "failed", "cancelled"):
                continue
            keys = active.setdefault(row["category"], [])
            if row["retry_of"] in keys:
                keys.remove(row["retry_of"])
            keys.append(attempt["id"])
        initial = [self.state["assignments"].get(key) for key in self.state["initial"]]
        history_complete = all(row and row["result"] is not None for row in initial)
        others = [
            {"role": "validator" if row["role"] == "finding-validator" else "adjudicator",
             "worker": row["worker"]}
            for row in self.state["assignments"].values()
            if row["role"] in ("report-adjudicator", "merge-adjudicator", "finding-validator") and
            row["registration"] is not None
        ]
        return ({"history_complete": history_complete, "attempts": attempts,
                 "active": active, "other_workers": others},
                {"reports": reports, "merge": None})

    def prepare_merge(self, handoff, adjudication, progress, posting):
        if not progress["merge_ready"]:
            return None
        if not assignments.assembly_enabled(self.plan["request"]):
            self.actions.append({"action": "merge-direct", "reason": "Code assembly is disabled for this phase."})
            return None
        decision_path = self.path("posting", self.plan["identity"])
        if decision_path.exists():
            saved = review_setup.read(decision_path)
            require(posting is None or posting == saved, "Frozen posting decision changed")
            posting = saved
        skip = isinstance(posting, dict) and set(posting) == {"skip"}
        if skip:
            assignments.text(posting["skip"], "Posting skip reason")
        input_path = self.path("merge-input", self.plan["identity"])
        if input_path.exists():
            previous = review_setup.read(input_path)
            posting_context = previous["posting"]
            if posting is not None and not skip:
                require(posting_context == {key: posting[key] for key in
                                           ("base", "reviewed_commit", "merge_base", "prior_threads")},
                        "Frozen posting context changed; retain the prepared merge")
        elif self.plan["request"]["review_options"].get("effective_post_comments") and posting is None and (
                progress["coverage_complete"]):
            self.actions.append({"action": "posting-context", "reason": "Supply POSTING.md's eligible context "
                                 "or an explicit ineligible/skipped decision before merge preparation."})
            return None
        else:
            posting_context = None if posting is None or skip else {
                key: posting[key] for key in ("base", "reviewed_commit", "merge_base", "prior_threads")}
        if posting is not None:
            review_setup.retain(decision_path, posting)
        merge_input = review_assembly.prepare(
            self.plan, handoff, adjudication["reports"], posting=posting_context)
        review_setup.retain(input_path, merge_input)
        assignment = "merge-adjudicator-" + assignments.digest(self.plan["identity"])
        created = not self.path("job", assignment).exists()
        job = self.job("merge-adjudicator", self.plan["identity"], [str(input_path)])
        self.launch_action(job, created=created)
        row = self.state["assignments"][job["assignment"]]
        if row["terminal"] is not None:
            self.archive(row, result=True)
            self.collect_merge(job, handoff, adjudication, merge_input)
        return str(input_path)

    def merge_judgment(self, row, merge_input):
        path = self.path("judgment", row["assignment"])
        receipt, replace_invalid = None, False
        if path.exists():
            receipt = review_setup.read(path)
            assignments.verify_identity(receipt)
            try:
                review_assembly.assemble(merge_input, receipt["judgment"])
            except (ValueError, KeyError, TypeError):
                self.projection("rejected-judgment", receipt)
                receipt, replace_invalid = None, True
        if receipt is not None:
            content = report_json.read_bytes(row["result_file"])
            require(storage.digest(content) == receipt["original_sha256"], "Original merge judgment changed")
            judgment = receipt["judgment"]
            require(judgment["worker"] == row["worker"], "Retained merge has a different native worker")
        else:
            content = report_json.read_bytes(row["result_file"])
            identity = storage.digest(content)
            self.retain("merge-submission", [row["assignment"], identity],
                        {"original_sha256": identity, "content": content.decode("utf-8")})
            draft, repairs = report_json.decode(content, recover=self.config["report_json_recovery_enabled"])
            require(draft.get("worker") in (None, row["worker"]), "Merge reports a different worker identity")
            judgment = {**draft, "worker": row["worker"]}
            receipt = assignments.seal({"original_sha256": identity, "json_repairs": repairs,
                                       "reported_worker": draft.get("worker"), "judgment": judgment})
        return judgment, receipt, replace_invalid

    def collect_merge(self, job, handoff, adjudication, merge_input):
        row = self.state["assignments"][job["assignment"]]
        try:
            if row["status"] != "completed":
                self.process_result(row, row["status"], False, Path(row["result_file"]).exists())
                self.recover(row, "Native merge did not complete; retain evidence and deliver incomplete")
                return
            judgment, receipt, replace_invalid = self.merge_judgment(row, merge_input)
            assembled = review_assembly.consolidate(
                self.plan, handoff, adjudication, judgment, posting=merge_input["posting"])
            save = review_setup.save if replace_invalid else review_setup.retain
            save(self.path("judgment", row["assignment"]), receipt)
            handback = self.projection("handback", assembled)
            checks = assignments.check(self.plan, handoff, assembled["adjudication"])
            try:
                source_check = review_setup.verify_sources(self.setup)
            except (OSError, ValueError, storage.LedgerError) as error:
                source_check = {"source_integrity": "unavailable-or-changed", "error": str(error)}
            complete = judgment["outcome"] == "complete"
            self.process_result(row, "complete" if complete else "incomplete", complete, True)
            complete = checks["structurally_complete"] and source_check["source_integrity"] == "unchanged" and all(
                item["result"] is not None and item["result"]["outcome"] == "complete"
                for item in self.state["assignments"].values()
                if item["required"] and item["role"] != "category-reviewer")
            checked = self.projection("checks", {
                "structurally_complete": complete, "assignments": checks, "source": source_check})
            outcome = "complete" if complete else "incomplete"
            self.record({
                "id": "dispatch-verification-" + assignments.digest([handback, checked]),
                "type": "verification", "data": {"outcome": outcome, "assembly_file": handback,
                    "checks_file": checked, "source": "Existing assembly, assignment and source checks"},
            })
            self.actions.append({
                "action": "finalize", "outcome": outcome, "handback": handback, "checks": checked,
                "adjudication": self.projection("adjudication", assembled["adjudication"]),
                "reason": "Complete permitted posting, terminal cleanup, optional native lifecycle import "
                          "and log closure before rendering timing. No extra review pass.",
            })
            comparison = review_compare.availability(self.setup["project"])
            if comparison["status"] == "unavailable":
                self.warnings.append({"comparison": comparison})
            if comparison["status"] == "enabled":
                self.actions[-1]["comparison_inputs"] = {
                    "run": self.state["run"], "plan": self.manifest["plan"],
                    "handoff": self.projection("handoff", handoff),
                    "adjudication": self.actions[-1]["adjudication"], "run_log": self.log}
                self.actions[-1]["comparison_command"] = [
                    "python3", "-B", str(Path(review_compare.__file__).resolve()),
                    "--project", self.setup["project"], "capture", "--run", self.state["run"],
                    "--plan", self.manifest["plan"], "--handoff", self.projection("handoff", handoff),
                    "--adjudication", self.actions[-1]["adjudication"], "--run-log", self.log,
                    "--output", str(self.path("comparison", self.plan["identity"])),
                ]
        except (OSError, ValueError, KeyError, TypeError, storage.LedgerError) as error:
            self.recover(row, error)

    def advance(self, posting=None):
        if self.state["closed"] is not None:
            return {"status": "closed", "run_log": self.log, "head": self.state["head"],
                    "outcome": self.state["closed"], "actions": [], "warnings": self.warnings}
        attempts, reports = [], []
        if not self.config.get("coverage_recovery_enabled", False) or not self.continuation_enabled():
            self.actions.extend({
                "action": "reconcile-disabled-recovery", "assignment": row["assignment"],
                "reason": "Coverage recovery or native continuation is disabled.",
                "recovery": "Abandon only with positive evidence that native launch never started. "
                            "Otherwise collect the existing native job; never replace the reviewer.",
            } for row in self.state["assignments"].values()
                if row.get("coverage_recovery") and row["status"] == "reserved")
        reviewers = [row for row in self.state["assignments"].values()
                     if row["role"] == "category-reviewer" and row["registration"] is not None]
        reviewers.sort(key=lambda row: row["registration"]["at"])
        for row in reviewers:
            try:
                attempt, usable = self.collect_reviewer(row)
                attempts.append(attempt)
                if not usable:
                    continue
                assignment = "report-adjudicator-" + assignments.digest(attempt["id"])
                created = not self.path("job", assignment).exists()
                job = self.assessment_job(attempt)
                assessment = self.collect_assessment(job, attempt)
                if assessment is not None:
                    reports.append(assessment)
                    self.prepare_recovery(attempt, assessment)
                self.launch_action(job, created=created)
            except (OSError, ValueError, KeyError, TypeError, storage.LedgerError) as error:
                self.recover(row, error)
        handoff, adjudication = self.project_handoff(attempts, reports)
        progress = review_progress.progress(self.plan, handoff, adjudication)
        if self.pending_recoveries or any(row.get("coverage_recovery") and (
                row["status"] in ("reserved", "registered") or row["result"] is None)
               for row in self.state["assignments"].values()):
            progress["merge_ready"] = False
        try:
            merge_input = self.prepare_merge(handoff, adjudication, progress, posting)
        except (OSError, ValueError, KeyError, TypeError, storage.LedgerError) as error:
            merge_input = None
            self.actions.append({"action": "recover-merge-input", "error": str(error),
                                 "recovery": "Retain completed assessments; correct merge inputs without rediscovery."})
        handoff, adjudication = self.project_handoff(attempts, reports)
        handoff_file = self.projection("handoff", handoff)
        adjudication_file = self.projection("adjudication", adjudication)
        waiting = [row["assignment"] for row in self.state["assignments"].values()
                   if row["status"] == "registered"]
        return {
            "status": "actions" if self.actions else "waiting" if waiting else "incomplete",
            "run_log": self.log, "head": self.state["head"], "plan": self.manifest["plan"],
            "handoff": handoff_file, "adjudication": adjudication_file, "merge_input": merge_input,
            "progress": progress, "actions": self.actions, "waiting": waiting,
            "systemic": self.state["systemic"], "warnings": self.warnings,
            "selection": self.manifest["selection"],
            "failures": [{"assignment": row["assignment"], "status": row["status"],
                          "failure_kind": row["terminal"]["data"]["failure_kind"] if row["terminal"] else None}
                         for row in self.state["assignments"].values()
                         if row["status"] in ("failed", "cancelled", "not-launched")],
        }


def operate(manifest, event=None, *, provenance=None, posting=None):
    runtime = Dispatch(manifest)
    reason = runtime.unavailable()
    if reason:
        return {"enabled": False, "reason": reason, "actions": []}
    runtime.directory.mkdir(mode=0o700, exist_ok=True)
    with review_records.locked(runtime.directory):
        runtime.state = review_run.load(runtime.log)
        if event is not None:
            runtime.ingest(event, {} if provenance is None else provenance)
        return {"enabled": True, **runtime.advance(posting)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("manifest", type=Path, help="review_setup.py launches.json")
    parser.add_argument("--event", help="RUN.md native event JSON; '-' reads stdin")
    parser.add_argument("--provenance", type=Path, help="Observed harness/model metadata")
    parser.add_argument("--posting", type=Path, help="Frozen POSTING.md merge context")
    args = parser.parse_args(argv)
    try:
        event = report_json.strict_loads(sys.stdin.read()) if args.event == "-" else (
            review_setup.read(args.event) if args.event else None)
        result = operate(args.manifest, event,
                         provenance=review_setup.read(args.provenance) if args.provenance else None,
                         posting=review_setup.read(args.posting) if args.posting else None)
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, storage.LedgerError) as error:
        print(f"review-dispatch: {error}. Preserve native work and originals; retry the same event "
              "after recovering its inputs or use the direct packet/run helpers. Never rerun discovery.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
