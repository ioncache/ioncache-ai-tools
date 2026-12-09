#!/usr/bin/env python3
"""Private, bounded development-run bookkeeping. Does not launch models or publish.

The caller executes returned assignments using its native host. Native permissions
remain authoritative. Results use stdout (JSON except plain summary); errors
use stderr and exit 2.
"""

import argparse
import copy
from contextlib import ExitStack, contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
from types import SimpleNamespace
import sys
import tempfile
import time
from uuid import uuid4

import development_manifest as plan
import development_audit as audit
import development_progress as monitoring
import development_models as models
import development_model_policy as worker_models
import development_dispatch as dispatches
import development_jobs as jobs
import development_finish as finishing
import development_replan as replanning
import development_operations as operations
import development_rebase as rebases
import development_followups as followups
import development_lifecycle as lifecycle
import development_review as review_acceptance
import review_assignments as assignments
import review_ledger as review

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks" / "scripts"))
from plugin_config import feature_settings


REVIEW_DEPENDENT_ROLES = ("commit", "draft", "ready", "evidence", "audit-initial", "audit-final")


def git(root, *args):
    try:
        return review.git(root, list(args)).decode().strip()
    except review.LedgerError as error:
        raise plan.ManifestError(f"Git check failed ({' '.join(args[:3])}): {error}") from error


def feature(root, settings=None):
    if settings is None:
        settings = feature_settings({"cwd": str(root)})
    features = {"autonomous-development", "skill:autonomous-development"}
    plan.require(features <= settings.catalog and not features.intersection(settings.disabled),
                 "Autonomous development is disabled; continue without this workflow. "
                 "Status and interruption commands remain available.")
    return settings


def audit_enabled(state, settings):
    key = "autonomous-development-audit"
    return (state["manifest"]["permissions"].get("publish_audit", False) and
            key in settings.catalog and key not in settings.disabled)


def require_final_audit(state, pr, commit, settings):
    if audit_enabled(state, settings):
        published = state["prs"][pr].get("audits", [{}])[-1]
        plan.require(published.get("stage") == "audit-final" and
                     published.get("code_commit") == commit and not published.get("disabled") and
                     published.get("index_url") == audit.wiki_index(state) and published.get("wiki_commit"),
                     "Final audit is missing, stale or not in the wiki; use rebase-review for an unchanged "
                     "target rebase, or reconcile for a counted review and audit")


def require_ready_evidence(state, pr, commit):
    if lifecycle.enabled(state):
        verification = state["prs"][pr].get("delivery_verification", {})
        plan.require(verification.get("commit") == commit,
                     "Final task/PR checks are missing or stale; complete verification for the published head")
    if state["manifest"]["permissions"]["screenshots"]:
        plan.require(state["prs"][pr].get("evidence", {}).get("commit") == commit,
                     "UI evidence is missing or stale; use rebase-review for an unchanged target rebase, "
                     "or reconcile for a counted review before refreshing evidence")


def common_directory(root):
    return (root / git(root, "rev-parse", "--git-common-dir")).resolve()


def save(folder, state):
    state["updated_at"] = time.time()
    review.atomic_write(folder / "RUN.json", plan.encode(state))


def load(folder):
    state = json.loads((folder / "RUN.json").read_bytes())
    plan.require(state["schema"] == 1 and state["store"] == str(folder), "Invalid run storage")
    plan.require(type(state.get("lifecycle", 1)) is int and state.get("lifecycle", 1) in (1, 2),
                 "Unsupported development lifecycle; use this run's pinned executor")
    plan.require(plan.digest(plan.encode(state["manifest"])) == state["approval"],
                 "Approved manifest changed")
    plan.require(json.loads((folder / "MANIFEST.json").read_bytes()) == state["manifest"],
                 "Shared approved manifest changed")
    return state


def input_error(state):
    try:
        plan.artifacts(state["manifest"]["artifacts"], Path(state["store"]) / "inputs")
    except (ValueError, OSError) as error:
        return str(error)
    return None


@contextmanager
def locked(folder):
    plan.require(folder.is_dir() and not folder.is_symlink(), "Run directory is unavailable")
    with (folder / ".lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def initialize(args, *, continuation=None):
    source = Path(args.manifest).resolve()
    validated = plan.read(source)
    manifest = validated["manifest"]
    retained = replanning.approved_payload(manifest, source.parent)
    plan.require(retained == continuation, "Use replan for an approved continuation; do not reset its accounting with init")
    plan.require_stacked_dependencies(manifest)
    plan.require_provider(manifest, args.provider)
    plan.require(args.approved == validated["identity"], "Approval must identify this exact manifest")
    root = Path(args.root).resolve()
    plan.require(Path(git(root, "rev-parse", "--show-toplevel")).resolve() == root,
                 "Use the repository worktree root")
    settings = feature(root)
    worker_models.validate(manifest["configuration"]["execution"], settings, store=args.store)
    repository = manifest["repository"]
    plan.require(git(root, "remote", "get-url", repository["remote"]) == repository["url"],
                 "Repository remote does not match the approved manifest")
    targets = worktree_targets(root, manifest)
    for item in manifest["prs"]:
        git(root, "check-ref-format", "--branch", item["branch"])
        git(root, "check-ref-format", "--branch", item["target"])
        git(root, "rev-parse", "--verify", item["base"] + "^{commit}")
        target = targets[item["id"]]
        plan.require(not target.exists() and not (root / item["worktree"]).is_symlink(),
                     f"Worktree already exists: {target}")
        plan.require(not git(root, "branch", "--list", item["branch"]), "Owned branch already exists")
    plan.require(not Path(args.store).is_symlink(), "Store cannot be a symlink")
    folder = Path(args.store).resolve()
    plan.require(not folder.exists() and not folder.is_symlink(), "Store already exists; inspect and resume it")
    plan.require(not folder.resolve().is_relative_to(root), "Keep run evidence outside the repository")
    separate_store(folder, root, targets)
    for target in targets.values():
        try:
            review.external_directory(folder / "reviews" / review.root_key(target), target)
        except review.LedgerError as error:
            raise plan.ManifestError(
                f"{error}; choose --store outside every repository before initialization") from error
    folder.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".initializing-development-", dir=folder.parent))
    try:
        for item in manifest["artifacts"]:
            target = temporary / "inputs" / item["snapshot"]
            target.parent.mkdir(parents=True, exist_ok=True)
            review.atomic_write(target, (source.parent / item["snapshot"]).read_bytes())
        plan.validate(manifest, temporary / "inputs")
        review.atomic_write(temporary / "MANIFEST.json", plan.encode(manifest))
        state = {"schema": 1, "lifecycle": lifecycle.VERSION, "id": uuid4().hex,
                 "store": str(folder), "root": str(root),
                 "worktree_roots": {key: str(path) for key, path in targets.items()},
                 "manifest": manifest, "approval": args.approved, "revision": 0,
                 "outcome": "running", "preflight": False, "active": None, "attempts": {},
                 "history": [], "prs": {item["id"]: {"position": 0, "waiting": False,
                                                    "accepted": None, "url": None}
                                       for item in manifest["prs"]}}
        if continuation is not None:
            state["continuation"] = copy.deepcopy(continuation)
        (temporary / "reports").mkdir(mode=0o700)
        save(temporary, state)
        os.rename(temporary, folder)
        review.sync_directory(folder.parent)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
    return state


def steps(manifest, pr_id):
    task_map = plan.indexed(manifest["tasks"])
    result = [("prepare", None)]
    for key in plan.dependency_order(task_map):
        if task_map[key]["pr"] == pr_id:
            result.extend((role, key) for role in ("implement", "review", "commit"))
    result.append(("draft", None))
    if manifest["permissions"].get("publish_audit", False):
        result.append(("audit-initial", None))
    result.extend((role, None) for role in ("review", "commit"))
    if manifest["permissions"]["screenshots"]:
        result.append(("evidence", None))
    if manifest["permissions"].get("publish_audit", False):
        result.append(("audit-final", None))
    result.append(("ready", None))
    return result


def current_target(state):
    if state.get("finish"):
        return finishing.target(state)
    if lifecycle.enabled(state):
        return lifecycle.target(state)
    if not state["preflight"]:
        return None, "preflight", None
    prs = plan.indexed(state["manifest"]["prs"])
    for key in plan.dependency_order(prs):
        progress = state["prs"][key]
        sequence = steps(state["manifest"], key)
        if progress["waiting"] or progress["position"] == len(sequence):
            continue
        if any(state["prs"][dep]["position"] != len(steps(state["manifest"], dep))
               for dep in prs[key]["dependencies"]):
            continue
        role, task = sequence[progress["position"]]
        return key, role, task
    return None


