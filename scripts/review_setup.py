#!/usr/bin/env python3
"""Prepare a standalone review from resolved scope and structured caller decisions."""

import argparse
import copy
import json
import os
from pathlib import Path
import sys
import tempfile

import review_assignments as assignments
import review_languages
import review_ledger as storage
import review_options
import review_pr_source
import review_records
import review_run
from report_json import strict_loads


require = assignments.require
DECISION_FIELDS = {
    "objective", "constraints", "language_groups", "project_sources", "project_categories",
    "exclusions", "readiness", "selection",
}


def read(path):
    return strict_loads(review_records.private_file(Path(path)))


def save(path, value):
    storage.atomic_write(path, review_records.bounded_encode(value))


def retain(path, value):
    if path.exists():
        require(read(path) == value, f"Retained input changed: {path}; recover its original bytes")
    else:
        save(path, value)


def options_for(project, argv, context=None):
    parsed = review_options.merge_context(
        review_options.parse_options("review-code", argv), {} if context is None else context)
    return review_options.configured_options(
        parsed, review_options.read_configuration("review-code", project))


def source_scope(project, base, *, files=None, all_files=False, head=None, languages=False):
    root = Path(os.fsdecode(storage.git(project, ["rev-parse", "--show-toplevel"])).strip()).resolve()
    current = storage.fingerprint(None, root)
    commit = storage.git(root, ["rev-parse", "--verify", "--end-of-options", base + "^{commit}"])
    commit = commit.decode().strip()
    require(head is None or current["manifest"]["head"] == head,
            "Requested head is not checked out; use the configured worktree launcher for that head")
    base = commit
    changed = storage.git(root, ["diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", base, "--"])
    names = set(os.fsdecode(changed).split("\0")) - {""}
    untracked = storage.git(root, ["ls-files", "-z", "--others", "--exclude-standard"])
    names.update(set(os.fsdecode(untracked).split("\0")) - {""})
    if all_files:
        names = set(current["manifest"]["files"])
    filters = []
    if files:
        prefixes = []
        for value in files:
            path = Path(os.path.abspath(project / value))
            require(path.is_relative_to(root) and ".git" not in path.relative_to(root).parts,
                    "Explicit scope must stay inside the worktree and outside Git metadata")
            prefixes.append(path.relative_to(root))
        require(all(any(Path(name).is_relative_to(prefix)
                        for name in set(current["manifest"]["files"]) | names) for prefix in prefixes),
                "Explicit scope is missing or excluded from the snapshot; supply an explicit alternative identity")
        names = {name for name in names if any(Path(name).is_relative_to(prefix) for prefix in prefixes)}
        filters = sorted({os.path.relpath(root / prefix, project) for prefix in prefixes})
    inventory = {}
    for name in sorted(names):
        entry = current["manifest"]["files"].get(name)
        if entry is None:
            body = storage.git(root, ["show", f"{base}:{name}"])
            entry = {"mode": "deleted", "blob": storage.digest(body)}
        inventory[name] = entry
    scope = {"root": str(root), "base": base, "comparison_ref": commit,
             "snapshot": current["snapshot"], "head": current["manifest"]["head"],
             "files": inventory, "untracked": sorted(set(os.fsdecode(untracked).split("\0")) - {""}),
             "all_files": all_files, "path_filters": filters}
    if languages:
        try:
            scope["language_detection"] = review_languages.detect(
                scope, current["manifest"]["files"].get(".gitattributes"))
        except (OSError, ValueError, storage.LedgerError) as error:
            scope["language_detection"] = {"records": {}, "unknown": dict.fromkeys(inventory, "detection unavailable"),
                                           "limitation": str(error)}
    require(current["manifest"] == storage.snapshot(root), "Worktree changed during scope discovery")
    return scope


def allocate(project, target, scratch_parent=None, context=None):
    limitations = []
    try:
        records = review_records.initialize(project, target, context)
    except (OSError, ValueError, storage.LedgerError) as error:
        records = {"enabled": False}
        limitations.append(f"Durable review records unavailable: {error}")
    if records["enabled"]:
        return records, limitations
    parent = Path(scratch_parent or tempfile.gettempdir()).resolve()
    storage.external_directory(parent, project)
    directory = Path(tempfile.mkdtemp(prefix="ioncache-review-", dir=parent))
    (directory / "reports").mkdir(mode=0o700)
    return {"enabled": False, "run_id": None, "directory": str(directory),
            "scratch_directory": str(directory / "reports")}, limitations


