"""Check authorization boundaries, exact payloads and lost-write recovery with fake GitHub."""

import copy
import json
from pathlib import Path

import pytest

import pr_comment_operations as ops


URL = "https://github.com/acme/widgets/pull/7"
ROOT = "repos/acme/widgets/pulls/7"
HEAD = "a" * 40
BODY = "Keep `x` literal and don't alter \"$value\".\n\n```suggestion\nvalue = 2\n```\n"
ANCHOR = {"path": "app.js", "line": 3, "start_line": 2, "side": "RIGHT"}
DIFF = """diff --git a/app.js b/app.js
--- a/app.js
+++ b/app.js
@@ -1,2 +1,3 @@
 stable()
-old()
+value = 1
+use(value)
"""


class GitHub:
    def __init__(self):
        self.head = HEAD
        self.pr = {"id": "pr"}
        self.review = {"id": "draft", "state": "PENDING", "viewerDidAuthor": True,
                       "commit": {"oid": HEAD}, "pullRequest": self.pr}
        self.pending = ["draft"]
        self.threads = {"thread": {"id": "thread", "path": "app.js", "line": 3, "startLine": None,
                                   "diffSide": "RIGHT", "startDiffSide": None, "pullRequest": self.pr}}
        self.comments = {"thread": []}
        self.rest = {1: self.rest_comment(1, "Original finding"), 2: self.rest_comment(2, "Follow-up", root=1)}
        self.nodes = {row["node_id"]: self.node_comment(row["node_id"], row["body"], "SUBMITTED")
                      for row in self.rest.values()}
        self.mutations = []
        self.failure = None

    def rest_comment(self, number, body, root=None):
        return {"id": number, "node_id": f"comment{number}", "body": body, "updated_at": "stamp",
                "pull_request_url": "https://api.github.com/" + ROOT, "user": {"id": 12},
                "commit_id": self.head, "path": "app.js", "side": "RIGHT", "line": 3,
                "start_line": 2, "start_side": "RIGHT", "in_reply_to_id": root}

    def node_comment(self, key, body, state="PENDING"):
        return {"id": key, "body": body, "state": state, "publishedAt": "stamp" if state == "SUBMITTED" else None,
                "viewerCanUpdate": True, "viewerDidAuthor": True, "pullRequest": self.pr,
                "pullRequestReview": self.review if state == "PENDING" else {"id": "submitted", "state": state}}

    def command(self, argv):
        assert argv == ["gh", "api", "--hostname", "github.com", ROOT, "-H", "Accept: application/vnd.github.diff"]
        return DIFF.encode()

    def graphql(self, query, variables):
        assert query.lstrip().startswith("query")
        if "reviews(author:" in query:
            reviews = {"totalCount": len(self.pending), "nodes": [{"id": key} for key in self.pending]}
            return {"repository": {"pullRequest": {**self.pr, "reviews": reviews}}}
        key = variables["id"]
        if "after:$after" in query:
            name = "reviewThreads" if "reviewThreads(first:" in query else "comments"
            rows = list(self.threads.values()) if name == "reviewThreads" else self.comments[key]
            return {"node": {"id": key, name: {"totalCount": len(rows), "nodes": rows,
                                               "pageInfo": {"hasNextPage": False, "endCursor": None}}}}
        value = self.review if key == "draft" else self.threads.get(key, self.nodes.get(key))
        return {"node": value}

    def graphql_write(self, data):
        payload = data["variables"]["input"]
        query = data["query"]
        if "addPullRequestReview(input:" in query:
            assert set(payload) == {"pullRequestId", "commitOID"}
            self.pending.append("draft")
            return {"addPullRequestReview": {"pullRequestReview": self.review}}
        if "addPullRequestReviewThread(" in query:
            assert self.review["state"] == "PENDING"
            row = self.node_comment("pending1", payload["body"])
            self.nodes[row["id"]] = row
            thread = {"id": "new-thread", "pullRequest": self.pr, "path": payload["path"], "line": payload["line"],
                      "startLine": payload["startLine"], "diffSide": payload["side"], "startDiffSide": payload["startSide"]}
            self.threads[thread["id"]] = thread
            self.comments[thread["id"]] = [row]
            return {"addPullRequestReviewThread": {"thread": {**thread, "comments": {"nodes": [row]}}}}
        if "addPullRequestReviewThreadReply(" in query:
            assert payload["pullRequestReviewId"] == "draft" and self.review["state"] == "PENDING"
            item = self.node_comment("pending-reply", payload["body"])
            item["replyTo"] = {"id": "root-comment"}
            self.nodes[item["id"]] = item
            self.comments[payload["pullRequestReviewThreadId"]].append(item)
            return {"addPullRequestReviewThreadReply": {"comment": item}}
        assert "updatePullRequestReviewComment(" in query and set(payload) == {"pullRequestReviewCommentId", "body"}
        item = self.nodes[payload["pullRequestReviewCommentId"]]
        item["body"] = payload["body"]
        self.rest[1]["body"] = payload["body"]
        return {"updatePullRequestReviewComment": {"pullRequestReviewComment": item}}

    def api(self, endpoint, *, data=None, paginate=False):
        if data is None:
            if endpoint == "user":
                return {"id": 12, "login": "reviewer"}
            if endpoint == ROOT:
                return {"html_url": URL, "node_id": "pr", "head": {"sha": self.head}, "base": {"sha": "b" * 40}}
            if paginate:
                assert endpoint == ROOT + "/comments?per_page=100"
                return [list(self.rest.values())]
            return self.rest[int(endpoint.rsplit("/", 1)[1])]
        self.mutations.append((endpoint, copy.deepcopy(data)))
        if self.failure == "no-result":
            raise ops.gh.ApiError("connection lost", None)
        if self.failure == "rejected":
            raise ops.gh.ApiError("validation failed", 422)
        if endpoint == "graphql":
            result = {"data": self.graphql_write(data)}
        else:
            assert endpoint in (ROOT + "/comments", ROOT + "/comments/1/replies")
            number = max(self.rest) + 1
            item = self.rest_comment(number, data["body"], root=1 if endpoint.endswith("/replies") else None)
            if self.failure == "mismatch":
                item["line"] = 99
            self.rest[number] = item
            self.nodes[item["node_id"]] = self.node_comment(item["node_id"], data["body"], "SUBMITTED")
            result = item
        if self.failure == "lost-result":
            raise ops.gh.ApiError("connection lost after the write", None)
        return result


