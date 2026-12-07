#!/usr/bin/env python3
"""Execute approved checks and journal owned-child refresh with snapshot-bound receipts."""

import argparse
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time
from uuid import uuid4

import development_jobs as jobs
import development_lifecycle as lifecycle
import development_manifest as plan
import review_ledger as review


CHECK_FEATURE = "autonomous-development-check-runner"
PUBLICATION_FEATURE = "autonomous-development-publication-observation"
OWNED_PUBLICATION_FEATURE = "autonomous-development-owned-publication"
OUTPUT_BYTES = 65536


def enabled(settings, feature=CHECK_FEATURE):
    return feature in settings.catalog and feature not in settings.disabled


def snapshot(root):
    return review.fingerprint(None, root)["manifest"]


def stop_command(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def command_result(root, check, timeout, *, argv=None, raw=False):
    directory = (root / check["cwd"]).resolve()
    plan.require(directory.is_relative_to(root.resolve()) and directory.is_dir(),
                 "Approved check cwd is unavailable or escapes the owned worktree; repair it before retrying")
    output = bytearray()
    count = 0
    deadline = time.monotonic() + timeout
    status = "failed"
    with subprocess.Popen(["/bin/sh", "-c", check["command"]] if argv is None else argv, cwd=directory,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, start_new_session=True) as process:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while selector.get_map() or process.poll() is None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        status = "timed_out"
                        break
                    for key, _ in selector.select(min(remaining, 0.1)):
                        chunk = os.read(key.fd, 8192)
                        if not chunk:
                            selector.unregister(key.fileobj)
                            continue
                        count += len(chunk)
                        output.extend(chunk[:max(0, OUTPUT_BYTES - len(output))])
                else:
                    status = "passed" if process.returncode == 0 else "failed"
        except KeyboardInterrupt:
            status = "interrupted"
        finally:
            if status in ("timed_out", "interrupted") or process.poll() is None:
                stop_command(process)
        return {"command": check["command"], "cwd": check["cwd"], "resolved_cwd": str(directory),
                "status": status, "exit_code": process.returncode,
                "output": bytes(output) if raw else output.decode("utf-8", errors="replace"),
                "output_truncated": count > len(output)}


def verification_receipts(requirements, executions, identity, path, *, stable):
    receipts = {}
    for scope, checks in requirements.items():
        receipts[scope] = {"snapshot": identity, "checks": []}
        for check in checks:
            observed = executions[(check["command"], check["cwd"])]
            receipts[scope]["checks"].append({
                **{name: check[name] for name in ("name", "command", "cwd")},
                "result": "passed" if stable and observed["status"] == "passed" else "failed",
                "evidence": f"Script-observed {observed['status']}, exit {observed['exit_code']}; {path}",
            })
    return receipts


def execute_verification(state, assignment, timeout=600):
    plan.require(type(timeout) in (int, float) and 0 < timeout <= 3600,
                 "Check timeout must be greater than zero and at most 3600 seconds")
    requirements = lifecycle.verification_requirements(state, assignment)
    plan.require(requirements, "This assignment has no approved verification operation")
    root = Path(assignment["root"])
    before = snapshot(root)
    directory = review.safe_path(Path(state["store"]), f"operations/{assignment['id']}")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = directory / f"checks-{uuid4().hex}.json"
    executions = {}
    for checks in requirements.values():
        for check in checks:
            key = check["command"], check["cwd"]
            if key not in executions:
                try:
                    executions[key] = command_result(root, check, timeout)
                except (OSError, ValueError) as error:
                    executions[key] = {"command": key[0], "cwd": key[1], "status": "unavailable",
                                       "exit_code": None, "error": str(error)}
            if executions[key]["status"] == "interrupted":
                break
        if any(item["status"] == "interrupted" for item in executions.values()):
            break
    after = snapshot(root)
    identity = plan.digest(plan.encode(after))
    for checks in requirements.values():
        for check in checks:
            executions.setdefault((check["command"], check["cwd"]), {
                "command": check["command"], "cwd": check["cwd"], "status": "not_run", "exit_code": None})
    receipts = verification_receipts(requirements, executions, identity, path, stable=before == after)
    passed = before == after and all(item["status"] == "passed" for item in executions.values())
    record = {"assignment": assignment["id"], "approval": state["approval"], "root": str(root),
              "before": plan.digest(plan.encode(before)), "after": identity,
              "outcome": "passed" if passed else "failed", "verification": receipts,
              "executions": list(executions.values()), "expectations": requirements}
    review.atomic_write(path, plan.encode(record))
    return {"outcome": record["outcome"], "verification_receipt": str(path), "verification": receipts,
            "semantic_assessment": "Still required: assess each approved expectation against these observations"}


def require_verification(state, assignment, data, after, settings):
    if not lifecycle.verification_requirements(state, assignment) or not enabled(settings):
        return
    directory = Path(state["store"]) / "operations" / assignment["id"]
    reference = data.get("verification_receipt")
    plan.require(isinstance(reference, str) and Path(reference).is_absolute() and
                 Path(reference).is_relative_to(directory),
                 "Use development_operations.py checks for this assignment, then reference its private receipt")
    path = review.safe_path(directory, str(Path(reference).relative_to(directory)))
    record = json.loads(jobs.read_bytes(path))
    identity = plan.digest(plan.encode(after))
    plan.require(record["assignment"] == assignment["id"] and record["approval"] == state["approval"] and
                 record["root"] == assignment["root"] and
                 record["before"] == record["after"] == identity and record["outcome"] == "passed",
                 "Check execution is missing, failed, interrupted or stale; retain it and verify the current source")
    expected = lifecycle.verification_requirements(state, assignment)
    plan.require(record["expectations"] == expected, "Check execution does not cover the approved requirements")
    executions = {(item["command"], item["cwd"]): item for item in record["executions"]}
    required = {(item["command"], item["cwd"]) for checks in expected.values() for item in checks}
    plan.require(executions.keys() == required and all(
        item["status"] == "passed" and item["exit_code"] == 0 for item in executions.values()),
        "Required command execution did not pass; retain failed evidence and repair the check environment")
    observed = jobs.verification(record["verification"], expected, snapshot=identity)
    for scope, receipt in observed.items():
        supplied = {item["name"]: item for item in data["verification"][scope]["checks"]}
        plan.require(all(all(supplied[item["name"]][key] == item[key]
                             for key in ("name", "command", "cwd", "result"))
                         for item in receipt["checks"]),
                     "Verification differs from observed command execution")
    plan.text(data.get("verification_assessment"))


def observe_publication(state, assignment, data):
    import development_audit as audit

    pull = audit.checked_pull(state, {**assignment, "pr_url": data["url"]},
                              {"code_commit": data["commit"]})
    pr = plan.indexed(state["manifest"]["prs"])[assignment["pr"]]
    plan.require(pull["base"].get("ref") == pr["target"],
                 "Observed PR base differs from the approved target; correct the owned PR and collect again")
    plan.require(type(pull.get("draft")) is bool and
                 pull["draft"] == (data["state"] == "draft"),
                 "Observed PR draft/readiness state differs from the publication receipt")
    return {"url": pull["html_url"], "commit": pull["head"]["sha"],
            "branch": pull["head"]["ref"], "base_branch": pull["base"]["ref"],
            "state": "draft" if pull["draft"] else "ready"}


def git_operation(root, *arguments):
    import development_audit as audit

    return audit.command(["git", *arguments], cwd=root).decode().strip()


def remote_head(root, remote, branch):
    rows = git_operation(root, "ls-remote", "--exit-code", remote, f"refs/heads/{branch}").splitlines()
    plan.require(len(rows) == 1 and rows[0].split()[1] == f"refs/heads/{branch}",
                 "Owned remote branch is missing or ambiguous; inspect publication before retrying")
    return rows[0].split()[0]


def refresh_remote(root, repository):
    remote, approved = repository["remote"], repository["url"]
    plan.require(git_operation(root, "config", "--get", f"remote.{remote}.url") == approved,
                 "Approved remote URL changed; restore it before retrying")
    destinations = [
        git_operation(root, "remote", "get-url", "--all", remote).splitlines(),
        git_operation(root, "remote", "get-url", "--push", "--all", remote).splitlines(),
    ]
    plan.require(all(values and all(value == approved for value in values) for values in destinations),
                 "Refresh destinations differ from the approved repository; correct remote URLs or Git URL "
                 "rewrites before retrying. No destination has been contacted")
    return remote


def refresh_inputs(state, assignment, settings):
    import development_run as run

    plan.require(assignment["role"] == "refresh" and lifecycle.enabled(state),
                 "Refresh requires its own lifecycle-2 assignment")
    run.permission(state["manifest"], "refresh")
    plan.require(enabled(settings, "autonomous-development-stack-refresh"),
                 "Owned-child refresh is disabled; retain the published draft and report incomplete")
    root = run.check_worktree(state, assignment["pr"])
    remote = refresh_remote(root, state["manifest"]["repository"])
    expected = assignment["dependency_refresh"]
    plan.require(expected["after"] == lifecycle.dependency_heads(state, assignment["pr"]),
                 "Recorded prerequisite heads changed; preserve the refresh and reconcile")
    prs = plan.indexed(state["manifest"]["prs"])
    for key, head in expected["after"].items():
        plan.require(remote_head(root, remote, prs[key]["branch"]) == head,
                     "Prerequisite remote head moved; preserve local work and reconcile, never refresh the lease")
    return root, remote, prs[assignment["pr"]]


def prepare_refresh(state, assignment, record, path, settings, timeout):
    root, remote, pr = refresh_inputs(state, assignment, settings)
    expected = assignment["dependency_refresh"]
    plan.require(remote_head(root, remote, pr["branch"]) == expected["published"]["commit"],
                 "Child remote head moved; retain the original lease and reconcile without overwriting it")
    plan.require(not git_operation(root, "status", "--porcelain", "--untracked-files=all"),
                 "Refresh needs a clean owned worktree. Finish the owned rebase or retain local changes "
                 "before retrying; do not delete unrelated files")
    backup = expected["backup_ref"]
    existing = git_operation(root, "for-each-ref", "--format=%(objectname)", backup)
    if not existing:
        plan.require(record["stage"] == "reserved" and
                     git_operation(root, "rev-parse", "HEAD") == assignment["before"]["head"],
                     "Original child head changed before backup; retain work and reconcile")
        git_operation(root, "update-ref", backup, assignment["before"]["head"], "0" * len(assignment["before"]["head"]))
    else:
        plan.require(existing == assignment["before"]["head"], "Original child backup changed; do not overwrite it")
    if git_operation(root, "rev-parse", "HEAD") == assignment["before"]["head"]:
        record["stage"] = "rebasing"
        review.atomic_write(path, plan.encode(record))
        git_operation(root, "-c", "core.editor=true", "rebase", "--onto",
                      expected["new_base"], expected["base"])
    for head in expected["after"].values():
        git_operation(root, "merge-base", "--is-ancestor", head, "HEAD")
    plan.require(not git_operation(root, "rev-list", "--merges", f"{expected['new_base']}..HEAD"),
                 "Refresh must not introduce merge commits")
    checks = execute_verification(state, assignment, timeout)
    record.update(stage="checked", checks=checks)
    review.atomic_write(path, plan.encode(record))
    plan.require(checks["outcome"] == "passed",
                 f"Refresh checks failed; retain {checks['verification_receipt']} and repair before retrying")
    record["data"] = {
        "commit": git_operation(root, "rev-parse", "HEAD"), "base": expected["new_base"],
        "dependency_heads": expected["after"], "previous_remote_head": expected["published"]["commit"],
        "verification": checks["verification"], "verification_receipt": checks["verification_receipt"],
        "evidence": f"Scripted owned-child refresh, original backup and exact lease retained at {path}",
    }
    record["stage"] = "verified"
    review.atomic_write(path, plan.encode(record))
    return {"outcome": "awaiting_assessment", "data": record["data"],
            "next": "Assess approved expectations, then refresh --publish --assessment TEXT"}


def publish_refresh(state, assignment, record, path, settings, assessment):
    root, remote, pr = refresh_inputs(state, assignment, settings)
    plan.require(record["stage"] in ("verified", "publishing", "published"),
                 "Run refresh preparation and its approved checks before publishing")
    data = record["data"]
    data["verification_assessment"] = plan.text(assessment)
    plan.require(not git_operation(root, "status", "--porcelain", "--untracked-files=all") and
                 git_operation(root, "rev-parse", "HEAD") == data["commit"],
                 "Verified refresh changed; retain work and repeat refresh preparation before publication")
    require_verification(state, assignment, data, snapshot(root), settings)
    current = remote_head(root, remote, pr["branch"])
    expected = assignment["dependency_refresh"]["published"]["commit"]
    if current != data["commit"]:
        plan.require(current == expected, "Child remote lease changed; do not adopt the new head or force-push")
        record["stage"] = "publishing"
        review.atomic_write(path, plan.encode(record))
        git_operation(root, "push", "--no-follow-tags", remote,
                      f"--force-with-lease=refs/heads/{pr['branch']}:{expected}",
                      f"HEAD:refs/heads/{pr['branch']}")
    git_operation(root, "fetch", "--no-tags", remote,
                  f"refs/heads/{pr['branch']}:refs/remotes/{remote}/{pr['branch']}")
    plan.require(remote_head(root, remote, pr["branch"]) == data["commit"],
                 "Publication changed after refresh; preserve both versions and reconcile")
    record["stage"] = "published"
    review.atomic_write(path, plan.encode(record))
    return {"outcome": "complete", "data": data}


def execute_refresh(state, assignment, settings, *, publish=False, assessment=None, timeout=600):
    plan.require(enabled(settings), "Scripted refresh requires the check runner. Manual approved refresh "
                 "and its exact receipts remain available when that helper is disabled")
    refresh_inputs(state, assignment, settings)
    directory = review.safe_path(Path(state["store"]), f"operations/{assignment['id']}")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = review.safe_path(directory, "refresh.json")
    identity = {"assignment": assignment["id"], "approval": state["approval"],
                "plan": plan.digest(plan.encode(assignment["dependency_refresh"]))}
    if path.exists():
        record = json.loads(jobs.read_bytes(path))
        plan.require(all(record[key] == value for key, value in identity.items()),
                     "Refresh journal belongs to another assignment or pinned dependency plan")
    else:
        record = {**identity, "stage": "reserved"}
        review.atomic_write(path, plan.encode(record))
    if publish or record["stage"] in ("publishing", "published"):
        return publish_refresh(state, assignment, record, path, settings,
                               assessment or record.get("data", {}).get("verification_assessment"))
    return prepare_refresh(state, assignment, record, path, settings, timeout)


def main():
    import development_executor as executor
    import development_run as run

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("checks", "refresh"))
    parser.add_argument("store")
    parser.add_argument("--assignment", required=True)
    parser.add_argument("--timeout", type=float, default=600)
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--assessment")
    args = parser.parse_args()
    try:
        folder = Path(args.store).resolve()
        with run.locked(folder):
            state = run.load(folder)
            settings = run.feature(Path(state["root"]))
            plan.require(enabled(settings), "Check runner is disabled; execute approved checks manually "
                         "and retain exact receipts without changing other safeguards")
            plan.validate(state["manifest"], folder / "inputs")
            if (folder / "EXECUTOR.json").exists():
                executor.require_current(folder)
            assignment = state["active"]
            plan.require(state["outcome"] == "running" and assignment is not None and
                         assignment["id"] == args.assignment, "Operation no longer owns the active assignment")
            run.check_worktree(state, assignment["pr"])
            result = (execute_verification(state, assignment, args.timeout) if args.command == "checks" else
                      execute_refresh(state, assignment, settings, publish=args.publish,
                                      assessment=args.assessment, timeout=args.timeout))
        print(json.dumps(result, indent=2))
        return 0 if result["outcome"] in ("passed", "complete", "awaiting_assessment") else 2
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"development-operations: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
