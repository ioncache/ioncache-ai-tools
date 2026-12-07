#!/usr/bin/env python3
"""Publish only the active development assignment's owned GitHub PR."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import quote, urlencode

import development_audit as audit
import development_jobs as jobs
import development_lifecycle as lifecycle
import development_manifest as plan
import development_operations as operations
import development_stacks as stacks
import pr_description as description
import review_ledger as ledger
from report_json import strict_loads
from review_comments import graphql


FEATURE = operations.OWNED_PUBLICATION_FEATURE
READY = """mutation($id:ID!) {
  markPullRequestReadyForReview(input:{pullRequestId:$id}) { pullRequest { id isDraft } }
}"""
CHECK_TARGET = """query($id:ID!) {
  node(id:$id) { ... on PullRequest {
    headRefOid baseRefOid
    potentialMergeCommit { oid parents(first:2) { nodes { oid } } }
  } }
}"""
CHECK_POLICY = """query($owner:String!, $repo:String!, $ref:String!) {
  repository(owner:$owner, name:$repo) {
    ref(qualifiedName:$ref) { branchProtectionRule {
      requiresStatusChecks requiredStatusChecks { context app { databaseId } }
    } }
  }
}"""
LIVE_CHECKS = """query($owner:String!, $repo:String!, $oid:GitObjectID!, $number:Int!, $cursor:String) {
  repository(owner:$owner, name:$repo) {
    object(oid:$oid) { ... on Commit { oid statusCheckRollup {
      contexts(first:100, after:$cursor) {
        pageInfo { hasNextPage endCursor }
        nodes {
          __typename
          ... on CheckRun {
            name status conclusion databaseId isRequired(pullRequestNumber:$number)
            checkSuite { app { databaseId slug } workflowRun { event } }
          }
          ... on StatusContext { context state isRequired(pullRequestNumber:$number) }
        }
      }
    } } }
  }
}"""
ERRORS = (OSError, ValueError, subprocess.TimeoutExpired)
RULESET_ACTIONS_EVENTS = frozenset({"push", "pull_request", "pull_request_review", "pull_request_target",
                                    "deployment", "deployment_status", "merge_group"})


def store(path, journal):
    ledger.atomic_write(path, plan.encode(journal))


def remote_branch(root, remote, branch):
    ref = f"refs/heads/{branch}"
    rows = operations.git_operation(root, "ls-remote", remote, ref).splitlines()
    if not rows:
        return None
    plan.require(len(rows) == 1 and len(rows[0].split()) == 2 and rows[0].split()[1] == ref
                 and re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", rows[0].split()[0]),
                 "Owned remote branch response is ambiguous")
    return rows[0].split()[0]


def pull_identity(pull, repo, pr):
    owner = repo.casefold()
    plan.require(pull["state"] == "open" and not pull.get("merged") and type(pull["draft"]) is bool and
                 pull["head"]["ref"] == pr["branch"] and pull["base"]["ref"] == pr["target"] and
                 (pull["head"]["repo"] or {}).get("full_name", "").casefold() == owner and
                 (pull["base"]["repo"] or {}).get("full_name", "").casefold() == owner and
                 type(pull["number"]) is int and pull["number"] > 0 and
                 audit.match_repository_url(pull["html_url"], repo, f"pull/{pull['number']}"),
                 "Owned PR identity or base changed; preserve the existing PR and reconcile")
    return pull


def locate(repo, pr, url):
    if url:
        coords, number = description.coordinates(url)
        plan.require(coords.casefold() == repo.casefold(), "Retained PR belongs to another repository")
        return pull_identity(audit.api(f"repos/{repo}/pulls/{number}"), repo, pr)
    owner = repo.split("/", 1)[0]
    query = urlencode({"head": f"{owner}:{pr['branch']}", "state": "all", "per_page": 100})
    matches = audit.api(f"repos/{repo}/pulls?{query}")
    plan.require(isinstance(matches, list) and len(matches) <= 1,
                 "Multiple historical PRs use the owned branch; recover the exact existing PR URL")
    if not matches:
        return None
    return pull_identity(matches[0], repo, pr)


def ready_evidence(state, assignment, settings, commit):
    import development_run as run

    pr_id = assignment["pr"]
    progress = state["prs"][pr_id]
    plan.require((progress.get("published") or {}).get("commit") == commit and
                 (progress.get("accepted") or {}).get("head") == commit,
                 "Readiness needs the exact accepted and published commit")
    run.require_ready_evidence(state, pr_id, commit)
    verify = {**assignment, "role": "verify"}
    jobs.verification(progress["delivery_verification"].get("checks"),
                      lifecycle.verification_requirements(state, verify),
                      snapshot=plan.digest(plan.encode(assignment["before"])))
    run.require_final_audit(state, pr_id, commit, settings)
    if run.audit_enabled(state, settings):
        confirm_audit(state, assignment, progress["audits"][-1])


def confirm_audit(state, assignment, receipt):
    original = [item for item in state["history"] if item["role"] == "audit-final"
                and item["pr"] == assignment["pr"] and item["before"]["head"] == receipt["code_commit"]
                and item.get("outcome") == "complete"]
    plan.require(bool(original), "No completed audit assignment owns this receipt")
    audit_assignment = original[-1]
    folder = audit.directory(state, audit_assignment)
    recorded = strict_loads(jobs.read_bytes(ledger.safe_path(folder, "receipt.json")))
    plan.require(recorded == receipt == audit_assignment.get("report", {}).get("data"),
                 "Final audit receipt differs from the collected publication")
    files = {name: jobs.read_bytes(ledger.safe_path(folder, name)) for name in audit.FILES}
    plan.require(audit.bundle_identity(files) == receipt["bundle"], "Reviewed audit export bytes changed")
    bundle = strict_loads(files["audit.json"])
    plan.require(bundle["schema"] == 2 and bundle["run"] == state["id"] and bundle["stage"] == "audit-final"
                 and bundle["code_commit"] == receipt["code_commit"],
                 "Final audit does not identify the accepted revision")
    pull = audit.checked_pull(state, audit_assignment, bundle)
    metadata = bundle["publication"]
    links = audit.publication_links(state, audit_assignment, metadata["title"])
    plan.require(all(receipt[key] == value for key, value in links.items() if key != "page"),
                 "Final audit links differ from the collected publication")
    publication = links | metadata
    body = pull.get("body") or ""
    plan.require(audit.pr_body(body, publication) == body,
                 "Final audit links are stale; repair the existing audit before marking ready")
    remote = state["manifest"]["repository"]["url"].removesuffix(".git") + ".wiki.git"
    with tempfile.TemporaryDirectory(prefix="ready-audit-", dir=state["store"]) as temp:
        root = Path(temp)
        audit.command(["git", "init", "-q"], cwd=root)
        audit.configure_wiki_credentials(root)
        audit.wiki_head(root, remote)
        audit.command(["git", "merge-base", "--is-ancestor", receipt["wiki_commit"], "FETCH_HEAD"], cwd=root)
        expected = audit.wiki_files(root, publication, files)
        audit.confirm_publication(root, publication, expected)


def context(state, assignment, settings, payload):
    import development_run as run

    role = assignment["role"]
    plan.require(role in lifecycle.PUBLISHING_ROLES and lifecycle.enabled(state) and
                 not assignment.get("controlled_finish"),
                 "This operation requires an ordinary lifecycle-2 publication assignment")
    plan.require(operations.enabled(settings, FEATURE), "Owned publication helper disabled; use the existing worker path")
    run.permission(state["manifest"], role)
    root = run.check_worktree(state, assignment["pr"])
    run.require_assignment_evidence(state, assignment)
    run.unchanged(assignment["before"], run.capture(root))
    progress = state["prs"][assignment["pr"]]
    planned = plan.indexed(state["manifest"]["prs"])[assignment["pr"]]
    repo = audit.repository(state["manifest"]["repository"]["url"])
    remote = operations.refresh_remote(root, state["manifest"]["repository"])
    default = audit.api(f"repos/{repo}")["default_branch"]
    plan.require(planned["branch"] != default and planned["branch"] != planned["target"],
                 "Owned publication cannot change the default branch or its base")
    expected = progress["published"]["commit"] if role == "draft-status" else assignment["before"]["head"]
    plan.require(payload["commit"] == expected == (progress["commit"] if role != "draft-status" else expected),
                 "Request does not identify the exact commit reserved for publication")
    stack = run.pr_stack(state, assignment["pr"])
    base = remote_branch(root, remote, planned["target"])
    plan.require(base is not None, "The approved PR base is missing from the remote")
    if stack:
        plan.require(base == stack["base_commit"],
                     "Predecessor remote head moved; reconcile this owned child without rewriting here")
        if role != "draft-status":
            run.require_stack_target(state, planned, stack["base_commit"])
    if role == "ready":
        ready_evidence(state, assignment, settings, expected)
    return root, repo, remote, planned, progress, stack


def push_owned(root, remote, branch, commit, previous, path, journal):
    remote_tip = remote_branch(root, remote, branch)
    if remote_tip != commit:
        plan.require(remote_tip == previous, "Owned remote head changed; preserve both revisions and reconcile")
        if remote_tip:
            operations.git_operation(root, "merge-base", "--is-ancestor", remote_tip, commit)
        journal["stage"] = "push"
        store(path, journal)
        try:
            operations.git_operation(root, "push", "--porcelain", "--no-follow-tags", "--no-mirror", remote,
                                     f"{commit}:refs/heads/{branch}")
        except ERRORS:
            if remote_branch(root, remote, branch) != commit:
                raise
    plan.require(remote_branch(root, remote, branch) == commit, "Remote push could not be verified; inspect before retrying")
    journal["remote_commit"] = commit
    store(path, journal)


def create_draft(repo, planned, approval, commit, path, journal):
    plan.fields(approval, "title body")
    plan.text(approval["title"])
    plan.text(approval["body"])
    journal["stage"] = "create"
    store(path, journal)
    try:
        audit.api(f"repos/{repo}/pulls", data={**approval, "head": planned["branch"],
                                             "base": planned["target"], "draft": True})
    except ERRORS:
        pull = locate(repo, planned, None)
        if pull is None:
            raise
    pull = locate(repo, planned, None)
    plan.require(pull is not None and pull["draft"] and pull["head"]["sha"] == commit,
                 "Draft creation is not yet verifiable; recheck the same owned branch before retry")
    return pull


def edit_description(url, edit, path, journal, guard):
    plan.fields(edit, "observed edits title owned_known")
    if journal.get("description"):
        current = description.observe(url)
        expected = journal["description"]
        if all(current[field] == value for field, value in expected["desired"].items()):
            return
        plan.require(not expected["complete"] and current == expected["before"],
                     "Description changed after attempted publication; inspect current content and history")

    def remember(live, patch):
        desired = {field: patch.get(field, live[field]) for field in ("id", "body", "title")}
        journal["description"] = {"before": live, "desired": desired, "complete": False}
        journal["stage"] = "edit"
        store(path, journal)

    guard()
    applied = description.apply(url, edit["observed"], edit["edits"], edit["title"], execute=True,
                                owned_known=edit["owned_known"], before_write=remember)
    journal["description"] = {"desired": {field: applied["observed"][field] for field in ("id", "body", "title")},
                              "complete": True}
    store(path, journal)


def mark_ready(repo, planned, pull, path, journal, *, ultimate_target=None):
    if pull["draft"]:
        require_live_checks(repo, pull, ultimate_target)
        current = locate(repo, planned, pull["html_url"])
        plan.require(current["draft"] and current["head"]["sha"] == pull["head"]["sha"]
                     and current["base"]["sha"] == pull["base"]["sha"],
                     "PR head, base or draft state changed during current required-check inspection")
        journal["stage"] = "ready"
        store(path, journal)
        try:
            graphql(READY, {"id": pull["node_id"]})
        except ERRORS:
            if locate(repo, planned, pull["html_url"])["draft"]:
                raise
    result = locate(repo, planned, pull["html_url"])
    plan.require(not result["draft"], "Readiness change is not yet verified; re-observe this PR")
    return result


def configured_checks(repo, branch):
    owner, name = repo.split("/")
    ref = graphql(CHECK_POLICY, {"owner": owner, "repo": name, "ref": f"refs/heads/{branch}"})["repository"]["ref"]
    plan.require(isinstance(ref, dict), "Required-check policy branch was unavailable")
    classic = ref["branchProtectionRule"]
    required = set()
    if classic and classic["requiresStatusChecks"]:
        required.update((row["context"], (row["app"] or {}).get("databaseId"))
                        for row in classic["requiredStatusChecks"])
        plan.require(bool(required), "Classic required-check configuration was unavailable")
    ruleset = set()
    for page in range(1, 11):
        rules = audit.api(f"repos/{repo}/rules/branches/{quote(branch, safe='')}?per_page=100&page={page}")
        plan.require(isinstance(rules, list), "Required-check rulesets were unavailable")
        for rule in rules:
            if rule["type"] == "required_status_checks":
                for row in rule["parameters"]["required_status_checks"]:
                    ruleset.add((row["context"], row.get("integration_id") or None))
        if len(rules) < 100:
            return required, ruleset
    raise ValueError("Required-check ruleset inspection reached its bound")


def commit_checks(repo, oid, number):
    cursor, seen = None, set()
    owner, name = repo.split("/")
    records, eligible = {}, {}
    for _ in range(10):
        remote = graphql(LIVE_CHECKS, {"owner": owner, "repo": name, "oid": oid, "number": number, "cursor": cursor})
        commit = remote["repository"]["object"]
        plan.require(isinstance(commit, dict) and commit["oid"] == oid, "Required-check commit was unavailable")
        rollup = commit["statusCheckRollup"]
        if rollup is None and cursor is None:
            return records, eligible
        page = rollup["contexts"]
        for check in page["nodes"]:
            plan.require(type(check.get("isRequired")) is bool, "Required-check status was unavailable")
            if check["__typename"] == "CheckRun":
                passed = check["status"] == "COMPLETED" and check["conclusion"] in ("SUCCESS", "NEUTRAL", "SKIPPED")
                suite = check["checkSuite"] or {}
                app = suite.get("app") or {}
                event = (suite.get("workflowRun") or {}).get("event")
                ruleset_eligible = app.get("slug") != "github-actions" or event in RULESET_ACTIONS_EVENTS
                key, order = (check["name"], app.get("databaseId"), "run"), check["databaseId"]
                plan.require(type(order) is int, "Check run identity was unavailable")
            else:
                plan.require(check["__typename"] == "StatusContext", "Required-check type was unavailable")
                key, order, passed = (check["context"], None, "status"), 0, check["state"] == "SUCCESS"
                ruleset_eligible = True
            record = (order, passed, check["isRequired"])
            if key not in records or order > records[key][0]:
                records[key] = record
            if ruleset_eligible and (key not in eligible or order > eligible[key][0]):
                eligible[key] = record
        if page["pageInfo"]["hasNextPage"] is False:
            return records, eligible
        cursor = page["pageInfo"]["endCursor"]
        plan.require(isinstance(cursor, str) and cursor and cursor not in seen,
                     "Current required-check pages could not be verified")
        seen.add(cursor)
    raise ValueError("Current required-check inspection reached its bound; verify GitHub checks before retrying")


def require_live_checks(repo, pull, ultimate_target):
    remote = graphql(CHECK_TARGET, {"id": pull["node_id"]})["node"]
    head, base = pull["head"]["sha"], pull["base"]["sha"]
    plan.require(remote["headRefOid"] == head and remote["baseRefOid"] == base,
                 "PR head or base changed during current required-check inspection")
    branches = {pull["base"]["ref"], ultimate_target} - {None}
    classic, ruleset = set(), set()
    for branch in sorted(branches):
        branch_classic, branch_ruleset = configured_checks(repo, branch)
        classic.update(branch_classic)
        ruleset.update(branch_ruleset)
    head_checks, eligible_head = commit_checks(repo, head, pull["number"])
    merge = remote["potentialMergeCommit"]
    merge_checks, eligible_merge = {}, {}
    if merge:
        plan.require([row["oid"] for row in merge["parents"]["nodes"]] == [base, head],
                     "Test merge commit does not match the current PR base and head")
        merge_checks, eligible_merge = commit_checks(repo, merge["oid"], pull["number"])
    configured_names = {name for name, _ in classic | ruleset}
    classic.update((name, None) for checks in (head_checks, merge_checks)
                   for (name, _, _), (_, _, needed) in checks.items()
                   if needed and name not in configured_names)
    require_check_results(classic, merge_checks or head_checks)
    require_check_results(ruleset, eligible_merge or eligible_head)


def require_check_results(required, reports):
    for name, app in sorted(required, key=lambda item: (item[0], item[1] or 0)):
        current = [passed for (context, source, kind), (_, passed, _) in reports.items()
                   if context == name and (app is None or app == source or kind == "status")]
        source_present = app is None or (name, app, "run") in reports
        plan.require(source_present and current and all(current),
                     f"Current required GitHub check {name!r} is missing, pending or did not pass")


def execute(state, assignment, settings, payload):
    plan.fields(payload, "commit create edit")
    role = assignment["role"]
    plan.require(payload["create"] is None or role == "draft", "Only the draft role may create a pull request")
    if payload["edit"] is not None:
        plan.require(payload["create"] is None, "Use either reviewed new-draft content or an existing PR observation")
        plan.fields(payload["edit"], "observed edits title owned_known")
        plan.require(role not in ("ready", "draft-status") or payload["edit"]["title"] is None,
                     "This role can update description text only")
        plan.require(operations.enabled(settings, description.FEATURE),
                     "Scoped description helper disabled; use the approved manual publication workflow")
    root, repo, remote, planned, progress, stack = context(state, assignment, settings, payload)
    identity = {"approval": state["approval"], "assignment": assignment["id"], "request": plan.digest(plan.encode(payload))}
    folder = ledger.safe_path(Path(state["store"]), f"operations/{assignment['id']}")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = ledger.safe_path(folder, "publication.json")
    journal = strict_loads(jobs.read_bytes(path)) if path.exists() else {**identity, "stage": "reserved"}
    plan.require(all(journal[key] == value for key, value in identity.items()),
                 "Publication request differs from the journal; reconcile the original operation first")
    commit = payload["commit"]
    pull = locate(repo, planned, journal.get("url") or progress.get("url"))
    if pull is None:
        plan.require(role == "draft" and payload["create"] is not None, "Existing owned PR not found; do not replace it")
        plan.fields(payload["create"], "title body")
        plan.text(payload["create"]["title"])
        plan.text(payload["create"]["body"])
    else:
        expected = "ready" if role == "ready" and journal["stage"] in ("ready", "complete") else "draft"
        plan.require(pull["draft"] or expected == "ready", "Existing PR is not the required draft")
        previous = progress.get("published") or {}
        plan.require(pull["head"]["sha"] in (commit, previous.get("commit")),
                     "PR head changed; preserve the existing draft and reconcile")
        journal["url"] = pull["html_url"]
        store(path, journal)
        if payload["edit"] is not None and "description" not in journal:
            edit = payload["edit"]
            description.apply(pull["html_url"], edit["observed"], edit["edits"], edit["title"],
                              owned_known=edit["owned_known"])
    if role in ("draft", "publish"):
        previous = (progress.get("published") or {}).get("commit")
        push_owned(root, remote, planned["branch"], commit, previous, path, journal)
    else:
        plan.require(remote_branch(root, remote, planned["branch"]) == commit,
                     "Current remote head does not match the assigned published commit")
    if pull is None:
        pull = create_draft(repo, planned, payload["create"], commit, path, journal)
    else:
        pull = locate(repo, planned, pull["html_url"])
    plan.require(pull["head"]["sha"] == commit, "PR head does not yet match the observed branch")
    url = journal["url"] = pull["html_url"]
    store(path, journal)

    def check_live():
        base = remote_branch(root, remote, planned["target"])
        plan.require(base is not None and (not stack or base == stack["base_commit"]),
                     "Planned comparison branch moved or disappeared")
        plan.require(remote_branch(root, remote, planned["branch"]) == commit, "Owned remote head moved")
        live = locate(repo, planned, url)
        plan.require(live["head"]["sha"] == commit, "Owned PR head moved")
        plan.require(live["draft"] or role == "ready" and journal["stage"] in ("ready", "complete"),
                     "Owned PR draft state changed")
        return live

    if payload["edit"] is not None:
        edit_description(url, payload["edit"], path, journal, check_live)
    if stack and role != "draft-status" and "stack" not in journal:
        check_live()
        journal["stack"] = stacks.execute(state, assignment, settings, url)
        store(path, journal)
    if role == "ready":
        if payload["edit"] is not None or stack:
            ready_evidence(state, assignment, settings, commit)
        mark_ready(repo, planned, check_live(), path, journal, ultimate_target=stack["ultimate_target"] if stack else None)
    check_live()
    data = {"commit": commit, "url": url, "state": "ready" if role == "ready" else "draft",
            "evidence": "Observed the approved Git remote branch and GitHub pull request after publication."}
    observation = operations.observe_publication(state, assignment, data)
    if stack and role != "draft-status":
        data.update(base_branch=planned["target"], base_commit=stack["base_commit"],
                    stack=journal["stack"])
    journal.update(stage="complete", data=data, observation=observation)
    store(path, journal)
    return {"outcome": "complete", "receipt": str(path), "data": data, "observation": observation}


def main():
    import development_executor as executor
    import development_run as run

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
            plan.require(state["outcome"] == "running" and assignment is not None and
                         assignment["id"] == args.assignment, "Publication no longer owns the active assignment")
            result = execute(state, assignment, settings, strict_loads(jobs.read_bytes(args.input)))
        print(json.dumps(result, indent=2))
        return 0
    except (*ERRORS, KeyError, TypeError) as error:
        print(f"development-publication: {error}. Inspect the retained operation and reuse the exact request.", file=sys.stderr)
        if re.fullmatch(r"A[0-9]+", args.assignment):
            print(f"Private receipt: {args.store / 'operations' / args.assignment / 'publication.json'} (if started)",
                  file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