def sequence(state, pr):
    return (lifecycle.steps if lifecycle.enabled(state) else steps)(state["manifest"], pr)


def requires_review(state, assignment):
    if finishing.active(state, assignment):
        return False
    if lifecycle.enabled(state):
        return lifecycle.requires_review(state, assignment)
    return assignment["role"] in REVIEW_DEPENDENT_ROLES


def require_assignment_evidence(state, assignment):
    if finishing.active(state, assignment):
        finishing.require_evidence(state, assignment)
        return
    progress = state["prs"][assignment["pr"]]
    root = Path(assignment["root"])
    if requires_review(state, assignment):
        require_cached_review_usable(state, assignment["pr"], root)
        plan.require(progress["accepted"] is not None, "A completed review is required")
        if lifecycle.enabled(state) and assignment["role"] in ("ready", "audit-final"):
            verification = progress.get("delivery_verification", {})
            plan.require(verification.get("commit") == progress["accepted"]["head"],
                         "Complete verification for the published head before final audit or readiness")
        return
    if assignment["role"] == "commit":
        plan.require(progress.get("verified") is not None, "Implementation verification is required")
        unchanged(progress["verified"], assignment["before"] if "before" in assignment else capture(root))
    elif assignment["role"] == "draft":
        plan.require(progress.get("verified") is not None, "Implementation verification is required")
        unchanged(progress["verified"], capture(root))
    elif assignment["role"] in ("audit-initial", *lifecycle.REPORTING_ROLES):
        plan.require(progress.get("published") and progress.get("url"),
                     "Publish the owned draft before reporting its state")
        if assignment["role"] == "audit-initial":
            unchanged(progress["published"]["snapshot"], capture(root))
        else:
            plan.require(progress.get("incomplete"), "Incomplete reporting needs a retained failure")


def overlaps(left, right):
    return left.is_relative_to(right) or right.is_relative_to(left)


def worktree_targets(root, manifest, *, strict=True):
    targets = {}
    metadata = Path(common_directory(root))
    for item in manifest["prs"]:
        (plan.executable_worktree if strict else plan.relative)(item["worktree"])
        target = (root / item["worktree"]).resolve()
        plan.require(not root.is_relative_to(target), "Worktree cannot contain the launch repository")
        plan.require(not any(part in (".git", ".review-loop") for part in target.parts) and
                     not target.is_relative_to(metadata),
                     "Worktree cannot be inside Git/review metadata")
        plan.require(not any(overlaps(target, other) for other in targets.values()),
                     "PR worktrees cannot overlap, including resolved aliases")
        targets[item["id"]] = target
    return targets


def separate_store(folder, root, targets):
    plan.require(not overlaps(folder, root) and
                 not any(overlaps(folder, target) for target in targets.values()),
                 "Private store and repository/worktrees cannot overlap")


def roots(state, pr_id):
    root = Path(state["root"])
    targets = worktree_targets(root, state["manifest"], strict="worktree_roots" in state)
    pinned = state.get("worktree_roots")
    if pinned is not None:
        plan.require(pinned == {key: str(path) for key, path in targets.items()}, "Worktree path changed")
    else:
        plan.require(all(path.is_relative_to(root) and path != root for path in targets.values()),
                     "Legacy run worktree path changed")
    separate_store(Path(state["store"]), root, targets)
    return root if pr_id is None else targets[pr_id]


def unchanged(before, after):
    plan.require(before == after, "Worktree drift invalidates this assignment; preserve work and reconcile")


def capture(root):
    return review.fingerprint(None, root)["manifest"]


def check_worktree(state, pr_id):
    root = roots(state, pr_id)
    pr = plan.indexed(state["manifest"]["prs"])[pr_id]
    plan.require(Path(git(root, "rev-parse", "--show-toplevel")).resolve() == root,
                 "Prepared directory is not a worktree root")
    plan.require(common_directory(root) == common_directory(Path(state["root"])),
                 "Prepared worktree belongs to another repository")
    plan.require(git(root, "branch", "--show-current") == pr["branch"], "Unexpected worktree branch")
    return root


def permission(manifest, role):
    for key in plan.ROLE_PERMISSIONS.get(role, ()):
        plan.require(manifest["permissions"][key], f"{key} was not approved for this run")


def cached_review_identity(reviewed):
    return plan.digest(plan.encode({key: reviewed[key] for key in ("ledger", "history", "snapshot")}))


def effective_review_base(progress):
    identity = cached_review_identity(progress["review"])
    matches = [item for item in progress.get("review_rebases", []) if item["review"] == identity]
    return matches[-1]["new_base"] if matches else progress["review"]["base"]


def cached_revocation(state, reviewed, reason=None):
    identity = cached_review_identity(reviewed)
    folder = review.safe_path(Path(state["store"]), "review-revocations")
    path = review.safe_path(folder, identity + ".json")
    if path.exists():
        plan.require(path.is_file() and path.stat().st_size <= 8192,
                     "Cached review revocation is not a regular bounded record")
        record = json.loads(path.read_bytes())
        plan.fields(record, "review reason")
        plan.require(record["review"] == identity, "Cached review revocation identity changed")
        return plan.text(record["reason"])
    if reason is not None:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        review.atomic_write(path, plan.encode({"review": identity, "reason": reason}))
    return reason


def require_cached_review_usable(state, pr_id, root):
    from itertools import chain
    from review_ownership import recovered_ledgers, require_unreleased

    reviewed = state["prs"][pr_id].get("review")
    if reviewed is None:
        return
    path = Path(reviewed["ledger"])
    try:
        retained_revocation = cached_revocation(state, reviewed)
        plan.require(retained_revocation is None, retained_revocation)
        plan.require(path.is_absolute() and path.parent.parent.name == review.root_key(root),
                     "Cached review lacks a pinned external store; migrate any retained legacy ledgers first")
        for retained in chain((path,), recovered_ledgers(root, path.parent.name)):
            require_unreleased(root, retained.parent.parent)
            invalidation = review.cached_invalidation(root, retained, reviewed)
            if invalidation is not None:
                cached_revocation(state, reviewed, invalidation)
            plan.require(invalidation is None, invalidation)
    except (ValueError, OSError, KeyError, TypeError) as error:
        raise plan.ManifestError(
            f"Cached review cannot authorize further work: {error}. "
            "For this development run, preserve existing Git and publication effects, stop and "
            "retire any outstanding worker with shutdown evidence, then use "
            f"reconcile --pr {pr_id} with --revision and --reason for a counted review. "
            "Do not replace cached acceptance or refund attempts") from error


@contextmanager
def claim_dispatch(state, args, settings):
    from review_ownership import locked as review_locked

    feature(Path(state["root"]), settings)
    assignment = state["active"]
    plan.require(state["outcome"] == "running" and assignment is not None and
                 assignment["id"] == args.assignment and requires_review(state, assignment),
                 "Dispatch claim requires the current review-dependent assignment")
    plan.require(not assignment.get("dispatch_claim"),
                 "Dispatch already claimed; inspect native effects and retire with shutdown evidence "
                 "before a counted retry. Do not launch the assignment again")
    permission(state["manifest"], assignment["role"])
    root = check_worktree(state, assignment["pr"])
    with review_locked(root):
        require_assignment_evidence(state, assignment)
        unchanged(assignment["before"], capture(root))
        assignment["dispatch_claim"] = {
            "review": cached_review_identity(state["prs"][assignment["pr"]]["review"]),
            "revision": state["revision"] + 1,
        }
        state["history"][-1] = assignment
        yield


def abandoned_pre_review_effect(state, target):
    pr, role, task = target
    if role != "refresh" and (role != "commit" or task is None):
        return None
    key = f"{pr}:{role}:{task or 'pr'}"
    previous = next((item for item in reversed(state["history"]) if item["key"] == key), None)
    if previous is None or previous["outcome"] == "complete":
        return None
    if role == "refresh":
        journal = Path(state["store"]) / "operations" / previous["id"] / "refresh.json"
        if journal.exists() or journal.is_symlink():
            return (f"Retired or blocked refresh {previous['id']} retains its original operation journal. "
                    "Preserve its backup, exact lease and receipts; report incomplete without replaying effects.")
    expected = state["prs"][pr].get("published" if role == "refresh" else "verified")
    if role == "refresh" and expected:
        expected = expected["snapshot"]
    try:
        current = capture(check_worktree(state, pr))
    except (ValueError, OSError, KeyError, TypeError):
        return (f"Cannot verify the retained checkout after {previous['id']}. Preserve its evidence "
                "and report incomplete without replaying effects.")
    if current != expected:
        return (f"Retired or blocked {role} {previous['id']} changed the pre-review checkout. "
                "Preserve its effects and receipts; report incomplete without adopting or replaying them.")
    return None


