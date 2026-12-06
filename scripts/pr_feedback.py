#!/usr/bin/env python3
"""Collect GitHub PR feedback and render a triage of the same observed inputs."""

import argparse
from datetime import datetime, timezone
import hashlib
import html
import json
from pathlib import Path
import re
import subprocess
import sys
import unicodedata

from review_comments import command, encode, graphql, parse_pr_url, require

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks" / "scripts"))
import plugin_config


FEATURE = "review-pr-feedback"
PAGE = "totalCount pageInfo { hasNextPage endCursor }"
PR = "id url headRefOid baseRefOid reviewDecision state updatedAt"
PR_CONTEXT = "title body lastEditedAt baseRefName headRefName isDraft"
THREAD = "id isResolved isOutdated path line startLine originalLine originalStartLine diffSide startDiffSide"
TEXT = "id author { login __typename } body url createdAt updatedAt"
FIELDS = {
    "reviewThreads": THREAD,
    "reviews": TEXT + " state submittedAt commit { oid }",
    "comments": TEXT,
}
THREAD_COMMENT = (TEXT + " path line startLine originalLine originalStartLine diffHunk "
                  "state commit { oid } originalCommit { oid } replyTo { id }")
PR_QUERY = "query($owner:String!, $repo:String!, $number:Int!) { %s }"
PAGE_QUERY = "query($owner:String!, $repo:String!, $number:Int!, $after:String) { %s }"
THREAD_QUERY = f"""
query($id:ID!, $after:String) {{
  node(id:$id) {{
    ... on PullRequestReviewThread {{
      {THREAD}
      pullRequest {{ {PR} }}
      comments(first:50, after:$after) {{ {PAGE} nodes {{ {THREAD_COMMENT} }} }}
    }}
  }}
}}"""
ACTIONS = ("Fix", "Decide", "Investigate", "No fix", "Resolve", "Await reviewer")
VALIDITY = ("Yes", "Partially", "No", "Unverified")
FAILURE = (
    "Failed to verify unresolved PR comments because review thread data with "
    "isResolved status is not available in this session."
)
EVIDENCE_FIELDS = ("schema", "pr", "threads", "reviews", "conversation")


def pr_shape(fields):
    return ("repository(owner:$owner, name:$repo) { "
            "pullRequest(number:$number) { " + fields + " } }")


def target(url):
    if url is None:
        url = json.loads(command(["gh", "pr", "view", "--json", "url"]))["url"]
    parsed = parse_pr_url(url)
    require(parsed is not None, "Use a github.com pull request URL or the active PR of this branch")
    repository, number = parsed
    owner, repo = repository.split("/")
    return {"owner": owner, "repo": repo, "number": number}


def pull(data):
    result = (data["repository"] or {}).get("pullRequest")
    require(isinstance(result, dict), "GitHub did not return the requested pull request")
    return result


def pr_identity(pr, variables):
    identity = {field: pr[field] for field in PR.split()}
    expected = f"{variables['owner']}/{variables['repo']}".lower(), variables["number"]
    parsed = parse_pr_url(identity["url"])
    require(parsed is not None and (parsed[0].lower(), parsed[1]) == expected,
            "Returned PR does not match the requested destination")
    for key in ("headRefOid", "baseRefOid"):
        require(isinstance(identity[key], str) and re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", identity[key]),
                "GitHub did not return a full PR head and base identity")
    for key in ("id", "state", "updatedAt"):
        require(isinstance(identity[key], str) and identity[key], f"Missing PR {key}")
    return identity


def pr_context(pr):
    fields = PR_CONTEXT.split()
    require(isinstance(pr, dict) and all(key in pr for key in fields)
            and all(isinstance(pr[key], str) and pr[key] for key in ("title", "baseRefName", "headRefName"))
            and isinstance(pr["body"], str)
            and (pr["lastEditedAt"] is None or isinstance(pr["lastEditedAt"], str) and pr["lastEditedAt"])
            and type(pr["isDraft"]) is bool,
            "PR description, draft state or branch context is unavailable; collect fresh evidence")
    return {key: pr[key] for key in fields}


