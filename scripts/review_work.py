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

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from review_assignments import (
    check_result, claim_source_rows, private_result, require, seal, strings, text, verify_identity,
)
from review_run import decode, regular_fd
import review_options

MAX_BYTES = 8 * 1024 * 1024
DEFAULT_BATCH_BYTES = 12000


def read_json(path):
    with os.fdopen(regular_fd(path, os.O_RDONLY), "rb") as stream:
        content = stream.read(MAX_BYTES + 1)
    require(len(content) <= MAX_BYTES, "Progress input exceeds the size limit")
    return decode(content)


def write_json(path, value, *, encoder=None):
    content = (encoder(value) if encoder else
               json.dumps(value, ensure_ascii=True, allow_nan=False, indent=2).encode() + b"\n")
    require(len(content) <= MAX_BYTES, "Progress output exceeds the size limit")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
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


def source_bytes(packet, name):
    path, root = Path(name), Path(packet["root"]).resolve()
    require(".." not in path.parts and name not in ("", "."), "Use an explicit source file path")
    if not path.is_absolute():
        path = root / path
        require(path.resolve().is_relative_to(root), "Relative source path escapes the review root")
    with os.fdopen(os.open(path.resolve(), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode), "Source is not a regular file")
        content = stream.read(MAX_BYTES + 1)
        after = os.fstat(stream.fileno())
        require((before.st_mtime_ns, before.st_size) == (after.st_mtime_ns, after.st_size),
                "Source changed while reading; preserve earlier evidence and retry the unchanged source")
    require(len(content) <= MAX_BYTES, "Source exceeds the progress size limit; retain explicit read evidence")
    return content


def source(packet, name):
    content = source_bytes(packet, name)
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


def checkpoint(packet, update, *, deliveries=None, batch_metrics=None, expected_sources=None):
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
        require(isinstance(receipt, dict) and {"path", "start", "end", "evidence"} <= receipt.keys()
                <= {"path", "start", "end", "evidence", "source"},
                "Read receipt needs path, start, end, actual tool evidence and optional read-time source")
        name = text(receipt["path"], "Read path")
        observed = source(packet, name)
        expected = receipt.get("source")
        if expected_sources is not None:
            expected = expected_sources[name]
        if expected is not None:
            require(observed == expected, "Source changed since delivery; do not credit stale ranges")
        start, end = receipt["start"], receipt["end"]
        require(type(start) is int and type(end) is int and
                (1 <= start <= end <= observed["lines"] or start == 0 == end == observed["lines"]),
                "Record only the actual returned line range; use 0..0 for a verified empty file")
        evidence = text(receipt["evidence"], "Read evidence")
        row = value["reads"].setdefault(name, {"source": observed, "ranges": [], "evidence": [],
                                             "source_observed_at": "read" if expected else "checkpoint"})
        require(row["source"] == observed, f"Source changed since its read receipt: {name}; preserve snapshot evidence")
        if expected is None:
            row["source_observed_at"] = "checkpoint"
        if [start, end] not in row["ranges"]:
            row["ranges"].append([start, end])
        if evidence not in row["evidence"]:
            row["evidence"].append(evidence)
    value.update(merge_claims(value, update))
    for note in strings(update.get("notes", []), "Continuation notes"):
        if note not in value["notes"]:
            value["notes"].append(note)
    if deliveries is not None:
        value["source_deliveries"] = deliveries
    if batch_metrics is not None:
        value["source_batch_metrics"] = batch_metrics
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
                          *(path for gap in packet.get("coverage_recovery", {}).get("gaps", [])
                            for path in gap["files"]),
                          *(path for row in claims for path in row["paths"])])
    for name in names:
        row = value["reads"].get(name)
        try:
            observed = source(packet, name)
            require(row is None or observed == row["source"], "Source changed since its recorded read")
        except (OSError, ValueError, RuntimeError) as error:
            unavailable[name] = str(error)
            read_log.append({"path": name, "how": "unreadable", "evidence": str(error)})
            continue
        gaps = missing(observed["lines"], row["ranges"] if row else [])
        if gaps:
            pending[name] = gaps
        else:
            provenance = ("read-time sha256:" if row.get("source_observed_at") == "read" else
                          "self-reported native ranges; read-time source unverified; checkpoint-time sha256:")
            read_log.append({"path": name, "how": "whole",
                             "evidence": "; ".join(row["evidence"]) + "; " + provenance + observed["sha256"]})
    return {"packet_identity": packet["identity"], "pending": pending, "unavailable": unavailable,
            "read_log": read_log, "caller_files": value.get("callers", []),
            "caller_exclusions": value.get("caller_exclusions", []),
            "claim_sources": claims, "open_claims": [row["key"] for row in claims if row["status"] == "open"],
            "rejected_hypotheses": value.get("rejected_hypotheses", []),
            "candidates": value["candidates"], "notes": value["notes"],
            **({"source_batch_metrics": value["source_batch_metrics"]} if "source_batch_metrics" in value else {}),
            **({"unacknowledged": [key for key, row in value["source_deliveries"].items()
                                  if not row["acknowledged"]]} if "source_deliveries" in value else {})}