def reservation_target(state, settings):
    if state.get("finish"):
        return finishing.target(state) if finishing.reserve_once(state) else None
    while True:
        target = current_target(state)
        if target is None or not lifecycle.enabled(state) or target[0] is None:
            return target
        pr, role, _ = target
        limits = state["manifest"]["limits"]
        key = f"{pr}:{role}:{target[2] or 'pr'}"
        exhausted = state["attempts"].get(key, 0) >= limits["attempts"]
        if role in lifecycle.REPORTING_ROLES:
            if replanning.consumed(state) < limits["assignments"] and not exhausted:
                return target
            progress = state["prs"][pr]
            progress.setdefault("reporting_errors", {})[role] = "Assignment allowance exhausted; not published"
            progress["reporting_position"] += 1
            continue
        if exhausted:
            lifecycle.incomplete(state, pr, role, f"Assignment allowance exhausted: {key}")
            continue
        abandoned = abandoned_pre_review_effect(state, target)
        if abandoned:
            lifecycle.incomplete(state, pr, role, abandoned)
            continue
        if role == "refresh":
            if pr_stack(state, pr) is None:
                lifecycle.incomplete(state, pr, role,
                                     "Retained dependency plan has no owned predecessor branch. Preserve its "
                                     "draft and report incomplete; independent PR work can continue.")
                continue
            feature_id = "autonomous-development-stack-refresh"
            approved = state["manifest"]["permissions"].get("restack_owned_branches", False)
            if not approved or feature_id not in settings.catalog or feature_id in settings.disabled:
                lifecycle.incomplete(state, pr, role, "Owned-branch restacking is unapproved or disabled")
                continue
        prospective = pr if role == "draft" else None
        reserve = lifecycle.reporting_allowance(state, prospective)
        if replanning.consumed(state) + 1 + reserve > limits["assignments"]:
            lifecycle.incomplete(state, pr, role, "Assignment capacity reserved for incomplete reporting")
            continue
        return target


def reserve(state, settings, launch_models=None):
    feature(Path(state["root"]), settings)
    replanning.require_execution(state)
    plan.require(state["outcome"] == "running", "Run is stopped; inspect it before resuming")
    plan.require(state["active"] is None, "An assignment is outstanding; collect or reconcile it first")
    worker_models.validate(state["manifest"]["configuration"]["execution"], settings,
                           store=state["store"], launch=launch_models)
    if launch_models is not None:
        models.configuration({"provider": state["manifest"]["configuration"]["execution"]["provider"],
                              "models": launch_models})
        plan.require(set(launch_models) == set(models.ROLES), "Provide launch choices for every worker role")
    target = reservation_target(state, settings)
    if target is None:
        if state.get("finish"):
            state["outcome"] = "incomplete"
            return
        if lifecycle.enabled(state):
            state["outcome"] = lifecycle.outcome(state)
            return
        waiting = any(item["waiting"] for item in state["prs"].values())
        state["outcome"] = "waiting" if waiting else "completed"
        return
    pr_id, role, task_id = target
    key = f"{pr_id or 'run'}:{role}:{task_id or 'pr'}"
    if state.get("finish"):
        key = f"{pr_id}:finish:{role}"
    limits = state["manifest"]["limits"]
    if replanning.consumed(state) >= limits["assignments"] or state["attempts"].get(key, 0) >= limits["attempts"]:
        if state.get("finish"):
            state.update(outcome="incomplete", reason="Controlled-finish allowance exhausted; preserve retained work")
            return
        if lifecycle.enabled(state) and pr_id is not None:
            lifecycle.incomplete(state, pr_id, role, f"Assignment allowance exhausted: {key}")
            if role in lifecycle.REPORTING_ROLES:
                state["prs"][pr_id]["reporting_position"] += 1
            return
        state["outcome"] = "failed"
        state["reason"] = f"Assignment allowance exhausted: {key}; retained work is not complete"
        return
    permission(state["manifest"], role)
    root = (roots(state, pr_id) if role in ("preflight", "prepare")
            else check_worktree(state, pr_id))
    probe = {"role": role, "task": task_id, "pr": pr_id, "root": str(root)}
    if state.get("finish"):
        probe["controlled_finish"] = True
    if pr_id is not None:
        require_assignment_evidence(state, probe)
    before = None if role in ("preflight", "prepare") else capture(root)
    if requires_review(state, probe) and role != "draft":
        progress = state["prs"][pr_id]
        accepted = progress["accepted"]
        plan.require(accepted is not None, "A completed review is required")
        plan.require(progress.get("review", {}).get("coverage", {}).get("structurally_complete"),
                     "Review lacks category coverage; reconcile this PR for a counted review "
                     "before continuing, preserving existing work and allowances")
        reviewed = progress["review"]
        files = reviewed["coverage"].get("files")
        plan.require(isinstance(files, list) and
                     set(review_files(root, effective_review_base(progress))) <= set(files),
                     "Review lacks complete file coverage; reconcile this PR for a counted review "
                     "before continuing, or use rebase-review for an unchanged patch rebased onto its target, "
                     "preserving existing work and allowances")
        plan.require(before["files"] == accepted["files"], "Reviewed content changed")
        unchanged(accepted, before)
        if role == "ready":
            require_ready_evidence(state, pr_id, before["head"])
            require_final_audit(state, pr_id, before["head"], settings)
    if role == "implement":
        state["prs"][pr_id].setdefault("task_bases", {}).setdefault(task_id, before["head"])
    state["attempts"][key] = state["attempts"].get(key, 0) + 1
    assignment = {"id": f"A{len(state['history']) + 1:04d}", "key": key, "role": role,
                  "pr": pr_id, "task": task_id, "root": str(root), "before": before,
                  "attempt": state["attempts"][key], "worker": None, "outcome": "reserved"}
    if state.get("finish"):
        assignment["controlled_finish"] = True
    assignment["launch_models"] = launch_models or {}
    assignment["model_selection"] = model_policy(state, settings)
    if role == "review":
        from review_ownership import release_path

        assignment["review_dispatch"] = dispatches.empty()
        feature_id = "autonomous-development-focused-acceptance"
        assignment["review_completion_policy"] = (
            "focused" if lifecycle.enabled(state) and feature_id in settings.catalog and feature_id not in settings.disabled
            else "full")
        storage = review.external_run_directory(Path(state["store"]), state["id"], root)
        base = storage / "reviews" / review.root_key(root)
        if release_path(root, base).exists():
            base = storage / "reviews" / assignment["id"] / review.root_key(root)
        assignment["review_storage"] = str(review.external_directory(base, root))
    if role == "refresh":
        stack = pr_stack(state, pr_id)
        plan.require(stack is not None, "Refresh requires an owned predecessor branch")
        unchanged(state["prs"][pr_id]["published"]["snapshot"], before)
        assignment["dependency_refresh"] = {
            "before": state["prs"][pr_id]["dependency_heads"],
            "after": lifecycle.dependency_heads(state, pr_id),
            "published": state["prs"][pr_id]["published"],
            "base": state["prs"][pr_id]["base"],
            "new_base": state["prs"][stack["parent"]]["published"]["commit"],
            "backup_ref": f"refs/ioncache/development/{state['id']}/{pr_id}/{assignment['id']}",
        }
    assignment["configured_model_fallbacks"] = models.consume_fallbacks(state, key)
    state["active"] = assignment
    state["history"].append(assignment)


def preserve_checkout(assignment, after):
    before = assignment["before"]
    plan.require(before["head"] == after["head"] and before["index"] == after["index"],
                 "Implementation and review must not change HEAD or staging")


def prepare_result(state, assignment, data):
    root = check_worktree(state, assignment["pr"])
    pr = plan.indexed(state["manifest"]["prs"])[assignment["pr"]]
    observed = git(root, "rev-parse", "HEAD")
    git(root, "merge-base", "--is-ancestor", pr["base"], observed)
    plan.require(data["base"] == observed, "Preparation must report the actual base")
    expected = (lifecycle.dependency_heads(state, pr["id"]) if lifecycle.enabled(state) else
                {key: state["prs"][key]["commit"] for key in pr["dependencies"]})
    if "dependency_heads" in data:
        plan.require(data["dependency_heads"] == expected,
                     "Preparation must identify every prerequisite's accepted published commit; "
                     "correct the receipt from the supplied dependency evidence without repeating work")
    else:
        plan.strings(data["merged_dependencies"], empty=True)
        plan.require(set(data["merged_dependencies"]) == set(expected),
                     "Preparation must identify every prerequisite; use dependency_heads with "
                     "the supplied accepted commits, not a merge requirement")
    for commit in expected.values():
        git(root, "merge-base", "--is-ancestor", commit, observed)
    stack = pr_stack(state, pr["id"])
    if stack:
        plan.require(observed == stack["base_commit"],
                     "Create the owned child worktree at the accepted predecessor commit, "
                     "without adding child changes during preparation")
        require_stack_target(state, pr, observed)
    state["prs"][pr["id"]].update(base=observed, dependency_heads=expected)