def decision_template(scope):
    groups = {}
    if "language_detection" not in scope:
        for name in scope["files"]:
            groups.setdefault(Path(name).suffix or "(no extension)", []).append(name)
    return {
        "objective": None, "constraints": [], "exclusions": [], "project_sources": [],
        "project_categories": [],
        "language_groups": [
            {"files": names, "languages": None, "evidence": None} for names in groups.values()],
        "readiness": {
            "mode": None, "delegation": None, "collection": None,
            "cancellation": None, "worker_storage": None, "requirements": None,
        },
        "selection": {"mode": None, "evidence": None, "disclosure": None,
                      "roles": {role: {"model": None, "effort": None} for role in review_options.ROLES}},
    }


def start(project, base, target, argv, *, files=None, all_files=False, head=None,
          scratch_parent=None, context=None, option_context=None, repository=None):
    started = {"at": review_run.now(), "kind": "observation",
               "source": "review_setup.py start; earlier invocation/target resolution excluded"}
    project = Path(project).resolve()
    options = options_for(project, argv, option_context)
    config = options["configuration"]
    if "post_comments" in options:
        # A PR review stages what a later post needs, so posting can follow the review without the flag.
        options["stage_posting"] = bool(options["stage_posting"] or (
            config["post_comments_enabled"] and review_pr_source.is_pr(target)))
    if not config["skill_enabled"] or not config["setup_enabled"]:
        return {"enabled": False, "skill_enabled": config["skill_enabled"],
                "reason": "Setup disabled; use the existing packet protocol only if the skill is enabled."}
    languages = config.get("source_languages_enabled", False)
    assignments.text(target, "Resolved target description")
    if context is not None:
        require(isinstance(context, dict) and context.keys() <= {"harness", "lead"},
                "Run context accepts only observed harness and lead provenance")
        review_records.observation(context.get("harness", {}), ("name", "version"))
        review_records.observation(context.get("lead", {}), ("model", "effort"))
    if review_pr_source.is_pr(target) and config.get("pr_source_enabled", False):
        base = review_pr_source.caller_base(project, base)
        root, facts = review_pr_source.prepare(project, target, repository=repository, head=head)
        if base:
            review_pr_source.ensure_base(root, project, base)
        filters = review_pr_source.caller_filters(project, facts, files)
        scope = source_scope(root, base or facts["merge_base"], files=filters, all_files=all_files, head=facts["head"],
                             languages=languages)
        scope["pr"] = facts
    else:
        require(base is not None, "Local-source reviews require an explicit comparison base (--base)")
        scope = source_scope(project, base, files=files, all_files=all_files, head=head, languages=languages)
    return initialize(project, target, scope, options, started, scratch_parent, context)


def initialize(project, target, scope, options, started, scratch_parent=None, context=None):
    records, limitations = allocate(project, target, scratch_parent, context)
    directory = Path(records["directory"])
    setup = directory / "setup.json"
    state = assignments.seal({
        "schema": 1, "setup_file": str(setup), "project": str(project),
        "target": target, "scope": scope, "review_options": options,
        "records": {key: value for key, value in records.items() if key != "record"},
        "started": started, "limitations": limitations,
    })
    save(setup, state)
    save(directory / "decisions.json", decision_template(scope))
    return {"enabled": True, "status": "needs-decisions", "setup_file": str(setup),
            "decisions_file": str(directory / "decisions.json"), "scope": scope,
            "review_options": options, "limitations": limitations,
            "next": "Read SETUP.md's decision fields; fill decisions.json, then run finish. "
                    "Do not create a controller or read helper implementations."}


def load(setup):
    setup = Path(os.path.abspath(setup))
    storage.external_directory(setup.parent)
    state = read(setup)
    assignments.verify_identity(state)
    require(state.get("schema") == 1 and state["setup_file"] == str(setup),
            "Setup moved or has an unsupported schema; retain the original location and evidence")
    require(state["records"]["directory"] == str(setup.parent) and
            state["records"]["scratch_directory"] == str(setup.parent / "reports"),
            "Setup storage boundaries changed")
    storage.external_directory(setup.parent, Path(state["scope"]["root"]))
    storage.external_directory(storage.safe_path(setup.parent, "reports"), Path(state["scope"]["root"]))
    return state


