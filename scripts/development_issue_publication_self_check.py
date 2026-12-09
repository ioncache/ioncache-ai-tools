"""Verify scoped follow-up decisions and idempotent publication against fake GitHub."""

import copy
import json
from pathlib import Path
import re
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

import development_followups as followups
import development_issue_publication as publisher


REPO = "example/project"
REPOSITORY = f"https://github.com/{REPO}"
PR = REPOSITORY + "/pull/3"
HEAD = "a" * 40


def issue(number, *, title="Already known", body="Prior evidence", state="open"):
    return {"number": number, "node_id": f"issue-{number}", "html_url": f"{REPOSITORY}/issues/{number}",
            "title": title, "body": body, "state": state, "updated_at": "fixture time", "type": None, "labels": []}


@pytest.fixture
def owned(tmp_path, monkeypatch):
    item = {"key": "fixture-key", "validation": "valid", "disposition": "open", "material": True,
            "sensitive": False, "title": "private title", "public": {"title": "public title", "summary": "summary",
                                                                     "reason": "deferred", "locations": ["src"]}}
    progress = {"url": PR, "finding_inventory": [item]}
    manifest = {"permissions": {"create_follow_up_issues": True, "push": True},
                "repository": {"url": REPOSITORY + ".git"},
                "prs": [{"id": "first", "branch": "first", "target": "main"}]}
    state = {"store": str(tmp_path), "id": "run", "approval": "approved", "manifest": manifest,
             "prs": {"first": progress}}
    assignment = {"id": "A1", "role": "publish", "pr": "first", "before": {"head": HEAD}}
    settings = SimpleNamespace(catalog={followups.FEATURE, followups.RECEIPT_FEATURE}, disabled=set())
    remote = SimpleNamespace(issues={}, searches=[], search_total=0, search_partial=False,
                             marker_searches=[], marker_search_partial=False, full_listing=False,
                             creates=0, hide_issue=False, lose_create=False, deny_type=False,
                             mismatch=False, api=[], classifications=[])

    def api(endpoint):
        remote.api.append(endpoint)
        path = urlsplit(endpoint).path
        if path == "search/issues":
            query = parse_qs(urlsplit(endpoint).query)
            if re.fullmatch(rf'repo:{re.escape(REPO)} is:issue in:title,body "[a-f0-9]{{64}}"', query["q"][0]):
                return {"total_count": len(remote.marker_searches), "incomplete_results": remote.marker_search_partial,
                        "items": copy.deepcopy(remote.marker_searches)}
            assert query["q"] == [f'repo:{REPO} is:issue in:title,body "fixture behavior"']
            return {"total_count": remote.search_total, "incomplete_results": remote.search_partial,
                    "items": copy.deepcopy(remote.searches)}
        if path == f"repos/{REPO}/issues":
            if remote.full_listing:
                page = int(parse_qs(urlsplit(endpoint).query)["page"][0])
                return [{"pull_request": {}, "number": 100 * page + n} for n in range(publisher.PER_PAGE)]
            return [] if remote.hide_issue else list(copy.deepcopy(remote.issues).values())
        if path.startswith(f"repos/{REPO}/issues/"):
            return copy.deepcopy(remote.issues[int(path.rsplit("/", 1)[1])])
        if path == f"repos/{REPO}":
            return {"full_name": REPO, "node_id": "matching-repository"}
        if path == f"repos/{REPO}/issue-types":
            if remote.deny_type:
                raise ValueError("issue type listing denied")
            return [{"name": "Bug", "is_enabled": True, "node_id": "bug-type"}]
        assert path == f"repos/{REPO}/labels"
        return [{"name": "bug", "node_id": "bug-label"}]

    def graphql(query, variables):
        values = variables["input"]
        if query == publisher.CREATE:
            assert values["repositoryId"] == "matching-repository"
            remote.creates += 1
            remote.issues[9] = issue(9, title=values["title"], body=values["body"])
            if remote.mismatch:
                remote.issues[9]["title"] = "Unmatched title"
            if remote.lose_create:
                raise OSError("lost create response")
            return {"createIssue": {"issue": {"number": 9, "url": remote.issues[9]["html_url"]}}}
        remote.classifications.append(values)
        if query == publisher.TYPE:
            assert values == {"id": "issue-9", "issueTypeId": "bug-type"}
            remote.issues[9]["type"] = {"node_id": "bug-type"}
        else:
            assert query == publisher.LABEL and values == {"labelableId": "issue-9", "labelIds": ["bug-label"]}
            remote.issues[9]["labels"] = [{"node_id": "bug-label"}]

    def pull(endpoint):
        assert endpoint == f"repos/{REPO}/pulls/3"
        return {"state": "open", "html_url": PR, "head": {"ref": "first", "sha": HEAD,
                                                       "repo": {"full_name": REPO}},
                "base": {"ref": "main", "repo": {"full_name": REPO}}}

    monkeypatch.setattr(publisher, "api", api)
    monkeypatch.setattr(publisher, "graphql", graphql)
    monkeypatch.setattr(publisher.audit, "api", pull)
    return SimpleNamespace(state=state, assignment=assignment, settings=settings, progress=progress,
                           item=item, remote=remote, key=item["key"])


