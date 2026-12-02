#!/usr/bin/env python3
"""Import Copilot's recorded worker lifecycle after review workers have settled."""

import argparse
import json
import os
from pathlib import Path
import sys

import review_run as run
from review_work import write_json

MAX_HISTORY_BYTES = 512 * 1024 * 1024
MAX_LINE_BYTES = 16 * 1024 * 1024


def lifecycle(path, workers):
    selected = {}
    with os.fdopen(run.regular_fd(path, os.O_RDONLY), "rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        run.require(size <= MAX_HISTORY_BYTES, "Native history exceeds the import size limit")
        remaining = size
        while remaining:
            line = stream.readline(min(remaining, MAX_LINE_BYTES))
            run.require(bool(line), "Native history changed during import")
            remaining -= len(line)
            if not line.endswith(b"\n"):
                run.require(remaining == 0, "Native history line exceeds the import size limit")
            if b"subagent." not in line:
                continue
            try:
                event = run.decode(line)
            except (ValueError, UnicodeError):
                if not line.endswith(b"\n"):
                    break
                raise
            kind = event.get("type")
            worker = event.get("agentId")
            if kind not in ("subagent.started", "subagent.completed") or worker not in workers:
                continue
            data = event["data"]
            retained = {"id": run.text(event.get("id"), "Native event ID"), "type": kind,
                        "agentId": worker, "timestamp": event["timestamp"],
                        "toolCallId": run.text(data.get("toolCallId"), "Native tool-call ID")}
            if kind == "subagent.completed" and data.get("firstDispatchedModel"):
                retained["model"] = run.text(data["firstDispatchedModel"], "Observed dispatched model")
            run.instant(retained["timestamp"])
            key = (worker, kind)
            run.require(key not in selected or selected[key] == retained,
                        f"Conflicting native lifecycle evidence for {worker}")
            selected[key] = retained
    return list(selected.values())


def observations(events, assignments, source):
    indexed = {(event["agentId"], event["type"]): event for event in events}
    result = {}
    for key, row in assignments.items():
        start = indexed.get((row["worker"], "subagent.started"))
        finish = indexed.get((row["worker"], "subagent.completed"))
        if start is None or finish is None:
            continue
        run.require(row["status"] == "completed", "Native completion contradicts retained terminal status")
        run.require(start["toolCallId"] == finish["toolCallId"], "Native call identity changed")
        run.require(run.instant(start["timestamp"]) <= run.instant(finish["timestamp"]),
                    "Native timestamps run backwards")
        times = {
            "started": {"at": start["timestamp"], "source": source + "#" + start["id"], "kind": "native"},
            "finished": {"at": finish["timestamp"], "source": source + "#" + finish["id"], "kind": "native"},
        }
        if "model" in finish:
            times["model"] = {"name": finish["model"], "source": source + "#" + finish["id"]}
        for name, old in (("started", row["work_started"]),
                          ("finished", row["terminal"]["data"]["native_at"])):
            run.require(old is None or old["kind"] != "native" or
                        run.instant(old["at"]) == run.instant(times[name]["at"]),
                        f"Conflicting previously recorded native {name} for {key}")
        result[key] = times
    return result


def ingest(log, history):
    state = run.load(log)
    if not state["plan"]["request"]["review_options"]["configuration"].get("timing_enabled", True):
        return {"enabled": False, "reason": "Timing is disabled; native history was not read"}
    run.require(state["closed"] is None, "Run already finalized; retain late evidence separately")
    run.settled(state)
    history = run.absolute(str(history))
    workers = {row["worker"] for row in state["assignments"].values() if row["worker"] is not None}
    events = lifecycle(history, workers)
    projected = observations(events, state["assignments"], str(history))
    evidence = {"harness": "copilot", "source": str(history), "events": events}
    identity = run.digest(evidence)
    destination = run.private_path(
        str(Path(state["paths"]["private"]) / f"native-lifecycle-{identity}.json"), state["paths"])
    if destination.exists():
        run.require(run.decode(destination.read_bytes()) == evidence, "Retained native evidence changed")
    else:
        write_json(destination, evidence)
    run.record(log, {"id": "native-lifecycle-" + identity, "type": "native-lifecycle",
                     "data": {"assignments": projected, "evidence_file": str(destination)}})
    return {"imported": sorted(projected), "unavailable": sorted(set(state["assignments"]) - set(projected)),
            "evidence_file": str(destination)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--copilot-events", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(ingest(args.log, args.copilot_events), indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"review-native: unavailable: {error}; retain observation timestamps. "
              "Do not restart workers or invent native timing.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