def check_pr(pr, observed, variables):
    require(pr_identity(pr, variables) == observed,
            "PR state, head, base or update time changed during collection; collect fresh evidence")


def add_nodes(index, nodes, label):
    require(isinstance(nodes, list), f"{label}: missing page nodes")
    for node in nodes:
        require(isinstance(node, dict) and isinstance(node.get("id"), str) and node["id"],
                f"{label}: missing stable node ID")
        require(node["id"] not in index, f"{label}: repeated node ID across pages")
        index[node["id"]] = node


def pages(fetch, label):
    index, cursors, cursor, expected = {}, set(), None, None
    while True:
        page = fetch(cursor)
        require(isinstance(page, dict), f"{label}: missing connection")
        total, info = page["totalCount"], page["pageInfo"]
        require(type(total) is int and total >= 0 and expected in (None, total),
                f"{label}: missing or changing total count")
        require(isinstance(info, dict) and type(info.get("hasNextPage")) is bool,
                f"{label}: missing pagination state")
        expected = total
        add_nodes(index, page.get("nodes"), label)
        if not info["hasNextPage"]:
            require(len(index) == expected, f"{label}: incomplete page coverage ({len(index)} of {expected})")
            return list(index.values())
        cursor = info.get("endCursor")
        require(isinstance(cursor, str) and cursor and cursor not in cursors,
                f"{label}: missing or repeated pagination cursor")
        require(bool(page["nodes"]) and len(index) < expected,
                f"{label}: pagination did not advance toward the observed total")
        cursors.add(cursor)


def pull_pages(variables, observed, connection):
    fields = FIELDS[connection]
    shape = f"{PR} {connection}(first:100, after:$after) {{ {PAGE} nodes {{ {fields} }} }}"
    query = PAGE_QUERY % pr_shape(shape)

    def fetch(cursor):
        pr = pull(graphql(query, {**variables, "after": cursor}))
        check_pr(pr, observed, variables)
        return pr[connection]

    return pages(fetch, connection)


def thread_comments(thread, observed, variables):
    fields = THREAD.split()

    def fetch(cursor):
        result = graphql(THREAD_QUERY, {"id": thread["id"], "after": cursor})["node"]
        require(isinstance(result, dict) and all(key in result and result[key] == thread[key] for key in fields),
                "Unresolved thread changed during collection; collect fresh evidence")
        check_pr(result["pullRequest"], observed, variables)
        return result["comments"]

    comments = pages(fetch, "unresolved thread comments")
    require(bool(comments), "Unresolved thread has no available comments")
    return submitted_comments(comments)


def submitted_comments(comments):
    require(all(item.get("state") in ("PENDING", "SUBMITTED") for item in comments),
            "Inline review comment state is unavailable")
    return [item for item in comments if item["state"] == "SUBMITTED"]


def check_text(item, label):
    require(isinstance(item.get("body"), str), f"{label}: missing feedback body")
    for key in ("url", "createdAt", "updatedAt"):
        require(isinstance(item.get(key), str) and item[key], f"{label}: missing {key}")
    author = item["author"]
    require(author is None or isinstance(author, dict) and isinstance(author.get("login"), str)
            and bool(author["login"]), f"{label}: invalid author")