def search(fixture):
    return publisher.observe(fixture.state, fixture.assignment, fixture.settings, fixture.key, ["fixture behavior"])


def request(*, decision="create", evidence=None, url=None, exclusions=None):
    return {"decision": decision, "reason": "Read the public behavior and assessed possible duplicates.",
            "draft": {"title": "Public problem", "body": "Sanitized evidence", "kind": "defect",
                      "discovery_pr": PR} if decision == "create" else None,
            "search": evidence["receipt"] if evidence else None, "exclusions": exclusions or {}, "url": url}


def apply(fixture, payload):
    return publisher.apply(fixture.state, fixture.assignment, fixture.settings, fixture.key, payload)


def receipt(fixture, payload):
    return apply(fixture, payload)["follow_up_issues"][fixture.key]


def test_ambiguous_create_waits_for_marker_and_never_creates_again(owned):
    owned.remote.lose_create = owned.remote.hide_issue = True
    payload = request(evidence=search(owned))
    assert receipt(owned, payload)["status"] == "not_filed"
    assert receipt(owned, payload)["status"] == "not_filed"
    assert owned.remote.creates == 1
    owned.remote.hide_issue = False
    result = apply(owned, payload)
    observed = result["follow_up_issues"][owned.key]
    assert observed["status"] == "created" and observed["url"] == REPOSITORY + "/issues/9"
    assert json.loads(Path(result["receipt"]).read_text())["result"] == observed
    assert owned.remote.issues[9]["body"].startswith("Sanitized evidence") and PR in owned.remote.issues[9]["body"]
    assert len(owned.remote.classifications) == 2
    assert receipt(owned, payload) == observed and owned.remote.creates == 1 and len(owned.remote.classifications) == 2


def test_tracking_marker_and_closed_semantic_match_do_not_create(owned):
    prior = issue(8, state="closed")
    owned.remote.issues[8] = prior
    result = receipt(owned, request(decision="reuse", url=prior["html_url"]))
    assert result["status"] == "reused" and result["url"] == prior["html_url"]
    prior["body"] += "\n" + followups.presentation(owned.progress, owned.settings)["known_issues"][0]["tracking_marker"]
    result = receipt(owned, request())
    assert result["status"] == "reused" and owned.remote.creates == 0


def test_saturated_or_stale_search_is_not_absence(owned, monkeypatch):
    monkeypatch.setattr(publisher, "MAX_PAGES", 1)
    monkeypatch.setattr(publisher, "PER_PAGE", 1)
    owned.remote.searches = [issue(5)]
    owned.remote.search_total = 2
    old = search(owned)
    assert not old["search"]["complete"]
    report = receipt(owned, request(evidence=old, exclusions={"5": "Different trigger."}))
    assert report["status"] == "not_filed" and "stale or incomplete" in report["reason"]
    owned.remote.searches = []
    owned.remote.search_total = 0
    complete = search(owned)
    owned.state["approval"] = "different approval"
    result = receipt(owned, request(evidence=complete))
    assert result["status"] == "not_filed" and owned.remote.creates == 0


