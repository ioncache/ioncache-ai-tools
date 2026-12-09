#!/usr/bin/env python3
"""Preview, apply and reconcile one explicitly scoped GitHub PR comment operation."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
import subprocess
import sys

from report_json import strict_loads
import review_comments as gh
import review_ledger as storage
import review_records as records

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks" / "scripts"))
import plugin_config


FEATURE = "review-scoped-comment-operations"
OPERATIONS = {
    "create-draft": set(),
    "add-draft": {"review", "anchor", "body"},
    "reply-draft": {"review", "thread", "body"},
    "add-published": {"anchor", "body"},
    "reply-published": {"comment", "body"},
    "edit-published": {"comment", "body"},
}
REVIEW = "id state viewerDidAuthor commit { oid } pullRequest { id }"
THREAD = "id path line startLine diffSide startDiffSide pullRequest { id }"
COMMENT = ("id body state publishedAt viewerCanUpdate viewerDidAuthor path line startLine "
           "originalLine originalStartLine pullRequest { id } pullRequestReview { id state } replyTo { id }")
NODE = {"PullRequestReview": REVIEW, "PullRequestReviewThread": THREAD, "PullRequestReviewComment": COMMENT}
RECOVERABLE = (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, storage.LedgerError)


def require(condition, message):
    gh.require(condition, message)


def digest(value):
    return hashlib.sha256(gh.encode(value)).hexdigest()


def positive(value):
    return type(value) is int and 0 < value < 2 ** 63


def body_text(value):
    require(isinstance(value, str) and value.strip() and len(value.encode()) <= 65536
            and "\0" not in value, "Supply a nonblank UTF-8 body of at most 65536 bytes")


def validate(request):
    require(isinstance(request, dict), "Request must be a JSON object")
    operation = request.get("operation")
    require(operation in OPERATIONS and request.keys() == {"pr", "operation"} | OPERATIONS[operation],
            "Unknown operation or unexpected fields; use the operation's exact request shape")
    require(gh.parse_pr_url(request["pr"]) is not None, "Use an explicit github.com pull request URL")
    if "body" in request:
        body_text(request["body"])
    for field in ("review", "thread"):
        if field in request:
            require(isinstance(request[field], str) and re.fullmatch(r"[\w=+/-]{1,200}", request[field], re.ASCII),
                    f"Expected an exact GitHub node ID for {field}")
    if "comment" in request:
        require(positive(request["comment"]), "Expected the numeric REST ID of the existing comment")
    if "anchor" in request:
        validate_anchor(request["anchor"])
    if "body" in request:
        validate_suggestion(request)


def validate_suggestion(request):
    body = request["body"]
    blocks = list(re.finditer(r"(?im)^[ \t]*(`{3,}|~{3,})[ \t]*suggestion\b[^\n]*", body))
    if blocks:
        require("anchor" in request and request["anchor"]["side"] == "RIGHT",
                "Suggestion blocks require a new RIGHT-side anchor; use prose for replies or edits")
        require(len(blocks) == 1 and re.fullmatch(r"[ \t]*`{3,}suggestion[ \t]*", blocks[0][0]),
                "Use one standard GitHub suggestion block for the selected range")
        closing = re.compile(r"(?m)^[ \t]*" + re.escape(blocks[0][1]) + r"`*[ \t]*$")
        require(closing.search(body, blocks[0].end()) is not None, "Suggestion fence is not closed")


def validate_anchor(anchor):
    need = {"path", "side", "line"}
    require(isinstance(anchor, dict) and need <= anchor.keys() <= need | {"start_line"},
            "Anchor needs path, side, line and optional start_line")
    path, end = anchor["path"], anchor["line"]
    start = anchor.get("start_line", end)
    require(isinstance(path, str) and path and "\0" not in path and anchor["side"] in ("LEFT", "RIGHT"),
            "Anchor needs a diff path and LEFT or RIGHT side")
    require(positive(start) and positive(end) and start <= end and end - start < 1000,
            "Anchor must have a positive range within 1000 lines")


def node(kind, key):
    query = f"query($id:ID!) {{ node(id:$id) {{ ... on {kind} {{ {NODE[kind]} }} }} }}"
    value = gh.graphql(query, {"id": key})["node"]
    require(isinstance(value, dict) and value.get("id") == key, f"Unable to verify {kind} identity")
    return value


class Pull:
    def __init__(self, url):
        project, number = gh.parse_pr_url(url)
        self.project = project
        self.number = number
        self.repo = f"repos/{project}"
        self.endpoint = f"{self.repo}/pulls/{number}"
        source = gh.api(self.endpoint)
        actual = gh.parse_pr_url(source["html_url"])
        require(actual is not None and (actual[0].lower(), actual[1]) == (project.lower(), number),
                "GitHub returned a different PR")
        self.facts = {"id": source["node_id"], "url": source["html_url"],
                      "head": source["head"]["sha"], "base": source["base"]["sha"]}
        require(all(isinstance(self.facts[k], str) and re.fullmatch(r"[0-9a-f]{40}", self.facts[k])
                    for k in ("head", "base")) and self.facts["id"], "PR head, base or node identity is unavailable")

    def member(self, value):
        require(value.get("pullRequest", {}).get("id") == self.facts["id"], "Target belongs to a different PR")
        return value

    def rest_comment(self, number):
        value = gh.api(f"{self.repo}/pulls/comments/{number}")
        require(value.get("id") == number
                and value.get("pull_request_url", "").lower() == f"https://api.github.com/{self.endpoint}".lower(),
                "Comment does not belong to the intended PR")
        return value

    def published(self, number):
        value = self.rest_comment(number)
        comment = self.member(node("PullRequestReviewComment", value["node_id"]))
        require(comment["state"] == "SUBMITTED" and comment["publishedAt"],
                "Comment is not verified as published")
        return value, comment

    def draft(self, key):
        draft = self.member(node("PullRequestReview", key))
        require(draft["viewerDidAuthor"] is True and draft["state"] == "PENDING"
                and (draft.get("commit") or {}).get("oid") == self.facts["head"],
                "Draft must belong to this viewer and remain pending on the current head")
        return draft

    def anchored(self, anchor):
        data = gh.command(["gh", "api", "--hostname", "github.com", self.endpoint,
                           "-H", "Accept: application/vnd.github.diff"]).decode()
        problem = gh.anchor_problem(anchor, gh.parse_diff(data))
        require(problem is None, f"Invalid current diff anchor: {problem}")

    def own_pending(self):
        query = """query($owner:String!, $repo:String!, $number:Int!, $login:String!) {
          repository(owner:$owner,name:$repo) {
            pullRequest(number:$number) {
              id reviews(author:$login,states:[PENDING],first:2) { totalCount nodes { id } }
            }
          }
        }"""
        viewer = gh.api("user")
        owner, repo = self.project.split("/")
        pr = gh.graphql(query, {"owner": owner, "repo": repo, "number": self.number,
                                "login": viewer["login"]})["repository"]["pullRequest"]
        require(pr["id"] == self.facts["id"], "Pending result refers to a different PR")
        page = pr["reviews"]
        require(page["totalCount"] == len(page["nodes"]) <= 1, "More than one pending review is visible")
        return [item["id"] for item in page["nodes"]]


def graphql_call(name, fields, payload):
    kind = name[0].upper() + name[1:] + "Input"
    return {"endpoint": "graphql", "payload": {
        "query": f"mutation($input:{kind}!) {{ {name}(input:$input) {{ {fields} }} }}",
        "variables": {"input": payload},
    }}


def draft_call(pull, request):
    operation = request["operation"]
    if operation == "create-draft":
        require(not pull.own_pending(), "Use the existing pending review; do not create a duplicate")
        return graphql_call("addPullRequestReview", f"pullRequestReview {{ {REVIEW} }}",
                            {"pullRequestId": pull.facts["id"], "commitOID": pull.facts["head"]})
    key = request["review"]
    pull.draft(key)
    payload = {"pullRequestReviewId": key, "body": request["body"]}
    if operation == "reply-draft":
        pull.member(node("PullRequestReviewThread", request["thread"]))
        payload["pullRequestReviewThreadId"] = request["thread"]
        return graphql_call("addPullRequestReviewThreadReply", f"comment {{ {COMMENT} }}", payload)
    anchor = request["anchor"]
    pull.anchored(anchor)
    payload.update({k: anchor[k] for k in ("path", "line", "side")})
    if "start_line" in anchor and anchor["start_line"] != anchor["line"]:
        payload.update(startLine=anchor["start_line"], startSide=anchor["side"])
    return graphql_call("addPullRequestReviewThread",
                        f"thread {{ {THREAD} comments(first:1) {{ nodes {{ {COMMENT} }} }} }}", payload)


def published_call(pull, request):
    operation = request["operation"]
    body = request["body"]
    if operation == "add-published":
        anchor = request["anchor"]
        pull.anchored(anchor)
        payload = {"body": body, "commit_id": pull.facts["head"],
                   **{k: anchor[k] for k in ("path", "line", "side")}}
        if "start_line" in anchor and anchor["start_line"] != anchor["line"]:
            payload.update(start_line=anchor["start_line"], start_side=anchor["side"])
        return {"endpoint": f"{pull.endpoint}/comments", "payload": payload}, None
    target, comment = pull.published(request["comment"])
    if operation == "edit-published":
        require(comment["viewerCanUpdate"] is True and comment["viewerDidAuthor"] is True,
                "Published wording edits must update a comment owned by the authenticated viewer")
        require(target["body"] != body, "The comment already has the requested body; no edit is needed")
        pinned = {k: target.get(k) for k in ("id", "node_id", "body", "updated_at", "path", "side", "line",
                                             "start_line", "in_reply_to_id")}
        return graphql_call("updatePullRequestReviewComment", f"pullRequestReviewComment {{ {COMMENT} }}",
                            {"pullRequestReviewCommentId": target["node_id"], "body": body}), pinned
    root = target.get("in_reply_to_id")
    if root is not None:
        require(positive(root), "Unable to verify the top-level comment ID")
        target, _ = pull.published(root)
        require(not target.get("in_reply_to_id"), "Unable to verify the top-level comment")
    return {"endpoint": f"{pull.endpoint}/comments/{target['id']}/replies", "payload": {"body": body}}, target["id"]


def preview(request):
    validate(request)
    request = json.loads(gh.encode(request))
    pull = Pull(request["pr"])
    viewer = gh.api("user")["id"]
    require(positive(viewer), "Authenticated viewer identity is unavailable")
    operation = request["operation"]
    if operation.endswith("-draft"):
        call, target = draft_call(pull, request), None
    else:
        call, target = published_call(pull, request)
    require(Pull(request["pr"]).facts == pull.facts, "PR changed during preview; preview the current target again")
    plan = {"schema": 1, "pr": pull.facts, "viewer": viewer, "request": request, "call": call, "target": target,
            "visibility": "pending" if operation.endswith("-draft") else "published"}
    return {**plan, "identity": digest(plan)}


def send(plan):
    call = plan["call"]
    response = gh.api(call["endpoint"], data=call["payload"])
    if call["endpoint"] != "graphql":
        return {"comment": response["id"]}
    require(not response.get("errors"), f"GitHub GraphQL mutation reported errors: {response.get('errors')!r}")
    data = response["data"]
    operation = plan["request"]["operation"]
    key, field = {
        "create-draft": ("addPullRequestReview", "pullRequestReview"),
        "add-draft": ("addPullRequestReviewThread", "thread"),
        "reply-draft": ("addPullRequestReviewThreadReply", "comment"),
        "edit-published": ("updatePullRequestReviewComment", "pullRequestReviewComment"),
    }[operation]
    value = data[key][field]
    if operation == "add-draft":
        return {"thread": value["id"], "comment_node": value["comments"]["nodes"][0]["id"]}
    return {"review" if operation == "create-draft" else "comment_node": value["id"]}


def anchor_matches(anchor, value, keys):
    side, start_key, start_side = keys
    start = anchor.get("start_line", anchor["line"])
    return (value.get("path"), value.get("line"), value.get(side),
            value.get(start_key) or value.get("line")) == (anchor["path"], anchor["line"], anchor["side"], start) and (
                start == anchor["line"] or value.get(start_side) == anchor["side"])


def scan(key, kind, connection, fields):
    query = (f"query($id:ID!, $after:String) {{ node(id:$id) {{ ... on {kind} {{ id "
             f"{connection}(first:100, after:$after) {{ totalCount pageInfo {{ hasNextPage endCursor }} "
             f"nodes {{ {fields} }} }} }} }} }}")
    after, cursors, ids, total = None, set(), set(), None
    while True:
        value = gh.graphql(query, {"id": key, "after": after})["node"]
        require(value.get("id") == key, "Connection identity changed while checking a comment")
        page = value[connection]
        count, info = page["totalCount"], page["pageInfo"]
        require(type(count) is int and total in (None, count) and type(info["hasNextPage"]) is bool,
                "Incomplete or changing GitHub connection")
        total = count
        for item in page["nodes"]:
            require(item["id"] and item["id"] not in ids, "Missing or repeated GitHub node ID")
            ids.add(item["id"])
            yield item
        if not info["hasNextPage"]:
            require(len(ids) == total, "GitHub returned fewer nodes than its connection total")
            return
        after = info["endCursor"]
        require(isinstance(after, str) and after and after not in cursors and page["nodes"] and len(ids) < total,
                "Missing or repeated GitHub pagination cursor")
        cursors.add(after)


def matching_published(plan, pull):
    request = plan["request"]
    pages = gh.api(f"{pull.endpoint}/comments?per_page=100", paginate=True)
    matches = {}
    for page in pages:
        for item in page:
            if item["body"] != request["body"] or (item.get("user") or {}).get("id") != plan["viewer"]:
                continue
            if request["operation"] == "reply-published":
                same = item.get("in_reply_to_id") == plan["target"]
            else:
                same = not item.get("in_reply_to_id") and item.get("commit_id") == plan["pr"]["head"] and (
                    anchor_matches(request["anchor"], item, ("side", "start_line", "start_side")))
            if same:
                matches[str(item["id"])] = {"comment": item["id"]}
    return matches


def matching_drafts(plan, pull):
    request = plan["request"]
    if request["operation"] == "create-draft":
        return {key: {"review": key} for key in pull.own_pending()}
    thread_ids = ([request["thread"]] if request["operation"] == "reply-draft" else [
        item["id"] for item in scan(pull.facts["id"], "PullRequest", "reviewThreads", THREAD)
        if anchor_matches(request["anchor"], item, ("diffSide", "startLine", "startDiffSide"))])
    matches = {}
    for thread in thread_ids:
        for item in scan(thread, "PullRequestReviewThread", "comments", COMMENT):
            review = item.get("pullRequestReview") or {}
            top_level = request["operation"] == "add-draft"
            if (review.get("id") == request["review"] and item["viewerDidAuthor"] is True
                    and item["body"] == request["body"] and (not item.get("replyTo")) == top_level):
                matches[item["id"]] = {"thread": thread, "comment_node": item["id"]}
    return matches


def candidates(plan):
    pull = Pull(plan["request"]["pr"])
    require(pull.facts == plan["pr"] and gh.api("user")["id"] == plan["viewer"],
            "PR or authenticated viewer no longer matches the preview")
    if plan["request"]["operation"] == "edit-published":
        return {}
    return matching_drafts(plan, pull) if plan["visibility"] == "pending" else matching_published(plan, pull)


def verify_result(plan, receipt):
    request = plan["request"]
    operation = request["operation"]
    pull = Pull(request["pr"])
    require(pull.facts == plan["pr"] and gh.api("user")["id"] == plan["viewer"],
            "PR or viewer changed; inspect the recorded result before any further mutation")
    if operation == "create-draft":
        return pull.draft(receipt["review"])
    if operation.endswith("-draft"):
        pull.draft(request["review"])
        item = pull.member(node("PullRequestReviewComment", receipt["comment_node"]))
        require(item["state"] == "PENDING" and not item["publishedAt"] and item["viewerDidAuthor"] is True
                and item["pullRequestReview"]["id"] == request["review"] and item["body"] == request["body"],
                "Draft comment read-back did not preserve body, ownership or visibility")
        thread = receipt["thread"] if operation == "add-draft" else request["thread"]
        details = pull.member(node("PullRequestReviewThread", thread))
        require(item["id"] in {entry["id"] for entry in scan(thread, "PullRequestReviewThread", "comments", "id")},
                "Draft comment is not on the intended thread")
        require((not item.get("replyTo")) == (operation == "add-draft"),
                "Draft result changed between a new thread and a reply")
        if operation == "add-draft":
            require(anchor_matches(request["anchor"], details, ("diffSide", "startLine", "startDiffSide")),
                    "Draft comment anchor did not match the preview")
        return {"comment": item, "thread": details}
    number = request["comment"] if operation == "edit-published" else receipt["comment"]
    value, comment = pull.published(number)
    require(comment["body"] == request["body"] and value["body"] == request["body"]
            and comment["viewerDidAuthor"] is True, "Published comment body or ownership did not match")
    if operation == "edit-published":
        require(not receipt or receipt.get("comment_node") == value["node_id"],
                "Mutation receipt names a different published comment")
        frozen = {k: v for k, v in plan["target"].items() if k not in ("body", "updated_at")}
        require(all(value.get(k) == v for k, v in frozen.items()), "Published edit changed the comment identity or anchor")
    elif operation == "reply-published":
        require(value.get("in_reply_to_id") == plan["target"], "Reply did not land on the intended top-level comment")
    else:
        require(not value.get("in_reply_to_id") and value.get("commit_id") == plan["pr"]["head"]
                and anchor_matches(request["anchor"], value, ("side", "start_line", "start_side")),
                "Published comment anchor did not match the preview")
    return value


def private_workspace(path):
    path = storage.external_directory(path, Path.cwd().resolve())
    storage.require(not path.is_symlink(), "Use an external private directory, not a symlink")
    path.mkdir(mode=0o700, exist_ok=True)
    storage.require(stat.S_IMODE(path.stat().st_mode) == 0o700,
                    "Use an owner-only journal directory (mode 0700)")
    records.private_directory(path)
    return path


def checked_plan(plan):
    require(isinstance(plan, dict), "Supply the retained preview")
    core = {key: value for key, value in plan.items() if key != "identity"}
    require(plan.get("identity") == digest(core), "Preview bytes changed; retain the original preview")
    validate(plan["request"])


def read(path):
    return strict_loads(records.private_file(path))


def save(path, value):
    storage.atomic_write(path, gh.encode(value))


def effect_target(plan):
    request = plan["request"]
    operation = request["operation"]
    target = request.get("anchor") or request.get("thread") or request.get("comment")
    if "anchor" in request:
        target = {**target, "start_line": target.get("start_line", target["line"])}
    if operation == "reply-published":
        target = plan["target"]
    return plan["pr"]["id"], operation, request.get("review"), target


def check_unsettled(folder, plan):
    for path in sorted(folder.iterdir()):
        if not re.fullmatch(r"[0-9a-f]{64}\.json", path.name):
            continue
        earlier = read(path)
        if earlier["state"] not in ("verified", "rejected") and effect_target(earlier["plan"]) == effect_target(plan):
            raise ValueError(f"A related write remains unverified at {path}; reconcile it before another mutation")


def apply(plan, workspace, *, reconcile=False):
    checked_plan(plan)
    folder = private_workspace(workspace)
    path = storage.safe_path(folder, plan["identity"] + ".json")
    with records.locked(folder):
        if path.exists():
            journal = read(path)
            require(journal["plan"] == plan, "Retained operation does not match the preview")
        else:
            require(not reconcile, "No attempted operation was recorded for this preview")
            check_unsettled(folder, plan)
            before = sorted(candidates(plan))
            require(not before, "An exact body and target already exist; inspect them without creating a duplicate")
            require(preview(plan["request"]) == plan, "PR, target or payload drifted; preserve the preview and inspect a new one")
            journal = {"plan": plan, "state": "attempted", "receipt": None, "before": before}
            save(path, journal)
            try:
                journal["receipt"] = send(plan)
            except RECOVERABLE as error:
                journal["error"] = str(error)
                if isinstance(error, gh.ApiError) and error.status == 422:
                    journal["state"] = "rejected"
            save(path, journal)
        if journal["state"] == "verified":
            return journal
        require(journal["state"] != "rejected", f"GitHub rejected the operation: {journal.get('error')}")
        return reconcile_journal(path, journal)


def reconcile_journal(path, journal):
    plan = journal["plan"]
    if journal["receipt"] is None and plan["request"]["operation"] != "edit-published":
        found = {key: value for key, value in candidates(plan).items() if key not in journal["before"]}
        require(len(found) == 1, f"No unique new matching target after the lost response; inspect {path}. "
                "Do not resend this mutation.")
        journal["receipt"] = next(iter(found.values()))
        journal["receipt_source"] = "unique-new-match"
        save(path, journal)
    evidence = verify_result(plan, journal["receipt"] or {})
    journal.update(state="verified", observed=evidence)
    save(path, journal)
    return journal


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_subparsers(dest="operation", required=True)
    dry = modes.add_parser("dry-run", allow_abbrev=False)
    dry.add_argument("request", type=Path)
    for name in ("apply", "reconcile"):
        mode = modes.add_parser(name, allow_abbrev=False)
        mode.add_argument("preview", type=Path)
        mode.add_argument("--journal", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        catalog = plugin_config.defaults()
        disabled = plugin_config.synchronize(str(Path.cwd()), catalog=catalog, persist=False, strict=True)
        if FEATURE not in catalog or FEATURE in disabled:
            print(json.dumps({"enabled": False, "reason": "Use the skill's operation reference."}))
        else:
            value = (preview(read(args.request)) if args.operation == "dry-run" else
                     apply(read(args.preview), args.journal, reconcile=args.operation == "reconcile"))
            print(json.dumps(value, indent=2))
        return 0
    except RECOVERABLE as error:
        print(f"pr-comment-operations: {error!r}. Preserve the request and any recorded receipt. "
              "For an attempted mutation, use reconcile before planning any further write.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