@pytest.fixture
def fake(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    project = root / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    for name in ("HOME", "CLAUDE_CONFIG_DIR", "CODEX_HOME", "COPILOT_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(name, str(root / name))
    github = GitHub()
    monkeypatch.setattr(ops.gh, "api", github.api)
    monkeypatch.setattr(ops.gh, "graphql", github.graphql)
    monkeypatch.setattr(ops.gh, "command", github.command)
    return github, root / "journal"


def request(operation, **extra):
    return {"operation": operation, "pr": URL, **extra}


def test_cli_preview_and_apply_preserve_exact_body_and_anchor(fake, tmp_path, capsys):
    github, journal = fake
    proposal = tmp_path / "request with spaces.json"
    proposal.write_text(json.dumps(request("add-published", anchor=ANCHOR, body=BODY)))
    assert ops.main(["dry-run", str(proposal)]) == 0
    output = capsys.readouterr()
    plan = json.loads(output.out)
    expected = {"body": BODY, "commit_id": HEAD, "path": "app.js", "line": 3,
                "side": "RIGHT", "start_line": 2, "start_side": "RIGHT"}
    assert plan["call"] == {"endpoint": ROOT + "/comments", "payload": expected}
    assert plan["visibility"] == "published" and not github.mutations
    preview = tmp_path / "preview.json"
    preview.write_text(output.out)
    assert ops.main(["apply", str(preview), "--journal", str(journal)]) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["state"] == "verified" and receipt["observed"]["body"] == BODY
    assert github.mutations == [(ROOT + "/comments", expected)]


@pytest.mark.parametrize("operation", ("create-draft", "add-draft", "reply-draft", "reply-published", "edit-published"))
def test_valid_scoped_routes_and_lost_response_read_back(fake, operation):
    github, journal = fake
    arguments = {
        "create-draft": {}, "add-draft": {"review": "draft", "anchor": ANCHOR, "body": BODY},
        "reply-draft": {"review": "draft", "thread": "thread", "body": "Draft reply"},
        "reply-published": {"comment": 2, "body": "Direct reply"},
        "edit-published": {"comment": 1, "body": "Amended text"},
    }
    if operation == "create-draft":
        github.pending.clear()
    original_anchor = github.rest[1]["start_line"], github.rest[1]["line"]
    plan = ops.preview(request(operation, **arguments[operation]))
    github.failure = "lost-result"
    result = ops.apply(plan, journal)
    assert result["state"] == "verified"
    assert ops.apply(plan, journal, reconcile=True) == result
    assert len(github.mutations) == 1
    if operation.endswith("-draft"):
        assert result["plan"]["visibility"] == "pending" and github.review["state"] == "PENDING"
    if operation == "reply-published":
        assert github.mutations[0][0] == ROOT + "/comments/1/replies"
    if operation == "edit-published":
        assert (github.rest[1]["start_line"], github.rest[1]["line"]) == original_anchor


def test_drift_wrong_scope_invalid_anchor_and_no_submission(fake):
    github, journal = fake
    proposed = request("add-draft", review="draft", anchor=ANCHOR, body=BODY)
    plan = ops.preview(proposed)
    github.review["state"] = "COMMENTED"
    with pytest.raises(ValueError, match="remain pending"):
        ops.apply(plan, journal)
    github.review["state"] = "PENDING"
    github.head = "c" * 40
    with pytest.raises(ValueError, match="no longer matches"):
        ops.apply(plan, journal)
    github.head = HEAD
    with pytest.raises(ValueError, match="Invalid current diff anchor"):
        ops.preview({**proposed, "anchor": {**ANCHOR, "line": 99}})
    github.rest[1]["pull_request_url"] = "https://api.github.com/repos/somewhere/else/pulls/7"
    with pytest.raises(ValueError, match="intended PR"):
        ops.preview(request("reply-published", comment=1, body="Reply"))
    with pytest.raises(ValueError, match="Unknown operation"):
        ops.preview(request("submit-draft"))
    assert not github.mutations
    assert ops.apply(ops.preview(proposed), journal)["state"] == "verified"


@pytest.mark.parametrize("failure,detail", (("mismatch", "anchor did not match"), ("no-result", "No unique new")))
def test_uncertainty_keeps_receipts_and_blocks_only_duplicate_target(fake, failure, detail):
    github, journal = fake
    proposed = request("add-published", anchor=ANCHOR, body=BODY)
    plan = ops.preview(proposed)
    github.failure = failure
    with pytest.raises(ValueError, match=detail):
        ops.apply(plan, journal)
    with pytest.raises(ValueError, match=detail):
        ops.apply(plan, journal, reconcile=True)
    changed = ops.preview({**proposed, "body": "Different text at the same anchor"})
    with pytest.raises(ValueError, match="related write remains unverified"):
        ops.apply(changed, journal)
    assert len(github.mutations) == 1
    github.failure = None
    unrelated = ops.preview(request("reply-published", comment=1, body="Other work"))
    assert ops.apply(unrelated, journal)["state"] == "verified"


def test_validation_rejection_allows_a_corrected_comment_without_resending(fake):
    github, journal = fake
    proposed = request("add-published", anchor=ANCHOR, body=BODY)
    plan = ops.preview(proposed)
    github.failure = "rejected"
    for reconcile in (False, True, False):
        with pytest.raises(ValueError, match="validation failed"):
            ops.apply(plan, journal, reconcile=reconcile)
    github.failure = None
    corrected = ops.preview({**proposed, "body": "Corrected text at the same anchor"})
    assert ops.apply(corrected, journal)["state"] == "verified"
    assert [mutation[1]["body"] for mutation in github.mutations] == [BODY, "Corrected text at the same anchor"]


def test_opt_out_leaves_api_unused(fake, tmp_path, capsys):
    github, _ = fake
    path, _ = ops.plugin_config.paths(str(Path.cwd()))["copilot"]
    path.parent.mkdir(parents=True, exist_ok=True)
    settings = '{"features":{"review-scoped-comment-operations":false}}'
    path.write_text(settings)
    assert ops.main(["dry-run", str(tmp_path / "unread.json")]) == 0
    assert not json.loads(capsys.readouterr().out)["enabled"]
    assert not github.mutations and path.read_text() == settings