def pr_stack(state, pr_id):
    if pr_id is None:
        return None
    prs = plan.indexed(state["manifest"]["prs"])
    chain = plan.stack_chain(prs, pr_id)
    if not chain:
        return None
    parent = chain[-1]
    progress = state["prs"][pr_id]
    return {"parent": parent, "base_branch": prs[parent]["branch"],
            "base_commit": progress.get("base", (
                state["prs"][parent].get("published", {}).get("commit")
                if lifecycle.enabled(state) else state["prs"][parent].get("commit"))),
            "ultimate_target": prs[chain[0]]["target"],
            "prs": [{"id": key, "branch": prs[key]["branch"],
                     "url": state["prs"][key].get("url"),
                     "commit": state["prs"][key].get("commit")} for key in [*chain, pr_id]]}


def require_stack_target(state, pr, commit):
    root = Path(state["root"])
    ref = f"refs/remotes/{state['manifest']['repository']['remote']}/{pr['target']}"
    available = git(root, "for-each-ref", "--format=%(refname)", ref).splitlines()
    plan.require(ref in available,
                 "Fetch the predecessor branch from the approved remote, then retry with retained evidence")
    plan.require(git(root, "rev-parse", ref) == commit,
                 "Predecessor tracking ref differs from the accepted base. Fetch and inspect its exact "
                 "remote head; preserve all branches and reconcile changed evidence, never merge")


def review_files(root, base):
    changed = review.git(root, ["diff", "--name-only", "--no-renames", "-z", base, "--"])
    untracked = review.git(root, ["ls-files", "--others", "--exclude-standard", "-z"])
    names = {os.fsdecode(name) for name in (changed + untracked).split(b"\0") if name}
    return sorted(names)


def review_coverage(state, assignment, report, data):
    return review_acceptance.coverage(state, assignment, report, data)


def review_result(state, assignment, data, settings=None):
    root = Path(assignment["root"])
    report = review.status(SimpleNamespace(ledger=data["ledger"]), root)
    if assignment.get("review_storage"):
        plan.require(Path(report["ledger"]).parent.parent == Path(assignment["review_storage"]),
                     "Move the complete review run directory into the pinned review_storage without "
                     "changing history, then report its new absolute ledger path")
    for previous in state["history"]:
        if previous["id"] == assignment["id"] or previous["role"] != "review" or previous["outcome"] != "complete":
            continue
        prior = previous.get("report", {}).get("data", {}).get("ledger")
        plan.require(not prior or Path(prior).parent.name != Path(report["ledger"]).parent.name,
                     f"Review ledger belongs to completed assignment {previous['id']}, not {assignment['id']}. "
                     "Preserve that history. Initialize this distinct assignment's own ledger and full phase, "
                     "then return dispatch requests within its remaining allowance; do not relabel prior coverage")
    plan.require(report["outcome"] in ("completed", "completed_with_exceptions") and report["drift"] is False,
                 "Review is incomplete or stale")
    if lifecycle.enabled(state):
        plan.require(report.get("completion_policy", "full") == assignment["review_completion_policy"],
                     "Review completion policy differs from the reserved assignment")
    progress = state["prs"][assignment["pr"]]
    base = progress["task_bases"][assignment["task"]] if assignment["task"] else progress["base"]
    plan.require(report["base"] == base, "Review comparison base does not match its assignment")
    manifest = state["manifest"]
    target = (plan.indexed(manifest["tasks"])[assignment["task"]] if assignment["task"]
              else plan.indexed(manifest["prs"])[assignment["pr"]])
    checks = report["loops"][-1]["review"]["checks"]
    if "acceptance_checks" in data:
        report["acceptance_checks"] = jobs.acceptance_checks(
            data["acceptance_checks"], target["checks"], snapshot=report["snapshot"])
        checks = report["acceptance_checks"]["checks"]
    observed = {item["name"]: item for item in checks}
    plan.require(all(item["name"] in observed and observed[item["name"]]["result"] == "passed"
                     for item in target["checks"]),
                 "Required acceptance checks did not all pass. Preserve the completed ledger and supply "
                 "data.acceptance_checks with its full snapshot digest and every approved name, command, "
                 "cwd, passed result and execution evidence. Run missing verification when authorized; "
                 "do not repeat review workers or rewrite history")
    plan.require(report["limits"] == {"outer": manifest["limits"]["review_loops"],
                                      "inner": manifest["limits"]["fix_cycles"]},
                 "Review allowances differ from the approved limits")
    after = capture(root)
    plan.require(review.digest(review.encode(after)) == report["snapshot"],
                 "Code changed after the completed review snapshot")
    if lifecycle.enabled(state):
        report["verification"] = jobs.verification(
            data.get("verification"), lifecycle.verification_requirements(state, assignment),
            snapshot=report["snapshot"])
        operations.require_verification(state, assignment, data, after,
                                        settings or feature_settings({"cwd": state["root"]}))
    report["coverage"] = review_coverage(state, assignment, report, data)
    preserve_checkout(assignment, after)
    unchanged(after, capture(root))
    progress["accepted"] = after
    if lifecycle.enabled(state):
        progress["review_status"] = "accepted"
    followups.retain(progress, report)
    progress["review"] = report


def recover_review_storage(state, args):
    from review_history import remember_location, require_current
    from review_ownership import require_unreleased

    active = state["active"]
    plan.require(active is not None and active["role"] == "review" and active.get("review_storage"),
                 "Recovery requires an active review with pinned storage")
    plan.text(args.reason)
    plan.text(args.shutdown_evidence)
    root = Path(active["root"])
    path = review.ledger_path(root, args.ledger, historical=True)
    source = path.parent.parent
    plan.require(source == Path(active["review_storage"]), "Ledger is outside the pinned review_storage")
    require_unreleased(root, source)
    recovery = review.external_run_directory(source, state["id"], root)
    plan.require(recovery != source, "Review storage is already eligible; resume its existing ledger")
    destination = review.external_directory(recovery / "reviews" / review.root_key(root), root)
    target = review.safe_path(destination, path.parent.name)
    with ExitStack() as locks:
        source_lock = review.safe_path(source, ".lock")
        if source_lock.exists():
            handle = locks.enter_context(source_lock.open("rb"))
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ledger, _ = review.load(path)
        review.ensure_owner(ledger, root)
        try:
            require_current(ledger)
        except review.LedgerError as error:
            raise review.LedgerError(
                f"{error}. If freshness cannot be restored in this ineligible store, copy the complete "
                "run directory, including objects, to unused external <worktree-identity>/<run-id> storage. "
                "Abandon that copy and recover-ownership of the closed copy with shutdown evidence, then "
                "retire the assignment and resume with a counted review retry") from error
        baseline = review.migration_snapshot(path.parent)
        destination.mkdir(parents=True, exist_ok=True, mode=0o700)
        handle = locks.enter_context(review.safe_path(destination, ".lock").open("a"))
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not target.exists():
            review.copy_run_evidence(path.parent, target, baseline)
        plan.require(review.migration_snapshot(path.parent) == baseline,
                     "Source evidence changed; stop its writers and retry recovery")
        plan.require(review.stored_files(target) == baseline["files"],
                     "Recovery destination conflicts with retained evidence; preserve both copies "
                     "and choose another external XDG_STATE_HOME")
        remember_location(target / path.name, root)
        active.setdefault("storage_recoveries", []).append({
            "source": str(path), "ledger": str(target / path.name),
            "reason": args.reason, "shutdown_evidence": args.shutdown_evidence,
        })
        active["review_storage"] = str(destination)
        if "review_dispatch" in active:
            dispatches.prepare_resume(active, target / path.name, {
                "reason": args.reason, "shutdown_evidence": args.shutdown_evidence,
            })
        state["history"][-1] = active


def commit_result(state, assignment, data):
    root = Path(assignment["root"])
    before = assignment["before"]
    after = capture(root)
    unchanged(before["files"], after["files"])
    plan.require(data["commit"] == after["head"], "Commit receipt does not match HEAD")
    if after["head"] != before["head"]:
        parents = git(root, "rev-list", "--parents", "-n", "1", "HEAD").split()
        plan.require(parents == [after["head"], before["head"]], "Commit must extend the accepted HEAD")
    git(root, "diff", "--exit-code")
    git(root, "diff", "--cached", "--exit-code")
    initial = next(item["before"] for item in state["history"]
                   if item["pr"] == assignment["pr"] and item["role"] == "implement")
    for name in review.changed(initial, after):
        if name in after["files"]:
            git(root, "ls-files", "--error-unmatch", "--", name)
    progress = state["prs"][assignment["pr"]]
    if requires_review(state, assignment):
        progress["accepted"] = after
    else:
        progress["verified"] = after
    progress["commit"] = after["head"]