def validate_decisions(value, options):
    require(isinstance(value, dict) and value.keys() == DECISION_FIELDS,
            "Decisions must use exactly the generated template fields")
    assignments.text(value["objective"], "Objective")
    assignments.strings(value["constraints"], "Constraints")
    readiness = value["readiness"]
    require(isinstance(readiness, dict) and set(readiness) == {
        "mode", "delegation", "collection", "cancellation", "worker_storage", "requirements"},
        "Readiness needs the template's native capability and requirement evidence")
    require(readiness["mode"] in ("flat", "nested"), "Readiness mode must be flat or nested")
    for key in set(readiness) - {"mode"}:
        assignments.text(readiness[key], f"Readiness {key}")
    selection = value["selection"]
    require(isinstance(selection, dict) and set(selection) == {"mode", "evidence", "disclosure", "roles"},
            "Selection needs mode, evidence, disclosure and roles")
    require(selection["mode"] in ("auto", "configured", "explicit", "mixed"),
            "Invalid observed selection mode")
    for key in ("evidence", "disclosure"):
        assignments.text(selection[key], f"Selection {key}")
    require(isinstance(selection["roles"], dict) and set(selection["roles"]) == set(review_options.ROLES),
            "Selection must retain all role choices")
    for role, choice in selection["roles"].items():
        require(isinstance(choice, dict) and set(choice) == {"model", "effort"},
                "Selected roles need model and effort, with null for configured defaults")
        for key, chosen in choice.items():
            if chosen is not None:
                assignments.text(chosen, f"Selected {role} {key}")
            requested = options["roles"][role][key]
            require(requested is None or requested == chosen, f"Explicit {role} {key} cannot be replaced")
            if options["effective_model_selection"] == "configured":
                require(chosen == requested,
                        "Configured selection must not introduce overrides for unspecified roles")


def source_inventory(state, decisions):
    inventory = {}
    require(isinstance(decisions["language_groups"], list), "Language groups must be a list")
    for group in decisions["language_groups"]:
        require(isinstance(group, dict) and set(group) == {"files", "languages", "evidence"},
                "Language groups need files, languages and evidence")
        for name in assignments.strings(group["files"], "Language group files"):
            require(name in state["scope"]["files"] and name not in inventory,
                    "Language groups must name each scoped file at most once")
            inventory[name] = {key: group[key] for key in ("languages", "evidence")}
    captured = state["scope"].get("language_detection", {}).get("records", {})
    return {**captured, **inventory}


def source_record(source):
    require(isinstance(source, dict) and "path" in source, "Project sources need an authoritative file path")
    path = Path(source["path"])
    require(path.is_absolute() and path.is_file(), "Project source path must be an existing absolute file")
    original = path.read_bytes()
    body = original.decode()
    if "ranges" in source:
        lines, selected, previous = body.splitlines(keepends=True), [], 0
        require(isinstance(source["ranges"], list) and source["ranges"], "Source ranges need a nonempty list")
        for span in source["ranges"]:
            require(isinstance(span, dict) and set(span) == {"start", "end"} and
                    type(span["start"]) is int and type(span["end"]) is int and
                    previous < span["start"] <= span["end"] <= len(lines),
                    "Source ranges must be ordered, non-overlapping complete line intervals")
            selected.append("".join(lines[span["start"] - 1:span["end"]]))
            previous = span["end"]
        body = "\n\n".join(selected)
    return {**{key: value for key, value in source.items() if key != "path"},
            "source": str(path), "source_identity": storage.digest(original), "content": body}


def scope_materials(state, inventory):
    scope = state["scope"]
    root = Path(scope["root"])
    private = Path(state["records"]["scratch_directory"])
    files, mapped, constraints = [], {}, []
    for name, entry in scope["files"].items():
        destination = name
        if entry["mode"] in ("deleted", "120000"):
            content = (storage.git(root, ["show", f"{scope['base']}:{name}"]) if entry["mode"] == "deleted"
                       else os.fsencode(os.readlink(root / name)))
            require(storage.digest(content) == entry["blob"], "Source input differs from captured scope")
            directory = storage.safe_path(private, "source-inputs")
            directory.mkdir(mode=0o700, exist_ok=True)
            path = storage.safe_path(directory, storage.digest(os.fsencode(name)))
            if path.exists():
                require(path.read_bytes() == content, "Retained baseline/link source changed")
            else:
                storage.atomic_write(path, content)
            destination = str(path)
            kind = ("deleted baseline source" if entry["mode"] == "deleted"
                    else "symlink target text (not target content)")
            constraints.append(f"{destination} is {kind} for {name}; use original path {name} in findings.")
        files.append(destination)
        if name in inventory:
            mapped[destination] = inventory[name]
    return files, mapped, constraints


