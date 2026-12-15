#!/usr/bin/env python3
"""Freeze comparable review inputs without sharing identities or consumed work."""

import argparse
import json
from pathlib import Path
import sys

import review_assignments as assignments
import review_ledger as storage
import review_options
import review_run
import review_setup as setup


def policy(plan):
    return {key: plan[key] for key in ("policy_resources", "registry", "required",
                                      "read_contract", "assessment_contract",
                                      "decision_contract", "execution_contract")}


def verify(value):
    assignments.verify_identity(value)
    assignments.require(value["schema"] == 1, "Unsupported input bundle")
    current = review_options.read_configuration("review-code", value["project"])
    assignments.require(current["skill_enabled"] and current["setup_enabled"],
                        "Setup or skill disabled; retain the bundle and use the permitted direct protocol")
    assignments.require(setup.configuration_matches(current, value["review_options"]["configuration"]),
                        "Frozen configuration changed; restore it or prepare a distinct comparison cohort")
    scope = value["scope"]
    assignments.require(isinstance(scope["path_filters"], list), "Frozen path filters need a list")
    actual = setup.source_scope(Path(scope["root"] if "pr" in scope else value["project"]),
                                scope["base"], files=scope["path_filters"],
                                all_files=scope["all_files"], head=scope["head"])
    if "pr" in scope:
        actual["pr"] = scope["pr"]
    normalized_scope = {key: item for key, item in scope.items() if key != "language_detection"}
    normalized_scope["path_filters"] = actual["path_filters"]
    assignments.require(actual == normalized_scope,
                        "Frozen source scope changed; restore it or prepare a distinct cohort")
    sources = {key: [setup.source_record(row) for row in value["decisions"][key]]
               for key in ("project_sources", "project_categories")}
    assignments.require(sources == value["governing_sources"],
                        "Frozen governing sources changed; restore them or prepare a distinct cohort")
    registry = assignments.effective_registry({"review_options": value["review_options"], **sources})
    resources = {name: assignments.resource(name) for name in value["policy"]["policy_resources"]}
    assignments.require(registry == value["policy"]["registry"] and
                        resources == value["policy"]["policy_resources"],
                        "Frozen review policy changed; restore it or prepare a distinct cohort")


def freeze(setup_file, output, *, decisions=None):
    state = setup.load(setup_file)
    private = Path(state["records"]["scratch_directory"])
    if decisions is None:
        plan = setup.read(private / "plan.json")
        decisions = setup.read(private / "decisions.json")
    else:
        decisions = setup.resolve_efforts(decisions, state["review_options"])
        plan = assignments.prepare(setup.request_for(state, decisions))
    assignments.verify_plan(plan)
    setup.verify_sources(state)
    value = assignments.seal({
        "schema": 1, **{key: state[key] for key in ("project", "target", "scope", "review_options")},
        "decisions": decisions, "policy": policy(plan),
        "governing_sources": {key: plan["request"][key] for key in ("project_sources", "project_categories")},
    })
    verify(value)
    output = Path(output).absolute()
    storage.external_directory(output.parent, Path(state["scope"]["root"]))
    setup.retain(output, value)
    return {"bundle": str(output), "identity": value["identity"]}


def reuse(bundle, *, scratch_parent=None, context=None):
    value = setup.read(bundle)
    verify(value)
    if context is not None:
        assignments.require(isinstance(context, dict) and context.keys() <= {"harness", "lead"},
                            "Run context accepts only observed harness and lead provenance")
        setup.review_records.observation(context.get("harness", {}), ("name", "version"))
        setup.review_records.observation(context.get("lead", {}), ("model", "effort"))
    started = {"at": review_run.now(), "kind": "observation",
               "source": "review_inputs.py reuse; frozen input preparation excluded"}
    result = setup.initialize(Path(value["project"]), value["target"], value["scope"],
                              value["review_options"], started, scratch_parent, context)
    setup.save(Path(result["decisions_file"]), value["decisions"])
    manifest = setup.finish(result["setup_file"], value["decisions"])
    plan = setup.read(manifest["plan"])
    assignments.require(policy(plan) == value["policy"],
                        "Generated contract differs from frozen inputs; retain this unused setup and prepare a distinct cohort")
    private = Path(manifest["records"]["scratch_directory"])
    setup.retain(private / "input-bundle.json", {"path": str(Path(bundle).absolute()), "identity": value["identity"]})
    return {**manifest, "input_bundle": value["identity"]}


def reference(private, plan):
    marker = Path(private) / "input-bundle.json"
    if not marker.exists():
        return None
    pointer = setup.read(marker)
    path = Path(pointer["path"])
    storage.external_directory(path.parent, Path(plan["request"]["root"]))
    value = setup.read(path)
    assignments.verify_identity(value)
    request = plan["request"]
    assignments.require(value["identity"] == pointer["identity"] and
                        all(value["scope"][key] == request[key] for key in ("root", "base", "snapshot")) and
                        value["review_options"] == request["review_options"] and
                        value["governing_sources"] == {
                            key: request[key] for key in ("project_sources", "project_categories")} and
                        value["decisions"] == setup.read(Path(private) / "decisions.json") and
                        value["policy"] == policy(plan),
                        "Input definition does not match the frozen review; recover its original reference")
    return pointer


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    capture = commands.add_parser("freeze")
    capture.add_argument("setup", type=Path)
    capture.add_argument("--output", type=Path, required=True)
    execute = commands.add_parser("reuse")
    execute.add_argument("bundle", type=Path)
    execute.add_argument("--scratch-parent", type=Path)
    execute.add_argument("--context", type=Path)
    args = parser.parse_args(argv)
    try:
        result = (freeze(args.setup, args.output) if args.command == "freeze" else
                  reuse(args.bundle, scratch_parent=args.scratch_parent,
                        context=setup.read(args.context) if args.context else None))
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, TypeError, KeyError, storage.LedgerError) as error:
        print(f"review-inputs: {error}. No workers launched; preserve existing runs and inputs.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
