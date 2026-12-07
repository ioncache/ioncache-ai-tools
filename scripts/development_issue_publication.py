#!/usr/bin/env python3
"""Publish run-owned follow-up issues from explicit disclosure and duplicate decisions."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlencode
from uuid import uuid4

import development_audit as audit
import development_followups as followups
import development_lifecycle as lifecycle
import development_manifest as plan
import development_operations as operations
from report_json import read_bytes, strict_loads
import review_ledger as ledger
from review_comments import api, graphql


ERRORS = (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired)
MAX_PAGES = 5
PER_PAGE = 100
CREATE = """mutation($input:CreateIssueInput!) {
  createIssue(input:$input) { issue { number url } }
}"""
TYPE = """mutation($input:UpdateIssueInput!) {
  updateIssue(input:$input) { issue { id } }
}"""
LABEL = """mutation($input:AddLabelsToLabelableInput!) {
  addLabelsToLabelable(input:$input) { clientMutationId }
}"""


def issue_number(repo, url):
    match = audit.match_repository_url(url, repo, r"issues/([1-9][0-9]*)")
    plan.require(match is not None, "Issue URL does not identify the approved repository")
    return int(match[1])


def issue_identity(repo, issue):
    number = issue_number(repo, issue["html_url"])
    plan.require(number == issue["number"] and "pull_request" not in issue and issue["state"] in ("open", "closed"),
                 "Issue observation does not match the approved repository")
    return issue


def read_issue(repo, url):
    number = issue_number(repo, url)
    issue = issue_identity(repo, api(f"repos/{repo}/issues/{number}"))
    plan.require(issue["number"] == number, "Issue read-back returned a different issue")
    return issue


def sorted_issues(issues):
    return [issues[number] for number in sorted(issues)]


def behavior_search(repo, queries):
    plan.strings(queries)
    plan.require(len(queries) <= 5, "Use at most five sanitized search phrases")
    results, ranges = {}, []
    for phrase in queries:
        plan.require(len(phrase) <= 100 and re.fullmatch(r"[A-Za-z0-9 ._/-]+", phrase),
                     "Use plain sanitized phrases without search qualifiers")
        observed, total, complete = set(), None, True
        for page in range(1, MAX_PAGES + 1):
            query = urlencode({"q": f'repo:{repo} is:issue in:title,body "{phrase}"',
                               "per_page": PER_PAGE, "page": page})
            response = api(f"search/issues?{query}")
            count = response["total_count"]
            items = response["items"]
            complete &= (response["incomplete_results"] is False and type(count) is int and count >= 0
                         and (total is None or count == total))
            total = count
            for raw in items:
                issue = issue_identity(repo, raw)
                number = issue["number"]
                item = {key: issue[key] for key in ("number", "html_url", "title", "body", "state", "updated_at")}
                complete &= number not in observed and (number not in results or results[number] == item)
                observed.add(number)
                results[number] = item
            if len(items) < PER_PAGE or len(observed) >= total:
                break
        ranges.append({"phrase": phrase, "total": total, "observed": len(observed),
                       "complete": complete and len(observed) == total})
    return {"queries": queries, "ranges": ranges, "candidates": sorted_issues(results),
            "complete": all(item["complete"] for item in ranges)}


def marked_issues(repo, marker):
    matches, numbers = {}, set()
    for page in range(1, MAX_PAGES + 1):
        query = urlencode({"state": "all", "sort": "created", "direction": "desc",
                           "per_page": PER_PAGE, "page": page})
        items = api(f"repos/{repo}/issues?{query}")
        plan.require(isinstance(items, list), "Existing issue list could not be inspected")
        for issue in items:
            if "pull_request" in issue:
                continue
            issue_identity(repo, issue)
            number = issue["number"]
            plan.require(number not in numbers, "GitHub issue listing changed during marker reconciliation")
            numbers.add(number)
            if marker in (issue["body"] or "").splitlines():
                matches[number] = issue
        if len(items) < PER_PAGE:
            return sorted_issues(matches), True
    if matches:
        return sorted_issues(matches), False
    marker_key = re.fullmatch(r"<!-- ioncache-follow-up:v1 key=([a-f0-9]{64}) -->", marker)
    plan.require(marker_key is not None, "Tracking marker has an unsupported format")
    indexed = behavior_search(repo, [marker_key[1]])
    for issue in indexed["candidates"]:
        if marker in (issue["body"] or "").splitlines():
            matches[issue["number"]] = issue
    return sorted_issues(matches), indexed["complete"]


def context(state, assignment, settings, key):
    import development_run as run

    role = assignment["role"]
    plan.require(role in lifecycle.PUBLISHING_ROLES and not assignment.get("controlled_finish"),
                 "Issue publication needs an active owned publisher assignment")
    plan.require(operations.enabled(settings, followups.RECEIPT_FEATURE),
                 "Follow-up issue helper disabled; use the existing manual role")
    run.permission(state["manifest"], role)
    progress = state["prs"][assignment["pr"]]
    items = followups.presentation(progress, settings)["known_issues"]
    matching = [item for item in items if item["key"] == key]
    plan.require(len(matching) == 1, "Finding is not an unresolved canonical entry for this publisher")
    repo = audit.repository(state["manifest"]["repository"]["url"])
    identity = {"run": state["id"], "approval": state["approval"], "repo": repo, "key": key,
                "marker": matching[0]["tracking_marker"]}
    return identity, matching[0], progress


def safe_disclosure(item):
    return item["sensitive"] is False and item["public"] is not None


def directory(state, identity):
    name = plan.digest(plan.encode([identity["repo"], identity["marker"]]))
    folder = ledger.safe_path(Path(state["store"]), f"operations/follow-up-issues/{name}")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def observe(state, assignment, settings, key, queries):
    identity, item, _ = context(state, assignment, settings, key)
    plan.require(safe_disclosure(item), "Do not send search terms for a withheld finding to GitHub")
    evidence = behavior_search(identity["repo"], queries)
    record = {**identity, "assignment": assignment["id"], "search": evidence}
    path = directory(state, identity) / f"search-{uuid4().hex}.json"
    ledger.atomic_write(path, plan.encode(record))
    return {**record, "receipt": str(path)}


def approve_search(path, folder, identity, assignment, exclusions):
    plan.text(path)
    document = Path(path)
    plan.require(document.is_absolute() and document.parent == folder and
                 re.fullmatch(r"search-[a-f0-9]{32}\.json", document.name),
                 "Use a retained search receipt for this finding")
    record = strict_loads(read_bytes(document))
    plan.require(all(record[key] == value for key, value in identity.items()) and
                 record["assignment"] == assignment and record["search"]["complete"],
                 "Search evidence is stale or incomplete; refine the search without assuming absence")
    saved = record["search"]
    needed = {str(item["number"]) for item in saved["candidates"]}
    plan.require(isinstance(exclusions, dict) and exclusions.keys() == needed and
                 all(isinstance(reason, str) and reason.strip() for reason in exclusions.values()),
                 "Supply an explicit reason for rejecting each plausible existing issue")
    plan.require(behavior_search(identity["repo"], saved["queries"]) == saved,
                 "Duplicate-search evidence changed; obtain a fresh selection")


def classify(repo, number, kind):
    if kind != "defect":
        return []
    issue = read_issue(repo, f"https://github.com/{repo}/issues/{number}")
    if issue["state"] != "open":
        return ["Issue was no longer open before classification."]
    notes = []
    for field, endpoint, apply in (
        ("type", "issue-types", TYPE), ("label", "labels", LABEL)
    ):
        try:
            entries = bug_classification(repo, endpoint, field)
            if len(entries) != 1:
                notes.append(f"Existing bug {field} not uniquely available.")
                continue
            entry = entries[0]
            issue = read_issue(repo, issue["html_url"])
            if issue["state"] != "open":
                notes.append(f"Bug {field} skipped because the issue closed before classification.")
                continue
            if field == "type":
                if issue.get("type") is not None:
                    if issue["type"].get("node_id") != entry["node_id"]:
                        notes.append("Preserved the existing issue type instead of replacing it with Bug.")
                    continue
                values = {"id": issue["node_id"], "issueTypeId": entry["node_id"]}
            else:
                values = {"labelableId": issue["node_id"], "labelIds": [entry["node_id"]]}
            graphql(apply, {"input": values})
            actual = read_issue(repo, issue["html_url"])
            confirmed = ((actual.get("type") or {}).get("node_id") == entry["node_id"] if field == "type"
                         else any(item.get("node_id") == entry["node_id"] for item in actual["labels"]))
            if not confirmed:
                notes.append(f"Bug {field} read-back was unavailable.")
        except ERRORS as error:
            notes.append(f"Bug {field} not verified: {str(error)[:400]}")
    return notes


def bug_classification(repo, endpoint, field):
    entries = []
    for page in range(1, MAX_PAGES + 1):
        items = api(f"repos/{repo}/{endpoint}?per_page={PER_PAGE}&page={page}")
        plan.require(isinstance(items, list), f"Bug {field} metadata is unavailable")
        entries.extend(item for item in items if item["name"].casefold() == "bug"
                       and (field != "type" or item.get("is_enabled") is True))
        if len(items) < PER_PAGE:
            return entries
    raise ValueError(f"Bug {field} listing reached its bound")


def result(status, reason, url=None):
    return {"status": status, "url": url, "reason": reason}


def publication_body(state, assignment, progress, draft, repo, marker):
    plan.fields(draft, "title body kind discovery_pr")
    for name in ("title", "body", "discovery_pr"):
        plan.text(draft[name])
    plan.require(len(draft["title"]) <= 256 and len(draft["body"]) <= 60000
                 and "<!-- ioncache-follow-up:" not in draft["body"],
                 "Supply bounded sanitized content without embedded tracking markers")
    plan.require(draft["kind"] in ("defect", "investigation"), "Unrecognized issue classification")
    commit = (progress["published"]["commit"] if assignment["role"] == "draft-status"
              else assignment["before"]["head"])
    pull = audit.checked_pull(state, {**assignment, "pr_url": draft["discovery_pr"]}, {"code_commit": commit})
    planned = plan.indexed(state["manifest"]["prs"])[assignment["pr"]]
    plan.require(pull["base"]["ref"] == planned["target"], "Discovery PR does not target the approved base")
    target = pull["html_url"]
    plan.require(audit.match_repository_url(target, repo, r"pull/[1-9][0-9]*"), "Discovery PR is outside the repository")
    return draft["body"] + f"\n\nDiscovered while reviewing {target}.\n\n{marker}\n"


def confirm_created(intent, actual):
    plan.require(actual["title"] == intent["title"] and actual["body"] == intent["body"],
                 f"Created issue read-back differs from the approved text; inspect {actual['html_url']} "
                 "without creating again")
    return actual


def read_retained_issue(repo, intent):
    actual = read_issue(repo, intent["url"])
    if "classification" not in intent:
        return confirm_created(intent, actual)
    plan.require("verified_node" not in intent or actual["node_id"] == intent["verified_node"],
                 "Previously verified issue identity changed; inspect it without creating again")
    plan.require(intent["marker"] in (actual["body"] or "").splitlines(),
                 "Previously verified issue no longer carries the exact tracking marker; inspect it without creating again")
    return actual


def journal_create(folder, identity, request, state, assignment, progress, item, payload):
    repo, marker = identity["repo"], identity["marker"]
    path = folder / "intent.json"
    existing = strict_loads(read_bytes(path)) if path.exists() else None
    if existing is not None:
        plan.require(all(existing[key] == identity[key] for key in identity),
                     "An earlier creation has a different retained intent; reconcile the existing effect")
        if existing.get("url"):
            actual = read_retained_issue(repo, existing)
            return existing if existing["request"] == request else None, actual
    matches, complete = marked_issues(repo, marker)
    plan.require(len(matches) <= 1, "Multiple issues carry the exact tracking marker; inspect them without creating")
    if existing is not None:
        plan.require(bool(matches), "Earlier create response is unresolved; wait for marker visibility and do not create again")
        actual = confirm_created(existing, read_issue(repo, matches[0]["html_url"]))
        existing["url"] = actual["html_url"]
        ledger.atomic_write(path, plan.encode(existing))
        return existing if existing["request"] == request else None, actual
    if matches:
        actual = read_issue(repo, matches[0]["html_url"])
        plan.require(marker in (actual["body"] or "").splitlines(),
                     "Tracking marker changed during read-back; inspect the existing issue before continuing")
        return None, actual
    plan.require(complete, "Tracking-marker lookup was incomplete; absence is not established")
    approve_search(payload["search"], folder, identity, assignment["id"], payload["exclusions"])
    draft = payload["draft"]
    body = publication_body(state, assignment, progress, draft, repo, marker)
    plan.require(draft["kind"] != "defect" or item["validation"] == "valid",
                 "An uncertain finding may only be an investigation")
    repository = api(f"repos/{repo}")
    plan.require(repository["full_name"].casefold() == repo.casefold(), "GitHub repository identity changed")
    intent = {**identity, "request": request, "assignment": assignment["id"], "title": draft["title"],
              "body": body, "kind": draft["kind"]}
    ledger.atomic_write(path, plan.encode(intent))
    try:
        issued = graphql(CREATE, {"input": {"repositoryId": repository["node_id"], "title": intent["title"],
                                            "body": body}})["createIssue"]["issue"]
        intent["url"] = issued["url"]
        issue_number(repo, intent["url"])
        ledger.atomic_write(path, plan.encode(intent))
        actual = read_issue(repo, issued["url"])
        plan.require(actual["number"] == issued["number"], "Create response and issue read-back disagree")
        confirm_created(intent, actual)
    except ERRORS:
        matches, _ = marked_issues(repo, marker)
        plan.require(len(matches) == 1, "Issue creation outcome is unresolved; reconcile the marker, never create again")
        actual = confirm_created(intent, read_issue(repo, matches[0]["html_url"]))
        intent["url"] = actual["html_url"]
        ledger.atomic_write(path, plan.encode(intent))
    return intent, actual


def apply(state, assignment, settings, key, payload):
    identity, item, progress = context(state, assignment, settings, key)
    folder = directory(state, identity)
    repo = identity["repo"]
    plan.fields(payload, "decision reason url draft search exclusions")
    reason = plan.text(payload["reason"])
    old = progress.get("follow_up_issues", {}).get(key)
    choice = payload["decision"]
    try:
        receipt = decide(state, assignment, settings, identity, item, progress, folder, payload)
    except ERRORS as error:
        receipt = result("not_filed", str(error)[:2000])
    if old and old.get("url") and not receipt["url"]:
        receipt = {**old, "reason": receipt["reason"] + " Earlier verified link retained."}
    path = folder / f"result-{assignment['id']}-{uuid4().hex}.json"
    ledger.atomic_write(path, plan.encode({**identity, "assignment": assignment["id"], "decision": choice,
                                           "decision_reason": reason, "result": receipt}))
    return {"follow_up_issues": {key: receipt}, "receipt": str(path)}


def decide(state, assignment, settings, identity, item, progress, folder, payload):
    choice, repo, key = payload["decision"], identity["repo"], identity["key"]
    old = progress.get("follow_up_issues", {}).get(key, {})
    if choice in ("withheld", "not_filed"):
        return result(choice, payload["reason"])
    if not safe_disclosure(item):
        return result("withheld", "Safe public disclosure was not established.")
    if old.get("url"):
        actual = read_issue(repo, old["url"])
        return result("reused", "Re-observed the earlier verified issue; no replacement was created.", actual["html_url"])
    if choice == "reuse":
        actual = read_issue(repo, payload["url"])
        return result("reused", payload["reason"], actual["html_url"])
    plan.require(choice == "create", "Choose reuse, create, not_filed or withheld")
    plan.require(followups.policy(state["manifest"], settings)["enabled"],
                 "Follow-up creation is not approved or is disabled; no issue was created")
    request = plan.digest(plan.encode(payload))
    intent, actual = journal_create(folder, identity, request, state, assignment, progress, item, payload)
    if intent is None or intent["assignment"] != assignment["id"]:
        return result("reused", "Re-observed the exact tracking marker; no replacement was created.", actual["html_url"])
    path = folder / "intent.json"
    if "classification" not in intent:
        intent["verified_node"] = plan.text(actual["node_id"])
        intent["classification"] = ["Classification response not yet verified."]
        ledger.atomic_write(path, plan.encode(intent))
        try:
            intent["classification"] = classify(repo, actual["number"], intent["kind"])
        except ERRORS as error:
            intent["classification"] = [f"Classification unavailable: {str(error)[:400]}"]
        ledger.atomic_write(path, plan.encode(intent))
    reason = "Observed the created issue with the exact approved text and tracking marker."
    return result("created", " ".join([reason, *intent["classification"]]), actual["html_url"])


def main():
    import development_executor as executor
    import development_run as run

    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("mode", choices=("search", "apply"))
    parser.add_argument("store", type=Path)
    parser.add_argument("--assignment", required=True)
    parser.add_argument("--key", required=True)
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
            plan.require(state["outcome"] == "running" and assignment and assignment["id"] == args.assignment,
                         "No matching active publisher assignment")
            payload = strict_loads(read_bytes(args.input))
            operation = observe if args.mode == "search" else apply
            output = operation(state, assignment, settings, args.key, payload)
        print(json.dumps(output, indent=2))
        return 0
    except ERRORS as error:
        print(f"development-issue-publication: {error}. Record not_filed and continue authorized PR work.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