def verify_sources(state):
    root = Path(state["scope"]["root"])
    require(storage.fingerprint(None, root)["snapshot"] == state["scope"]["snapshot"],
            "Source snapshot changed; retain this run as incomplete, never adopt a new target on resume")
    private = Path(state["records"]["scratch_directory"])
    for name, entry in state["scope"]["files"].items():
        if entry["mode"] in ("deleted", "120000"):
            path = storage.safe_path(private, "source-inputs/" + storage.digest(os.fsencode(name)))
            require(storage.digest(review_records.private_file(path)) == entry["blob"],
                    f"Retained baseline/link source changed: {name}; recover the original input")
    return {"source_integrity": "unchanged", "snapshot": state["scope"]["snapshot"]}


def request_for(state, decisions):
    decisions = resolve_efforts(decisions, state["review_options"])
    validate_decisions(decisions, state["review_options"])
    scope = state["scope"]
    files, inventory, material_constraints = scope_materials(state, source_inventory(state, decisions))
    request = {
        "objective": decisions["objective"], "kind": "full", "target": state["target"],
        **{key: scope[key] for key in ("root", "base", "snapshot")},
        "files": files, "language_inventory": inventory,
        "source_paths": dict(zip(files, scope["files"])),
        "constraints": decisions["constraints"] + material_constraints,
        "scratch_directory": state["records"]["scratch_directory"],
        "review_options": state["review_options"],
        "exclusions": decisions["exclusions"] + assignments.depth_exclusions(
            state["review_options"], [row["id"] for row in decisions["project_categories"]],
            decisions["exclusions"]),
        "project_sources": [source_record(row) for row in decisions["project_sources"]],
        "project_categories": [source_record(row) for row in decisions["project_categories"]],
    }
    if state["records"]["run_id"]:
        request["run_id"] = state["records"]["run_id"]
    return request


def freeze_plan(state, decisions):
    private = Path(state["records"]["scratch_directory"])
    plan_path = storage.safe_path(private, "plan.json")
    decision_path = storage.safe_path(private, "decisions.json")
    if plan_path.exists():
        require(read(decision_path) == decisions,
                "Prepared decisions changed; retain the existing plan and spent work")
        plan = read(plan_path)
        assignments.verify_plan(plan)
        require(plan["request"]["review_options"] == state["review_options"] and
                all(plan["request"][key] == state["scope"][key] for key in ("root", "base", "snapshot")),
                "Plan does not belong to this setup")
        return plan_path, plan
    request = request_for(state, decisions)
    plan = assignments.prepare(request)
    retain(decision_path, decisions)
    retain(plan_path, plan)
    return plan_path, plan


def launch_records(state, plan):
    records = []
    private = Path(state["records"]["scratch_directory"])
    for key in plan["required"]:
        packet = plan["packets"][key]
        path = storage.safe_path(private, key.replace(":", "-") + "-packet.json")
        retain(path, packet)
        records.append({
            "assignment": packet["assignment"], "category": key, "role": "category-reviewer",
            "packet": str(path), "result_file": packet["result_file"],
            "prompt": assignments.launch_prompt(str(path), "category-reviewer", compact=True),
            "after": (["correctness-initial"] if key != "correctness" and
                      "correctness" in plan["required"] and
                      state["review_options"]["effective_strategy"] == "sweep-first" else []),
        })
    return records


def prepare_run(state, plan, launches):
    private = Path(state["records"]["scratch_directory"])
    log = storage.safe_path(private, "run.jsonl")
    status = review_run.init(
        log, plan, state["records"]["run_id"] or plan["phase_id"], started=state["started"],
        posting_requested=state["review_options"]["effective_post_comments"],
        limitations=state["limitations"])
    if status.get("enabled") is False:
        return None
    for row in launches:
        review_run.record(log, {
            "id": "setup-reserve-" + row["assignment"], "type": "reserve",
            "data": {"assignment": row["assignment"], "category": row["category"],
                     "role": row["role"], "retry_of": None, "result_file": row["result_file"],
                     "required": True},
        })
    return str(log)


def resolve_efforts(decisions, options):
    """Carry each role's resolved effort, including a depth default, into the frozen selection.

    Code does this so the launched worker and the report use the value the options resolved,
    whoever wrote the decisions. A caller's own non-null choice is left for validation to check."""
    value = copy.deepcopy(decisions)
    for role, choice in options["roles"].items():
        selected = value["selection"]["roles"].get(role)
        if selected is not None and selected.get("effort") is None and choice["effort"] is not None:
            selected["effort"] = choice["effort"]
    return value


