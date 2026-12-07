"""Check drafts and continue only unfinished work in the original native session."""

import json
from pathlib import Path
from uuid import uuid4

import report_json
import review_assignments as records
import review_assembly
import review_ledger as storage
import review_progress
import review_setup


def report_binding(packet):
    return {**{key: packet[key] for key in (
        "assignment", "review_type", "snapshot", "run_id") if key in packet},
        "packet_identity": packet["identity"], "instruction_set": packet["instruction_set"]["identity"]}


class Correction:
    def __init__(self, directory, job):
        self.directory = directory
        self.job = job
        self.offset = 0
        self.turn = 0
        self.message = None
        self.handled = set()
        self.seen = set()
        self.last = None

    def send(self, process, prompt):
        self.message = str(uuid4())
        value = {"type": "user", "uuid": self.message, "session_id": self.job["session"],
                 "parent_tool_use_id": None, "message": {"role": "user", "content": prompt}}
        review_setup.retain(self.directory / f"input-{self.turn}.json", value)
        process.stdin.write((json.dumps(value) + "\n").encode())
        process.stdin.flush()

    def submission(self):
        if self.last is not None:
            return self.last
        configuration = self.job["report_correction"]
        original = None
        value = {"turn": self.turn, "status": "unavailable", "original": None, "error": None}
        try:
            packet = review_setup.read(configuration["packet"])
            records.verify_identity(packet)
            records.require(packet["identity"] == configuration["packet_identity"] and
                            packet["assignment"] == self.job["assignment"] and
                            packet["result_file"] == self.job["result_file"],
                            "Frozen report-check packet changed")
            attempt = merge_input = None
            if self.job["role"] == "report-adjudicator":
                attempt = review_setup.read(configuration["attempt"])
                records.require(review_progress.assessment_binding(attempt) == packet["assessment_binding"],
                                "Frozen assessment input changed")
            if self.job["role"] == "merge-adjudicator":
                merge_input = review_setup.read(configuration["merge_input"])
                records.verify_identity(merge_input)
                records.require(merge_input["identity"] == configuration["input_identity"] and
                                configuration["merge_input"] in packet["inputs"],
                                "Frozen merge input changed")
            try:
                original = report_json.read_bytes(Path(self.job["result_file"]))
            except FileNotFoundError:
                value.update(status="invalid", error="The assigned result file is missing.")
            if original is not None:
                path = self.directory / f"submission-{self.turn}.original"
                storage.atomic_write(path, original)
                value.update(original=str(path), sha256=storage.digest(original))
                try:
                    result, repairs = report_json.decode(original, recover=configuration["json_recovery"])
                    if merge_input is not None:
                        records.require(result.get("worker") in (None, self.job["session"]),
                                        "Merge reports a different worker identity")
                        checked = review_assembly.assemble(merge_input, {**result, "worker": self.job["session"]})
                    elif attempt is None:
                        checked = records.checked_report_result({
                            "packet": packet, "worker": self.job["session"], "result": result})
                    else:
                        checked = review_progress.bind_assessment(packet, attempt, result, self.job["session"])
                    value.update(status="valid", check=checked, json_repairs=repairs)
                    if self.job["role"] == "category-reviewer" and not checked["structurally_complete"]:
                        value.update(status="partial", error="Original category work remains incomplete: " +
                                     json.dumps(result.get("limitations", [])))
                except (ValueError, KeyError, TypeError) as error:
                    value.update(status="invalid", error=str(error))
            if self.job["role"] == "category-reviewer":
                value["binding"] = report_binding(packet)
        except (OSError, ValueError, KeyError, TypeError) as error:
            value.update(status="unavailable", error=f"Report checker unavailable: {error}")
        review_setup.retain(self.directory / f"submission-{self.turn}.json", value)
        self.last = value
        return value

    def followup(self, checked, *, interrupted=False):
        config = self.job["report_correction"]
        signature = (checked.get("sha256"), checked["status"], checked["error"], interrupted)
        permitted = (checked["status"] == "invalid" and config.get("format_recovery", True) or
                     checked["status"] == "partial" and config.get("coverage_recovery", False) or interrupted)
        if not permitted or checked["status"] == "unavailable" or self.turn >= config["limit"] or signature in self.seen:
            return None
        self.seen.add(signature)
        if self.job["role"] == "merge-adjudicator":
            instructions = (
                "Follow this merge packet's output_contract and frozen ASSEMBLY.md. Preserve the original "
                "input_identity, evidence and judgment. The envelope contains exactly schema, input_identity, "
                "worker, outcome, summary, evidence and decisions. Each decision contains record and reason, "
                "with only optional changes, duplicate_of and related. Assessment fields such as reason_code "
                "belong inside changes, not beside record; duplicate_of alone records a duplicate. "
                "Do not discard candidates or invent evidence to satisfy the checker. The controller binds "
                "your native worker identity and rechecks the complete assembly. ")
        elif self.job["role"] == "report-adjudicator":
            instructions = (
                "Follow this assessment packet's output_contract. coverage is the JSON string "
                "\"complete\" or \"incomplete\", never an object. Put coverage explanations in evidence. "
                "Preserve every candidate decision and substantive observation; do not copy identities "
                "from the original reviewer. The controller binds and checks this assessment. "
                "Do not run the category check-result helper on an assessment. "
                "Report genuinely missing evidence as incomplete coverage or unresolved claim judgments. ")
        else:
            instructions = (
                "Use these exact top-level packet bindings: " + json.dumps(checked["binding"]) + ". "
                "The research.run_id identifies the evidence cache, not the report's run_id. "
                "Keep every finding, rejected hypothesis and actual source observation. Claim-source keys "
                "must name those existing claims, not new topic names. Do not invent evidence, rename a "
                "claim by guesswork or remove it to pass. Finish only missing work within this assignment; "
                "if evidence is genuinely unavailable, report that limitation and a partial outcome. "
                "Run the supplied check-result helper before returning. ")
        prompt = (
            "Continue this same assignment from your own retained context and progress. " +
            ("The native process stopped before completion. " if interrupted else "") +
            "Remaining report work: " + (checked["error"] or "Confirm the interrupted work and finish its report.") + "\n"
            "Correct the same assigned draft at " + self.job["result_file"] + ". " + instructions +
            "Never restart discovery, launch workers, read sibling reports or change permissions. "
            "Original draft bytes were retained "
            "by the controller; do not modify those copies.")
        self.turn += 1
        self.last = None
        return prompt

    def respond(self, process, event):
        records.require(event.get("session_id") == self.job["session"],
                        "Report correction received a different native session")
        if event.get("user_message_uuid") not in (None, self.message):
            return
        key = event.get("uuid")
        if key is not None and key in self.handled:
            return
        if key is not None:
            self.handled.add(key)
        if event.get("subtype") != "success" or event.get("is_error"):
            process.stdin.close()
            return
        prompt = self.followup(self.submission())
        if prompt is None:
            process.stdin.close()
        else:
            self.send(process, prompt)

    def advance(self, process):
        if process.stdin.closed:
            return
        with (self.directory / "stdout.jsonl").open("rb") as stream:
            stream.seek(self.offset)
            while line := stream.readline(report_json.MAX_JSON_BYTES + 1):
                records.require(len(line) <= report_json.MAX_JSON_BYTES, "Native event exceeds supported size")
                if not line.endswith(b"\n"):
                    return
                self.offset = stream.tell()
                try:
                    event = report_json.strict_loads(line.decode())
                except (ValueError, UnicodeError):
                    continue
                if isinstance(event, dict) and event.get("type") == "result":
                    self.respond(process, event)
                    if process.stdin.closed:
                        return
