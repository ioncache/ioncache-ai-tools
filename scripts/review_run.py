#!/usr/bin/env python3
"""Append and replay private review lifecycle evidence. Never launch workers."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import stat
import sys
import time

from review_assignments import derive_packet, digest, require, strings, text, verify_packet, verify_plan


ROLES = ("coordinator", "category-reviewer", "report-adjudicator",
         "finding-validator", "merge-adjudicator", "publication-inspector")
TERMINAL = ("completed", "failed", "cancelled", "not-launched")
STAGES = ("setup", "adjudication", "final_merge", "posting")
MAX_BYTES = 64 * 1024 * 1024
LOCK_SECONDS = 2


def now():
    return datetime.now(timezone.utc).isoformat()


def object_pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def decode(content):
    def invalid(value):
        raise ValueError(f"Non-finite JSON value: {value}")
    try:
        return json.loads(content, object_pairs_hook=object_pairs, parse_constant=invalid)
    except RecursionError as error:
        raise ValueError("JSON nesting exceeds the parser limit") from error


def fields(value, required, optional=()):
    require(isinstance(value, dict) and set(required) <= value.keys() and
            value.keys() <= set(required) | set(optional), f"Expected fields: {', '.join(required)}")


def validate_event(event):
    fields(event, ("id", "type", "data"))
    text(event["type"], "Event type")
    require(isinstance(event["data"], dict), "Event data must be an object")
    return text(event["id"], "Event ID")


def instant(value):
    parsed = datetime.fromisoformat(text(value, "Timestamp"))
    require(parsed.utcoffset() is not None, "Timestamp requires an explicit timezone")
    return parsed.timestamp()


def sourced_time(value):
    fields(value, ("at", "source", "kind"))
    instant(value["at"])
    text(value["source"], "Timestamp source")
    require(value["kind"] in ("native", "observation"), "Invalid timestamp kind")
    return value


def observation(record, source):
    return {"at": record["recorded"], "source": source, "kind": "observation"}


def absolute(value):
    path = Path(text(value, "Absolute path"))
    require(path.is_absolute() and ".." not in path.parts, "Use an absolute path without '..'")
    return path


def boundaries(plan, log):
    request = plan["request"]
    root, private = (absolute(request[key]) for key in ("root", "scratch_directory"))
    require(root.is_dir() and private.is_dir(), "Target and private directories must already exist")
    return {"root": str(root), "private": str(private), "root_resolved": str(root.resolve()),
            "private_resolved": str(private.resolve()), "log": str(absolute(str(log)))}


def private_path(value, bounds):
    path = absolute(value)
    root, private = Path(bounds["root"]), Path(bounds["private"])
    resolved = path.resolve()
    require(str(root.resolve()) == bounds["root_resolved"] and
            str(private.resolve()) == bounds["private_resolved"], "Storage boundary changed")
    require(path != private and path.is_relative_to(private) and
            resolved.is_relative_to(Path(bounds["private_resolved"])) and
            not path.is_relative_to(root) and
            not resolved.is_relative_to(Path(bounds["root_resolved"])) and
            ".git" not in path.parts and ".git" not in resolved.parts,
            "Files must stay inside private storage and outside the target repository and Git metadata")
    return path


def regular_fd(path, flags):
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
                "Expected a regular, non-hardlinked file")
        return fd
    except BaseException:
        os.close(fd)
        raise


def file_reference(value, bounds):
    path = private_path(value, bounds)
    require(path.resolve() != Path(bounds["log"]).resolve(), "The run log is not an output file")
    fd = regular_fd(path, os.O_RDONLY)
    try:
        before = os.fstat(fd)
        require(before.st_size <= MAX_BYTES, "Evidence file exceeds the size limit")
        with os.fdopen(os.dup(fd), "rb") as stream:
            content = stream.read(MAX_BYTES + 1)
        after = os.fstat(fd)
        require(len(content) <= MAX_BYTES and
                (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns),
                "Evidence file changed during verification; retain a finalized copy")
        return {"path": str(path), "resolved": str(path.resolve()), "bytes": len(content),
                "sha256": hashlib.sha256(content).hexdigest()}
    finally:
        os.close(fd)


@contextmanager
def locked(path, *, create=False, timeout=LOCK_SECONDS):
    require(type(timeout) in (int, float) and math.isfinite(timeout) and 0 <= timeout <= 30,
            "Lock timeout must be between zero and 30 seconds")
    fd = regular_fd(path, os.O_RDWR | os.O_APPEND | (os.O_CREAT if create else 0))
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                require(time.monotonic() < deadline,
                        "Run log is busy; retry this same event after its writer finishes")
                time.sleep(min(0.02, max(0, deadline - time.monotonic())))
        require(os.fstat(fd).st_ino == path.stat().st_ino, "Run log was replaced while locking")
        yield fd
    finally:
        os.close(fd)


def read_records(fd, *, recovery_path=None, initialization=None):
    require(os.fstat(fd).st_size <= MAX_BYTES, "Run log exceeds the size limit")
    os.lseek(fd, 0, os.SEEK_SET)
    with os.fdopen(os.dup(fd), "rb") as stream:
        content = stream.read(MAX_BYTES + 1)
    require(len(content) <= MAX_BYTES, "Run log exceeds the size limit")
    if content and not content.endswith(b"\n"):
        require(recovery_path is not None,
                "Incomplete run-log append; run review_run.py recover LOG before resuming the same event")
        boundary = content.rfind(b"\n") + 1
        prefix, tail = content[:boundary], content[boundary:]
        if prefix:
            state = replay([decode(line) for line in prefix.splitlines()])
        else:
            require(initialization is not None,
                    "Incomplete initialization; retry init with the original frozen plan and run inputs")
            state = initialize_state({"event": {"data": initialization}, "recorded": now()})
        require(str(recovery_path) == state["paths"]["log"], "Run log moved; use its pinned location")
        import review_ledger

        archive = recovery_path.with_name(recovery_path.name + ".torn-" + hashlib.sha256(tail).hexdigest())
        if archive.exists():
            require(archive.read_bytes() == tail, "Torn-append archive changed")
        else:
            review_ledger.atomic_write(archive, tail)
        os.ftruncate(fd, boundary)
        os.fsync(fd)
        content = prefix
    return [decode(line) for line in content.splitlines()]


def reference_fields(event):
    return {key: value for key, value in event["data"].items()
            if key in ("evidence_file", "output_file", "assembly_file", "checks_file", "receipt_file")
            and value is not None}


def check_references(record, state, *, verify_files):
    require(isinstance(record["files"], dict), "File references must be an object")
    expected = reference_fields(record["event"])
    require(set(record["files"]) == set(expected), "Missing or unexpected file reference")
    for key, value in expected.items():
        ref = record["files"][key]
        fields(ref, ("path", "resolved", "bytes", "sha256"))
        path = private_path(value, state["paths"])
        require(ref["path"] == str(path) and ref["resolved"] == str(path.resolve()) and
                type(ref["bytes"]) is int and 0 <= ref["bytes"] <= MAX_BYTES and
                isinstance(ref["sha256"], str) and len(ref["sha256"]) == 64 and
                all(char in "0123456789abcdef" for char in ref["sha256"]), "Invalid file reference")
        if verify_files:
            require(file_reference(value, state["paths"]) == ref,
                    "Retained evidence changed or was replaced; recover the original, do not rerun reviewers")


def logging_enabled(plan):
    enabled = plan["request"]["review_options"]["configuration"].get("run_log_enabled", True)
    require(type(enabled) is bool, "run_log_enabled must be boolean")
    return enabled


def default_initial_packets(plan):
    return [plan["packets"][category] for category in strings(plan["required"], "Required categories")]


def initial_roster(data):
    plan = data["plan"]
    packets = data.get("initial_packets", default_initial_packets(plan))
    require(isinstance(packets, list), "Initial packets must be a list")
    required, initial, covered, destinations = set(plan["required"]), {}, {}, set()
    for packet in packets:
        verify_packet(plan, packet)
        category, key = packet["review_type"], packet["assignment"]
        require(category in required, "Initial roster contains an unrequired category")
        require(key not in initial, "Duplicate initial assignment")
        owned = set(packet["scope_files"])
        require(category not in covered or bool(owned) and not covered[category].intersection(owned),
                "Initial shards must have disjoint scope ownership within each category")
        destination = private_path(packet["result_file"], data["paths"]).resolve()
        require(destination not in destinations and destination != Path(data["paths"]["log"]).resolve(),
                "Initial packets need distinct output files separate from the run log")
        destinations.add(destination)
        covered.setdefault(category, set()).update(owned)
        initial[key] = {"category": category, "result_file": packet["result_file"],
                        "scope_files": packet["scope_files"], "packet_identity": packet["identity"]}
    require(set(covered) == required, "Initial roster must cover exactly the required categories")
    require(all(owned == set(plan["request"]["files"]) for owned in covered.values()),
            "Initial shards must cover the whole candidate union for every required category")
    return initial


def initialize_state(record):
    data = record["event"]["data"]
    fields(data, ("run", "plan", "paths", "posting_requested", "started", "limitations"), ("initial_packets",))
    text(data["run"], "Run identity")
    verify_plan(data["plan"])
    require(data["paths"] == boundaries(data["plan"], data["paths"]["log"]), "Changed run boundaries")
    private_path(data["paths"]["log"], data["paths"])
    require(type(data["posting_requested"]) is bool, "posting_requested must be boolean")
    sourced_time(data["started"])
    strings(data["limitations"], "Timing limitations")
    require(instant(data["started"]["at"]) <= instant(record["recorded"]),
            "Review start cannot follow initialization")
    return {**data, "limitations": list(data["limitations"]),
            "initial": initial_roster(data), "assignments": {}, "stages": {}, "waits": {},
            "verification": None, "posting": None, "closed": None, "systemic": False}


def assignment(state, data):
    key = text(data.get("assignment"), "Assignment")
    require(key in state["assignments"], "Reserve the assignment first; resume its existing record")
    return state["assignments"][key]


def successful_initial(state):
    return any(row["status"] == "completed" and row["result"] is not None and
               row["result"]["outcome"] == "complete"
               for key, row in state["assignments"].items() if key in state["initial"])


def reviewer_reservation(state, data):
    category, original = data["category"], data["retry_of"]
    require(category in state["plan"]["packets"], "Category is not in the frozen initial roster")
    require(not state["systemic"], "All initial reviewers failed; retain evidence and finalize incomplete")
    recovery = data.get("coverage_recovery")
    if recovery is not None:
        from review_coverage import is_continuation, validate

        validate(recovery)
        parent = state["assignments"].get(recovery["attempt"])
        require(state["plan"].get("coverage_contract", 0) == 1 and original is None and
                data["assignment"] not in state["initial"], "Recovery cannot replace an initial reviewer")
        require(parent is not None and parent["role"] == "category-reviewer" and
                parent["category"] == category and parent["packet_identity"] == recovery["packet_identity"] and
                parent["status"] == "completed" and parent["result"] is not None and
                (parent["result"]["outcome"] == "complete" or
                 is_continuation(recovery) and parent["result"]["outcome"] == "incomplete") and
                not parent.get("coverage_recovery"),
                "Recovery needs a completed original category report, not a discovery restart")
        require(not any(row.get("coverage_recovery", {}).get("attempt") == recovery["attempt"]
                        for row in state["assignments"].values()),
                "Only one coverage supplement is allowed for each original assignment")
        return
    if original is None:
        require(data["assignment"] in state["initial"] and
                {key: state["initial"][data["assignment"]][key] for key in ("category", "result_file")} ==
                {"category": category, "result_file": data["result_file"]},
                "Initial reviewer must use its frozen assignment and output; no second roster")
        return
    require(original in state["initial"] and state["initial"][original]["category"] == category,
            "Retry must reference the original initial reviewer in this run")
    require(data["assignment"] not in state["initial"], "Retry must not reuse any initial assignment ID")
    row = state["assignments"].get(original)
    require(row is not None and row["status"] == "failed" and
            row["terminal"]["data"]["failure_kind"] == "startup" and
            row["terminal"]["data"]["work_started"] is False and
            not row["work_started"] and row["result"] is not None and
            row["result"]["outcome"] == "failed" and row["result"]["output"] is None,
            "Retry requires processed native immediate-startup failure before any review work")
    require(successful_initial(state),
            "Wait for a successful initial reviewer; never retry an all-failed initial cohort")
    require(not any(item["retry_of"] == original for item in state["assignments"].values()),
            "Only one startup retry per failed initial shard is permitted in a run")


def reserve(state, record):
    data = record["event"]["data"]
    fields(data, ("assignment", "role", "category", "retry_of", "result_file", "required"),
           ("coverage_recovery",))
    key = text(data["assignment"], "Assignment")
    require(key not in state["assignments"], "Assignment already reserved; resume it without launching again")
    require(data["role"] in ROLES and type(data["required"]) is bool, "Invalid role or required flag")
    require(data["category"] is None or data["category"] in state["plan"]["packets"],
            "Unknown assignment category")
    if data["role"] == "category-reviewer":
        require(data["required"] is True, "Reviewer results must be processed")
        reviewer_reservation(state, data)
    else:
        require(data["retry_of"] is None and key not in state["initial"] and
                "coverage_recovery" not in data,
                "Non-review work cannot replace an initial reviewer")
    if data["result_file"] is not None:
        destination = private_path(data["result_file"], state["paths"]).resolve()
        require(destination != Path(state["paths"]["log"]).resolve(), "Output must not overwrite the run log")
        require(all(owner == key or Path(row["result_file"]).resolve() != destination
                    for owner, row in state["initial"].items()),
                "Output belongs to a frozen initial reviewer; use a distinct destination")
        require(all(row["result_file"] is None or Path(row["result_file"]).resolve() != destination
                    for row in state["assignments"].values()),
                "Assignments must retain distinct output files")
    require(not data["required"] or data["result_file"] is not None,
            "Required assignments need an output destination, even if the worker later fails")
    packet = None
    if data["role"] == "category-reviewer":
        recovery = data.get("coverage_recovery")
        original = None if recovery else state["initial"][data["retry_of"] or key]
        packet = derive_packet(state["plan"], data["category"], key, data["result_file"],
                               [] if recovery else original["scope_files"], recovery=recovery)
    state["assignments"][key] = {
        **data, "status": "reserved", "worker": None, "registration": None,
        "scope_files": packet["scope_files"] if packet else None,
        "packet_identity": packet["identity"] if packet else None,
        "queued": observation(record, "caller reservation observation"), "work_started": None,
        "terminal": None, "result": None, "usage": [],
    }
    state["verification"] = state["posting"] = None


def register(state, record):
    data = record["event"]["data"]
    fields(data, ("assignment", "worker", "source"), ("reconstructed",))
    require(type(data.get("reconstructed", False)) is bool, "reconstructed must be boolean")
    row = assignment(state, data)
    require(row["status"] == "reserved", "Assignment already registered; use the existing native identity")
    text(data["source"], "Native registration source")
    require(data["worker"] is None or isinstance(data["worker"], str) and data["worker"].strip(),
            "Native worker must be an observed identity or null for failed allocation")
    from review_coverage import is_continuation

    continuation = row.get("coverage_recovery", {})
    parent = state["assignments"].get(continuation.get("attempt"))
    if is_continuation(continuation):
        require(parent is not None and parent["terminal"] is not None and
                (data["worker"] is None or data["worker"] == parent["worker"]) and
                row["category"] == parent["category"],
                "Coverage continuation must retain its completed original reviewer session")
    require(data["worker"] is None or all(other["worker"] != data["worker"] or
            is_continuation(continuation) and other is parent
            for other in state["assignments"].values()), "Native worker identity reused")
    row.update(worker=data["worker"], status="registered", reconstructed=data.get("reconstructed", False),
               registration=observation(record, "caller registration observation: " + data["source"]))


def native_time(data):
    value = data["native_at"]
    if value is not None:
        sourced_time(value)
        require(value["kind"] == "native", "Native timestamp must be labelled native")
    return value


def work_started(state, record):
    data = record["event"]["data"]
    fields(data, ("assignment", "source", "native_at", "evidence_file"))
    row = assignment(state, data)
    text(data["source"], "Work-start evidence source")
    text(data["evidence_file"], "Original native work-start evidence file")
    require(record["files"]["evidence_file"]["bytes"] > 0, "Native evidence file cannot be empty")
    require(row["registration"] is not None and row["worker"] is not None,
            "Work start needs a registered native worker")
    require(row["work_started"] is None, "Work start already recorded")
    when = native_time(data)
    if row["terminal"] is not None:
        terminal = row["terminal"]["data"]
        require(terminal["work_started"] is not False, "Work-start evidence contradicts terminal evidence")
        require(when is not None and terminal["native_at"] is not None and
                instant(when["at"]) <= instant(terminal["native_at"]["at"]),
                "Late work-start delivery needs ordered native timestamps")
    row["work_started"] = when or observation(record, "caller work-start observation")


def terminal(state, record):
    data = record["event"]["data"]
    fields(data, ("assignment", "status", "source", "native_at", "evidence_file",
                  "failure_kind", "work_started"), ("model",))
    row = assignment(state, data)
    require(row["registration"] is not None and row["status"] not in TERMINAL,
            "Native terminal outcome already recorded or assignment not registered")
    require(data["status"] in TERMINAL[:-1], "Invalid native terminal status")
    text(data["source"], "Native terminal source")
    text(data["evidence_file"], "Original native terminal evidence file")
    require(record["files"]["evidence_file"]["bytes"] > 0, "Native evidence file cannot be empty")
    if "model" in data:
        fields(data["model"], ("name", "source"))
        text(data["model"]["name"], "Observed dispatched model")
        text(data["model"]["source"], "Model evidence source")
    when = native_time(data)
    started = row["work_started"]
    if when is not None and started is not None and started["kind"] == "native":
        require(instant(started["at"]) <= instant(when["at"]),
                "Work start and terminal evidence need ordered native timestamps")
    require(data["work_started"] is None or type(data["work_started"]) is bool,
            "work_started must be native true, false or unknown (null)")
    require(data["failure_kind"] in (None, "startup", "runtime"), "Invalid failure kind")
    require(data["status"] == "failed" or data["failure_kind"] is None,
            "Only failed outcomes have failure kinds")
    require(data["failure_kind"] != "startup" or
            data["work_started"] is False and row["work_started"] is None,
            "Startup failure must be immediate and before any review work")
    require(data["work_started"] is not False or row["work_started"] is None,
            "Terminal evidence contradicts recorded work")
    require(data["status"] != "completed" or row["worker"] is not None and
            data["work_started"] is not False, "Completed work needs a native worker")
    row["status"] = data["status"]
    row["terminal"] = {"data": data, "files": record["files"],
                       "observed": observation(record, "caller terminal-notification observation")}


def abandon(state, record):
    data = record["event"]["data"]
    fields(data, ("assignment", "reason"))
    row = assignment(state, data)
    require(row["status"] == "reserved", "Only never-dispatched reservations can be abandoned")
    text(data["reason"], "Abandonment reason")
    row["status"] = "not-launched"
    row["result"] = {"outcome": "unavailable", "output": None, "finalized": False,
                     "source": data["reason"], "collected": observation(record, "reservation abandoned")}


def result(state, record):
    data = record["event"]["data"]
    fields(data, ("assignment", "outcome", "output_file", "finalized", "source"))
    row = assignment(state, data)
    require(row["terminal"] is not None, "Result requires native terminal notification, not file existence")
    require(row["result"] is None, "Result already processed; retain original and use separate claim validation")
    require(data["outcome"] in ("complete", "incomplete", "failed", "cancelled", "unavailable") and
            type(data["finalized"]) is bool, "Invalid result outcome or finalized flag")
    text(data["source"], "Coordinator verification source")
    require(data["output_file"] is None or data["output_file"] == row["result_file"],
            "Result must use its reserved output file")
    require(not data["finalized"] or data["output_file"] is not None,
            "Finalized output needs a verified file reference")
    require(data["outcome"] != "complete" or row["status"] == "completed" and data["finalized"],
            "Complete result needs native completion and coordinator-verified finalized output")
    row["result"] = {**data, "output": record["files"].get("output_file"),
                     "collected": observation(record, "coordinator result-processing observation")}
    state["verification"] = state["posting"] = None


def usage(state, record):
    data = record["event"]["data"]
    fields(data, ("assignment", "source", "metrics"))
    row = assignment(state, data)
    text(data["source"], "Usage source")
    require(isinstance(data["metrics"], dict) and bool(data["metrics"]), "Usage needs reported metrics")
    for key, value in data["metrics"].items():
        text(key, "Usage metric")
        require(type(value) in (int, float) and math.isfinite(value) and value >= 0,
                "Usage metric must be finite and nonnegative")
    row["usage"].append(data)


def stage(state, record):
    data = record["event"]["data"]
    fields(data, ("id", "name", "action", "source"))
    key = text(data["id"], "Stage ID")
    require(data["name"] in STAGES and data["action"] in ("start", "finish", "skip"), "Invalid stage")
    text(data["source"], "Stage observation source")
    if data["action"] == "finish":
        row = state["stages"].get(key)
        require(row is not None and row["name"] == data["name"] and row["status"] == "running",
                "Finish the matching running stage")
        row.update(status="complete", finished=observation(record, data["source"]))
    else:
        require(key not in state["stages"], "Stage already recorded; use a distinct interval ID")
        state["stages"][key] = {
            "id": key, "name": data["name"], "status": "skipped" if data["action"] == "skip" else "running",
            "started": observation(record, data["source"]) if data["action"] == "start" else None,
            "finished": None,
        }


def settled(state):
    require(set(state["initial"]) <= state["assignments"].keys(),
            "Initial roster has unrecorded assignments; reserve and abandon undispatched work")
    require(all(row["status"] in TERMINAL for row in state["assignments"].values()),
            "Agents or reservations are pending; finish terminal cleanup using their existing identities")
    require(all(not row["required"] or row["result"] is not None
                for row in state["assignments"].values()), "Process every required terminal result")


def verification(state, record):
    data = record["event"]["data"]
    fields(data, ("outcome", "assembly_file", "checks_file", "source"))
    settled(state)
    require(data["outcome"] in ("complete", "incomplete"), "Invalid verification outcome")
    text(data["source"], "Final assembly/checks source")
    require(data["assembly_file"] is not None and data["checks_file"] is not None,
            "Retain final code assembly and check outputs, including incomplete-run diagnostics")
    if data["outcome"] == "complete":
        require(not state["systemic"], "Systemic initial failure cannot become a complete review")
        for original in state["initial"]:
            require(any(row["role"] == "category-reviewer" and
                        (key == original or row["retry_of"] == original or
                         row.get("coverage_recovery", {}).get("kind") == "same-reviewer" and
                         (row["coverage_recovery"]["attempt"] == original or
                          state["assignments"][row["coverage_recovery"]["attempt"]]["retry_of"] == original)) and
                        row["result"] is not None and row["result"]["outcome"] == "complete"
                        for key, row in state["assignments"].items()), "Initial shard coverage remains incomplete")
        require(all(not row["required"] or row["role"] == "category-reviewer" or
                    row["result"]["outcome"] == "complete" for row in state["assignments"].values()),
                "Required adjudication or validation remains incomplete")
    state["verification"] = {"data": data, "files": record["files"], "at": record["recorded"]}
    state["posting"] = None


def posting(state, record):
    data = record["event"]["data"]
    fields(data, ("outcome", "receipt_file", "source"))
    require(state["verification"] is not None, "Record final assembly and checks before posting completion")
    require(data["outcome"] in ("complete", "failed", "skipped"), "Invalid posting outcome")
    text(data["source"], "Posting outcome source")
    require(state["posting_requested"] or data["outcome"] == "skipped",
            "Posting was not requested; record skipped")
    require(data["outcome"] != "complete" or data["receipt_file"] is not None,
            "Completed posting requires its retained receipt")
    state["posting"] = {"data": data, "files": record["files"], "at": record["recorded"]}


def close_run(state, record):
    data = record["event"]["data"]
    fields(data, ("outcome",))
    settled(state)
    require(state["verification"] is not None and state["posting"] is not None,
            "Finish final assembly/checks and optional posting before closing review work")
    require(all(row["status"] != "running" for row in state["stages"].values()),
            "Finish recorded stage intervals before closing review work")
    require(data["outcome"] in ("complete", "incomplete", "systemic"), "Invalid run outcome")
    require(data["outcome"] != "complete" or state["verification"]["data"]["outcome"] == "complete",
            "Incomplete checks cannot yield review complete")
    require(not state["systemic"] or data["outcome"] == "systemic",
            "All initial reviewers failed; close with the systemic outcome")
    require(data["outcome"] != "systemic" or state["systemic"], "No systemic initial failure recorded")
    state["closed"] = {"outcome": data["outcome"], "at": record["recorded"],
                       "identity": record["identity"]}


def native_lifecycle(state, record):
    data = record["event"]["data"]
    fields(data, ("assignments", "evidence_file"))
    settled(state)
    require(isinstance(data["assignments"], dict), "Native assignments must be an object")
    for key, times in data["assignments"].items():
        require(key in state["assignments"], "Unknown native assignment")
        row = state["assignments"][key]
        require(row["status"] == "completed", "Native evidence cannot change terminal status")
        fields(times, ("started", "finished"), ("model",))
        for value in (times["started"], times["finished"]):
            require(sourced_time(value)["kind"] == "native", "Expected native timing evidence")
        if "model" in times:
            fields(times["model"], ("name", "source"))
            text(times["model"]["name"], "Observed dispatched model")
            text(times["model"]["source"], "Model evidence source")
        require(instant(times["started"]["at"]) <= instant(times["finished"]["at"]) <=
                instant(record["recorded"]), "Invalid native execution interval")
        require(row.get("native_lifecycle") in (None, times), "Conflicting native execution interval")
        row["native_lifecycle"] = times


HANDLERS = {"reserve": reserve, "register": register, "work-started": work_started,
            "terminal": terminal, "abandon": abandon, "result": result, "usage": usage,
            "stage": stage, "verification": verification, "posting": posting, "close": close_run,
            "native-lifecycle": native_lifecycle}


def replay(records, *, verify_files=True):
    state, previous, seen = None, None, set()
    for index, record in enumerate(records):
        fields(record, ("schema", "seq", "previous", "recorded", "event", "files", "identity"))
        require(type(record["schema"]) is int and record["schema"] == 1 and
                type(record["seq"]) is int and record["seq"] == index and record["previous"] == previous,
                "Broken run-log sequence")
        require(record["identity"] == digest({k: v for k, v in record.items() if k != "identity"}),
                "Run-log digest mismatch; preserve the original and recover retained evidence")
        instant(record["recorded"])
        event = record["event"]
        key = validate_event(event)
        require(key not in seen, "Duplicate persisted event ID")
        seen.add(key)
        if index == 0:
            require(event["type"] == "init" and record["files"] == {}, "Run log must begin with init")
            state = initialize_state(record)
        else:
            require(state["closed"] is None, "Run log already finalized; retain late evidence separately")
            require(event["type"] in HANDLERS, "Unknown lifecycle event")
            check_references(record, state, verify_files=verify_files)
            HANDLERS[event["type"]](state, record)
            initial = [state["assignments"].get(key) for key in state["initial"]]
            state["systemic"] = any(row is not None and row["status"] == "failed" for row in initial) and all(
                row is not None and row["status"] in ("failed", "cancelled", "not-launched")
                for row in initial)
        previous = record["identity"]
    require(state is not None, "Empty run log; initialize it from the original frozen plan")
    if any(record["event"]["type"] == "native-lifecycle" for record in records):
        missing = [key for key, row in state["assignments"].items()
                   if row["worker"] is not None and not row.get("native_lifecycle")]
        if missing:
            note = "Native lifecycle unavailable for " + ", ".join(missing) + "; retain labelled observations."
            if note not in state["limitations"]:
                state["limitations"].append(note)
    state["head"] = previous
    state["event_count"] = len(records)
    return state


def append_record(fd, records, event, files):
    value = {"schema": 1, "seq": len(records),
             "previous": records[-1]["identity"] if records else None,
             "recorded": now(), "event": event, "files": files}
    value["identity"] = digest(value)
    state = replay([*records, value])
    content = (json.dumps(value, separators=(",", ":"), allow_nan=False) + "\n").encode()
    require(os.fstat(fd).st_size + len(content) <= MAX_BYTES, "Run log exceeds the size limit")
    view = memoryview(content)
    while view:
        count = os.write(fd, view)
        require(count > 0, "Could not append run event")
        view = view[count:]
    os.fsync(fd)
    return state


def init(log, plan, run, *, started=None, posting_requested=False, limitations=(), initial_packets=None):
    verify_plan(plan)
    if not logging_enabled(plan):
        return {"enabled": False, "run": run, "seconds": None,
                "reason": "Run logging disabled; final timing unavailable. No-rerun and terminal cleanup rules remain."}
    paths = boundaries(plan, log)
    path = private_path(str(log), paths)
    data = {"run": run, "plan": plan, "paths": paths, "posting_requested": posting_requested,
            "started": started, "limitations": list(limitations),
            "initial_packets": default_initial_packets(plan) if initial_packets is None else initial_packets}
    require(type(posting_requested) is bool, "posting_requested must be boolean")
    text(run, "Run identity")
    strings(data["limitations"], "Timing limitations")
    if started is not None:
        sourced_time(started)
    data["started"] = started or {"at": now(), "kind": "observation",
                                  "source": "review_run.py initialization observation"}
    if started is None:
        data["limitations"].append(
            "Partial window: measured time begins at run initialization and excludes earlier invocation/setup.")
    initialize_state({"event": {"data": data}, "recorded": now()})
    with locked(path, create=True) as fd:
        records = read_records(fd, recovery_path=path, initialization=data)
        if records:
            state = replay(records)
            prior = records[0]["event"]["data"]
            pinned = prior.get("initial_packets", default_initial_packets(prior["plan"]))
            if initial_packets is None:
                data["initial_packets"] = pinned
            require(data["initial_packets"] == pinned and
                    all(data[key] == prior[key] for key in data
                        if key not in ("started", "limitations", "initial_packets"))
                    and (started is None or started == prior["started"]),
                    "Run already exists with different inputs; reuse its frozen plan and history")
            return state
        return append_record(fd, [], {"id": "init", "type": "init", "data": data}, {})


def load(log):
    path = absolute(str(log))
    fd = regular_fd(path, os.O_RDONLY)
    try:
        state = replay(read_records(fd))
        require(str(path) == state["paths"]["log"], "Run log moved; use its original pinned location")
        return state
    finally:
        os.close(fd)


def recover(log):
    path = absolute(str(log))
    with locked(path) as fd:
        return replay(read_records(fd, recovery_path=path))


def record(log, event, *, timeout=LOCK_SECONDS):
    validate_event(event)
    path = absolute(str(log))
    with locked(path, timeout=timeout) as fd:
        records = read_records(fd, recovery_path=path)
        state = replay(records)
        require(logging_enabled(state["plan"]), "Run logging disabled; retain existing evidence without new writes")
        require(str(path) == state["paths"]["log"], "Run log moved; use its original pinned location")
        for prior in records:
            if prior["event"]["id"] == event["id"]:
                require(prior["event"] == event, "Event ID reused with different data")
                return state
        require(state["closed"] is None, "Run log already finalized; retain late evidence separately")
        require(event["type"] in HANDLERS, "Unknown lifecycle event")
        files = {key: file_reference(value, state["paths"]) for key, value in reference_fields(event).items()}
        if event["type"] == "reserve" and event["data"].get("retry_of") in state["initial"]:
            original = state["initial"][event["data"]["retry_of"]]["result_file"]
            require(not private_path(original, state["paths"]).exists(),
                    "Original output exists; retain and process partial/completed work, never rediscover it")
        return append_record(fd, records, event, files)


def finalize(log, event_id, outcome):
    return record(log, {"id": event_id, "type": "close", "data": {"outcome": outcome}})


def finalized_evidence(log, *, plan_identity=None):
    state = load(log)
    require(state["closed"] is not None, "Run evidence is not finalized; complete terminal cleanup first")
    require(plan_identity is None or plan_identity == state["plan"]["identity"],
            "Finalized run belongs to a different frozen plan")
    return {"run": state["run"], "plan_identity": state["plan"]["identity"],
            "head": state["head"], "outcome": state["closed"]["outcome"],
            "complete": state["closed"]["outcome"] == "complete",
            "assembly": state["verification"]["files"]["assembly_file"],
            "checks": state["verification"]["files"]["checks_file"],
            "posting": state["posting"], "events": state["event_count"],
            "assignments": {key: {"role": row["role"], "worker": row["worker"],
                                 "status": row["status"], "result": row["result"],
                                 "scope_files": row["scope_files"], "packet_identity": row["packet_identity"]}
                            for key, row in state["assignments"].items()}}


def timing_document(state):
    require(state["closed"] is not None, "Timing requires finalized run evidence after terminal cleanup")
    agents = []
    for key, row in state["assignments"].items():
        terminal_record = row["terminal"]
        finished = None if terminal_record is None else (
            terminal_record["data"]["native_at"] or terminal_record["observed"])
        native = row.get("native_lifecycle", {})
        agents.append({
            "id": key, "role": row["role"], "category": row["category"], "worker": row["worker"],
            "status": row["status"], "queued": row["queued"],
            "started": native.get("started") or row["work_started"] or (
                None if row.get("reconstructed") else row["registration"]),
            "finished": native.get("finished") or finished,
            "model": native.get("model") or (
                terminal_record["data"].get("model") if terminal_record is not None else None),
            "collected": row["result"]["collected"] if row["result"] else None, "usage": row["usage"],
        })
    return {"schema": 1, "review": state["run"], "started": state["started"],
            "finished": {"at": state["closed"]["at"], "kind": "observation",
                         "source": "review_run.py closed review-work interval"},
            "agents": agents, "stages": timing_stages(state, agents), "waits": [],
            "limitations": [*state["limitations"], *(
                ["Native phase metrics: setup ends at first reviewer start; assessment and merge "
                 "are unions of agent intervals. Coordinator processing stays in total elapsed."]
                if any(row.get("native_lifecycle") for row in state["assignments"].values()) else [])],
            "run_outcome": state["closed"]["outcome"],
            "finalization": {"kind": "replayed-run-log", "identity": state["head"],
                             "events": state["event_count"]}}


def timing_stages(state, agents):
    stages = list(state["stages"].values())
    generated = []
    groups = {"setup": ("category-reviewer",),
              "adjudication": ("report-adjudicator", "finding-validator"),
              "final_merge": ("merge-adjudicator",)}
    for name, roles in groups.items():
        selected = [row for row in agents if row["role"] in roles]
        if not selected or any(not isinstance(row[field], dict) or
                               row[field].get("kind") not in ("native", "observation")
                               for row in selected for field in ("started", "finished")):
            continue
        native = all(row[field]["kind"] == "native"
                     for row in selected for field in ("started", "finished"))
        if not native and any(row["name"] == name for row in stages):
            continue
        prefix = "native-" if native else "observed-"
        stages = [row for row in stages if row["name"] != name]
        if name == "setup":
            first = min(selected, key=lambda row: instant(row["started"]["at"]))
            generated.append({"id": prefix + "setup", "name": name, "status": "complete",
                              "started": state["started"], "finished": first["started"]})
        else:
            generated.extend({"id": prefix + name + "-" + row["id"], "name": name, "status": "complete",
                              "started": row["started"], "finished": row["finished"]} for row in selected)
    posting = state.get("posting") or {}
    if (state.get("posting_requested") is False and posting.get("data", {}).get("outcome") == "skipped"
            and not any(row["name"] == "posting" for row in stages)):
        generated.append({"id": "posting-not-requested", "name": "posting", "status": "skipped"})
    used = {row["id"] for row in stages}
    for row in generated:
        key, suffix = row["id"], 1
        while key in used:
            suffix += 1
            key = f"{row['id']}-{suffix}"
        stages.append({**row, "id": key})
        used.add(key)
    return stages


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("init")
    start.add_argument("log", type=Path)
    start.add_argument("--plan", type=Path, required=True)
    start.add_argument("--run", required=True)
    start.add_argument("--started", help="Sourced timestamp JSON with at, source, kind")
    start.add_argument("--posting-requested", action="store_true")
    start.add_argument("--initial-packets", type=Path, help="JSON list of verified pre-launch initial packets")
    append = commands.add_parser("record")
    append.add_argument("log", type=Path)
    append.add_argument("event", type=Path)
    inspect = commands.add_parser("inspect")
    inspect.add_argument("log", type=Path)
    recovery = commands.add_parser("recover")
    recovery.add_argument("log", type=Path)
    finalized = commands.add_parser("finalized")
    finalized.add_argument("log", type=Path)
    finalized.add_argument("--plan-identity")
    close = commands.add_parser("close")
    close.add_argument("log", type=Path)
    close.add_argument("--event-id", required=True)
    close.add_argument("--outcome", choices=("complete", "incomplete", "systemic"), required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            state = init(args.log, decode(args.plan.read_bytes()), args.run,
                         started=decode(args.started) if args.started else None,
                         posting_requested=args.posting_requested,
                         initial_packets=decode(args.initial_packets.read_bytes()) if args.initial_packets else None)
        elif args.command == "record":
            state = record(args.log, decode(args.event.read_bytes()))
        elif args.command == "close":
            state = finalize(args.log, args.event_id, args.outcome)
        elif args.command == "recover":
            state = recover(args.log)
        elif args.command == "finalized":
            print(json.dumps(finalized_evidence(args.log, plan_identity=args.plan_identity), indent=2))
            return 0
        else:
            state = load(args.log)
        if state.get("enabled") is False:
            print(json.dumps(state, indent=2))
            return 0
        output = ({key: value for key, value in state.items() if key not in ("plan", "initial_packets")}
                  if args.command == "inspect" else
                  {key: state[key] for key in ("run", "head", "event_count", "systemic", "closed")})
        if args.command == "init":
            output["initial"] = state["initial"]
        print(json.dumps(output, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as error:
        print(f"review-run: {error}; retain existing work and native identities", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
