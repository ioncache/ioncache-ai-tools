"""Offline Claude protocol fixture. No model, network, or external commands."""

import json
from pathlib import Path
import re
import sys


def draft(packet, fixture, turn):
    role = packet.get("role", "category-reviewer")
    if role == "category-reviewer":
        return fixture["reports"][packet["assignment"]]
    if role == "report-adjudicator":
        if "assessment_binding" not in packet:
            attempt = json.loads(Path(next(
                path for path in packet["inputs"] if "/attempt-" in path)).read_text())
            return {
                **fixture["legacy_bindings"][attempt["id"]], "worker": None,
                "coverage": "complete", "evidence": ["Offline legacy assessment fixture"],
                "assessments": [{"key": candidate["key"], **fixture["judgment"]}
                                for candidate in attempt["result"]["candidates"]],
            }
        report = fixture["reports"][packet["assessment_binding"]["attempt"]]
        return {
            "coverage": {"status": "complete"} if turn == 0 else "complete",
            "evidence": ["Offline assessment fixture"],
            "decisions": [{"key": candidate["key"], "judgment": fixture["judgment"]}
                          for candidate in report["candidates"]],
        }
    assert role == "merge-adjudicator"
    manifest = json.loads(Path(packet["inputs"][0]).read_text())
    decisions = [{"record": row["ref"], "reason": "Retain the original judgment"}
                 for row in manifest["records"]]
    if turn == 0:
        decisions[0]["reason_code"] = "duplicate"
    return {
        "schema": 1, "input_identity": manifest["identity"], "worker": None, "outcome": "complete",
        "summary": "Offline merge fixture", "evidence": ["Retained assessment fixtures"],
        "decisions": decisions,
    }


def main():
    assert sys.argv[sys.argv.index("--permission-mode") + 1] == "auto"
    session = sys.argv[sys.argv.index("--session-id") + 1]
    fixture = json.loads(Path(sys.argv[0]).with_suffix(".json").read_text())
    print(json.dumps({"type": "system", "subtype": "init", "session_id": session,
                      "permissionMode": "auto", "claude_code_version": "offline-fixture"}), flush=True)
    inputs = (sys.stdin if "--input-format" in sys.argv else [json.dumps({
        "message": {"content": sys.argv[sys.argv.index("--print") + 1]}})])
    packet = None
    for turn, line in enumerate(inputs):
        message = json.loads(line)
        if packet is None:
            descriptor = re.search(r"(?m)^IONCACHE_REVIEW_ASSIGNMENT=(\{[^\n]+\})",
                                   message["message"]["content"])
            packet = json.loads(Path(json.loads(descriptor[1])["packet"]).read_text())
        value = draft(packet, fixture, turn)
        Path(packet["result_file"]).write_text(json.dumps(value))
        print(json.dumps({"type": "result", "session_id": session, "uuid": str(turn),
                          "user_message_uuid": message.get("uuid"), "num_turns": 1,
                          "subtype": "success", "is_error": False, "permission_denials": []}), flush=True)


if __name__ == "__main__":
    main()
