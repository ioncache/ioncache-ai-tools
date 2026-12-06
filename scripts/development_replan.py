"""Approve a successor plan without rewriting the source run or refunding its work."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import development_manifest as plan
import review_ledger as review


FEATURE = "autonomous-development-replanning"
KIND = "development-continuation"


def require_execution(state):
    successor = state.get("successor") or state.get("replan_intent", {}).get("store")
    plan.require(not successor, f"Source run is retained; continue the successor at {successor}, "
                 "or use replan-cancel if its reservation never created a run")


def consumed(state):
    return state.get("continuation", {}).get("consumed_assignments", 0) + len(state["history"])


def assignment_context(state, assignment):
    carry = state.get("continuation")
    if carry is None:
        return {}
    mapping = carry["mapping"]
    selected = mapping[assignment["pr"]] if assignment["pr"] else carry["sources"]
    return {"continuation": {
        "source_run": carry["source_run"], "source_store": carry["source_store"],
        "sources": {key: carry["sources"][key] for key in selected},
        "consumed_assignments": carry["consumed_assignments"], "acceptance_transferred": False,
        "instruction": "Use only the approved task's slice of these recorded source commits. Read the "
                       "pinned plan for change allocation; a shared source PR is not permission to copy "
                       "its entire diff. Preserve original branches and evidence. Newly split scopes "
                       "require their own checks and review; prior coverage is not acceptance."}}


def source_snapshot(state):
    import development_run as run

    sources = {}
    for key, value in state["prs"].items():
        root = run.roots(state, key)
        if not root.exists():
            sources[key] = {"prepared": False}
            continue
        root = run.check_worktree(state, key)
        plan.require(not run.git(root, "status", "--porcelain", "--untracked-files=all"),
                     "Commit the intended source work before replanning; preserve unrelated files")
        sources[key] = {"prepared": True, "root": str(root), "head": run.git(root, "rev-parse", "HEAD"),
                        "base": value.get("base"), "url": value.get("url"),
                        "snapshot": plan.digest(plan.encode(run.capture(root))),
                        "finding_inventory": copy.deepcopy(value.get("finding_inventory", [])),
                        "review_status": value.get("review_status", "unknown")}
    return sources


def export(state, mapping):
    plan.require(state["active"] is None and state["outcome"] != "running",
                 "Stop native workers and retire their assignments before exporting a successor plan")
    plan.require(not state.get("successor"), "This run already has a successor; continue from that run")
    plan.require(isinstance(mapping, dict) and bool(mapping), "Provide successor PR IDs mapped to source PR IDs")
    covered = set()
    for key, values in mapping.items():
        plan.identifier(key)
        plan.require(key not in state["prs"], "Use distinct successor PR IDs; retain original scope identities")
        plan.strings(values)
        plan.require(set(values) <= state["prs"].keys(), "Unknown source PR in successor mapping")
        covered.update(values)
    plan.require(covered == state["prs"].keys(), "Map every source PR; do not silently drop unfinished scope")
    return {"schema": 1, "kind": KIND, "source_run": state["id"], "source_store": state["store"],
            "approval": state["approval"], "revision": state["revision"],
            "history_digest": plan.digest(plan.encode(state["history"])),
            "sources": source_snapshot(state), "mapping": copy.deepcopy(mapping),
            "consumed_assignments": consumed(state), "prior_limits": copy.deepcopy(state["manifest"]["limits"]),
            "attempts": copy.deepcopy(state["attempts"]),
            "review_dispatches": {item["id"]: item.get("review_dispatch", {}).get("calls")
                                  for item in state["history"] if item["role"] == "review"},
            "finish": copy.deepcopy(state.get("finish")),
            "previous_continuation": copy.deepcopy(state.get("continuation")),
            "acceptance_transferred": False}


def approved_payload(manifest, directory):
    payloads = []
    for artifact in manifest["artifacts"]:
        if artifact["role"] != "plan" or not artifact["snapshot"].endswith(".json"):
            continue
        path = directory / artifact["snapshot"]
        try:
            value = json.loads(path.read_bytes())
        except (ValueError, OSError):
            continue
        if isinstance(value, dict) and value.get("kind") == KIND:
            payloads.append(value)
    plan.require(len(payloads) <= 1, "Only one approved continuation artifact is supported")
    return payloads[0] if payloads else None


def validate_successor(state, approved, carry):
    manifest = approved["manifest"]
    plan.require(carry is not None and carry.get("schema") == 1 and carry["source_run"] == state["id"] and
                 carry["source_store"] == state["store"] and carry["approval"] == state["approval"],
                 "Successor needs this run's unchanged exported continuation as a plan artifact")
    expected = export({**state, "revision": carry["revision"], "successor": None}, carry["mapping"])
    plan.require(carry == expected, "Source evidence changed after export; export and approve a new plan")
    plan.require(manifest["repository"] == state["manifest"]["repository"],
                 "Successor must target the same approved repository")
    plan.require(set(carry["mapping"]) == set(plan.indexed(manifest["prs"])),
                 "Continuation mapping must cover every successor PR exactly")
    plan.require(manifest["limits"]["assignments"] > consumed(state),
                 "Successor assignment limit includes all spent assignments; explicitly approve more if needed")
    old_branches = {item["branch"] for item in state["manifest"]["prs"]}
    plan.require(not old_branches.intersection(item["branch"] for item in manifest["prs"]),
                 "Use new split branches; never overwrite source branches")


def continue_run(folder, args):
    import development_run as run

    with run.locked(folder):
        state = run.load(folder)
        settings = run.feature(Path(state["root"]))
        plan.require(FEATURE in settings.catalog and FEATURE not in settings.disabled,
                     "Replanning is disabled; source evidence and ordinary recovery remain available")
        plan.require(args.revision == state["revision"], "Stale revision; inspect status before retrying")
        plan.text(args.reason)
        approved = plan.read(args.manifest)
        plan.require(args.approved == approved["identity"], "Approve the exact successor manifest")
        carry = approved_payload(approved["manifest"], Path(args.manifest).resolve().parent)
        successor = Path(args.successor).resolve()
        intent = {"store": str(successor), "approval": args.approved,
                  "carry": plan.digest(plan.encode(carry)), "reason": args.reason}
        previous = state.get("replan_intent")
        plan.require(not previous or previous == intent, "Preserve the reserved successor; do not create a second run")
        plan.require(not state.get("successor") or state["successor"] == str(successor),
                     "Run already has a different successor")
        validate_successor(state, approved, carry)
        run.worker_models.validate(approved["manifest"]["configuration"]["execution"],
                                   settings, store=successor)
        if not previous:
            state["replan_intent"] = intent
            state["outcome"] = "incomplete"
            state["stop_kind"] = "replanned"
            state["revision"] += 1
            run.save(folder, state)
        if successor.exists():
            continued = run.load(successor)
            plan.require(continued.get("continuation") == carry and continued["approval"] == args.approved,
                         "Successor directory belongs to different work; preserve both stores")
        else:
            continued = run.initialize(SimpleNamespace(
                manifest=args.manifest, approved=args.approved, root=state["root"],
                store=str(successor), provider=args.provider), continuation=carry)
        state["successor"] = str(successor)
        state["revision"] += 1
        run.save(folder, state)
        return {"source": run.summary(state, settings), "successor": run.summary(continued, settings)}


def export_file(folder, args):
    import development_run as run

    with run.locked(folder):
        state = run.load(folder)
        mapping = json.loads(Path(args.mapping).read_bytes())
        value = export(state, mapping)
        path = Path(args.output)
        plan.require(path.is_absolute() and not path.exists() and not path.is_symlink(),
                     "Choose a fresh absolute continuation artifact path; preserve earlier proposals")
        destination = path.resolve()
        plan.require(not destination.is_relative_to(Path(state["root"])),
                     "Keep continuation evidence in the private approval bundle outside the repository")
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        review.atomic_write(path, plan.encode(value))
    return {"path": str(path), "sha256": plan.digest(plan.encode(value)), "role": "plan",
            "consumed_assignments": value["consumed_assignments"],
            "instruction": "Include this unchanged artifact in the new manifest and approve its exact identity"}


def cancel_intent(folder, args):
    import development_run as run

    with run.locked(folder):
        state = run.load(folder)
        plan.require(args.revision == state["revision"], "Stale revision; inspect status before retrying")
        plan.text(args.reason)
        intent = state.get("replan_intent")
        plan.require(intent and not state.get("successor") and not Path(intent["store"]).exists(),
                     "Only an uncreated successor reservation can be cancelled; preserve an existing run")
        state.setdefault("abandoned_replans", []).append({**intent, "cancellation": args.reason})
        state.pop("replan_intent")
        state.pop("stop_kind", None)
        state.update(outcome="blocked", reason=args.reason, revision=state["revision"] + 1)
        run.save(folder, state)
        return run.summary(state)


def add_commands(commands):
    export_command = commands.add_parser("replan-export")
    export_command.add_argument("store")
    export_command.add_argument("--mapping", required=True)
    export_command.add_argument("--output", required=True)
    successor = commands.add_parser("replan")
    successor.add_argument("store")
    successor.add_argument("--revision", required=True, type=int)
    for name in ("manifest", "approved", "successor", "reason"):
        successor.add_argument("--" + name, required=True)
    successor.add_argument("--provider")
    cancel = commands.add_parser("replan-cancel")
    cancel.add_argument("store")
    cancel.add_argument("--revision", required=True, type=int)
    cancel.add_argument("--reason", required=True)
