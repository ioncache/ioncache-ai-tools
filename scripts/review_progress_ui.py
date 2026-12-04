#!/usr/bin/env python3
"""Read review progress and retained reports for Claude's native UI."""

import argparse
import json
from pathlib import Path
import re
import sys

import review_options
import review_report
import review_runner
import review_setup

from rule_engine import command_executable, is_shell_operator, split_into_simple_commands, tokenize_command


def discover(command, cwd):
    tokens = tokenize_command(command)
    if any(is_shell_operator(token, {"<<", "<<-"}) for token in tokens):
        return []
    manifests = []
    for simple in split_into_simple_commands(tokens):
        args = command_executable(simple)
        if len(args) == 2 and args[0] == "cd":
            cwd = (cwd / args[1]).resolve()
            continue
        if args and re.fullmatch(r"python(?:3(?:\.\d+)?)?", args[0]):
            args = args[1:]
            while args and args[0] in ("-B", "-u"):
                args = args[1:]
        if len(args) < 3:
            continue
        script = Path(args[0]).name
        action = {"review_entry.py": "run", "review_runner.py": "run", "review_report.py": "report"}.get(script)
        if action is None or args[1] != action:
            continue
        if script == "review_report.py" and (
                "--format=json" in args or any(args[i:i + 2] == ["--format", "json"] for i in range(3, len(args)))):
            continue
        path = (cwd / args[2]).absolute()
        if script == "review_entry.py":
            state = review_setup.load(path)
            path = Path(state["records"]["scratch_directory"]) / "launches.json"
        manifests.append(str(path))
    return list(dict.fromkeys(manifests))


def display_settings(config, frozen):
    return {
        "enabled": all(value.get("live_progress_enabled", False) for value in (config, frozen)),
        "report_enabled": all(value.get("canonical_output_enabled", False) for value in (config, frozen)),
    }


def read(manifest):
    if not manifest.exists():
        state = review_setup.load(manifest.parent.parent / "setup.json")
        if manifest != Path(state["records"]["scratch_directory"]) / "launches.json":
            raise ValueError("Progress path does not belong to this setup")
        config = review_options.read_configuration("review-code", state["project"])
        frozen = state["review_options"]["configuration"]
        return {**display_settings(config, frozen), "pending": True}
    runner = review_runner.Runner(manifest)
    frozen = runner.runtime.plan["request"]["review_options"]["configuration"]
    settings = display_settings(runner.runtime.config, frozen)
    if not any(settings.values()):
        return settings
    snapshot = runner.progress_snapshot()
    report = None
    if settings["report_enabled"] and snapshot["closed"] is not None:
        saved = review_report.retained(runner.runtime, allow_pending=True)
        if saved is not None:
            report = {"identity": saved["document"]["identity"], "path": saved["report"], "text": saved["text"]}
    return {
        **settings,
        "done": snapshot["closed"] is not None and (not settings["report_enabled"] or report is not None),
        "signature": review_runner.records.digest({"workers": snapshot["workers"], "closed": snapshot["closed"]}),
        "message": review_runner.progress_message(
            snapshot, f"{runner.runtime.setup['project']} ({runner.runtime.setup['target']})"),
        "report": report,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    discovery = commands.add_parser("discover")
    discovery.add_argument("--cwd", type=Path, required=True)
    snapshot = commands.add_parser("read")
    snapshot.add_argument("manifest", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "discover":
            command = sys.stdin.read(131073)
            if len(command) > 131072:
                raise ValueError("Review command exceeds the display input limit")
            value = {"manifests": discover(command, args.cwd)}
        else:
            value = read(args.manifest)
        print(json.dumps(value))
        return 0
    except (OSError, ValueError, KeyError, TypeError, review_runner.storage.LedgerError):
        print("Review display unavailable; native work and its command output are unchanged.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
