#!/usr/bin/env python3
"""Persist one reviewer's own read receipts and draft evidence across compaction."""

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile

from review_assignments import (
    check_result, claim_source_rows, private_result, require, seal, strings, text, verify_identity,
)
from review_run import decode, regular_fd

MAX_BYTES = 8 * 1024 * 1024


def read_json(path):
    with os.fdopen(regular_fd(path, os.O_RDONLY), "rb") as stream:
        content = stream.read(MAX_BYTES + 1)
    require(len(content) <= MAX_BYTES, "Progress input exceeds the size limit")
    return decode(content)


def write_json(path, value):
    content = json.dumps(value, ensure_ascii=True, allow_nan=False, indent=2).encode() + b"\n"
    require(len(content) <= MAX_BYTES, "Progress output exceeds the size limit")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def paths(packet):
    verify_identity(packet)
    require(packet.get("progress_file") is not None,
            "Assignment progress is disabled; retain evidence in the assigned report")
    result = Path(packet["result_file"])
    request = {"root": packet["root"], "scratch_directory": str(result.parent)}
    progress = Path(private_result(request, packet["progress_file"]))
    require(progress == Path(str(result.resolve()) + ".progress.json"),
            "Progress must use this assignment's exact private destination")
    require(not progress.is_symlink(), "Progress cannot be a symlink")
    return progress, Path(private_result(request, result))


def source(packet, name):
    path, root = Path(name), Path(packet["root"]).resolve()
    require(".." not in path.parts and name not in ("", "."), "Use an explicit source file path")
    if not path.is_absolute():
        path = root / path
        require(path.resolve().is_relative_to(root), "Relative source path escapes the review root")
    with os.fdopen(os.open(path.resolve(), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), "Source is not a regular file")
        content = stream.read(MAX_BYTES + 1)
    require(len(content) <= MAX_BYTES, "Source exceeds the progress size limit; retain explicit read evidence")
    return {"sha256": hashlib.sha256(content).hexdigest(), "lines": len(content.splitlines())}


def load(packet):
    path, _ = paths(packet)
    if path.exists():
        value = read_json(path)
        verify_identity(value)
        require(value["packet_identity"] == packet["identity"] and value["snapshot"] == packet["snapshot"],
                "Progress belongs to a different assignment or snapshot; preserve its original evidence")
    else:
        value = {"schema": 1, "packet_identity": packet["identity"], "snapshot": packet["snapshot"],
                 "reads": {}, "candidates": [], "notes": []}
    return value


def merge_claims(previous, update):
    incoming, retained = {}, {}
    for field in ("candidates", "rejected_hypotheses"):
        rows = update.get(field, [])
        require(isinstance(rows, list), f"{field} must be a list")
        incoming[field] = {}
        retained[field] = {row["key"]: copy.deepcopy(row) for row in previous.get(field, [])}
        for row in rows:
            require(isinstance(row, dict), f"{field} entries must be objects")
            key = text(row.get("key"), "Stable claim key")
            if field == "rejected_hypotheses":
                text(row.get("reason"), "Rejected hypothesis reason")
            incoming[field][key] = copy.deepcopy(row)
    require(not incoming["candidates"].keys() & incoming["rejected_hypotheses"].keys(),
            "A claim needs one classification per update; supply it in candidates or "
            "rejected_hypotheses, not both")
    for field, other in (("candidates", "rejected_hypotheses"), ("rejected_hypotheses", "candidates")):
        for key, row in incoming[field].items():
            retained[field][key] = row
            retained[other].pop(key, None)
    return {field: list(rows.values()) for field, rows in retained.items()}


def checkpoint(packet, update):
    require(isinstance(update, dict) and
            update.keys() <= {"reads", "callers", "caller_exclusions", "claim_sources",
                              "rejected_hypotheses", "candidates", "notes"},
            "Checkpoint accepts only reads, callers, caller_exclusions, claim_sources, "
            "rejected_hypotheses, candidates and notes")
    value = load(packet)
    claims = {row["key"]: row for row in value.get("claim_sources", [])}
    for row in claim_source_rows(update.get("claim_sources", [])):
        claims[row["key"]] = copy.deepcopy(row)
    value["claim_sources"] = list(claims.values())
    callers = strings(update.get("callers", []), "Supporting caller worklist")
    value["callers"] = list(dict.fromkeys([*value.get("callers", []), *callers]))
    exclusions = update.get("caller_exclusions", [])
    require(isinstance(exclusions, list), "Caller exclusions must be a list")
    for exclusion in exclusions:
        require(isinstance(exclusion, dict) and set(exclusion) == {"path", "reason"},
                "A caller exclusion needs its path and source-grounded reason")
        name = text(exclusion["path"], "Excluded caller path")
        text(exclusion["reason"], "Caller exclusion reason")
        require(name in value["callers"], "Exclude only a registered caller; retain owned-file requirements")
        value["callers"].remove(name)
        value.setdefault("caller_exclusions", []).append(copy.deepcopy(exclusion))
    reads = update.get("reads", [])
    require(isinstance(reads, list), "Read receipts must be a list")
    for receipt in reads:
        require(isinstance(receipt, dict) and set(receipt) == {"path", "start", "end", "evidence"},
                "Read receipt needs path, start, end and actual tool evidence")
        name = text(receipt["path"], "Read path")
        observed = source(packet, name)
        start, end = receipt["start"], receipt["end"]
        require(type(start) is int and type(end) is int and
                (1 <= start <= end <= observed["lines"] or start == 0 == end == observed["lines"]),
                "Record only the actual returned line range; use 0..0 for a verified empty file")
        evidence = text(receipt["evidence"], "Read evidence")
        row = value["reads"].setdefault(name, {"source": observed, "ranges": [], "evidence": []})
        require(row["source"] == observed, f"Source changed since its read receipt: {name}; preserve snapshot evidence")
        if [start, end] not in row["ranges"]:
            row["ranges"].append([start, end])
        if evidence not in row["evidence"]:
            row["evidence"].append(evidence)
    value.update(merge_claims(value, update))
    for note in strings(update.get("notes", []), "Continuation notes"):
        if note not in value["notes"]:
            value["notes"].append(note)
    value = seal({key: item for key, item in value.items() if key != "identity"})
    write_json(paths(packet)[0], value)
    return status(packet)