def collect(url=None):
    variables = target(url)
    query = PR_QUERY % pr_shape(f"{PR} {PR_CONTEXT}")
    initial = pull(graphql(query, variables))
    observed = pr_identity(initial, variables)
    context = pr_context(initial)
    threads = pull_pages(variables, observed, "reviewThreads")
    for thread in threads:
        require(type(thread.get("isResolved")) is bool and type(thread.get("isOutdated")) is bool,
                "Review thread is missing resolution or outdated status")
        require(set(THREAD.split()) <= thread.keys(), "Review thread is missing location fields")
        if not thread["isResolved"]:
            thread["comments"] = thread_comments(thread, observed, variables)
            for item in thread["comments"]:
                check_text(item, "unresolved thread comment")
                require("diffHunk" in item and "originalLine" in item,
                        "Unresolved comment is missing diff context fields")
    reviews = pull_pages(variables, observed, "reviews")
    conversation = pull_pages(variables, observed, "comments")
    for item in reviews + conversation:
        check_text(item, "PR feedback")
    require(all(isinstance(item.get("state"), str) and item["state"] for item in reviews),
            "PR review state is unavailable")
    final = pull(graphql(query, variables))
    check_pr(final, observed, variables)
    require(pr_context(final) == context, "PR description or branch context changed during collection")
    published_threads = [thread for thread in threads if thread["isResolved"] or thread["comments"]]
    published_reviews = [review for review in reviews if review["state"] != "PENDING"]
    evidence = {"schema": 1, "pr": {**observed, **context}, "threads": published_threads, "reviews": published_reviews,
                "conversation": conversation}
    inventory(evidence)
    return {"enabled": True, **evidence, "identity": digest(evidence),
            "observed_at": datetime.now(timezone.utc).isoformat()}


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def inventory(evidence):
    items = {}
    for thread in evidence["threads"]:
        if not thread["isResolved"]:
            for item in submitted_comments(thread["comments"]):
                add_item(items, item, thread)
    for item in evidence["reviews"]:
        if item["state"] != "PENDING" and (item["body"].strip() or item["state"] == "CHANGES_REQUESTED"):
            add_item(items, item)
    for item in evidence["conversation"]:
        if item["body"].strip():
            add_item(items, item)
    return items


def add_item(items, item, thread=None):
    require(item["id"] not in items, "Feedback IDs collide across sources; collect again")
    items[item["id"]] = (item, thread)


def verify_snapshot(snapshot, assessment):
    fields = set(EVIDENCE_FIELDS)
    require(isinstance(snapshot, dict) and snapshot.keys() == fields | {"enabled", "identity", "observed_at"}
            and snapshot["enabled"] is True and snapshot["schema"] == 1,
            "Supply an intact successful collection")
    evidence = {key: snapshot[key] for key in fields}
    require(snapshot["identity"] == digest(evidence), "Retained feedback changed; use the original collection")
    pr_context(evidence["pr"])
    require(isinstance(assessment, dict) and assessment.keys() == {"identity", "rows", "omissions"}
            and assessment["identity"] == snapshot["identity"],
            "Assessments must reference the retained collection identity")
    return inventory(evidence)


def text(value):
    return isinstance(value, str) and bool(value.strip())


def verify_row(row):
    fields = {"ids", "summary", "severity", "action", "validity", "reason", "response"}
    require(isinstance(row, dict) and row.keys() == fields, "Each row must use the documented assessment fields")
    require(isinstance(row["ids"], list) and row["ids"] and all(text(value) for value in row["ids"]),
            "Each row needs one or more feedback IDs")
    require(all(text(row[key]) for key in ("summary", "reason", "response")), "Assessment row text is incomplete")
    require(row["severity"] in ("High", "Medium", "Low", "-") and row["action"] in ACTIONS
            and row["validity"] in VALIDITY, "Invalid assessment severity, action or validity")
    require(row["severity"] != "-" or row["validity"] == "No", "Only a refuted claim can omit severity")
    require(row["action"] != "Fix" or row["validity"] in ("Yes", "Partially"),
            "Fix requires a supported claim")


def assessments(snapshot, assessment):
    items = verify_snapshot(snapshot, assessment)
    rows, omissions = assessment["rows"], assessment["omissions"]
    require(isinstance(rows, list) and isinstance(omissions, dict), "Expected rows and an omissions object")
    seen = set(omissions)
    require(all(key in items and items[key][1] is None and text(reason) for key, reason in omissions.items()),
            "Only non-inline feedback can be omitted, with a reason")
    for row in rows:
        verify_row(row)
        for key in row["ids"]:
            require(key in items and key not in seen, "Unknown or repeated feedback ID in assessment rows")
            seen.add(key)
    require(seen == items.keys(), f"Assessments are incomplete: {len(items.keys() - seen)} feedback item(s) unaccounted for")
    rank = {key: index for index, key in enumerate(items)}
    ordered = [{**row, "ids": sorted(row["ids"], key=rank.get)} for row in rows]
    return items, sorted(ordered, key=lambda row: rank[row["ids"][0]])


