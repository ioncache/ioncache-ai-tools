#!/usr/bin/env python3
"""Commit only the exact verified change owned by the active development assignment."""

import argparse
import json
import os
from pathlib import Path
from secrets import token_hex
import subprocess
import sys

import development_audit as audit
import development_lifecycle as lifecycle
import development_manifest as plan
import development_operations as operations
import review_ledger as ledger
from report_json import read_bytes, strict_loads


FEATURE = "autonomous-development-owned-commit"
ERRORS = (ValueError, OSError, subprocess.TimeoutExpired)


def git(root, *argv, data=None, reflog_action=None):
    command = ["git", "--no-replace-objects", "--literal-pathspecs"]
    if reflog_action is not None:
        mode = audit.command([*command, "config", "--type=bool-or-str", "--get", "--default", "true",
                              "core.logAllRefUpdates"], cwd=root)
        if mode.strip() == b"false":
            command.extend(["-c", "core.logAllRefUpdates=true"])
    return audit.command([*command, *argv], cwd=root, data=data, git_reflog_action=reflog_action)


def names(root, *argv):
    return {os.fsdecode(item) for item in git(root, *argv).split(b"\0") if item}


def tracked_changes(root, *, staged):
    options = ["--cached"] if staged else []
    return names(root, "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", *options, "--")


def approved_change(state, assignment):
    import development_run as run

    run.require_assignment_evidence(state, assignment)
    before = assignment["before"]
    progress = state["prs"][assignment["pr"]]
    if assignment["task"] is None:
        run.unchanged(progress["accepted"], before)
        baseline = progress["published"]["snapshot"]
    else:
        prior = [item for item in state["history"] if item["role"] == "implement" and
                 item["pr"] == assignment["pr"] and item["task"] == assignment["task"]
                 and item["outcome"] == "complete"]
        plan.require(bool(prior), "No completed implementation owns this task commit")
        baseline = prior[-1]["before"]
    return set(ledger.changed(baseline, before))


def request(payload):
    plan.fields(payload, "message paths")
    message = plan.text(payload["message"])
    plan.require("\0" not in message and len(message.encode("utf-8")) <= 65536, "Invalid commit message")
    paths = plan.strings(payload["paths"], empty=True)
    for name in paths:
        plan.relative(name)
    return message.rstrip("\n").encode("utf-8") + b"\n", paths


def inspect(root, before, paths):
    staged = tracked_changes(root, staged=True)
    unstaged = tracked_changes(root, staged=False)
    new = names(root, "ls-files", "--others", "--exclude-standard", "-z", "--")
    plan.require((staged | unstaged | new) == set(paths),
                 "Actual staged, unstaged or new paths differ from the exact owned set; preserve them and reconcile")
    plan.require(not (staged & unstaged),
                 "Owned paths have separately staged and unstaged content; preserve both versions and reconcile")
    plan.require(not names(root, "ls-files", "--unmerged", "-z", "--"),
                 "Unmerged entries prevent an owned commit; preserve them and resolve through the authorized workflow")
    plan.require(not any((
        root / name).is_dir() and not (root / name).is_symlink() for name in paths),
        "A selected file path is now a directory; reconcile before staging")
    plan.require(all(name in before["files"] or name in staged | unstaged for name in paths),
                 "Selected new file is absent from the verified snapshot")


def stage(root, before, paths, path, record):
    import development_run as run

    inspect(root, before, paths)
    current = run.capture(root)
    plan.require(current["head"] == before["head"] and current["files"] == before["files"],
                 "HEAD or source changed before staging; keep all actual Git effects")
    if "staged" in record:
        run.unchanged(record["staged"], current)
        return
    if record["phase"] == "reserved":
        run.unchanged(before, current)
        record["phase"] = "staging"
        ledger.atomic_write(path, plan.encode(record))
    git(root, "add", "-A", "--", *paths)
    staged = run.capture(root)
    plan.require(staged["head"] == before["head"] and staged["files"] == before["files"] and
                 tracked_changes(root, staged=True) == set(paths) and not tracked_changes(root, staged=False),
                 "Source or index changed while staging; inspect owned paths and retain existing changes")
    tree = git(root, "write-tree").decode().strip()
    run.unchanged(staged, run.capture(root))
    record.update(phase="staged", staged=staged, tree=tree)
    ledger.atomic_write(path, plan.encode(record))


def ensure_checkout(root, branch):
    plan.require(git(root, "branch", "--show-current").decode().strip() == branch,
                 "The owned worktree branch changed; do not stage or commit another branch")
    for ref in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply", "sequencer"):
        marker = Path(os.fsdecode(git(root, "rev-parse", "--git-path", ref)).strip())
        plan.require(not (root / marker).exists(),
                     "Another Git operation is in progress; preserve it and reconcile the assignment")


