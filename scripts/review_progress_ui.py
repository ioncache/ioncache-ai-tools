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


def invocations(command, cwd):
    """Each review script the command runs or replays, with its literal path argument."""
    tokens = tokenize_command(command)
    if any(is_shell_operator(token, {"<<", "<<-"}) for token in tokens):
        return []
    found = []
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
        found.append((script, (cwd / args[2]).absolute()))
    return found


def discover(command, cwd):
    manifests = []
    for script, path in invocations(command, cwd):
        if script == "review_entry.py":
            state = review_setup.load(path)
            path = Path(state["records"]["scratch_directory"]) / "launches.json"
        manifests.append(str(path))
    return list(dict.fromkeys(manifests))


def rejection(command, cwd):
    """Why a review run must be reissued: an unexpanded shell path hides it from the progress display."""
    for script, path in invocations(command, cwd):
        literal = str(path)
        if script != "review_report.py" and ("$" in literal or "`" in literal) and not path.exists():
            return ("The review progress display reads the literal command text, and this review run uses a "
                    "shell variable or substitution in its path. Run the returned next_command_line again "
                    "exactly as given, with no variables, cd, chaining or redirects.")
    return None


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
    label = f"{runner.runtime.setup['project']} ({runner.runtime.setup['target']})"
    report = None
    if settings["report_enabled"] and snapshot["closed"] is not None:
        saved = review_report.retained(runner.runtime, allow_pending=True)
        if saved is not None:
            report = {"identity": saved["document"]["identity"], "path": saved["report"], "text": saved["text"]}
    return {
        **settings,
        "done": snapshot["closed"] is not None and (not settings["report_enabled"] or report is not None),
        "message": review_runner.progress_message(snapshot, label),
        "view": review_runner.progress_view(snapshot, label),
        "report": report,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    discovery = commands.add_parser("discover")
    discovery.add_argument("--cwd", type=Path, required=True)
    checking = commands.add_parser("check")
    checking.add_argument("--cwd", type=Path, required=True)
    snapshot = commands.add_parser("read")
    snapshot.add_argument("manifest", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command in ("discover", "check"):
            command = sys.stdin.read(131073)
            if len(command) > 131072:
                raise ValueError("Review command exceeds the display input limit")
            value = ({"reason": rejection(command, args.cwd)} if args.command == "check"
                     else {"manifests": discover(command, args.cwd)})
        else:
            value = read(args.manifest)
        print(json.dumps(value))
        return 0
    except (OSError, ValueError, KeyError, TypeError, review_runner.storage.LedgerError):
        print("Review display unavailable; native work and its command output are unchanged.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
