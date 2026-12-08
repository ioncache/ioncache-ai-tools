#!/usr/bin/env python3
"""Store read-only discovery rounds without launching or evaluating reviewers."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
from uuid import uuid4

import review_ledger as ledger
from report_json import strict_loads
from review_loop_state import positive as capacity, strings
from review_records import MAX_BYTES, private_file

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks" / "scripts"))
import plugin_config


FEATURE = "review-triage-ledger"
FILENAME = "TRIAGE_LEDGER.json"
require = ledger.require
text = ledger.text
fields = ledger.fields


def local_digest(path):
    path = Path(path)
    require(path.is_absolute(), "Supporting files need absolute paths")
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), "Supporting input must be a regular file")
        return hashlib.file_digest(stream, "sha256").hexdigest()


def supporting(paths):
    require(isinstance(paths, list) and len(set(paths)) == len(paths), "Supply distinct supporting file paths")
    return {name: local_digest(name) for name in paths}


def initial(saved):
    fields(saved, "schema id root scope invocation snapshot cap support events")
    require(saved["schema"] == 1, "Unsupported triage ledger schema; retain the original run")
    fields(saved["scope"], "target base exclusions")
    text(saved["scope"]["target"])
    return {"cap": capacity(saved["cap"]), "rounds": [], "findings": {}, "ever": set(),
            "streak": 0, "support": saved["support"], "stale": set(), "paused": False,
            "refresh_updates": set(), "withdrawals": []}


def active(state):
    return state["rounds"][-1] if state["rounds"] else None


def reportable(finding):
    return finding["action"] in ("Act", "Decide", "Investigate") or finding["known"]


def outcome(state):
    row = active(state)
    if row and row["status"] in ("reserved", "reviewing", "validating"):
        return row["status"]
    if state["stale"]:
        return "revalidation needed"
    if row and not row["delivered"]:
        return "report pending"
    if state["paused"]:
        return "blocked"
    if state["streak"] >= 2:
        return "quiet stop"
    if len(state["rounds"]) >= state["cap"]:
        return "round limit reached"
    return "ready"


def assess(state, assessment, source):
    fields(assessment, "issue summary location trigger consequence evidence validity kind reachability risk "
           "confidence priority action known next_action material_update reason")
    issue = text(assessment["issue"])
    for name in ("summary", "location", "trigger", "consequence", "validity", "kind", "reachability", "risk",
                 "confidence", "next_action", "reason"):
        text(assessment[name])
    strings(assessment["evidence"])
    require(assessment["priority"] in ("P0", "P1", "P2", "P3", "none") and
            assessment["action"] in ("Act", "Decide", "Investigate", "None"), "Invalid action or priority")
    require(type(assessment["known"]) is bool and type(assessment["material_update"]) is bool,
            "State known-issue membership and whether the assessment materially changed")
    previous = state["findings"].get(issue)
    identity = previous["id"] if previous else f"F{len(state['findings']) + 1:03}"
    require(previous or not assessment["material_update"], "A new issue cannot update a prior assessment")
    if previous and any(previous[key] != assessment[key] for key in ("action", "known", "priority")):
        require(assessment["material_update"], "Changed action, known-issue membership or priority needs explicit judgment")
    history = previous["history"] if previous else []
    state["findings"][issue] = {**assessment, "id": identity, "first_round": (
        previous["first_round"] if previous else source["round"]),
        "history": [*history, {"source": source, "assessment": assessment}]}
    state["stale"].discard(issue)
    return identity


def reserve(saved, state, event):
    fields(event, "type")
    require(outcome(state) == "ready", f"Cannot reserve: {outcome(state)}")
    scope = saved["scope"]
    assignment = f"Do a full review of {scope['target']}. Report every in-scope issue you find. Do not edit any file."
    if scope["base"] is not None:
        assignment += f"\nUse the pinned comparison base {scope['base']}."
    if scope["exclusions"]:
        assignment += "\nDo not inspect or review these explicit exclusions: " + json.dumps(scope["exclusions"])
    if state["rounds"]:
        assignment += ("\n\nThese issues have already been found. Do not report them again; report only issues not "
                       "on this list. Report a previously recorded issue only when new evidence changes its "
                       "assessment, and identify that evidence.")
        for item in state["findings"].values():
            assignment += ("\n\n" + "\n".join(
                [f"{item['id']}: {item['summary']}",
                 f"{item['validity']}; {item['reachability']}; {item['risk']}; {item['priority']}; {item['action']}",
                 f"{item['location']}: {item['trigger']}. {item['consequence']}",
                 item["reason"], *item["evidence"]]))
    state["rounds"].append({"number": len(state["rounds"]) + 1, "status": "reserved", "assignment": assignment,
                            "worker": None, "response": None, "candidates": [], "mapped": {}, "updates": set(),
                            "delivered": False, "new": [], "material": [], "total": len(state["ever"]),
                            "streak": None, "gap": None})


def finish(state, row):
    require(row["status"] == "validating" and set(row["candidates"]) == row["mapped"].keys(),
            "Assess every returned candidate before completing the round")
    current = {item["id"] for item in state["findings"].values() if reportable(item)}
    row["new"] = sorted(current - state["ever"])
    row["material"] = sorted(row["updates"] & state["ever"])
    for item in state["findings"].values():
        if item["id"] not in row["material"] or reportable(item):
            continue
        previous = next((entry["assessment"] for entry in reversed(item["history"])
                         if entry["source"]["round"] != row["number"]), None)
        if previous and reportable(previous):
            state["withdrawals"].append((item["id"], f"round {row['number']}", item["reason"]))
    state["ever"].update(current)
    state["streak"] = 0 if row["new"] or row["material"] else state["streak"] + 1
    row.update(status="complete", streak=state["streak"], total=len(state["ever"]))


def round_event(state, kind, event):
    row = active(state)
    require(row is not None and event["round"] == row["number"], "Event must identify the current round")
    if kind == "register":
        fields(event, "type round worker")
        require(row["status"] == "reserved", "Round already has launch evidence")
        worker = event["worker"]
        require(worker is None or text(worker), "Use an observed identity or null")
        require(worker is None or all(other["worker"] != worker for other in state["rounds"][:-1]),
                "Each round needs a fresh reviewer")
        row.update(status="reviewing", worker=worker)
    elif kind == "response":
        fields(event, "type round response candidates")
        require(row["status"] == "reviewing", "Record the launch before its response")
        candidates = event["candidates"]
        require(isinstance(candidates, list), "Identify each candidate in the untouched response")
        for candidate in candidates:
            text(candidate)
        row.update(status="validating", response=text(event["response"]), candidates=[*range(len(candidates))],
                   candidate_text=candidates)
    elif kind == "assess":
        fields(event, "type round candidate assessment")
        key = event["candidate"]
        require(row["status"] == "validating" and type(key) is int and key in row["candidates"]
                and key not in row["mapped"], "Check the saved response and assess an unmapped candidate")
        identity = assess(state, event["assessment"], {"round": row["number"], "candidate": key})
        row["mapped"][key] = identity
        if event["assessment"]["material_update"]:
            row["updates"].add(identity)
    elif kind == "finish":
        fields(event, "type round")
        finish(state, row)
    elif kind == "fail":
        fields(event, "type round reason response")
        require(row["status"] in ("reserved", "reviewing", "validating"), "Round has already ended")
        require(event["response"] is None or isinstance(event["response"], str), "Retain any partial response")
        row.update(status="incomplete", gap=text(event["reason"]), partial_response=event["response"])
        state.update(streak=0, paused=True)
    else:
        fields(event, "type round")
        require(row["status"] in ("incomplete", "complete"), "Report finished or incomplete rounds only")
        row["delivered"] = True


def apply(saved, state, event):
    kind = text(event["type"])
    if kind == "reserve":
        reserve(saved, state, event)
    elif kind == "resume":
        fields(event, "type invocation")
        text(event["invocation"])
        require(outcome(state) == "blocked", "Deliver retained reports and resolve stale evidence before resuming")
        state["paused"] = False
    elif kind == "cap":
        fields(event, "type cap invocation")
        text(event["invocation"])
        new = capacity(event["cap"])
        require(new >= len(state["rounds"]), "Cap cannot be lower than the number of rounds already started")
        state["cap"] = new
    elif kind == "invalidate":
        fields(event, "type paths support reason")
        text(event["reason"])
        require(outcome(state) not in ("reserved", "reviewing", "validating"),
                "Retain the active round and mark it incomplete before invalidating old conclusions")
        require(isinstance(event["support"], dict) and set(event["paths"]) == event["support"].keys(),
                "Retain the refreshed supporting file inventory")
        state.update(streak=0, support=event["support"], stale=set(state["findings"]))
    elif kind == "reassess":
        fields(event, "type assessment")
        assessment = event["assessment"]
        issue = assessment["issue"]
        require(issue in state["stale"], "Revalidate a recorded stale conclusion")
        was_reportable = reportable(state["findings"][issue])
        identity = assess(state, assessment, {"round": None, "checkpoint": "evidence refresh"})
        if assessment["material_update"] and identity in state["ever"]:
            state["refresh_updates"].add(identity)
            if was_reportable and not reportable(assessment):
                state["withdrawals"].append((identity, "evidence refresh", assessment["reason"]))
        if reportable(assessment):
            state["ever"].add(identity)
    else:
        require(kind in ("register", "response", "assess", "finish", "fail", "delivered"), "Unknown ledger event")
        round_event(state, kind, event)


def replay(saved):
    state = initial(saved)
    for event in saved["events"]:
        apply(saved, state, event)
    return state


def markdown(state):
    lines = [f"{outcome(state)}; {len(state['rounds'])}/{state['cap']} rounds; quiet streak: {state['streak']}", "",
             "| Round | Newly reportable | Material updates | Total | Result |",
             "| --- | --- | --- | --- | --- |"]
    for row in state["rounds"]:
        new = ", ".join(row["new"]) or "0"
        material = ", ".join(row["material"]) or "0"
        if row["status"] != "complete":
            new = material = "incomplete"
        lines.append(f"| {row['number']} | {new} | {material} | {row['total']} | {row['status']} |")
    if state["refresh_updates"]:
        lines.extend(["", "Material updates from evidence refresh: " + ", ".join(sorted(state["refresh_updates"]))])
    if state["withdrawals"]:
        lines.extend(["", "## Withdrawn findings", ""])
        lines.extend(f"- {identity} withdrawn ({origin}): {reason}"
                     for identity, origin, reason in state["withdrawals"])
    findings = sorted(state["findings"].values(), key=lambda item: (item["priority"], item["id"]))
    for heading, selected in (("Actions and uncertainties", [item for item in findings if item["action"] != "None"]),
                              ("Known issues not fixed here", [item for item in findings if item["known"]])):
        lines.extend(["", "## " + heading, ""])
        for item in selected:
            pending = " [evidence refresh required]" if item["issue"] in state["stale"] else ""
            lines.append(f"- {item['id']} (round {item['first_round']}, {item['priority']}, {item['risk']}){pending}: "
                         f"Action: {item['action']}; validity: {item['validity']}. "
                         f"{item['summary']} {item['trigger']} {item['consequence']} {item['next_action']} "
                         f"Evidence: {'; '.join(item['evidence'])}.")
        if not selected:
            lines.append("None recorded.")
    lines.extend(f"\nRound {row['number']} gap: {row['gap']}" for row in state["rounds"] if row["gap"])
    return "\n".join(lines)


def projection(path, saved, state):
    row = active(state)
    return {"ledger": str(path), "revision": len(saved["events"]), "outcome": outcome(state), "cap": state["cap"],
            "scope": saved["scope"], "support": state["support"],
            "stale": sorted(state["stale"]), "round": None if row is None else {
                **row, "updates": sorted(row["updates"])}, "report": markdown(state)}


def read(path):
    return strict_loads(private_file(path))


def write(path, saved):
    data = ledger.encode(saved)
    require(len(data) <= MAX_BYTES, "Ledger size limit reached; preserve the last durable record")
    ledger.atomic_write(path, data)
    require(read(path) == saved, "Triage ledger read-back failed; inspect before retrying")


def initialize(root, cap, scope, invocation, paths, directory=None):
    cap = capacity(cap)
    fields(scope, "target base exclusions")
    text(scope["target"])
    text(invocation)
    require(isinstance(scope["exclusions"], list), "Record explicit scope exclusions")
    if scope["base"] is not None:
        base = ledger.git(root, ["rev-parse", "--verify", "--end-of-options", text(scope["base"]) + "^{commit}"])
        scope = {**scope, "base": base.decode().strip()}
    fingerprint = ledger.fingerprint(None, root)
    id_ = uuid4().hex
    parent = ledger.external_directory(directory or ledger.state_directory() / "review-triage-loop", root)
    saved = {"schema": 1, "id": id_, "root": str(root), "scope": scope, "invocation": invocation,
             "snapshot": fingerprint, "cap": cap, "support": supporting(paths), "events": []}
    folder = parent / id_
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    path = folder / FILENAME
    write(path, saved)
    return projection(path, saved, replay(saved))


def operate(root, path, revision=None, event=None):
    require(path.is_absolute() and path.name == FILENAME, "Use the exact JSON ledger path or the legacy Markdown protocol")
    path = ledger.external_directory(path.parent, root) / FILENAME
    directory = path.parent.stat()
    require(directory.st_uid == os.getuid() and stat.S_IMODE(directory.st_mode) == 0o700,
            "Run directory must be owner-only; restore its permissions and retry")
    lock = ledger.safe_path(path.parent, ".lock")
    with os.fdopen(os.open(lock, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600), "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        saved = read(path)
        require(saved["root"] == str(root) and saved["id"] == path.parent.name, "Ledger belongs to another checkout or run")
        state = replay(saved)
        if event is not None:
            events = saved["events"]
            require(type(revision) is int and revision >= 0, "Supply the expected ledger revision")
            if revision == len(events) - 1:
                previous = events[-1]
                if previous["type"] == "invalidate":
                    previous = {key: value for key, value in previous.items() if key != "support"}
                if previous == event:
                    return projection(path, saved, state)
            require(revision == len(events), "Stale ledger revision; read status before retrying")
            if event["type"] in ("reserve", "finish", "reassess", "invalidate"):
                require(ledger.fingerprint(None, root) == saved["snapshot"],
                        "Review target changed; retain the current run and do not launch another reviewer")
                if event["type"] == "invalidate":
                    fields(event, "type paths reason")
                    event = {**event, "support": supporting(event["paths"])}
                else:
                    require(state["support"] == supporting(list(state["support"])),
                            "Supporting files changed; retain evidence and record invalidation before continuing")
            apply(saved, state, event)
            events.append(event)
            write(path, saved)
        result = projection(path, saved, state)
        if event is None:
            result["target_changed"] = ledger.fingerprint(None, root) != saved["snapshot"]
            try:
                result["support_changed"] = state["support"] != supporting(list(state["support"]))
            except FileNotFoundError:
                result["support_changed"] = True
        return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    initialize_parser = commands.add_parser("init")
    initialize_parser.add_argument("--max-rounds", type=int, default=5)
    initialize_parser.add_argument("--storage", type=Path)
    for name in ("status", "apply"):
        command = commands.add_parser(name)
        command.add_argument("ledger", type=Path)
        if name == "apply":
            command.add_argument("--revision", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        root = ledger.worktree()
        catalog = plugin_config.defaults()
        disabled = plugin_config.synchronize(str(root), catalog=catalog, strict=True, persist=False)
        if args.command == "init" and (FEATURE not in catalog or FEATURE in disabled):
            result = {"enabled": False, "reason": "Use the documented legacy ledger for new runs."}
        elif args.command == "init":
            value = strict_loads(sys.stdin.read())
            fields(value, "scope invocation support")
            result = initialize(root, args.max_rounds, value["scope"], value["invocation"], value["support"], args.storage)
        else:
            result = operate(root, args.ledger, getattr(args, "revision", None),
                             strict_loads(sys.stdin.read()) if args.command == "apply" else None)
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, TypeError, ValueError, KeyError) as error:
        print(f"review-triage-ledger: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