def acknowledge(packet, identifiers, update=None):
    identifiers = strings(identifiers, "Actually received and inspected source receipts")
    value = load(packet)
    deliveries = copy.deepcopy(value.get("source_deliveries", {}))
    metrics = dict(value.get("source_batch_metrics", {}))
    reads, newly_acknowledged, expected = [], 0, {}
    for key in identifiers:
        require(key in deliveries, "Unknown receipt; reread the source rather than inventing delivery")
        receipt = deliveries[key]
        require(receipt["path"] not in expected or expected[receipt["path"]] == receipt["source"],
                "Receipts contain conflicting source versions; acknowledge only one unchanged version")
        expected[receipt["path"]] = receipt["source"]
        require(source(packet, receipt["path"]) == receipt["source"],
                "Source changed since delivery; do not credit stale ranges")
        reads.append({field: receipt[field] for field in ("path", "start", "end")} |
                     {"evidence": "Inspected complete source-batch receipt " + key})
        newly_acknowledged += not receipt["acknowledged"]
        receipt["acknowledged"] = True
    update = {} if update is None else copy.deepcopy(update)
    require("reads" not in update, "Use acknowledgements for batched reads; direct reads use checkpoint")
    metrics["receipts_acknowledged"] = metrics.get("receipts_acknowledged", 0) + newly_acknowledged
    metrics["checkpoint_updates"] = metrics.get("checkpoint_updates", 0) + 1
    return checkpoint(packet, {**update, "reads": reads}, deliveries=deliveries, batch_metrics=metrics,
                      expected_sources=expected)