def missing(lines, ranges):
    if not lines:
        return [] if [0, 0] in ranges else [[0, 0]]
    cursor, gaps = 1, []
    for start, end in sorted(ranges):
        if start > cursor:
            gaps.append([cursor, start - 1])
        cursor = max(cursor, end + 1)
    if cursor <= lines:
        gaps.append([cursor, lines])
    return gaps


def status(packet):
    value = load(packet)
    pending, read_log, unavailable = {}, [], {}
    claims = value.get("claim_sources", [])
    names = dict.fromkeys([*packet.get("scope_files", []), *value.get("callers", []), *value["reads"],
                          *(path for row in claims for path in row["paths"])])
    for name in names:
        row = value["reads"].get(name)
        try:
            observed = source(packet, name)
            require(row is None or observed == row["source"], "Source changed since its recorded read")
        except (OSError, ValueError) as error:
            unavailable[name] = str(error)
            read_log.append({"path": name, "how": "unreadable", "evidence": str(error)})
            continue
        gaps = missing(observed["lines"], row["ranges"] if row else [])
        if gaps:
            pending[name] = gaps
        else:
            read_log.append({"path": name, "how": "whole",
                             "evidence": "; ".join(row["evidence"]) + "; sha256:" + observed["sha256"]})
    return {"packet_identity": packet["identity"], "pending": pending, "unavailable": unavailable,
            "read_log": read_log, "caller_files": value.get("callers", []),
            "caller_exclusions": value.get("caller_exclusions", []),
            "claim_sources": claims, "open_claims": [row["key"] for row in claims if row["status"] == "open"],
            "rejected_hypotheses": value.get("rejected_hypotheses", []),
            "candidates": value["candidates"], "notes": value["notes"]}


def write_report(packet, draft):
    progress = status(packet)
    result = copy.deepcopy(draft)
    result["coverage"]["read_log"] = progress["read_log"]
    result["coverage"]["caller_files"] = list(dict.fromkeys([
        *strings(result["coverage"].get("caller_files", []), "Supporting caller files"),
        *progress["caller_files"]]))
    if progress["caller_exclusions"]:
        result["coverage"]["caller_exclusions"] = progress["caller_exclusions"]
    claims = {row["key"]: row for row in progress["claim_sources"]}
    for row in claim_source_rows(result["coverage"].get("claim_sources", [])):
        claims[row["key"]] = copy.deepcopy(row)
    if claims:
        result["coverage"]["claim_sources"] = list(claims.values())
    merged = merge_claims(progress, {
        "candidates": result["candidates"],
        "rejected_hypotheses": result["coverage"].get("rejected_hypotheses", []),
    })
    if merged["rejected_hypotheses"] or "rejected_hypotheses" in result["coverage"]:
        result["coverage"]["rejected_hypotheses"] = merged["rejected_hypotheses"]
    result["candidates"] = merged["candidates"]
    checked = check_result(packet, result)["normalized_result"]
    write_json(paths(packet)[1], checked)
    return checked


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("status", "checkpoint", "report"))
    parser.add_argument("packet", type=Path)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--details", action="store_true", help="Print full state after writes; status always does")
    args = parser.parse_args(argv)
    try:
        packet = read_json(args.packet)
        if "packet" in packet:
            packet = packet["packet"]
        if args.command == "status":
            value = status(packet)
        else:
            require(args.input is not None, "Supply --input with this assignment's private JSON")
            if str(args.input) == "-":
                content = sys.stdin.buffer.read(MAX_BYTES + 1)
                require(len(content) <= MAX_BYTES, "Progress input exceeds the size limit")
                update = decode(content)
            else:
                update = read_json(args.input)
            value = (checkpoint if args.command == "checkpoint" else write_report)(packet, update)
        exit_code = int(args.command == "report" and
                        (value["outcome"] != "complete" or value["coverage"]["isolation"] == "contaminated"))
        if args.command != "status" and not args.details:
            value = {"packet_identity": packet["identity"], "result_file": packet["result_file"],
                     "progress_file": packet["progress_file"],
                     "read_count": sum(row["how"] == "whole" for row in
                                       value.get("read_log", value.get("coverage", {}).get("read_log", []))),
                     "candidate_count": len(value["candidates"]),
                     **({"pending": value["pending"], "unavailable": value["unavailable"],
                         "open_claims": value["open_claims"]}
                        if args.command == "checkpoint" else {"outcome": value["outcome"]})}
        print(json.dumps(value, indent=2))
        return exit_code
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"review-work: {error}; preserve your evidence and continue the same assignment. "
              "Do not restart discovery or fabricate read receipts.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