def delivery_result(state, assignment, data, settings):
    progress = state["prs"][assignment["pr"]]
    after = capture(Path(assignment["root"]))
    unchanged(assignment["before"], after)
    expected_commit = (progress["published"]["commit"] if assignment["role"] == "draft-status"
                       else after["head"])
    plan.require(data["commit"] == expected_commit, "Publication receipt is stale")
    plan.text(data["url"])
    plan.text(data["evidence"])
    expected = "ready" if assignment["role"] == "ready" else "draft"
    plan.require(data["state"] == expected, "PR state does not match the assignment")
    observation = None
    if lifecycle.enabled(state) and operations.enabled(settings, operations.PUBLICATION_FEATURE):
        observation = operations.observe_publication(state, assignment, data)
    stack = pr_stack(state, assignment["pr"])
    if stack and assignment["role"] != "draft-status":
        plan.require(data["base_branch"] == stack["base_branch"] and
                     data["base_commit"] == stack["base_commit"],
                     "PR must target its predecessor branch at the reviewed comparison base; "
                     "inspect and correct the owned PR's base or reconcile changed evidence, never merge")
        pr = plan.indexed(state["manifest"]["prs"])[assignment["pr"]]
        require_stack_target(state, pr, stack["base_commit"])
        progress["stack"] = data["stack"]
    if assignment["role"] == "ready":
        require_ready_evidence(state, assignment["pr"], after["head"])
        require_final_audit(state, assignment["pr"], after["head"], settings)
    if progress["url"]:
        plan.require(progress["url"] == data["url"], "Publication cannot replace the owned PR")
    progress["url"] = data["url"]
    if lifecycle.enabled(state) and assignment["role"] != "draft-status":
        progress["published"] = {"commit": after["head"], "snapshot": after,
                                 "base": progress["base"], "url": data["url"],
                                 "observation": observation,
                                 "review_snapshot": (progress["review"]["snapshot"]
                                                     if progress.get("accepted") == after else None)}
    followups.record(progress, data, state["manifest"], settings)


def refresh_result(state, assignment, data, settings=None):
    root = Path(assignment["root"])
    expected = assignment["dependency_refresh"]
    plan.require(data["dependency_heads"] == expected["after"] == lifecycle.dependency_heads(state, assignment["pr"]),
                 "Prerequisite heads changed during refresh; retain work and reconcile their publication")
    plan.require(data["base"] == expected["new_base"] and
                 data["previous_remote_head"] == expected["published"]["commit"],
                 "Refresh must use the pinned parent and exact previously published child head")
    plan.require(git(root, "rev-parse", expected["backup_ref"]) == assignment["before"]["head"],
                 "Retain the original child at the assigned backup ref before restacking")
    pr = plan.indexed(state["manifest"]["prs"])[assignment["pr"]]
    require_stack_target(state, pr, expected["new_base"])
    for head in expected["after"].values():
        git(root, "merge-base", "--is-ancestor", head, "HEAD")
    plan.require(not git(root, "rev-list", "--merges", f"{expected['new_base']}..HEAD"),
                 "Dependency refresh must not create merge commits")
    git(root, "diff", "--exit-code")
    git(root, "diff", "--cached", "--exit-code")
    plan.require(not git(root, "status", "--porcelain", "--untracked-files=all"),
                 "Refresh source contains uncommitted or untracked files. Retain generated output outside "
                 "the source tree, or commit an approved correction and rerun checks before publication")
    after = capture(root)
    tracking = f"refs/remotes/{state['manifest']['repository']['remote']}/{pr['branch']}"
    plan.require(data["commit"] == after["head"] == git(root, "rev-parse", tracking),
                 "Refresh receipt must match the published child tracking head")
    verification = jobs.verification(
        data.get("verification"), lifecycle.verification_requirements(state, assignment),
        snapshot=plan.digest(plan.encode(after)))
    operations.require_verification(state, assignment, data, after,
                                    settings or feature_settings({"cwd": state["root"]}))
    progress = state["prs"][assignment["pr"]]
    settings = settings or feature_settings({"cwd": state["root"]})
    observation = None
    if operations.enabled(settings, operations.PUBLICATION_FEATURE):
        observation = operations.observe_publication(
            state, assignment, {"commit": after["head"], "url": progress["url"], "state": "draft"})
    progress.setdefault("dependency_refreshes", []).append({**expected, "commit": after["head"],
                                                           "evidence": data["evidence"]})
    progress.update(base=expected["new_base"], dependency_heads=expected["after"], accepted=None,
                    verified=after, commit=after["head"], refresh_verification=verification)
    progress["published"] = {"commit": after["head"], "snapshot": after,
                             "base": progress["base"], "url": progress["url"], "observation": observation}


@contextmanager
def complete(state, report, settings):
    fields = "assignment worker outcome summary evidence artifacts data"
    plan.fields(report, fields + (" model_report" if "model_report" in report else ""))
    active = state["active"]
    plan.require(active is not None and report["assignment"] == active["id"], "Unexpected assignment result")
    if report["worker"] is not None:
        plan.text(report["worker"])
    plan.text(report["summary"])
    plan.strings(report["evidence"])
    expected = {item["id"]: item["sha256"] for item in state["manifest"]["artifacts"]}
    plan.require(report["artifacts"] == expected, "Approved artifact identity or freshness is missing")
    plan.require(report["outcome"] in jobs.REPORT_OUTCOMES,
                 f"Unknown worker outcome {report['outcome']!r}; allowed: {', '.join(jobs.REPORT_OUTCOMES)}")
    plan.require(isinstance(report["data"], dict), "Result data must be an object")
    if "model_report" in report:
        models.report_reference(state, active, report["model_report"])
    with ExitStack() as guards:
        if report["outcome"] == "complete":
            jobs.validate_data(request(state, settings), active["role"], report["data"])
            if requires_review(state, active):
                from review_ownership import locked as review_locked

                guards.enter_context(review_locked(check_worktree(state, active["pr"])))
            complete_role(state, active, report["data"], settings)
            if finishing.active(state, active):
                pass
            elif lifecycle.enabled(state) and active["role"] in lifecycle.REPORTING_ROLES:
                state["prs"][active["pr"]]["reporting_position"] += 1
            elif active["role"] == "refresh":
                pass
            elif active["pr"]:
                state["prs"][active["pr"]]["position"] += 1
            else:
                state["preflight"] = True
        elif report["outcome"] == "waiting" and active["role"] == "prepare":
            state["prs"][active["pr"]]["waiting"] = True
        else:
            retain_incomplete_findings(state, report["data"].get("ledger"))
            if (lifecycle.enabled(state) and active["pr"] is not None and
                    not lifecycle.retryable_failure(state, active)):
                lifecycle.incomplete(state, active["pr"], active["role"], report["summary"])
                if active["role"] in lifecycle.REPORTING_ROLES:
                    progress = state["prs"][active["pr"]]
                    progress.setdefault("reporting_errors", {})[active["role"]] = report["summary"]
                    progress["reporting_position"] += 1
            else:
                state["outcome"] = "blocked"
                state["reason"] = report["summary"]
                state.pop("stop_kind", None)
        active.update(worker=report["worker"], outcome=report["outcome"], report=report)
        state["history"][-1] = active
        state["active"] = None
        yield


def observed_launch(state, assignment):
    """Returns capabilities the handoff helper itself observed for this assignment's batch.

    A worker cannot attest to its own launch or to delivery of the report it is
    still writing; the start receipt and validated submission establish both.
    Direct-controller assignments without a generated batch add nothing.
    """
    batch = state.get("handoffs", {}).get(assignment.get("handoff"))
    if not batch or not batch.get("started") or not batch.get("submitted"):
        return {}
    return {
        "fresh_workers": {"status": "verified", "evidence": (
            f"Handoff batch {batch['id']} recorded a start receipt from a newly launched native worker")},
        "result_delivery": {"status": "verified", "evidence": (
            f"Handoff batch {batch['id']} validated the worker's report file before collection")},
    }