def batch_encode(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def page_encode(value):
    value = copy.deepcopy(value)
    for row in value["files"]:
        content = row.pop("text")
        row["text_fragments"] = [line[start:start + 128] for line in content.splitlines(keepends=True)
                                 for start in range(0, len(line), 128)]
    content = json.dumps(value, ensure_ascii=True, indent=1, allow_nan=False).encode() + b"\n"
    require(all(len(line) <= 1800 for line in content.splitlines()),
            "Source page metadata exceeds the line limit; use bounded native reads")
    return content


def batch_entry(packet, row):
    if isinstance(row, str):
        row = {"path": row}
    require(isinstance(row, dict) and {"path"} <= row.keys() <= {"path", "start", "end"},
            "Each source needs path and optional inclusive start/end")
    name = text(row["path"], "Source path")
    path = Path(name)
    resolved = (Path(packet["root"]) / path).resolve()
    allowed = set(packet["scope_files"])
    allowed.update(name for gap in packet.get("coverage_recovery", {}).get("gaps", []) for name in gap["files"]
                   if name in packet["candidate_files"])
    owned = {(Path(packet["root"]) / Path(item)).resolve() for item in allowed}
    directory = packet.get("research", {}).get("directory")
    require(isinstance(directory, str) and Path(directory).is_absolute(),
            "Frozen private source boundary unavailable; use native source reads and checkpoint")
    private = Path(directory).parent.resolve()
    require(Path(packet["result_file"]).resolve().is_relative_to(private),
            "Result differs from the frozen private boundary; use native source reads and checkpoint")
    require(resolved in owned or not resolved.is_relative_to(private),
            "Read reviewed source, not a worker's private reports, drafts or notes")
    require(not resolved.name.endswith(".progress.json"), "Use status for your own checkpoint, never source reads")
    content = source_bytes(packet, name)
    lines = content.decode("utf-8").splitlines(keepends=True)
    require(len(lines) == len(content.splitlines()), "Nonstandard line separators need direct read evidence")
    start = row.get("start", 1 if lines else 0)
    end = row.get("end", len(lines))
    require(type(start) is int and type(end) is int and
            (1 <= start <= end <= len(lines) or start == end == 0 == len(lines)),
            "Source range is outside the file; empty files use 0..0")
    return name, lines, start, end, {"sha256": hashlib.sha256(content).hexdigest(), "lines": len(lines)}


def fitted_entry(packet, name, lines, start, end, observed, result, budget, *, encode=batch_encode):
    lower, upper, best = start if lines else 0, end, None
    while lower <= upper:
        finish = (lower + upper) // 2
        receipt = seal({"packet_identity": packet["identity"], "path": name,
                        "start": start, "end": finish, "source": observed})
        item = {"path": name, "start": start, "end": finish, **observed,
                "text": "".join(lines[start - 1:finish]) if lines else "",
                "receipt": receipt["identity"]}
        if len(encode({**result, "files": [*result["files"], item]})) <= budget:
            best, lower = item, finish + 1
        else:
            upper = finish - 1
    return best


def read_batch(packet, request, *, max_bytes=DEFAULT_BATCH_BYTES, page_format=False):
    verify_identity(packet)
    if not packet.get("progress_file") or not packet.get("source_batches_enabled", False) or not review_options.read_configuration(
            "review-code", packet["root"])["source_batches_enabled"]:
        return {"enabled": False, "reason": "Source batches disabled; use native reads and checkpoint."}
    paths(packet)
    require(type(max_bytes) is int and 1024 <= max_bytes <= 65536, "Batch output limit must be 1024..65536 bytes")
    require(isinstance(request, dict) and request.keys() <= {"files", "acknowledgements", "update"},
            "Source batch accepts files, acknowledgements and checkpoint update")
    files = request.get("files", [])
    require(isinstance(files, list) and len(files) <= 64, "Request at most 64 source paths per batch")
    if request.get("acknowledgements") or request.get("update"):
        acknowledge(packet, request.get("acknowledgements", []), request.get("update"))
    value = load(packet)
    encode = page_encode if page_format else batch_encode
    result = {"enabled": True, "packet_identity": packet["identity"], "files": [], "unavailable": [],
              "next": None, "coverage_credited": False}
    delivered = value.setdefault("source_deliveries", {})
    for index, row in enumerate(files):
        result["next"] = {"index": index, "start": None}
        try:
            name, lines, start, end, observed = batch_entry(packet, row)
            result["next"]["start"] = end + 1
            item = fitted_entry(packet, name, lines, start, end, observed, result, max_bytes - 64, encode=encode)
            if item is None and (result["files"] or result["unavailable"]):
                empty = {**result, "files": [], "unavailable": []}
                if fitted_entry(packet, name, lines, start, start, observed, empty, max_bytes - 64, encode=encode):
                    result["next"]["start"] = start
                    break
            require(item is not None, "One source line exceeds this output limit; use a larger batch or native reads")
        except (OSError, ValueError, RuntimeError) as error:
            result["next"] = {"index": index, "start": None}
            detail = str(error)[:500]
            while len(batch_encode(detail)) > 512:
                detail = detail[:len(detail) // 2]
            problem = {"index": index, "error": detail, "detail_truncated": detail != str(error)}
            if len(encode({**result, "unavailable": [*result["unavailable"], problem]})) > max_bytes - 64:
                break
            result["unavailable"].append(problem)
            continue
        result["files"].append(item)
        delivered.setdefault(item["receipt"], {
            "path": name, "start": start, "end": item["end"], "source": observed, "acknowledged": False})
        if item["end"] < end:
            result["next"] = {"index": index, "start": item["end"] + 1}
            break
    else:
        result["next"] = None
    content = encode(result)
    require(len(content) <= max_bytes, "Batch metadata exceeds output limit; request fewer paths")
    metrics = value.setdefault("source_batch_metrics", {})
    for key, amount in (("calls", 1), ("output_bytes", len(content)), ("receipts_issued", len(result["files"]))):
        metrics[key] = metrics.get(key, 0) + amount
    write_json(paths(packet)[0], seal({key: row for key, row in value.items() if key != "identity"}))
    return result


def prepare_reads(packet, request, *, max_bytes=DEFAULT_BATCH_BYTES, max_batches=4):
    require(type(max_batches) is int and 1 <= max_batches <= 8, "Prepare between 1 and 8 source pages")
    remaining = copy.deepcopy(request)
    pages, offset, cursor = [], 0, None
    for _ in range(max_batches):
        batch = read_batch(packet, remaining, max_bytes=max_bytes, page_format=True)
        if not batch["enabled"]:
            return batch
        directory = Path(str(paths(packet)[0]) + ".sources")
        require(not directory.is_symlink(), "Source page directory cannot be a symlink; use native reads")
        directory.mkdir(mode=0o700, exist_ok=True)
        content = page_encode(batch)
        page = directory / (hashlib.sha256(content).hexdigest() + ".json")
        if page.exists():
            with os.fdopen(regular_fd(page, os.O_RDONLY), "rb") as stream:
                retained = stream.read(max_bytes + 1)
            require(retained == content,
                    "Retained source page changed; preserve evidence and use native reads")
        else:
            write_json(page, batch, encoder=page_encode)
        pages.append({"path": str(page), "bytes": len(content), "input_offset": offset})
        cursor = batch["next"]
        if cursor is None:
            break
        offset += cursor["index"]
        files = remaining["files"][cursor["index"]:]
        if cursor["start"] is not None:
            files[0] = ({"path": files[0]} if isinstance(files[0], str) else files[0]) | {
                "start": cursor["start"]}
        remaining = {"files": files}
    return {"enabled": True, "packet_identity": packet["identity"], "batches": pages,
            "next": None if cursor is None else {"index": offset, "start": cursor["start"]},
            "coverage_credited": False}


def write_report(packet, draft):
    draft = copy.deepcopy(draft)
    if "source_acknowledgements" in draft:
        acknowledge(packet, draft.pop("source_acknowledgements"))
    progress = status(packet)
    result = copy.deepcopy(draft)
    result["coverage"]["read_log"] = progress["read_log"]
    excluded = {row["path"] for row in progress["caller_exclusions"]}
    result["coverage"]["caller_files"] = list(dict.fromkeys([
        *(path for path in strings(result["coverage"].get("caller_files", []), "Supporting caller files")
          if path not in excluded),
        *progress["caller_files"]]))
    if progress["caller_exclusions"]:
        result["coverage"]["caller_exclusions"] = progress["caller_exclusions"]
    if "source_batch_metrics" in progress:
        result["coverage"]["source_batch_metrics"] = progress["source_batch_metrics"]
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
    parser.add_argument("command", choices=("status", "checkpoint", "report", "read", "prepare-reads"))
    parser.add_argument("packet", type=Path)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--details", action="store_true", help="Print full state after writes; status always does")
    parser.add_argument("--max-bytes", type=int, default=DEFAULT_BATCH_BYTES, help="Encoded source-batch output limit")
    parser.add_argument("--max-batches", type=int, default=4, help="Source pages per preparation, from 1 through 8")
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
            if args.command == "read":
                value = read_batch(packet, update, max_bytes=args.max_bytes)
            elif args.command == "prepare-reads":
                value = prepare_reads(packet, update, max_bytes=args.max_bytes, max_batches=args.max_batches)
            else:
                value = (checkpoint if args.command == "checkpoint" else write_report)(packet, update)
        exit_code = int(args.command == "report" and
                        (value["outcome"] != "complete" or value["coverage"]["isolation"] == "contaminated"))
        if args.command not in ("status", "read", "prepare-reads") and not args.details:
            value = {"packet_identity": packet["identity"], "result_file": packet["result_file"],
                     "progress_file": packet["progress_file"],
                     "read_count": sum(row["how"] == "whole" for row in
                                       value.get("read_log", value.get("coverage", {}).get("read_log", []))),
                     "candidate_count": len(value["candidates"]),
                     **({"pending": value["pending"], "unavailable": value["unavailable"],
                         "open_claims": value["open_claims"]}
                        if args.command == "checkpoint" else {"outcome": value["outcome"]})}
        if args.command == "read":
            sys.stdout.write(batch_encode(value).decode())
        else:
            print(json.dumps(value, indent=2))
        return exit_code
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"review-work: {error}; preserve your evidence and continue the same assignment. "
              "Do not restart discovery or fabricate read receipts.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
