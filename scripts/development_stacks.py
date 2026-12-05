"""Register approved dependent PRs with GitHub's native stack API, never merge."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
from uuid import uuid4

import development_audit as audit
import development_manifest as plan
import review_ledger as review


FEATURE = "autonomous-development-native-stacks"


def instructions(assignment):
    helper = Path(assignment["store"]) / "executor/scripts/development_stacks.py"
    command = ["python3", str(helper), assignment["store"], "--assignment", assignment["id"],
               "--pull-request", "<this PR's observed URL>"]
    return (
        "Keep the approved predecessor base and verify its observed remote head. "
        "Read the pinned skills/autonomous-development/STACKS.md. Use native GitHub REST stacks, "
        "not the gh stack extension. After the owned PR exists, invoke this pinned argv with separately "
        "quoted arguments and replace only the PR URL placeholder: " + json.dumps(command) + ". "
        "Copy its returned object unchanged into data.stack. It preserves complete existing membership "
        "and appends only missing top PRs. Never merge, unstack, reorder, enable auto-merge or enqueue. "
        "Disabled or confirmed unsupported native linking leaves an explicitly reported ordinary branch "
        "chain. Authentication, network and linking errors are not tool absence or empty membership; "
        "retain the cause, reconcile effects, and continue unrelated authorized work. ")


def api(endpoint, *, data=None):
    argv = ["gh", "api", "--hostname", "github.com", "-H",
            "X-GitHub-Api-Version: 2026-03-10", endpoint]
    if data is not None:
        argv.extend(["--method", "POST", "--input", "-"])
    return json.loads(audit.command(argv, data=plan.encode(data) if data is not None else None))


def positive(value):
    plan.require(type(value) is int and value > 0, "Invalid GitHub PR or stack number")
    return value


def ref(value):
    plan.require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9._/-]+", value),
                 "Unsupported GitHub ref; preserve the chain and inspect its branch names")
    audit.command(["git", "check-ref-format", "--branch", value])
    return value


def pull_number(url, repo):
    match = audit.match_repository_url(url, repo, r"pull/([1-9][0-9]*)")
    plan.require(match is not None, "Every stack PR must belong to the approved repository")
    return int(match[1])


def locks(repo, number):
    owner, name = repo.split("/")
    query = """query($owner:String!, $name:String!, $number:Int!) {
      repository(owner:$owner, name:$name) { pullRequest(number:$number) {
        headRefOid autoMergeRequest { enabledAt } mergeQueueEntry { id }
      } }
    }"""
    result = api("graphql", data={"query": query, "variables": {
        "owner": owner, "name": name, "number": number}})
    plan.require(not result.get("errors"), "Cannot establish stack merge/queue state; retain the API error")
    value = result["data"]["repository"]["pullRequest"]
    plan.require(isinstance(value, dict) and
                 {"headRefOid", "autoMergeRequest", "mergeQueueEntry"} <= value.keys(),
                 "Missing stack merge/queue evidence; inspect before retrying")
    return value


def pull_snapshot(repo, number):
    value = api(f"repos/{repo}/pulls/{positive(number)}")
    head, base = value["head"], value["base"]
    plan.require(value["number"] == number and
                 head["repo"]["id"] == base["repo"]["id"] and
                 base["repo"]["full_name"].lower() == repo.lower(),
                 "Native stacks require same-repository heads; keep the ordinary chain for fork PRs")
    head_ref, base_ref = ref(head["ref"]), ref(base["ref"])
    sha = head["sha"]
    plan.require(isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha),
                 "Invalid GitHub head SHA")
    lock = locks(repo, number)
    plan.require(lock["headRefOid"] == sha, "PR head moved during inspection; re-read before retrying")
    plan.require(lock["autoMergeRequest"] is None and lock["mergeQueueEntry"] is None,
                 "Stack member is merging or queued; do not modify its stack")
    plan.require(value["state"] == "open" or value.get("merged_at"),
                 "Closed-unmerged stack member needs reconciliation before linking")
    if value["state"] == "open":
        live = api(f"repos/{repo}/git/ref/heads/{head_ref}")
        plan.require(live["object"]["sha"] == sha, "Stack head ref changed or is unavailable")
    memberships = api(f"repos/{repo}/stacks?pull_request={number}")
    plan.require(isinstance(memberships, list) and len(memberships) <= 1,
                 "Ambiguous native stack membership; preserve it and reconcile")
    return {"number": number, "head": head_ref, "sha": sha, "base": base_ref,
            "state": value["state"], "merged_at": value.get("merged_at"),
            "draft": value["draft"], "lock": lock,
            "stack": positive(memberships[0]["number"]) if memberships else None}


def snapshot(repo, candidates, ultimate):
    observed = [pull_snapshot(repo, item["number"]) for item in candidates]
    for expected, actual in zip(candidates, observed):
        plan.require(actual["head"] == expected["branch"] and
                     (not expected.get("commit") or actual["sha"] == expected["commit"]),
                     "Stack PR head differs from the approved branch/commit; reconcile before linking")
    plan.require(observed[0]["base"] == ultimate and all(
        upper["base"] == lower["head"] for lower, upper in zip(observed, observed[1:])),
        "PR bases do not form the approved bottom-to-top chain; correct owned bases before linking")
    numbers = {item["stack"] for item in observed if item["stack"] is not None}
    plan.require(len(numbers) <= 1, "Approved PRs already belong to different stacks; do not restructure them")
    detail = api(f"repos/{repo}/stacks/{next(iter(numbers))}") if numbers else None
    if detail:
        plan.require(detail["number"] in numbers, "Stack identity changed")
        members = [positive(item["number"]) for item in detail["pull_requests"]]
        plan.require(len(set(members)) == len(members), "Repeated stack member")
        extra = [pull_snapshot(repo, number) for number in members
                 if number not in {item["number"] for item in observed}]
        plan.require(all(item["stack"] == detail["number"] for item in extra),
                     "Existing stack membership changed during inspection")
    else:
        extra = []
    return {"pulls": observed, "detail": detail, "other_members": extra}


def operation(observation):
    pulls, detail = observation["pulls"], observation["detail"]
    desired = [item["number"] for item in pulls]
    if detail is None:
        plan.require(all(item["state"] == "open" and not item["merged_at"] for item in pulls),
                     "A new stack needs open unmerged PRs")
        return "stacks", desired, desired
    existing = [item["number"] for item in detail["pull_requests"]]
    plan.require(desired[0] in existing, "Cannot insert below an existing stack; preserve its membership")
    start = existing.index(desired[0])
    overlap = min(len(existing) - start, len(desired))
    plan.require(existing[start:start + overlap] == desired[:overlap],
                 "Stack order changed; do not remove, reorder or recreate existing members")
    added = desired[overlap:]
    if added:
        top = next(item for item in [*pulls, *observation["other_members"]]
                   if item["number"] == existing[-1])
        plan.require(top["state"] == "open" and not top["merged_at"],
                     "Existing stack top is no longer open; preserve the stack and replan")
        plan.require(all(item["stack"] is None and item["state"] == "open" and not item["merged_at"]
                         for item in pulls[overlap:]), "Append candidates must be standalone and open")
    return f"stacks/{positive(detail['number'])}/add", added, [*existing, *added]


def link(repo, candidates, ultimate, receipt_path):
    plan.require(2 <= len(candidates) <= 100, "Native linking needs two to one hundred planned PRs")
    plan.require(len({item["number"] for item in candidates}) == len(candidates),
                 "A PR cannot occur twice in a stack")
    ref(ultimate)
    api(f"repos/{repo}")
    api(f"repos/{repo}/stacks?per_page=1")
    before = snapshot(repo, candidates, ultimate)
    endpoint, added, intended = operation(before)
    record = {"repository": repo, "before": before, "intended": intended, "added": added}
    review.atomic_write(receipt_path, plan.encode(record))
    if added:
        plan.require(snapshot(repo, candidates, ultimate) == before,
                     "Stack changed before linking; retain the snapshot and retry fresh inspection")
        result = api(f"repos/{repo}/{endpoint}", data={"pull_requests": added})
        number = positive(result["number"])
        if before["detail"]:
            plan.require(number == before["detail"]["number"], "Append returned a different stack")
    else:
        number = positive(before["detail"]["number"])
    after = api(f"repos/{repo}/stacks/{number}")
    expected_base = before["detail"]["base"]["ref"] if before["detail"] else ultimate
    plan.require(after["number"] == number and after["base"]["ref"] == expected_base and
                 [item["number"] for item in after["pull_requests"]] == intended,
                 "Native stack differs after linking; retain evidence and reconcile, never blindly retry")
    verified = snapshot(repo, candidates, ultimate)
    plan.require(all(item["stack"] == number for item in verified["pulls"]) and
                 verified["other_members"] == before["other_members"] and
                 [item["number"] for item in verified["detail"]["pull_requests"]] == intended and
                 [{k: v for k, v in item.items() if k != "stack"} for item in verified["pulls"]] ==
                 [{k: v for k, v in item.items() if k != "stack"} for item in before["pulls"]],
                 "PR state changed while linking; preserve the stack and reconcile")
    record["after"] = after
    review.atomic_write(receipt_path, plan.encode(record))
    return {"tool": "github-rest", "available": True,
            "evidence": f"Verified native stack {number}, bottom-to-top PRs {intended}; {receipt_path}"}


def execute(state, assignment, settings, url):
    import development_run as run

    plan.require(assignment["role"] in ("draft", "publish", "ready"),
                 "Native stack linking belongs only to the owned publication assignment")
    run.permission(state["manifest"], assignment["role"])
    if FEATURE not in settings.catalog or FEATURE in settings.disabled:
        return {"tool": "branches", "available": False,
                "evidence": "Native stack helper disabled; preserve the ordinary dependent-PR chain"}
    repo = audit.repository(state["manifest"]["repository"]["url"])
    stack = run.pr_stack(state, assignment["pr"])
    plan.require(stack is not None, "This PR has no planned stack predecessor")
    recorded = state["prs"][assignment["pr"]].get("url")
    plan.require(not recorded or pull_number(recorded, repo) == pull_number(url, repo),
                 "Cannot replace the run's recorded PR")
    candidates = []
    for item in stack["prs"]:
        current = item["id"] == assignment["pr"]
        candidates.append({"number": pull_number(url if current else item["url"], repo),
                           "branch": item["branch"],
                           "commit": run.git(Path(assignment["root"]), "rev-parse", "HEAD") if current else
                           state["prs"][item["id"]].get("published", {}).get("commit", item["commit"])})
    directory = review.safe_path(Path(state["store"]), f"operations/{assignment['id']}")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = directory / f"stack-{uuid4().hex}.json"
    return link(repo, candidates, stack["ultimate_target"], path)


def main():
    import development_executor as executor
    import development_run as run

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("store")
    parser.add_argument("--assignment", required=True)
    parser.add_argument("--pull-request", required=True)
    args = parser.parse_args()
    try:
        folder = Path(args.store).resolve()
        with run.locked(folder):
            state = run.load(folder)
            settings = run.feature(Path(state["root"]))
            if (folder / "EXECUTOR.json").exists():
                executor.require_current(folder)
            assignment = state["active"]
            plan.require(state["outcome"] == "running" and assignment and assignment["id"] == args.assignment,
                         "Stack operation no longer owns the active publication assignment")
            run.check_worktree(state, assignment["pr"])
            result = execute(state, assignment, settings, args.pull_request)
        print(json.dumps(result, indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(f"development-stacks: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