def cell(value):
    printable = "".join(" " if char.isspace() or unicodedata.category(char) == "Cc" else char
                        for char in value)
    return re.sub(r"([\\|`*_~\[\]])", r"\\\1", html.escape(printable.strip(), quote=False))


def author(item):
    return (item.get("author") or {}).get("login") or "(unknown)"


def location(item):
    if not item.get("path"):
        return "-"
    if item.get("line") is not None:
        return f"{item['path']}:{item['line']}"
    if item.get("originalLine") is not None:
        return f"{item['path']}:{item['originalLine']} (original)"
    return item["path"]


def row_cells(row, items):
    authors, places = [], []
    for key in row["ids"]:
        item, thread = items[key]
        authors.append(author(item))
        places.append(location(thread) if thread is not None else "-")
    validity = f"{row['validity']}: {row['reason']}"
    return [", ".join(dict.fromkeys(authors)), ", ".join(dict.fromkeys(places)),
            row["summary"], row["severity"], row["action"], validity, row["response"]]


def published_evidence(snapshot):
    evidence = {key: snapshot[key] for key in EVIDENCE_FIELDS}
    # The PR timestamp guards each paginated read, but is not itself feedback.
    evidence["pr"] = {key: value for key, value in evidence["pr"].items() if key != "updatedAt"}
    return evidence


def render(snapshot, assessment):
    items, rows = assessments(snapshot, assessment)
    require(published_evidence(collect(snapshot["pr"]["url"])) == published_evidence(snapshot),
            "PR or feedback changed since assessment; retain the original evidence and collect again")
    table = [
        "| # | Author | File | Issue Summary | Severity | Action | Suggestion Valid? | Required Action / PR Response |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for index, row in enumerate(rows, 1):
        table.append("| " + " | ".join([str(index), *map(cell, row_cells(row, items))]) + " |")
    counts = {action: sum(row["action"] == action for row in rows) for action in ACTIONS}
    incomplete = sum(row["validity"] == "Unverified" for row in rows)
    table.extend(["", f"Fix: {counts['Fix']}; decide or investigate: {counts['Decide'] + counts['Investigate']}; "
                  f"respond without changes: {counts['No fix']}; resolve: {counts['Resolve']}; "
                  f"awaiting reviewer: {counts['Await reviewer']}; incomplete verification: {incomplete}."])
    return "\n".join(table)


def feature_enabled():
    catalog = plugin_config.defaults()
    disabled = plugin_config.synchronize(str(Path.cwd()), catalog=catalog, persist=False, strict=True)
    return FEATURE in catalog and FEATURE not in disabled


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="operation", required=True)
    gather = sub.add_parser("collect", allow_abbrev=False)
    gather.add_argument("--pr", help="github.com pull request URL; omit for the active branch's PR")
    report = sub.add_parser("render", allow_abbrev=False)
    report.add_argument("snapshot", type=Path)
    report.add_argument("assessment", type=Path)
    args = parser.parse_args(argv)
    try:
        if not feature_enabled():
            print(json.dumps({"enabled": False, "reason": "Use the skill's read-only fallback."}))
        elif args.operation == "collect":
            print(json.dumps(collect(args.pr), indent=2))
        else:
            print(render(json.loads(args.snapshot.read_bytes()), json.loads(args.assessment.read_bytes())))
        return 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
        message = FAILURE if args.operation == "collect" else "Failed to render verified PR feedback."
        print(f"{message} Detail: {error!r}. "
              "Keep any prior collection. Correct the input or retry a fresh read-only collection; "
              "use the skill's read-only fallback if this helper is unavailable.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