def finish(setup, decisions):
    state = load(setup)
    decisions = resolve_efforts(decisions, state["review_options"])
    directory = Path(setup).parent
    with review_records.locked(directory):
        require(storage.fingerprint(None, Path(state["scope"]["root"]))["snapshot"] == state["scope"]["snapshot"],
                "Source snapshot changed; retain this run as incomplete, never adopt a new target on resume")
        config = review_options.read_configuration("review-code", state["project"])
        require(config["skill_enabled"] and config["setup_enabled"],
                "Setup or skill disabled; retain existing records and use the permitted fallback")
        require(configuration_matches(config, state["review_options"]["configuration"]),
                "Configuration changed; retain existing work and reconcile it through the packet protocol")
        plan_path, plan = freeze_plan(state, decisions)
        launches = launch_records(state, plan)
        verify_sources(state)
        log = prepare_run(state, plan, launches)
        manifest_path = storage.safe_path(Path(state["records"]["scratch_directory"]), "launches.json")
        previously_delivered = manifest_path.exists()
        manifest = {
            "schema": 1, "setup_file": state["setup_file"], "plan": str(plan_path),
            "plan_identity": plan["identity"], "run_log": log, "records": state["records"],
            "readiness": decisions["readiness"], "selection": decisions["selection"],
            "final_source_check": ["python3", "-B", str(Path(__file__).resolve()), "verify", state["setup_file"]],
            "launches": launches, "limitations": state["limitations"],
            "deferred_categories": [key for key, value in plan["technical_applicability"].items()
                                    if value["status"] == "unknown" and plan["registry"][key]["enabled"]],
        }
        retain(manifest_path, manifest)
    return {**manifest, "manifest_file": str(manifest_path),
            "delivery": "resume-reconcile-native-state" if previously_delivered else "prepared",
            "next": "Standalone reviews continue through review_entry.py run; code selects the execution route. "
                    "Pinned controllers retain their existing dispatch protocol. Reservations are not launches; "
                    "reconcile retained native state before dispatch and never rerun the roster."}


def configuration_matches(current, frozen):
    if "source_languages_enabled" not in frozen:
        current = {key: value for key, value in current.items() if key != "source_languages_enabled"}
    return current == frozen


def inspect(setup):
    state = load(setup)
    private = Path(state["records"]["scratch_directory"])
    plan = private / "plan.json"
    log = private / "run.jsonl"
    lifecycle = review_run.load(log) if log.exists() else None
    return {"setup_file": str(setup), "scope": state["scope"], "records": state["records"],
            "plan": str(plan) if plan.exists() else None,
            "run_log": str(log) if lifecycle else None,
            "assignments": lifecycle["assignments"] if lifecycle else {},
            "closed": lifecycle["closed"] if lifecycle else None,
            "next": "Reuse finish with the retained decisions to recover incomplete preparation. "
                    "Reconcile reservations against native history, not file existence, before dispatch."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    begin = commands.add_parser("start", allow_abbrev=False)
    begin.add_argument("--root", type=Path, default=Path.cwd())
    begin.add_argument("--base")
    begin.add_argument("--target", required=True)
    begin.add_argument("--repo", dest="repository")
    begin.add_argument("--head")
    begin.add_argument("--file", action="append")
    begin.add_argument("--all-files", action="store_true")
    begin.add_argument("--scratch-parent", type=Path)
    begin.add_argument("--context", type=Path, help="Observed harness/lead provenance, not requested models")
    begin.add_argument("--option-context", type=Path, help="Conversational choices in the OPTIONS.md schema")
    begin.add_argument("options", nargs=argparse.REMAINDER)
    complete = commands.add_parser("finish")
    complete.add_argument("setup", type=Path)
    complete.add_argument("--decisions", type=Path, required=True)
    resume = commands.add_parser("inspect")
    resume.add_argument("setup", type=Path)
    verify = commands.add_parser("verify")
    verify.add_argument("setup", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "start":
            options = args.options[1:] if args.options[:1] == ["--"] else args.options
            result = start(args.root, args.base, args.target, options, files=args.file,
                           all_files=args.all_files, head=args.head, scratch_parent=args.scratch_parent,
                           context=read(args.context) if args.context else None,
                           option_context=read(args.option_context) if args.option_context else None,
                           repository=args.repository)
        elif args.command == "finish":
            result = finish(args.setup, read(args.decisions))
        elif args.command == "verify":
            result = verify_sources(load(args.setup))
        else:
            result = inspect(args.setup)
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, TypeError, KeyError, storage.LedgerError) as error:
        print(f"review-setup: {error}. Preserve existing artifacts; correct the input or use the "
              "existing packet helpers. Never restart dispatched discovery to repair setup.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
