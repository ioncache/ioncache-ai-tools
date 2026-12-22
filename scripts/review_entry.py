#!/usr/bin/env python3
"""Own ordinary review input reuse and native execution routing."""

import argparse
import copy
import json
from pathlib import Path
import shlex
import re
import subprocess
import sys
import time
from uuid import uuid4

import review_assignments as records
import review_dispatch
import review_inputs
import review_ledger as storage
import review_process
import review_runner
import review_setup as setup
import review_source


PLUGIN = Path(__file__).resolve().parents[1]


def start(project, base, target, argv, *, host, intent, fresh_inputs=False, **scope):
    records.require(host in review_process.HOSTS, "Choose the current authorized native host")
    records.text(intent, "Verbatim user request and explicit constraints")
    result = setup.start(project, base, target, argv, **scope)
    if not result["enabled"]:
        return result
    state = setup.load(result["setup_file"])
    reuse = (state["review_options"]["configuration"].get("input_reuse_enabled", False) and
             state["records"]["enabled"])
    identity = records.digest({
        **{key: state[key] for key in ("project", "target", "scope", "review_options")},
        "intent": intent, "host": host, "plugin": review_source.describe(PLUGIN)["identity"],
        "fresh": uuid4().hex if fresh_inputs or not reuse else None,
    })
    parent = (storage.state_directory() / "reviews" / "inputs" if reuse else
              Path(state["records"]["directory"]) / "inputs")
    folder = storage.external_directory(parent / identity, Path(state["scope"]["root"]))
    setup.review_records.private_directory(folder)
    value = records.seal({"schema": 1, "setup_identity": state["identity"], "host": host,
                          "intent": intent, "cohort": identity, "bundle": str(folder / "bundle.json")})
    setup.retain(Path(result["setup_file"]).parent / "entry.json", value)
    if Path(value["bundle"]).exists():
        bundle = setup.read(value["bundle"])
        review_inputs.verify(bundle)
        setup.save(Path(result["decisions_file"]), bundle["decisions"])
        result.update(status="inputs-reused", input_bundle=bundle["identity"])
    command = ["python3", "-B", str(Path(__file__).resolve()), "run",
               result["setup_file"], "--decisions", result["decisions_file"]]
    return {**result, "input_cohort": identity, "next_command": command, "next_command_line": shlex.join(command),
            "next": "Fill only unresolved judgment inputs, then run next_command_line exactly as given. "
                    "Code chooses native execution or an evidenced direct fallback; do not choose a route."}


def entry_for(state):
    value = setup.read(Path(state["setup_file"]).parent / "entry.json")
    records.verify_identity(value)
    records.require(value["schema"] == 1 and value["setup_identity"] == state["identity"],
                    "Entry belongs to a different setup; retain the original entry")
    path = Path(value["bundle"])
    storage.external_directory(path.parent, Path(state["scope"]["root"]))
    records.require(path.name == "bundle.json" and path.parent.name == value["cohort"],
                    "Input cohort storage changed")
    return value


def execution_decisions(decisions, entry):
    value = copy.deepcopy(decisions)
    value["readiness"].update(
        mode="flat",
        delegation=f"Fresh independent {entry['host']} contexts; execution-route.json identifies the launch owner.",
        collection="Collect native completion from the selected route's owner; never infer it from file existence.",
        cancellation="Use the selected route's owner: review_runner.py cancel for native-cli, "
                     "the host's native stop controls for direct dispatch. Confirm owned worker termination.",
        worker_storage="Assigned private report paths outside the source tree; native permissions remain enforced.")
    intent = "User request and explicit constraints: " + entry["intent"]
    if intent not in value["constraints"]:
        value["constraints"].insert(0, intent)
    return value


def prepare_locked(state, entry, decisions):
    bundle_path = Path(entry["bundle"])
    if bundle_path.exists():
        bundle = setup.read(bundle_path)
        review_inputs.verify(bundle)
        selected = bundle["decisions"]
    else:
        selected = execution_decisions(decisions, entry)
        review_inputs.freeze(state["setup_file"], bundle_path, decisions=selected)
    manifest = setup.finish(state["setup_file"], selected)
    setup.retain(Path(state["setup_file"]).parent / "proposed-decisions.json", decisions)
    bundle = review_inputs.freeze(state["setup_file"], bundle_path)
    setup.retain(Path(manifest["records"]["scratch_directory"]) / "input-bundle.json", {
        "path": str(bundle_path), "identity": bundle["identity"], "cohort": entry["cohort"]})
    return {**manifest, "input_bundle": bundle["identity"], "input_cohort": entry["cohort"]}


def prepare(setup_file, decisions):
    state = setup.load(setup_file)
    entry = entry_for(state)
    private = Path(state["records"]["scratch_directory"])
    marker = private / "input-bundle.json"
    if marker.exists():
        records.require(setup.read(Path(setup_file).parent / "proposed-decisions.json") == decisions,
                        "Prepared decisions changed; resume the original work, not new discovery")
        manifest, bundle = setup.read(private / "launches.json"), setup.read(marker)
        return {**manifest, "manifest_file": str(private / "launches.json"),
                "input_bundle": bundle["identity"], "input_cohort": entry["cohort"]}
    deadline = time.monotonic() + 5
    while True:
        try:
            with setup.review_records.locked(Path(entry["bundle"]).parent):
                return prepare_locked(state, entry, decisions)
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise ValueError("Input cohort is busy; retry this same setup after the other writer finishes") from None
            time.sleep(0.05)


