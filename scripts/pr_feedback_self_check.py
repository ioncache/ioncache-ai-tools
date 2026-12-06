"""Exercise the read-only feedback workflow without contacting GitHub."""

import copy
import json
import re

import pytest

import pr_feedback as feedback
import review_comments


URL = "https://github.com/acme/widgets/pull/7"
STAMP = "2026-12-07T10:00:00Z"


def note(key, login, actor="User", **fields):
    return {"id": key, "body": "Check the changed value.", "url": f"{URL}#{key}",
            "createdAt": STAMP, "updatedAt": STAMP,
            "author": {"login": login, "__typename": actor} if login else None, **fields}


def thread(key, resolved=False, outdated=False):
    return {"id": key, "isResolved": resolved, "isOutdated": outdated, "path": "src/a.py",
            "line": None if outdated else 12, "startLine": None, "originalLine": 9,
            "originalStartLine": 7, "diffSide": "RIGHT", "startDiffSide": "RIGHT"}


def inline(key, login, actor="User", reply=None, state="SUBMITTED"):
    return note(key, login, actor, path="src/a.py", line=None, startLine=None,
                originalLine=9, originalStartLine=7, diffHunk="@@ -7,1 +7,1 @@\n-old\n+new",
                state=state, commit=None, originalCommit={"oid": "c" * 40},
                replyTo={"id": reply} if reply else None)


class GitHub:
    def __init__(self):
        self.pr = {"id": "pr", "url": URL, "headRefOid": "a" * 40, "baseRefOid": "b" * 40,
                   "state": "OPEN", "reviewDecision": "CHANGES_REQUESTED", "updatedAt": STAMP,
                   "title": "Update rollout", "body": "Deploy on Friday.", "lastEditedAt": None,
                   "baseRefName": "main", "headRefName": "rollout", "isDraft": False}
        self.data = {
            "reviewThreads": [thread("unresolved", outdated=True), thread("resolved", resolved=True)],
            "reviews": [note("review", "reviewer", state="CHANGES_REQUESTED"),
                        note("approval", "other", state="APPROVED", body="")],
            "comments": [note("conversation", None), note("status", "bot", "Bot")],
            "unresolved": [inline("first", "bot", "Bot"), inline("reply", "person", reply="first")],
        }
        self.calls = []
        self.fault = None

    def page(self, name, cursor):
        self.calls.append((name, cursor))
        nodes = self.data[name]
        start = int(cursor) if cursor else 0
        more = start + 1 < len(nodes)
        page = {"totalCount": len(nodes), "pageInfo": {"hasNextPage": more,
                "endCursor": str(start + 1) if more else None}, "nodes": nodes[start:start + 1]}
        if self.fault:
            self.fault(name, cursor, page)
        return page

    def command(self, argv, *, data=None):
        if argv == ["gh", "pr", "view", "--json", "url"]:
            return json.dumps({"url": URL}).encode()
        assert argv == ["gh", "api", "--hostname", "github.com", "graphql", "--method", "POST", "--input", "-"]
        request = json.loads(data)
        query, variables = request["query"], request["variables"]
        assert query.startswith(("query", "\nquery")) and "mutation" not in query
        cursor = variables.get("after")
        if "node(id:$id)" in query:
            key = variables["id"]
            assert key != "resolved" and key in self.data
            node = next(item for item in self.data["reviewThreads"] if item["id"] == key)
            response = {"node": {**node, "pullRequest": self.pr, "comments": self.page(key, cursor)}}
        else:
            assert {key: variables[key] for key in ("owner", "repo", "number")} == {
                "owner": "acme", "repo": "widgets", "number": 7}
            requested = query.split("pullRequest(number:$number) {", 1)[1]
            pr = {key: value for key, value in self.pr.items() if re.search(rf"\b{key}\b", requested)}
            for name in ("reviewThreads", "reviews", "comments"):
                if f"{name}(first:" in query:
                    pr[name] = self.page(name, cursor)
            response = {"repository": {"pullRequest": pr}}
        return json.dumps({"data": response}).encode()