def complete_role(state, assignment, data, settings):
    role = assignment["role"]
    if assignment["pr"] and role != "prepare":
        check_worktree(state, assignment["pr"])
    if finishing.active(state, assignment):
        finishing.complete(state, assignment, data, settings)
        return
    if assignment["pr"] and role != "prepare":
        require_assignment_evidence(state, assignment)
    if role == "preflight":
        publishing = audit_enabled(state, settings)
        if publishing:
            audit.repository(state["manifest"]["repository"]["url"])
        capabilities = jobs.preflight_capabilities(data, audit=publishing)
        capabilities.update(observed_launch(state, assignment))
        state["capabilities"] = capabilities
    elif role == "prepare":
        prepare_result(state, assignment, data)
    elif role == "implement":
        after = capture(Path(assignment["root"]))
        preserve_checkout(assignment, after)
        if lifecycle.enabled(state):
            verification = jobs.verification(
                data.get("verification"), lifecycle.verification_requirements(state, assignment),
                snapshot=plan.digest(plan.encode(after)))
            operations.require_verification(state, assignment, data, after, settings)
            progress = state["prs"][assignment["pr"]]
            progress.setdefault("task_verification", {})[assignment["task"]] = verification
            progress["verified"] = after
    elif role == "review":
        review_result(state, assignment, data, settings)
    elif role == "commit":
        commit_result(state, assignment, data)
    elif role in lifecycle.PUBLISHING_ROLES:
        delivery_result(state, assignment, data, settings)
    elif role == "refresh":
        refresh_result(state, assignment, data, settings)
    elif role == "verify":
        after = capture(Path(assignment["root"]))
        unchanged(assignment["before"], after)
        progress = state["prs"][assignment["pr"]]
        plan.require(data["commit"] == after["head"] == progress["published"]["commit"],
                     "Verification must identify the published head")
        verified = jobs.verification(data.get("verification"),
                                     lifecycle.verification_requirements(state, assignment),
                                     snapshot=plan.digest(plan.encode(after)))
        operations.require_verification(state, assignment, data, after, settings)
        progress["delivery_verification"] = {"commit": after["head"], "checks": verified}
    elif role in ("audit-initial", "audit-final", "audit-incomplete"):
        unchanged(assignment["before"], capture(Path(assignment["root"])))
        if not audit_enabled(state, settings):
            plan.require(data == {"disabled": True}, "Record disabled audit publication explicitly")
            result = {**data, "stage": role, "code_commit": assignment["before"]["head"]}
        else:
            result = audit.validate_receipt(state, assignment, data)
        state["prs"][assignment["pr"]].setdefault("audits", []).append(result)
    else:
        plan.require(role == "evidence", "Unsupported assignment role")
        unchanged(assignment["before"], capture(Path(assignment["root"])))
        plan.require(data["commit"] == assignment["before"]["head"], "UI evidence is for a different revision")
        plan.strings(data["artifacts"])
        state["prs"][assignment["pr"]]["evidence"] = data


def request(state, settings):
    assignment = state["active"]
    if assignment is None:
        return None
    if settings is None:
        settings = feature_settings({"cwd": state["root"]})
    manifest = state["manifest"]
    before = assignment["before"]
    before_identity = snapshot_summary(before)
    progress = state["prs"].get(assignment["pr"], {})
    comparison = (progress.get("task_bases", {}).get(assignment["task"]) if assignment["task"]
                  else progress.get("base"))
    recoveries = assignment.get("storage_recoveries", [])
    return {**assignment, "before": before_identity, "comparison_base": comparison,
            **replanning.assignment_context(state, assignment),
            **({"controlled_finish": finishing.context(state)} if finishing.active(state, assignment) else {}),
            **({"dependency_refresh": refresh_summary(assignment["dependency_refresh"])}
               if "dependency_refresh" in assignment else {}),
            "requires_dispatch_claim": requires_review(state, assignment),
            "lifecycle": state.get("lifecycle", 1),
            "owned_commit_enabled": (
                assignment["role"] == "commit" and lifecycle.enabled(state) and
                not finishing.active(state, assignment) and
                operations.enabled(settings, "autonomous-development-owned-commit") and
                (Path(state["store"]) / "executor/scripts/development_commit.py").is_file()),
            "verification_requirements": lifecycle.verification_requirements(state, assignment),
            "check_runner_enabled": operations.enabled(settings),
            "owned_publication_enabled": (
                lifecycle.enabled(state) and not finishing.active(state, assignment) and
                operations.enabled(settings, operations.OWNED_PUBLICATION_FEATURE) and
                (Path(state["store"]) / "executor/scripts/development_publication.py").is_file()),
            "worker_scratch_enabled": operations.enabled(settings, "autonomous-development-worker-scratch"),
            "contaminated_category_recovery_enabled": operations.enabled(
                settings, "review-contaminated-category-recovery"),
            "review_materialization_enabled": operations.enabled(
                settings, review_acceptance.MATERIALIZATION_FEATURE),
            "recovered_ledger": recoveries[-1]["ledger"] if recoveries else None,
            "store": state["store"], "approval": state["approval"],
            "manifest_file": str(Path(state["store"]) / "MANIFEST.json"),
            "objective": manifest["objective"], "configuration": manifest["configuration"],
            "repository": manifest["repository"], "constraints": manifest["constraints"],
            "limits": manifest["limits"], "permissions": manifest["permissions"],
            "artifacts": [{**item, "snapshot": str(Path(state["store"]) / "inputs" / item["snapshot"])}
                          for item in manifest["artifacts"]],
            "pr_plan": plan.indexed(manifest["prs"]).get(assignment["pr"]),
            "pr_stack": pr_stack(state, assignment["pr"]),
            "task_plan": task_details(manifest, assignment["task"]),
            "dependencies": {
                key: progress_summary(state["prs"][key], settings)
                for key in (plan.indexed(manifest["prs"])[assignment["pr"]]["dependencies"]
                            if assignment["pr"] else [])
            },
            "progress": progress_summary(state["prs"][assignment["pr"]], settings) if assignment["pr"] else None,
            "follow_ups": followups.policy(manifest, settings),
            "follow_up_receipts_enabled": (
                assignment["role"] in lifecycle.PUBLISHING_ROLES and not finishing.active(state, assignment)
                and operations.enabled(settings, followups.RECEIPT_FEATURE)
                and (Path(state["store"]) / "executor/scripts/development_issue_publication.py").is_file()),
            "audit": {"enabled": audit_enabled(state, settings),
                      "index_url": audit.wiki_index(state) if audit_enabled(state, settings) else None},
            "monitoring": {"enabled": monitoring.enabled(settings)},
            "preflight_evidence_enabled": (
                assignment["role"] == "preflight" and
                operations.enabled(settings, "autonomous-development-preflight-evidence") and
                (Path(state["store"]) / "executor/scripts/development_preflight.py").is_file()),
            "report_contract_enabled": "autonomous-development-report-contract" in settings.catalog and
                                       "autonomous-development-report-contract" not in settings.disabled,
            "report_json_recovery_enabled": "review-report-json-recovery" in settings.catalog and
                                            "review-report-json-recovery" not in settings.disabled,
            "review_report_envelope_enabled": "autonomous-development-review-report-envelope" in settings.catalog and
                                              "autonomous-development-review-report-envelope" not in settings.disabled,
            "model_selection": assignment.get("model_selection", model_policy(state, settings)),
            "result_file": str(Path(state["store"]) / "reports" / (assignment["id"] + ".json"))}


def coverage_summary(coverage):
    if coverage is None:
        return None
    result = {key: copy.deepcopy(coverage[key]) for key in (
        "plan", "handoff", "identity", "files", "structurally_complete", "missing_categories",
        "errors", "limitations", "unresolved_applicability", "replacement_rounds_used", "evidence_limit",
        "completion_policy", "snapshot",
    ) if key in coverage}
    if "corrections" in coverage:
        result["corrections"] = [coverage_summary(item) for item in coverage["corrections"]]
    if coverage.get("adjudication") is not None:
        result["adjudication"] = {
            key: copy.deepcopy(coverage["adjudication"][key])
            for key in ("ready", "merge_ready", "complete", "errors", "limitations", "evidence_limit")
            if key in coverage["adjudication"]}
    if coverage.get("adjudication_evidence"):
        result["adjudication_evidence"] = {
            key: coverage["adjudication_evidence"][key] for key in ("path", "identity")}
    for key, fields in (
        ("report_repairs", ("attempt", "original_identity", "normalized_identity")),
        ("report_json_repairs", ("attempt", "archive", "original_sha256", "decoded_identity")),
    ):
        if key in coverage:
            result[key] = [{field: item[field] for field in fields if field in item}
                           for item in coverage[key]]
    return result


def snapshot_summary(snapshot):
    if snapshot is None:
        return None
    return {"head": snapshot["head"], "index": snapshot["index"],
            "snapshot": plan.digest(plan.encode(snapshot))}


