"""Check category drafts between turns of the same native Claude process."""

import json
from pathlib import Path
from uuid import uuid4

import report_json
import review_assignments as records
import review_ledger as storage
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

    def send(self, process, prompt):
        self.message = str(uuid4())
        value = {"type": "user", "uuid": self.message, "session_id": self.job["session"],
                 "parent_tool_use_id": None, "message": {"role": "user", "content": prompt}}
        review_setup.retain(self.directory / f"input-{self.turn}.json", value)
        process.stdin.write((json.dumps(value) + "\n").encode())
        process.stdin.flush()

    def submission(self):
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
                    checked = records.checked_report_result({
                        "packet": packet, "worker": self.job["session"], "result": result})
                    value.update(status="valid", check=checked, json_repairs=repairs)
                except (ValueError, KeyError, TypeError) as error:
                    value.update(status="invalid", error=str(error))
            if value["status"] == "invalid":
                value["binding"] = report_binding(packet)
        except (OSError, ValueError, KeyError, TypeError) as error:
            value.update(status="unavailable", error=f"Report checker unavailable: {error}")
        review_setup.retain(self.directory / f"submission-{self.turn}.json", value)
        return value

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
        checked = self.submission()
        if checked["status"] != "invalid" or self.turn >= self.job["report_correction"]["limit"]:
            process.stdin.close()
            return
        prompt = (
            "Continue this same category assignment from your own retained context and progress. "
            "The report checker rejected your draft: " + checked["error"] + "\n"
            "Correct the same assigned draft at " + self.job["result_file"] + ". "
            "Use these exact top-level packet bindings: " + json.dumps(checked["binding"]) + ". "
            "The research.run_id identifies the evidence cache, not the report's run_id. "
            "Keep every finding, rejected hypothesis and actual source observation. Claim-source keys "
            "must name those existing claims, not new topic names. Do not invent evidence, rename a "
            "claim by guesswork or remove it to pass. Finish only missing work within this assignment; "
            "if evidence is genuinely unavailable, report that limitation and a partial outcome. "
            "Never restart discovery, launch workers, read sibling reports or change permissions. "
            "Run the supplied check-result helper before returning. Original draft bytes were retained "
            "by the controller; do not modify those copies.")
        self.turn += 1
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