def test_full_repository_listing_uses_exact_indexed_marker_before_fresh_create(owned):
    owned.remote.full_listing = True
    payload = request(evidence=search(owned))
    owned.remote.marker_search_partial = True
    assert "marker lookup was incomplete" in receipt(owned, payload)["reason"]
    assert owned.remote.creates == 0
    owned.remote.marker_search_partial = False
    assert receipt(owned, payload)["status"] == "created"
    assert owned.remote.creates == 1


def test_full_repository_listing_can_reuse_an_older_exact_marker(owned):
    owned.remote.full_listing = True
    marker = followups.presentation(owned.progress, owned.settings)["known_issues"][0]["tracking_marker"]
    prior = issue(8, state="closed", body=f"Prior evidence.\n\n{marker}\n")
    owned.remote.issues[8] = prior
    owned.remote.marker_searches = [prior]
    observed = receipt(owned, request())
    assert observed["status"] == "reused" and observed["url"] == prior["html_url"]
    assert owned.remote.creates == 0


def test_each_candidate_needs_an_explicit_decision_and_unchanged_search(owned):
    owned.remote.searches = [issue(5, state="closed")]
    owned.remote.search_total = 1
    evidence = search(owned)
    assert "explicit reason" in receipt(owned, request(evidence=evidence))["reason"]
    payload = request(evidence=evidence, exclusions={"5": "The closed issue concerns a different trigger."})
    owned.remote.searches[0]["body"] = "New reproduction evidence."
    assert "evidence changed" in receipt(owned, payload)["reason"]
    assert owned.remote.creates == 0


def test_unapproved_or_sensitive_findings_never_send_creation_data(owned):
    owned.state["manifest"]["permissions"]["create_follow_up_issues"] = False
    assert receipt(owned, request())["status"] == "not_filed"
    assert not owned.remote.api and owned.remote.creates == 0
    owned.state["manifest"]["permissions"]["create_follow_up_issues"] = True
    owned.item["sensitive"] = True
    assert receipt(owned, request())["status"] == "withheld"
    with pytest.raises(ValueError, match="Do not send search terms"):
        search(owned)
    assert not owned.remote.api and owned.remote.creates == 0
    owned.settings.disabled.add(followups.RECEIPT_FEATURE)
    with pytest.raises(ValueError, match="existing manual role"):
        apply(owned, request())


def test_classification_failure_keeps_observed_issue_link(owned):
    owned.remote.deny_type = True
    result = apply(owned, request(evidence=search(owned)))
    observed = result["follow_up_issues"][owned.key]
    assert observed["status"] == "created" and "issue type listing denied" in observed["reason"]
    assert owned.remote.issues[9]["labels"] == [{"node_id": "bug-label"}]
    followups.record(owned.progress, result, owned.state["manifest"], owned.settings)
    failed = receipt(owned, request(decision="not_filed"))
    assert failed["url"] == observed["url"] and "Earlier verified link retained" in failed["reason"]


def test_readback_mismatch_remains_unfiled_and_does_not_repeat_creation(owned):
    owned.remote.mismatch = True
    payload = request(evidence=search(owned))
    for _ in range(2):
        observed = receipt(owned, payload)
        assert observed["status"] == "not_filed" and observed["url"] is None
        assert "read-back differs" in observed["reason"]
    assert owned.remote.creates == 1 and not owned.remote.classifications


def test_verified_create_replays_after_rename_before_collection(owned):
    payload = request(evidence=search(owned))
    observed = receipt(owned, payload)
    assert observed["status"] == "created" and observed["url"] == REPOSITORY + "/issues/9"
    assert "follow_up_issues" not in owned.progress

    remote_issue = owned.remote.issues[9]
    remote_issue["title"] = "Edited public title"
    assert receipt(owned, payload) == observed

    remote_issue["node_id"] = "different-issue"
    replay = receipt(owned, payload)
    assert replay["status"] == "not_filed" and replay["url"] is None
    assert "issue identity changed" in replay["reason"]
    remote_issue["node_id"] = "issue-9"

    remote_issue["body"] = "Tracking marker was removed."
    replay = receipt(owned, payload)
    assert replay["status"] == "not_filed" and replay["url"] is None
    assert "tracking marker" in replay["reason"]
    assert owned.remote.creates == 1 and len(owned.remote.classifications) == 2