def publication_summary(published):
    return {**published, "snapshot": snapshot_summary(published["snapshot"])} if published else published


def refresh_summary(refresh):
    return {**refresh, "published": publication_summary(refresh["published"])}


def progress_summary(progress, settings):
    result = {key: value for key, value in progress.items()
              if key not in ("accepted", "review", "changed", "finding_inventory")}
    result.update(followups.presentation(progress, settings))
    if "verified" in result:
        result["verified"] = snapshot_summary(result["verified"])
    if result.get("published"):
        result["published"] = publication_summary(result["published"])
    if "dependency_refreshes" in result:
        result["dependency_refreshes"] = [refresh_summary(item) for item in result["dependency_refreshes"]]
    reviewed = progress.get("review")
    if reviewed:
        result["review"] = {"ledger": reviewed["ledger"], "outcome": reviewed["outcome"],
                            "snapshot": reviewed["snapshot"],
                            "coverage": coverage_summary(reviewed.get("coverage"))}
    return result


def task_details(manifest, task_id):
    task = plan.indexed(manifest["tasks"]).get(task_id)
    return {key: value for key, value in task.items() if key != "paths"} if task else None


def model_policy(state, settings):
    return {
        "worker_policy": True,
        "enabled": "autonomous-development-model-selection" in settings.catalog and
                   "autonomous-development-model-selection" not in settings.disabled,
        "review_auto_enabled": False,
        "review_options": models.review_choices(state["manifest"]["configuration"]["execution"]),
    }


def summary(state, settings=None):
    if settings is None:
        settings = feature_settings({"cwd": state["root"]})
    observed = monitoring.snapshot(state)
    return {"run": state["id"], "lifecycle": state.get("lifecycle", 1),
            "store": state["store"], "revision": state["revision"],
            "outcome": state["outcome"], "reason": state.get("reason"),
            **{key: observed[key] for key in ("condition", "updated_at", "review_progress", "progress_error", "handoff")},
            "execution": {**plan.execution(state["manifest"]),
                          "models": state["manifest"]["configuration"]["execution"].get("models", {})},
            "model_selection": model_policy(state, settings),
            "role_models": worker_models.role_summary(state),
            "input_error": input_error(state),
            "consumed_assignments": replanning.consumed(state), "limits": state["manifest"]["limits"],
            "controlled_finish": finishing.audit_summary(state, state.get("finish", {}).get("pr")),
            "successor": state.get("successor"),
            "prs": {key: progress_summary(value, settings) for key, value in state["prs"].items()},
            "assignment": request(state, settings),
            "usage": "Model tokens, cost, and native retries are not measured by this ledger"}


def reconcile(state, args, settings):
    feature(Path(state["root"]), settings)
    plan.require(state["outcome"] in ("running", "blocked", "waiting") and state["active"] is None,
                 "Collect or retire the outstanding worker before reconciling an unfinished run")
    plan.text(args.reason)
    plan.require(args.pr in state["prs"], "Unknown PR")
    progress = state["prs"][args.pr]
    stages = sequence(state, args.pr)
    plan.require(progress["position"] < len(stages), "Cannot reopen an already delivered PR")
    reviews = [(index, task) for index, (role, task) in enumerate(stages)
               if role == "review" and index <= progress["position"]]
    plan.require(bool(reviews) and progress["accepted"] is not None,
                 "No accepted review to reconcile; resume the unfinished assignment instead")
    index, task = reviews[-1]
    key = f"{args.pr}:review:{task or 'pr'}"
    plan.require(state["attempts"].get(key, 0) < state["manifest"]["limits"]["attempts"],
                 "No review attempts remain; acceptance was preserved. For an unchanged target rebase use "
                 "rebase-review; otherwise retain the incomplete work without resetting allowances.")
    plan.require(replanning.consumed(state) < state["manifest"]["limits"]["assignments"],
                 "No assignment allowance remains; acceptance was preserved. Do not reset the run.")
    check_worktree(state, args.pr)
    progress.update(position=index, accepted=None, waiting=False, reconciliation=args.reason)
    state["outcome"] = "running"


def rebase_delivery_position(state, pr, commit, settings):
    progress = state["prs"][pr]
    stages = sequence(state, pr)
    position = progress["position"]
    for index, (role, _) in enumerate(stages[:position]):
        stale_publication = (role == "publish" and
                             progress.get("published", {}).get("commit") != commit)
        stale_checks = (role == "verify" and
                        progress.get("delivery_verification", {}).get("commit") != commit)
        stale_evidence = role == "evidence" and progress.get("evidence", {}).get("commit") != commit
        stale_audit = (role == "audit-final" and audit_enabled(state, settings) and
                       (progress.get("audits", [{}])[-1].get("code_commit") != commit or
                        progress.get("audits", [{}])[-1].get("disabled")))
        if stale_publication or stale_checks or stale_evidence or stale_audit:
            position = min(position, index)
    if position < progress["position"]:
        remaining = stages[position:]
        limits = state["manifest"]["limits"]
        plan.require(replanning.consumed(state) + len(remaining) <= limits["assignments"],
                     "Not enough assignment allowance to refresh rebased delivery evidence and finish this PR; "
                     "preserve the accepted review and incomplete work without resetting allowances")
        for role, task in remaining:
            key = f"{pr}:{role}:{task or 'pr'}"
            plan.require(state["attempts"].get(key, 0) < limits["attempts"],
                         f"No attempts remain for {key} after rebase; preserve the accepted review "
                         "and incomplete work without resetting allowances")
    return position


def rebase_review(state, args, settings):
    feature(Path(state["root"]), settings)
    name = "autonomous-development-rebase-review"
    plan.require(name in settings.catalog and name not in settings.disabled,
                 "Clean-rebase review recovery is disabled; existing review and inspection remain available")
    plan.require(state["active"] is None and state["outcome"] in ("running", "blocked", "waiting"),
                 "Collect the outstanding report or retire its worker after native shutdown before rebase recovery")
    plan.text(args.reason)
    plan.require(args.pr in state["prs"], "Unknown PR")
    progress = state["prs"][args.pr]
    plan.require(progress["accepted"] is not None and progress.get("review", {}).get("coverage", {}).get(
        "structurally_complete"), "A completed accepted review with category coverage is required")
    plan.require(progress["position"] < len(sequence(state, args.pr)), "PR is already delivered")
    root = check_worktree(state, args.pr)
    require_cached_review_usable(state, args.pr, root)
    plan.require(re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", args.new_base) is not None,
                 "new-base must be a full commit ID from the target branch")
    pr = plan.indexed(state["manifest"]["prs"])[args.pr]
    refs = [f"refs/remotes/{state['manifest']['repository']['remote']}/{pr['target']}",
            f"refs/heads/{pr['target']}"]
    available = git(root, "for-each-ref", "--format=%(refname)", *refs).splitlines()
    target_ref = next((ref for ref in refs if ref in available), None)
    plan.require(target_ref is not None, "Target branch is unavailable; fetch its approved remote and retry")
    target = git(root, "rev-parse", target_ref)
    plan.require(git(root, "merge-base", args.new_base, target) == args.new_base,
                 "New base is not reachable from the PR target branch; fetch the target and use its commit")
    old_base = effective_review_base(progress)
    for ancestor in (pr["base"], old_base):
        plan.require(git(root, "merge-base", ancestor, args.new_base) == ancestor,
                     "New base must descend from the approved and previously accepted bases")
    plan.require(git(root, "merge-base", args.new_base, "HEAD") == args.new_base,
                 "Branch does not descend from new-base; finish the authorized rebase before recovery")
    current, evidence = rebases.verify(root, progress["review"], args.new_base)
    plan.require(git(root, "rev-parse", target_ref) == target, "Target moved during verification; retry")
    unchanged(current, capture(root))
    position = rebase_delivery_position(state, args.pr, current["head"], settings)
    if old_base != args.new_base or current != progress["accepted"]:
        progress.setdefault("review_rebases", []).append({
            "review": cached_review_identity(progress["review"]), "old_base": old_base,
            "new_base": args.new_base, "target_ref": target_ref, "target_commit": target,
            "old_head": progress["accepted"]["head"], "new_head": current["head"],
            "before": plan.digest(plan.encode(progress["accepted"])),
            "after": plan.digest(plan.encode(current)), "reason": args.reason, **evidence,
            "delivery_refresh": [role for role, _ in sequence(state, args.pr)[position:progress["position"]]],
        })
    progress.update(base=args.new_base, accepted=current, position=position)
    if progress.get("commit"):
        progress["commit"] = current["head"]
    state["outcome"], state["reason"] = "running", args.reason


