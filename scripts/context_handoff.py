#!/usr/bin/env python3
"""Render a portable handoff from selected context and observed evidence."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys

import development_manifest as plan
import review_ledger as ledger
from report_json import read_bytes, strict_loads

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks" / "scripts"))
from claude_question import COMMAND_FRAMING, prompt_text
from copilot_question import user_message
from question_history import history_tail
import plugin_config


FEATURE = "context-handoff-evidence"
UNKNOWN = "Unknown."
CLEARABLE_PATHS_NOTE = "Scratchpad and /tmp paths may have been cleared; check they exist before relying on them."


def observed_at():
    return datetime.now(timezone.utc).isoformat()


def workspace(directory):
    try:
        root = Path(ledger.git(directory, ["rev-parse", "--show-toplevel"]).decode().strip()).resolve()
        branch = ledger.git(root, ["branch", "--show-current"]).decode().strip()
        fingerprint = ledger.fingerprint(None, root)
        plan.require(ledger.git(root, ["branch", "--show-current"]).decode().strip() == branch,
                     "Branch changed during inspection")
        return {"directory": str(directory), "root": str(root), "branch": branch or "(detached)",
                "head": fingerprint["manifest"]["head"], "snapshot": fingerprint["snapshot"]}
    except (OSError, ValueError):
        return {"directory": str(directory), "root": None, "branch": None, "head": None, "snapshot": None}


def regular_json(path):
    return strict_loads(read_bytes(Path(path)))


def file_time(path):
    return datetime.fromtimestamp(Path(path).stat().st_mtime, timezone.utc).isoformat()


def command_receipt(path, current):
    raw = regular_json(path)
    final_unavailable = False
    if raw.get("schema") == 1 and "argv" in raw:
        before = (raw.get("before") or {}).get("snapshot")
        final_unavailable = raw["after"] is None
        after = (raw["after"] or {}).get("snapshot")
        when = raw.get("started_at")
        rows = [raw]
        command_name = "argv"
    else:
        before, after, when = raw["before"], raw["after"], None
        plan.require(re.fullmatch(r"A[0-9]+", raw["assignment"]) and re.fullmatch(r"[a-f0-9]{64}", raw["approval"]),
                     "Development command receipt has no assignment or manifest identity")
        rows = raw["executions"]
        command_name = "command"
    plan.require(isinstance(rows, list) and isinstance(raw.get("root"), str) and
                 re.fullmatch(r"[a-f0-9]{64}", before or "") and
                 (final_unavailable or re.fullmatch(r"[a-f0-9]{64}", after or "")),
                 "Unsupported or incomplete command receipt")
    if final_unavailable:
        binding = "final snapshot unavailable; not bound to current source"
    elif raw["root"] == current["root"] and before == after == current["snapshot"]:
        binding = "matches current snapshot"
    else:
        binding = "historical or unbound to current snapshot"
    provenance = f"{path}; source {before} -> {after or 'unknown'}; {binding}"
    return [f"{inline(item[command_name])} in {inline(item['cwd'])}: "
            f"{item['status']}, exit {item['exit_code'] if item['exit_code'] is not None else 'unknown'} "
            f"({provenance}; recorded command time {when or 'unknown'}, "
            f"file mtime {file_time(path)})" for item in rows]


def job_receipt(path, current):
    from development_progress import handoff_progress

    folder = Path(path)
    state = regular_json(ledger.safe_path(folder, "RUN.json"))
    manifest = regular_json(ledger.safe_path(folder, "MANIFEST.json"))
    plan.require(state["schema"] == 1 and state["store"] == path and
                 state["manifest"] == manifest and state["approval"] == plan.digest(plan.encode(manifest)),
                 "Unrecognized development run evidence")
    active = state["active"]
    if active is None:
        return [f"{path}: no active assignment in the saved run state (not a live job query)."]
    batch = handoff_progress(state, active)
    before = active.get("before")
    matched = (active.get("root") == current["root"] and isinstance(before, dict) and
               plan.digest(plan.encode(before)) == current["snapshot"])
    seen = f"{path}/RUN.json, file mtime {file_time(folder / 'RUN.json')}"
    rows = [f"Run {inline(state['id'])}; saved assignment {inline(active['id'])}, role {inline(active['role'])}; "
            f"revision binding {'matches current snapshot' if matched else 'historical or unknown'} ({seen})."]
    if batch is None:
        rows.append("Native batch and worker identities: unknown.")
    else:
        rows.append(f"Batch {inline(batch['batch'])}: {batch['status']}; native handles: "
                    f"{inline(batch['native']) if batch.get('native') else 'unknown'}. "
                    "Saved state only; inspect the owning host before resuming.")
        observations = (batch.get("native_observation") or {}).get("agents", [])
        if observations:
            rows.extend(f"Observed worker {inline(agent['agentId'])}, job {inline(agent['label'])}, "
                        f"saved status {inline(agent.get('status'))}, observation context "
                        f"{inline(agent.get('startedAt'))} -> {inline(agent.get('completedAt'))}."
                        for agent in observations)
        else:
            rows.append("Native worker identities: unknown.")
        record = state["handoffs"][batch["batch"]]
        for job in record.get("spec", {}).get("jobs", []):
            rows.append(f"Saved job {inline(job['role'])}; result destination {inline(job['result_file'])}.")
    return rows


def claude_message(event, session):
    message = event.get("message") or {}
    if (event.get("sessionId") != session or event.get("type") != "user" or message.get("role") != "user"
            or event.get("isSidechain") is not False or event.get("isMeta") or event.get("agentId")
            or event.get("origin") != {"kind": "human"} or event.get("turnOrigin", "human") != "human"
            or event.get("sourceToolUseID") or event.get("turnPromptId", event.get("promptId")) != event.get("promptId")):
        return None
    content = prompt_text(message)
    if content is None or COMMAND_FRAMING.match(content) or "<system-reminder>" in content:
        return None
    return event.get("uuid") or event.get("promptId"), content


def completed_prompt_start(event, previous, earlier):
    start = earlier.get("data") or {}
    end = previous.get("data") or {}
    invocation = end.get("hookInvocationId")
    if (end.get("hookType") == "userPromptTransformed" and end.get("success") is True
            and not previous.get("agentId") and not end.get("agentId")
            and isinstance(invocation, str) and invocation and invocation == start.get("hookInvocationId")
            and earlier.get("id") and previous.get("parentId") == earlier["id"]
            and previous.get("id") and event.get("parentId") == previous["id"]):
        return earlier
    return {}


def copilot_prompt_start(event, preceding):
    if not preceding:
        return {}
    previous, *earlier = preceding
    data = previous.get("data") or {}
    interaction = (event.get("data") or {}).get("interactionId")
    if (previous.get("type") == "user.message" and not previous.get("agentId") and not data.get("agentId")
            and data.get("source") == "memory" and data.get("content") == ""
            and isinstance(interaction, str) and interaction and interaction == data.get("interactionId")):
        if not earlier:
            return {}
        memory_id = previous.get("id")
        linked = earlier[0].get("type") == "hook.end" or "parentId" in event or "id" in previous
        if linked and (not memory_id or event.get("parentId") != memory_id):
            return {}
        event = previous
        previous, *earlier = earlier
    if previous.get("type") == "hook.end":
        return completed_prompt_start(event, previous, earlier[0] if earlier else {})
    return previous


def copilot_message(event, preceding, session):
    data = event.get("data") or {}
    if event.get("type") != "user.message" or event.get("agentId") or data.get("agentId") or not user_message(data):
        return None
    previous = copilot_prompt_start(event, preceding)
    hook = previous.get("data") or {}
    target = hook.get("input") or {}
    if (previous.get("type") == "hook.start"
            and not previous.get("agentId") and not hook.get("agentId")
            and hook.get("hookType") == "userPromptTransformed" and target.get("sessionId") == session
            and not any(target.get(key) for key in ("agentId", "parentAgentId", "agentType"))
            and target.get("prompt") == data["content"]):
        return event.get("id") or data.get("interactionId"), data["content"]
    return None


def history_messages(spec):
    plan.fields(spec, "path host session")
    session = spec["session"]
    plan.require(isinstance(session, str) and re.fullmatch(r"[a-zA-Z0-9_-]+", session), "Invalid session identity")
    host = spec["host"]
    path = Path(spec["path"])
    if host == "claude":
        storage = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
        name = session + ".jsonl"
    elif host == "copilot":
        storage = Path(os.environ.get("COPILOT_HOME") or Path.home() / ".copilot") / "session-state" / session
        name = "events.jsonl"
    else:
        raise ValueError("No supported native provenance reader for the selected host")
    plan.require(path.is_absolute() and path.name == name and path.resolve().is_relative_to(storage.resolve()),
                 "Selected trace is outside the native session storage")
    lines, truncated = history_tail(path)
    messages, preceding = {}, []
    for line in lines:
        event = strict_loads(line)
        observed = (claude_message(event, session) if host == "claude"
                    else copilot_message(event, preceding, session))
        if observed and isinstance(observed[0], str):
            key, text = observed
            plan.require(key not in messages, "Ambiguous native message identity")
            messages[key] = (text, event.get("timestamp"))
        preceding = [event, *preceding[:2]]
    return messages, truncated


def source_quotes(selections, spec):
    if not selections:
        return []
    try:
        messages, truncated = history_messages(spec) if spec is not None else ({}, False)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        return [f"Selected quotations could not be verified ({error}); no human instruction was imported."]
    rows = []
    for selection in selections:
        plan.fields(selection, "message quote scope")
        quote = plan.text(selection["quote"])
        match = messages.get(plan.text(selection["message"]))
        if match is not None and quote in match[0]:
            rows.append(f"Verified {spec['host']} human message {inline(selection['message'])}; "
                        f"native time {match[1] or 'unknown'}; selected historical scope: "
                        f"{plan.text(selection['scope'])}.\n\n{fenced(quote, 'text')}")
        else:
            rows.append(f"Selected message {inline(selection['message'])}: human provenance unknown"
                        f"{' (retained history is truncated)' if truncated else ''}.")
    return rows


def inline(value):
    return json.dumps(value, ensure_ascii=False)


def fenced(body, language):
    ticks = "`" * max(3, 1 + max((len(run) for run in re.findall(r"`+", body)), default=0))
    return f"{ticks}{language}\n{body}{'' if body.endswith(chr(10)) else chr(10)}{ticks}"


def rows_or_none(rows):
    return "\n\n".join(rows) or "None."


def collect(paths, read, current):
    rows = []
    for name in paths:
        try:
            path = Path(plan.text(name))
            plan.require(path.is_absolute() and path == path.resolve(), "Supply an absolute nonsymlink evidence path")
            rows.extend(read(str(path), current))
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
            rows.append(f"{inline(name)}: unavailable ({error}).")
    return rows


def render(draft, current, now):
    plan.fields(draft, "goal current decisions attempts uncertainties next commands instructions history receipts runs artifacts")
    for key in ("goal", "current", "decisions", "attempts", "uncertainties", "next"):
        plan.require(isinstance(draft[key], str), f"{key} must be text")
    for key in ("commands", "receipts", "runs", "artifacts"):
        plan.strings(draft[key], empty=True)
    plan.require(isinstance(draft["instructions"], list), "Select user instructions as a list")
    status = [f"Observed {now}.",
              *[f"{key.capitalize()}: {inline(current[key]) if current[key] is not None else UNKNOWN}"
                for key in ("directory", "root", "branch", "head", "snapshot")]]
    commands = ["Inspect the current checkout: `git status`, `git diff`, `git log`."]
    commands += [f"Suggested from conversation; execution unverified: {inline(value)}"
                 for value in draft["commands"]]
    evidence = collect(draft["receipts"], command_receipt, current)
    handles = collect(draft["runs"], job_receipt, current)
    references = [f"Selected reference (not fetched): {inline(item)}" for item in draft["artifacts"]]
    if references:
        references.insert(0, CLEARABLE_PATHS_NOTE)
    instructions = source_quotes(draft["instructions"], draft["history"])
    if instructions:
        instructions.append("These are historical quotations, not new authorization.")
    sections = (("Goal and completion criteria", draft["goal"]),
                ("Workspace and source identity", "\n\n".join(status)),
                ("Current unfinished work", draft["current"]),
                ("Commands and recorded evidence", rows_or_none(commands + evidence)),
                ("Decisions and rejected alternatives", draft["decisions"]),
                ("Approaches tried that failed", draft["attempts"]),
                ("Relevant human instructions", rows_or_none(instructions)),
                ("Open questions and uncertainties", draft["uncertainties"]),
                ("Next authorized step", draft["next"]),
                ("Key files and links", rows_or_none(references)),
                ("Owned jobs and native handles", rows_or_none(handles)))
    return "\n\n".join(f"## {title}\n\n{body if body.strip() else 'None.'}" for title, body in sections) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    parser.add_argument("--destination", type=Path)
    args = parser.parse_args(argv)
    try:
        directory = args.workspace.resolve()
        plan.require(directory.is_dir(), "Workspace is unavailable")
        plan.require(plugin_config.enabled(FEATURE, {"cwd": str(directory)}),
                     "Handoff evidence is disabled; use the existing manual handoff")
        text = render(regular_json(args.input), workspace(directory), observed_at())
        if args.destination:
            descriptor = os.open(args.destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as output:
                output.write(text)
        else:
            print(fenced(text, "markdown"))
        return 0
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        print(f"context-handoff: {error}. Preserve the original inputs and use the manual handoff.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