def declared_flags(help_text):
    flags, options = set(), False
    for line in help_text.splitlines():
        if line.strip() == "Options:":
            options = True
        elif line and not line[0].isspace():
            options = False
        elif options:
            declaration = re.match(r"^ {2,6}(-[\w-]+(?:,\s*-[\w-]+)*)(?=\s|=|$)", line)
            if declaration:
                flags.update(re.findall(r"-[\w-]+", declaration[1]))
    return flags


def native_profile(host, roles=None):
    profile = (review_process.profile(host, plugin_dir=PLUGIN) if host == "copilot" else
               review_process.profile(host))
    available = {}
    for subcommand in ([], ["exec"]) if host == "codex" else ([],):
        result = subprocess.run([profile["executable"], *subcommand, "--help"],
                                capture_output=True, text=True, timeout=15, check=True)
        available["exec" if subcommand else "root"] = declared_flags(result.stdout + result.stderr)
    required = {key: set() for key in available}
    choices = roles or {"default": {"model": None, "effort": None}}
    for choice in choices.values():
        args = review_process.command({
            "profile": profile, "selection": choice, "session": "preflight",
            "root": "/source", "private": "/private", "plugin_root": str(PLUGIN),
            "prompt": "preflight",
            **({"report_correction": True, "directory": "/private/job"} if host == "claude" else {}),
        })
        scope = "root"
        for arg in args[1:]:
            if host == "codex" and arg == "exec":
                scope = "exec"
            elif arg.startswith("-"):
                required[scope].add(arg)
    missing = sorted(f"{flag} ({scope})" for scope in required for flag in required[scope] - available[scope])
    records.require(not missing, "Native CLI lacks required flags: " + ", ".join(missing))
    return profile


def route(manifest, host):
    runtime = review_dispatch.Dispatch(manifest["manifest_file"])
    configuration = runtime.private / "runner/configuration.json"
    if configuration.exists():
        return {"mode": "native-cli", "reason": "Resume the original runner; do not transfer started work."}
    config = runtime.config
    disabled = [key for key in ("runner_enabled", "run_log_enabled", "dispatch_enabled",
                                "incremental_adjudication_enabled", "report_assembly_enabled",
                                "canonical_output_enabled")
                if not config.get(key) or not runtime.plan["request"]["review_options"]["configuration"].get(key)]
    reason = "Required automation disabled: " + ", ".join(disabled) if disabled else runtime.unavailable()
    if not reason and runtime.state is not None and any(
            row["status"] != "reserved" for row in runtime.state["assignments"].values()):
        reason = "Existing direct-dispatch workers remain owned by their native caller; reconcile them."
    if not reason:
        try:
            return {"mode": "native-cli", "profile": native_profile(host, runtime.manifest["selection"]["roles"]),
                    "reason": "Native executable and required flags verified; actual access is observed during work."}
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            reason = f"Native preflight failed: {error}"
    return {"mode": "direct", "reason": reason, "manifest": manifest["manifest_file"],
            "next_command": ["python3", "-B", str(PLUGIN / "scripts/review_dispatch.py"),
                             manifest["manifest_file"]],
            "instructions": "Follow DISPATCH.md with the retained manifest. Reservations are not launches; "
                            "reconcile existing native workers before dispatching unstarted assignments."}


def run(setup_file, decisions):
    manifest = prepare(setup_file, decisions)
    entry = entry_for(setup.load(setup_file))
    execution = route(manifest, entry["host"])
    path = Path(setup_file).parent / "execution-route.json"
    if execution["mode"] == "direct":
        setup.save(path, execution)
        print(json.dumps(execution, indent=2))
        return 0
    if not path.exists() or setup.read(path)["mode"] != "native-cli":
        setup.save(path, execution)
    args = ["run", manifest["manifest_file"], "--host", entry["host"]]
    if entry["host"] == "copilot":
        args += ["--plugin-dir", str(PLUGIN)]
    return review_runner.main(args)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    begin = commands.add_parser("start", allow_abbrev=False)
    begin.add_argument("--root", type=Path, default=Path.cwd())
    begin.add_argument("--base")
    begin.add_argument("--target", required=True)
    begin.add_argument("--repo", dest="repository")
    begin.add_argument("--host", choices=review_process.HOSTS, required=True)
    begin.add_argument("--intent", required=True, help="Verbatim user request, including explicit conversational limits")
    begin.add_argument("--fresh-inputs", action="store_true", help="Prepare a distinct, non-comparable input cohort")
    begin.add_argument("--head")
    begin.add_argument("--file", action="append")
    begin.add_argument("--all-files", action="store_true")
    begin.add_argument("--scratch-parent", type=Path)
    begin.add_argument("--context", type=Path)
    begin.add_argument("--option-context", type=Path)
    begin.add_argument("options", nargs=argparse.REMAINDER)
    execute = commands.add_parser("run")
    execute.add_argument("setup", type=Path)
    execute.add_argument("--decisions", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            return run(args.setup, setup.read(args.decisions))
        options = args.options[1:] if args.options[:1] == ["--"] else args.options
        result = start(args.root, args.base, args.target, options, host=args.host, intent=args.intent,
                       fresh_inputs=args.fresh_inputs, files=args.file, all_files=args.all_files,
                       head=args.head, scratch_parent=args.scratch_parent,
                       context=setup.read(args.context) if args.context else None,
                       option_context=setup.read(args.option_context) if args.option_context else None,
                       repository=args.repository)
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, storage.LedgerError) as error:
        print(f"review-entry: {error}. Preserve this setup and retry after correcting the input. "
              "Use start --fresh-inputs only for an explicitly distinct input definition, never to restart "
              "dispatched work. No permission is granted by a failed check.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