def incomplete_review_path(state, reference):
    active = state["active"]
    root = Path(active["root"])
    reference = reference or active.get("resume_ledger")
    if reference:
        path = review.ledger_path(root, reference, allow_unavailable=True)
    else:
        recorded = {
            Path(reference).parent.name for item in state["history"] if item["pr"] == active["pr"]
            for reference in (item.get("report", {}).get("data", {}).get("ledger"),
                              item.get("retired_review_ledger"), item.get("finding_ledger"))
            if isinstance(reference, str)
        }
        paths = [path for path in audit.stored_review_paths(root, [Path(active["review_storage"])])
                 if path.parent.name not in recorded]
        plan.require(len(paths) == 1, "Incomplete review ledger is missing or ambiguous")
        path = paths[0]
    if active.get("review_storage"):
        plan.require(path.parent.parent == Path(active["review_storage"]),
                     "Incomplete review ledger is outside the pinned review storage")
    return path


def retain_incomplete_findings(state, reference=None):
    active = state["active"]
    if active["role"] != "review":
        return
    progress = state["prs"][active["pr"]]
    try:
        path = incomplete_review_path(state, reference)
        active["finding_ledger"] = str(path)
        retained = review.status(SimpleNamespace(ledger=str(path)), Path(active["root"]))
        followups.retain(progress, retained)
    except (ValueError, OSError, KeyError, TypeError):
        progress["finding_reporting_error"] = (
            "Incomplete review findings unavailable; inspect the retained assignment and review storage.")


def mutate(args, folder):
    with locked(folder), ExitStack() as guards:
        state = load(folder)
        if args.command not in ("interrupt", "retire"):
            plan.validate(state["manifest"], folder / "inputs")
        report = json.loads(Path(args.report).read_bytes()) if args.command == "record" else None
        settings = feature_settings({"cwd": state["root"]})
        if report is not None and any(item.get("report") == report for item in state["history"]):
            return summary(state, settings)
        plan.require(args.revision == state["revision"], "Stale revision; inspect status before retrying")
        if args.command == "next":
            plan.require_provider(state["manifest"], args.provider,
                                  strict_worktrees="worktree_roots" in state)
            reserve(state, settings, args.models)
        elif args.command == "claim-dispatch":
            plan.require_provider(state["manifest"], args.provider,
                                  strict_worktrees="worktree_roots" in state)
            guards.enter_context(claim_dispatch(state, args, settings))
        elif args.command == "record":
            feature(Path(state["root"]), settings)
            guards.enter_context(complete(state, report, settings))
        elif args.command == "interrupt":
            plan.text(args.reason)
            state["outcome"], state["reason"] = "blocked", args.reason
            state["stop_kind"] = "interrupted"
        elif args.command == "finish-review":
            feature(Path(state["root"]), settings)
            finishing.start(state, args, settings)
        elif args.command == "resume":
            feature(Path(state["root"]), settings)
            replanning.require_execution(state)
            plan.require(state["outcome"] in ("blocked", "waiting"), "Run cannot resume from this outcome")
            plan.require(state["active"] is None, "Collect the outstanding result or retire it after native worker shutdown")
            plan.text(args.reason)
            state["outcome"], state["reason"] = "running", args.reason
            state.pop("stop_kind", None)
            for progress in state["prs"].values():
                progress["waiting"] = False
        elif args.command == "retire":
            plan.require(state["active"] is not None, "No outstanding assignment")
            plan.text(args.reason)
            plan.text(args.shutdown_evidence)
            retain_incomplete_findings(state)
            state["active"].update(outcome="retired", reason=args.reason,
                                   shutdown_evidence=args.shutdown_evidence)
            state["history"][-1] = state["active"]
            state["active"] = None
            state["outcome"] = "blocked"
        elif args.command == "reconcile":
            reconcile(state, args, settings)
        elif args.command == "rebase-review":
            from review_ownership import locked as review_locked

            plan.require(args.pr in state["prs"], "Unknown PR")
            guards.enter_context(review_locked(check_worktree(state, args.pr)))
            rebase_review(state, args, settings)
        elif args.command in ("recover-review-storage", "resume-review", "claim-review"):
            from review_ownership import locked as review_locked

            feature(Path(state["root"]), settings)
            active = dispatches.active_review(state)
            guards.enter_context(review_locked(Path(active["root"])))
            if args.command == "recover-review-storage":
                recover_review_storage(state, args)
            elif args.command == "resume-review":
                dispatches.resume(state, args)
            else:
                plan.require_provider(state["manifest"], args.provider,
                                      strict_worktrees="worktree_roots" in state)
                check_worktree(state, active["pr"])
                dispatches.claim(state)
        elif args.command == "review-checkpoint":
            feature(Path(state["root"]), settings)
            dispatches.checkpoint(state, json.load(sys.stdin))
        elif args.command == "model-fallback":
            feature(Path(state["root"]), settings)
            models.schedule_fallback(state, args)
        state["revision"] += 1
        save(folder, state)
        return summary(state, settings)


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    monitoring.add_commands(commands)
    replanning.add_commands(commands)
    models.add_command(commands)
    validate = commands.add_parser("validate")
    validate.add_argument("manifest")
    validate.add_argument("--provider", help="Check the selected packaged execution adapter")
    validate.add_argument("--root", default=os.getcwd(), help="Repository root for model policy settings")
    validate.add_argument("--store", help="Intended run store for checking model-request scope")
    initialize = commands.add_parser("init")
    initialize.add_argument("manifest")
    initialize.add_argument("--provider", help="Refuse incompatible packaged execution before creating state")
    for name in ("approved", "root", "store"):
        initialize.add_argument("--" + name, required=True)
    for name in ("status", "next", "record", "interrupt", "resume", "retire", "reconcile", "rebase-review",
                 "model-fallback", "recover-review-storage", "resume-review", "claim-review", "review-checkpoint",
                 "claim-dispatch", "finish-review"):
        command = commands.add_parser(name)
        command.add_argument("store")
        if name != "status":
            command.add_argument("--revision", type=int, required=True)
        if name in ("next", "claim-review", "claim-dispatch"):
            command.add_argument("--provider", help="Check the packaged adapter before reserving capacity")
        if name == "claim-dispatch":
            command.add_argument("--assignment", required=True)
        if name == "next":
            command.add_argument("--models", type=json.loads,
                                 help="Complete JSON launch choices, retained without changing the manifest")
        if name == "record":
            command.add_argument("--report", required=True)
        if name in ("interrupt", "resume", "retire", "reconcile", "rebase-review", "model-fallback",
                    "recover-review-storage", "resume-review", "finish-review"):
            command.add_argument("--reason", required=True)
        if name in ("retire", "model-fallback", "recover-review-storage", "resume-review", "finish-review"):
            command.add_argument("--shutdown-evidence", required=True)
        if name in ("recover-review-storage", "resume-review"):
            command.add_argument("--ledger", required=True)
        if name == "resume-review":
            command.add_argument("--used-dispatches", type=int)
            command.add_argument("--dispatch-evidence")
        if name == "model-fallback":
            command.add_argument("--key", required=True)
            command.add_argument("--role", choices=models.ROLES, required=True)
        if name in ("reconcile", "rebase-review", "finish-review"):
            command.add_argument("--pr", required=True)
        if name == "finish-review":
            command.add_argument("--authorization", required=True)
        if name == "rebase-review":
            command.add_argument("--new-base", required=True)
    return cli


def main():
    args = parser().parse_args()
    try:
        if args.command == "validate":
            result = plan.read(args.manifest)
            plan.require_provider(result["manifest"], args.provider)
            worker_models.validate(result["manifest"]["configuration"]["execution"],
                                   feature_settings({"cwd": args.root}), store=args.store)
        elif args.command == "init":
            result = summary(initialize(args))
        else:
            folder = Path(args.store).resolve()
            if args.command == "watch":
                return monitoring.watch(folder, load, args)
            if args.command == "summary":
                print(monitoring.summary(load(folder), as_json=args.json))
                return 0
            if args.command == "replan-export":
                result = replanning.export_file(folder, args)
            elif args.command == "replan":
                result = replanning.continue_run(folder, args)
            elif args.command == "replan-cancel":
                result = replanning.cancel_intent(folder, args)
            elif args.command == "model-report":
                path = models.write(load(folder), args)
                result = {"model_report": str(path)}
            elif args.command == "progress":
                state = load(folder)
                settings = feature_settings({"cwd": state["root"]})
                result = ({"recorded": True, "progress": monitoring.write(state, args)}
                          if monitoring.enabled(settings) else {"recorded": False, "reason": "disabled"})
            else:
                result = summary(load(folder)) if args.command == "status" else mutate(args, folder)
        print(json.dumps(result, indent=2))
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(f"development-run: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