@pytest.fixture
def github(monkeypatch, tmp_path):
    fake = GitHub()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    monkeypatch.setenv("COPILOT_HOME", str(tmp_path / "copilot"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(feedback, "command", fake.command)
    monkeypatch.setattr(review_comments, "command", fake.command)
    return fake


def row(ids, action="No fix", validity="Yes", **changes):
    return {"ids": ids, "summary": "Use `value` | <tag>", "severity": "Low",
            "action": action, "validity": validity, "reason": "Read the caller.",
            "response": "Keep the value.\nNo other change.", **changes}


def decision(snapshot):
    return {"identity": snapshot["identity"], "rows": [
        row(["conversation"], "Investigate", "Unverified"),
        row(["review"], "Fix"),
        row(["reply", "first"]),
    ], "omissions": {"status": "Status update only."}}


def test_command_path_matches_previous_table_for_same_assessments(github, tmp_path, capsys):
    assert feedback.main(["collect"]) == 0
    captured = capsys.readouterr()
    snapshot = json.loads(captured.out)
    assert captured.err == ""
    assert github.calls == [(name, cursor) for name in
                            ("reviewThreads", "unresolved", "reviews", "comments")
                            for cursor in (None, "1")]
    outdated, resolved = snapshot["threads"]
    assert resolved["isResolved"] and "comments" not in resolved
    assert outdated["isOutdated"] and outdated["originalStartLine"] == 7
    first, reply = outdated["comments"]
    assert first["author"]["__typename"] == "Bot" and reply["author"]["__typename"] == "User"
    assert first["originalCommit"]["oid"] == "c" * 40 and first["diffHunk"].endswith("+new")
    assert reply["replyTo"]["id"] == first["id"]
    paths = [tmp_path / "snapshot.json", tmp_path / "assessment.json"]
    for path, data in zip(paths, (snapshot, decision(snapshot))):
        path.write_text(json.dumps(data))
    assert feedback.main(["render", *map(str, paths)]) == 0
    # Reference output from the former manual contract for these same semantic judgments.
    assert capsys.readouterr().out.splitlines()[2:] == [
        r"| 1 | bot, person | src/a.py:9 (original) | Use \`value\` \| &lt;tag&gt; | Low | No fix | Yes: Read the caller. | Keep the value. No other change. |",
        r"| 2 | reviewer | - | Use \`value\` \| &lt;tag&gt; | Low | Fix | Yes: Read the caller. | Keep the value. No other change. |",
        r"| 3 | (unknown) | - | Use \`value\` \| &lt;tag&gt; | Low | Investigate | Unverified: Read the caller. | Keep the value. No other change. |",
        "",
        "Fix: 1; decide or investigate: 1; respond without changes: 1; resolve: 0; awaiting reviewer: 0; "
        "incomplete verification: 1.",
    ]


@pytest.mark.parametrize("action,response,summary", [
    ("Resolve", "The current code handles the reported case.", "resolve: 1; awaiting reviewer: 0"),
    ("Await reviewer", "The reviewer needs to confirm the intended behavior.", "resolve: 0; awaiting reviewer: 1"),
])
def test_discussed_thread_does_not_count_as_a_new_response(github, action, response, summary):
    snapshot = feedback.collect(URL)
    assessment = decision(snapshot)
    assessment["rows"][2] = row(["first", "reply"], action, response=response)
    result = feedback.render(snapshot, assessment)
    assert f"| {action} | Yes: Read the caller. | {response} |" in result.splitlines()[2]
    assert f"respond without changes: 0; {summary};" in result.splitlines()[-1]


@pytest.mark.parametrize("problem,detail", [
    ("missing-cursor", "missing or repeated pagination cursor"),
    ("repeated-cursor", "missing or repeated pagination cursor"),
    ("partial", "incomplete page coverage"),
    ("missing-state", "missing resolution"),
    ("missing-comment-state", "Inline review comment state is unavailable"),
    ("api-error", "GitHub read failed"),
])
def test_incomplete_collection_fails_and_clean_read_recovers(github, capsys, problem, detail):
    def fault(name, cursor, page):
        if problem == "missing-cursor" and name == "unresolved":
            page["pageInfo"]["endCursor"] = None
        elif problem == "repeated-cursor" and name == "comments":
            page["totalCount"] += 1
            page["pageInfo"] = {"hasNextPage": True, "endCursor": "1"}
        elif problem == "partial" and name == "reviews" and cursor:
            page["nodes"] = []
        elif problem == "missing-state" and name == "reviewThreads" and cursor:
            page["nodes"] = [{"id": "resolved"}]
        elif problem == "missing-comment-state" and name == "unresolved" and cursor:
            page["nodes"] = [{key: value for key, value in page["nodes"][0].items() if key != "state"}]
        elif problem == "api-error" and name == "unresolved" and cursor:
            raise review_comments.ApiError("GitHub read failed", 503)

    github.fault = fault
    assert feedback.main(["collect", "--pr", URL]) == 2
    captured = capsys.readouterr()
    assert not captured.out and detail in captured.err and "read-only" in captured.err
    github.fault = None
    assert feedback.main(["collect", "--pr", URL]) == 0
    assert json.loads(capsys.readouterr().out)["pr"]["url"] == URL


def test_snapshot_drift_and_missing_ids_never_render(github):
    snapshot = feedback.collect(URL)
    good = decision(snapshot)
    incomplete = copy.deepcopy(good)
    incomplete["rows"][2]["ids"].remove("reply")
    with pytest.raises(ValueError, match="unaccounted"):
        feedback.render(snapshot, incomplete)
    with pytest.raises(ValueError, match="collection identity"):
        feedback.render(snapshot, {**good, "identity": "previous"})
    github.data["unresolved"][1]["body"] += " Updated."
    with pytest.raises(ValueError, match="feedback changed"):
        feedback.render(snapshot, good)
    pinned = feedback.collect(URL)
    github.pr["headRefOid"] = "d" * 40
    with pytest.raises(ValueError, match="feedback changed"):
        feedback.render(pinned, decision(pinned))
    fresh = feedback.collect(URL)
    assert "Fix: 1" in feedback.render(fresh, decision(fresh))
    assert snapshot["pr"]["headRefOid"] == "a" * 40
    assert snapshot["threads"][0]["comments"][1]["body"] == "Check the changed value."


def test_pending_inline_is_excluded_until_submitted(github):
    snapshot = feedback.collect(URL)
    github.data["unresolved"].append(inline("draft-reply", "person", reply="first", state="PENDING"))
    github.data["reviewThreads"].append(thread("draft-only"))
    github.data["draft-only"] = [inline("draft-root", "person", state="PENDING")]
    github.data["reviews"].append(note("draft-review", "person", state="PENDING"))
    github.pr["updatedAt"] = "2026-12-07T11:00:00Z"
    with_drafts = feedback.collect(URL)
    assert with_drafts["threads"] == snapshot["threads"] and with_drafts["reviews"] == snapshot["reviews"]
    assert "Fix: 1" in feedback.render(snapshot, decision(snapshot))

    github.data["reviewThreads"].pop()
    github.data["reviews"].pop()
    assert "Fix: 1" in feedback.render(with_drafts, decision(with_drafts))
    github.data["reviewThreads"].append(thread("draft-only"))

    github.data["unresolved"][-1]["state"] = "SUBMITTED"
    with pytest.raises(ValueError, match="feedback changed"):
        feedback.render(snapshot, decision(snapshot))
    fresh = feedback.collect(URL)
    assert "draft-reply" in feedback.inventory(fresh) and "draft-root" not in feedback.inventory(fresh)


@pytest.mark.parametrize("field,value", [
    ("body", "Do not deploy on Friday."),
    ("title", "Cancel rollout"),
    ("lastEditedAt", "2026-12-07T11:00:00Z"),
    ("baseRefName", "release"),
    ("headRefName", "new-rollout"),
    ("isDraft", True),
])
def test_pr_context_drift_invalidates_retained_assessment(github, field, value):
    snapshot = feedback.collect(URL)
    github.pr[field] = value
    github.pr["updatedAt"] = "2026-12-07T11:00:00Z"
    with pytest.raises(ValueError, match="PR or feedback changed"):
        feedback.render(snapshot, decision(snapshot))
    fresh = feedback.collect(URL)
    assert "Fix: 1" in feedback.render(fresh, decision(fresh))


def test_missing_pr_context_requires_recollection(github):
    snapshot = feedback.collect(URL)
    del snapshot["pr"]["body"]
    snapshot["identity"] = feedback.digest({key: snapshot[key] for key in feedback.EVIDENCE_FIELDS})
    github.calls.clear()
    with pytest.raises(ValueError, match="collect fresh evidence"):
        feedback.render(snapshot, decision(snapshot))
    assert not github.calls

    del github.pr["lastEditedAt"]
    with pytest.raises(ValueError, match="context is unavailable"):
        feedback.collect(URL)
    assert not github.calls


@pytest.mark.parametrize("field,error", [
    ("updatedAt", "update time changed during collection"),
    ("body", "branch context changed during collection"),
])
def test_collect_rejects_context_changes_during_pagination(github, field, error):
    def fault(name, cursor, page):
        if name == "reviewThreads" and cursor is None:
            github.pr[field] = "changed during collection"

    github.fault = fault
    with pytest.raises(ValueError, match=error):
        feedback.collect(URL)
    github.fault = None
    fresh = feedback.collect(URL)
    assert "Fix: 1" in feedback.render(fresh, decision(fresh))


def test_empty_feedback_and_opt_out(github, tmp_path, capsys):
    for name in github.data:
        github.data[name] = []
    snapshot = feedback.collect(URL)
    result = feedback.render(snapshot, {"identity": snapshot["identity"], "rows": [], "omissions": {}})
    assert result.endswith("Fix: 0; decide or investigate: 0; respond without changes: 0; resolve: 0; "
                           "awaiting reviewer: 0; incomplete verification: 0.")
    global_path, _ = feedback.plugin_config.paths(str(tmp_path))["copilot"]
    global_path.parent.mkdir(parents=True, exist_ok=True)
    settings = '{"features": {"review-pr-feedback": false}}'
    global_path.write_text(settings)
    github.calls.clear()
    assert feedback.main(["collect", "--pr", URL]) == 0
    assert json.loads(capsys.readouterr().out)["enabled"] is False
    assert not github.calls and global_path.read_text() == settings