def matches_owned_commit(root, head, actual, record):
    if record["phase"] == "complete":
        return head == record.get("commit") and ledger.digest(actual) == record.get("message_digest")
    action = record.get("reflog_action")
    if not action:
        return False
    entry = git(root, "reflog", "show", "-1", "--format=%H%x00%gs", "HEAD")
    oid, _, subject = entry.partition(b"\0")
    return oid == head.encode("ascii") and subject.startswith(action.encode("ascii") + b": ")


def observed_commit(root, state, assignment, before, record):
    import development_run as run

    run.check_worktree(state, assignment["pr"])
    current = run.capture(root)
    plan.require(current["files"] == before["files"], "Working files changed; preserve actual Git state")
    head = current["head"]
    if head == before["head"]:
        plan.require(not record["paths"], "The intended commit is not yet observed")
    else:
        plan.require(record["phase"] in ("committing", "complete") and record["paths"],
                     "HEAD changed outside the journaled commit operation")
        identity = git(root, "show", "-s", "--format=%P%n%T", head).decode().splitlines()
        actual = git(root, "cat-file", "commit", head).partition(b"\n\n")[2]
        plan.require(identity == [before["head"], record["tree"]] and
                     matches_owned_commit(root, head, actual, record),
                     "Actual commit parent, tree, message or ownership differs; retain it and reconcile instead of duplicating it")
        record["message_digest"] = ledger.digest(actual)
    plan.require(not tracked_changes(root, staged=True) and not tracked_changes(root, staged=False)
                 and not names(root, "ls-files", "--others", "--exclude-standard", "-z", "--"),
                 "The owned checkout is not clean after the observed commit")
    if record.get("commit"):
        plan.require(record["commit"] == head, "Retained commit differs from HEAD")
    return head


def execute(state, assignment, settings, payload):
    import development_run as run

    plan.require(assignment["role"] == "commit" and lifecycle.enabled(state)
                 and not assignment.get("controlled_finish"), "Requires an ordinary draft-first commit assignment")
    plan.require(operations.enabled(settings, FEATURE), "Commit helper is disabled; use the existing manual role")
    run.permission(state["manifest"], "commit")
    root = run.check_worktree(state, assignment["pr"])
    planned = plan.indexed(state["manifest"]["prs"])[assignment["pr"]]
    before = assignment["before"]
    message, paths = request(payload)
    folder = ledger.safe_path(Path(state["store"]), f"operations/{assignment['id']}")
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = ledger.safe_path(folder, "commit.json")
    identity = {"approval": state["approval"], "assignment": assignment["id"], "root": str(root),
                "branch": planned["branch"], "source": plan.digest(plan.encode(before)),
                "request": plan.digest(plan.encode(payload)), "paths": paths}
    record = strict_loads(read_bytes(path)) if path.exists() else {**identity, "phase": "reserved"}
    plan.require(all(record[key] == value for key, value in identity.items()),
                 "Commit request changed; reconcile the retained intent before trying another")
    ensure_checkout(root, planned["branch"])
    current = run.capture(root)
    if current["head"] == before["head"]:
        allowed = approved_change(state, assignment)
        plan.require(set(paths) <= allowed, "Commit paths include work outside the verified assignment delta")
        if paths:
            stage(root, before, paths, path, record)
            ensure_checkout(root, planned["branch"])
            run.unchanged(record["staged"], run.capture(root))
            record.update(phase="committing", reflog_action=f"ioncache-owned-commit-{token_hex(16)}")
            ledger.atomic_write(path, plan.encode(record))
            try:
                git(root, "commit", "--only", "--cleanup=verbatim", "-F", "-", "--", *paths,
                    data=message, reflog_action=record["reflog_action"])
            except ERRORS:
                if run.capture(root)["head"] == before["head"]:
                    raise
        else:
            run.unchanged(before, current)
    head = observed_commit(root, state, assignment, before, record)
    record.update(phase="complete", commit=head)
    ledger.atomic_write(path, plan.encode(record))
    return {"outcome": "complete", "data": {"commit": head}, "receipt": str(path)}


def main():
    import development_executor as executor
    import development_run as run
    from contextlib import nullcontext
    from review_ownership import locked as review_locked

    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("store", type=Path)
    parser.add_argument("--assignment", required=True)
    parser.add_argument("--input", type=Path, required=True)
    args = parser.parse_args()
    try:
        folder = args.store.resolve()
        with run.locked(folder):
            state = run.load(folder)
            settings = run.feature(Path(state["root"]))
            plan.validate(state["manifest"], folder / "inputs")
            if (folder / "EXECUTOR.json").exists():
                executor.require_current(folder)
            assignment = state["active"]
            plan.require(state["outcome"] == "running" and assignment and assignment["role"] == "commit"
                         and assignment["id"] == args.assignment, "Commit no longer owns this assignment")
            root = run.check_worktree(state, assignment["pr"])
            with review_locked(root) if run.requires_review(state, assignment) else nullcontext():
                result = execute(state, assignment, settings, strict_loads(read_bytes(args.input)))
        print(json.dumps(result, indent=2))
        return 0
    except (*ERRORS, KeyError, TypeError) as error:
        print(f"development-commit: {error}. Inspect the owned worktree and retained intent; never reset it.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
