"""Exercise owned publication against an isolated Git remote and fake GitHub."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import development_jobs as jobs
import development_publication as publication
import development_run as run
import pr_description
from pr_description_self_check import BODY, snapshot
from review_setup_self_check import source


REPO = "example/project"
URL = f"https://github.com/{REPO}/pull/3"


@pytest.fixture
def owned(source, tmp_path, monkeypatch):
    git = publication.operations.git_operation
    previous = git(source, "rev-parse", "HEAD")
    git(source, "switch", "-c", "owned")
    git(source, "add", "app.txt")
    git(source, "commit", "-m", "fixture change")
    before = run.capture(source)
    remote = tmp_path / "approved.git"
    git(source, "init", "--bare", str(remote))
    git(source, "remote", "add", "approved", str(remote))
    git(source, "push", "approved", f"{previous}:refs/heads/main")
    store = tmp_path / "private"
    store.mkdir()
    assignment = {"id": "A1", "pr": "first", "task": None, "role": "draft",
                  "before": before, "root": str(source)}
    approved = {"url": str(remote), "remote": "approved"}
    manifest = {"repository": approved, "permissions": {"push": True, "create_pr": True,
                 "mark_ready": True, "screenshots": False},
                "tasks": [{"id": "change", "pr": "first", "checks": [], "dependencies": []}],
                "prs": [{"id": "first", "branch": "owned", "target": "main",
                         "dependencies": [], "checks": []}]}
    progress = {"url": None, "commit": before["head"], "verified": before, "base": previous}
    state = {"id": "a" * 32, "store": str(store), "approval": "fixture approval", "root": str(source),
             "lifecycle": 2, "prs": {"first": progress}, "manifest": manifest, "active": assignment}
    settings = SimpleNamespace(catalog={publication.FEATURE, pr_description.FEATURE}, disabled=set())
    server = SimpleNamespace(pull=None, creates=0, ready=0, lose_create=False, description=snapshot(), checks=[],
                             merge=None, merge_checks=[], required=[])

    def existing(commit, *, base="main"):
        return {"number": 3, "html_url": URL, "node_id": "native", "state": "open", "draft": True,
                "head": {"ref": "owned", "sha": commit, "repo": {"full_name": REPO}},
                "base": {"ref": base, "sha": previous, "repo": {"full_name": REPO}}}

    def api(endpoint, *, data=None):
        if endpoint == f"repos/{REPO}":
            return {"default_branch": "main"}
        if endpoint == f"repos/{REPO}/pulls/3":
            return copy.deepcopy(server.pull)
        if endpoint == f"repos/{REPO}/rules/branches/main?per_page=100&page=1":
            return [{"type": "required_status_checks", "parameters": {"required_status_checks": server.required}}]
        if endpoint.startswith(f"repos/{REPO}/pulls?"):
            return [copy.deepcopy(server.pull)] if server.pull else []
        assert endpoint == f"repos/{REPO}/pulls" and data == {
            "title": "Fixture", "body": "Reviewed text.", "base": "main", "head": "owned", "draft": True}
        server.creates += 1
        server.pull = existing(publication.remote_branch(source, "approved", "owned"))
        if server.lose_create:
            raise OSError("lost creation response")
        return copy.deepcopy(server.pull)

    def mark_ready(query, variables):
        if query == publication.CHECK_POLICY:
            assert variables == {"owner": "example", "repo": "project", "ref": "refs/heads/main"}
            return {"repository": {"ref": {"branchProtectionRule": None}}}
        if query == publication.CHECK_TARGET:
            assert variables == {"id": "native"}
            head = server.pull["head"]["sha"]
            merge = {"oid": server.merge, "parents": {"nodes": [{"oid": previous}, {"oid": head}]}}
            return {"node": {"headRefOid": head, "baseRefOid": previous,
                             "potentialMergeCommit": merge if server.merge else None}}
        if query == publication.LIVE_CHECKS:
            oid = variables["oid"]
            assert oid in (server.pull["head"]["sha"], server.merge)
            assert variables == {"owner": "example", "repo": "project", "oid": oid, "number": 3, "cursor": None}
            checks = server.merge_checks if oid == server.merge else server.checks
            rollup = {"contexts": {"nodes": checks, "pageInfo": {"hasNextPage": False, "endCursor": None}}}
            return {"repository": {"object": {"oid": oid, "statusCheckRollup": rollup if checks else None}}}
        assert query == publication.READY and variables == {"id": "native"}
        server.ready += 1
        server.pull["draft"] = False
        raise OSError("lost readiness response")

    repository = publication.audit.repository
    monkeypatch.setattr(publication.audit, "repository", lambda url: REPO if url == str(remote) else repository(url))
    monkeypatch.setattr(publication.audit, "api", api)
    monkeypatch.setattr(publication, "graphql", mark_ready)
    monkeypatch.setattr(run, "check_worktree", lambda *_: source)
    reviewed = {"commit": before["head"], "create": {"title": "Fixture", "body": "Reviewed text."}, "edit": None}
    return SimpleNamespace(state=state, assignment=assignment, progress=progress, settings=settings, server=server,
                           request=reviewed, root=source, git=git, existing=existing, previous=previous,
                           head=lambda: publication.remote_branch(source, "approved", "owned"))


def execute(fixture):
    return publication.execute(fixture.state, fixture.assignment, fixture.settings, fixture.request)


def seed_draft(fixture, commit, *, base="main"):
    fixture.git(fixture.root, "push", "approved", f"{commit}:refs/heads/owned")
    fixture.server.pull = fixture.existing(commit, base=base)
    fixture.progress.update(url=URL, published={"commit": commit})


def test_lost_create_reconciles_and_matches_the_existing_delivery_contract(owned):
    owned.server.lose_create = True
    result = execute(owned)
    assert execute(owned) == result
    assert owned.head() == owned.request["commit"]
    assert owned.server.creates == 1
    expected = {"commit": owned.head(), "url": URL, "state": "draft",
                "evidence": "Manual worker observed the same owned branch and draft."}
    assert publication.operations.observe_publication(owned.state, owned.assignment, expected) == result["observation"]
    run.delivery_result(owned.state, owned.assignment, result["data"], owned.settings)
    assert owned.progress["published"]["commit"] == owned.head()
    assert json.loads(Path(result["receipt"]).read_bytes())["stage"] == "complete"


def test_wrong_base_or_changed_remote_refuses_before_mutation(owned):
    seed_draft(owned, owned.previous, base="wrong")
    with pytest.raises(ValueError, match="identity or base"):
        execute(owned)
    assert owned.head() == owned.previous
    owned.server.pull["base"]["ref"] = "main"
    owned.progress.pop("published")
    owned.server.pull["head"]["sha"] = owned.request["commit"]
    with pytest.raises(ValueError, match="remote head changed"):
        execute(owned)
    assert owned.head() == owned.previous
    assert owned.server.creates == 0


def test_matching_existing_draft_is_reused_without_replacing_its_description(owned):
    seed_draft(owned, owned.request["commit"])
    assert execute(owned)["data"]["url"] == URL
    assert owned.server.creates == 0


def test_lost_push_response_does_not_repeat_the_push(owned, monkeypatch):
    pushes = []

    def git(root, *argv):
        result = owned.git(root, *argv)
        if argv[0] == "push":
            pushes.append(argv)
            raise OSError("lost push response")
        return result

    monkeypatch.setattr(publication.operations, "git_operation", git)
    result = execute(owned)
    assert execute(owned) == result
    assert len(pushes) == 1 and not any(flag.startswith("--force") for flag in pushes[0])


@pytest.mark.parametrize("heading", [
    "## Known issues not fixed here\n",
    "[docs]: /docs\nKnown issues not fixed here\n-------------------------\n",
])
def test_draft_status_keeps_unpublished_corrections_and_human_text_private(owned, monkeypatch, heading):
    seed_draft(owned, owned.previous)
    owned.progress["incomplete"] = {"reason": "No accepted correction"}
    owned.assignment["role"] = "draft-status"
    body = BODY.replace("## Known issues not fixed here\n", heading)
    old = snapshot(body)
    owned.server.description = snapshot("Human addition.\n\n" + body, revisions=(1,))
    writes = []
    monkeypatch.setattr(pr_description, "observe", lambda _: copy.deepcopy(owned.server.description))

    def mutate(_, patch):
        writes.append(patch)
        owned.server.description = snapshot(patch["body"], revisions=(1, 2))
        raise OSError("lost edit response")

    monkeypatch.setattr(pr_description, "mutation", mutate)
    replacement = body.replace("Existing issue.", "Disclosed update.")
    section = heading.removeprefix("[docs]: /docs\n") + "\nExisting issue.\n\n"
    owned.request = {"commit": owned.previous, "create": None, "edit": {
        "observed": old, "title": None, "edits": [{"before": "Existing issue.", "after": "Disclosed update."}],
        "owned_known": {"before": [section], "after": [section.replace("Existing issue.", "Disclosed update.")]}}}
    result = execute(owned)
    assert execute(owned) == result
    assert writes == [{"body": "Human addition.\n\n" + replacement}]
    assert owned.head() == owned.previous
    assert owned.server.ready == owned.server.creates == 0
    owned.server.description = snapshot(replacement.replace("Disclosed update.", "Later human edit."), revisions=(1, 2, 3))
    with pytest.raises(ValueError, match="changed after attempted publication"):
        execute(owned)
    assert len(writes) == 1


def test_ready_checks_and_audit_precede_mutation_and_lost_response_is_idempotent(owned, monkeypatch):
    commit = owned.request["commit"]
    seed_draft(owned, commit)
    check = {"name": "CI", "command": "gh checks", "cwd": ".", "expected": "passing"}
    owned.state["manifest"]["prs"][0]["checks"] = [check]
    owned.assignment["role"] = "ready"
    owned.request["create"] = None
    owned.progress["accepted"] = owned.assignment["before"]
    monkeypatch.setattr(run, "require_cached_review_usable", lambda *_: None)
    receipt = {"name": "CI", "command": "gh checks", "cwd": ".", "result": "pending", "evidence": "CI observed"}
    checked = {"snapshot": publication.plan.digest(publication.plan.encode(owned.assignment["before"])),
               "checks": [receipt]}
    owned.progress["delivery_verification"] = {"commit": commit, "checks": {
        "pr:first": checked, "task:change": {**checked, "checks": []}}}
    for result in ("pending", "failed"):
        receipt["result"] = result
        with pytest.raises(ValueError, match="did not pass"):
            execute(owned)
    assert owned.server.ready == 0
    receipt["result"] = "passed"
    audit_feature = "autonomous-development-audit"
    owned.settings.catalog.add(audit_feature)
    owned.state["manifest"]["permissions"]["publish_audit"] = True
    owned.progress["audits"] = [{"stage": "audit-final", "code_commit": owned.previous}]
    with pytest.raises(ValueError, match="audit is missing, stale"):
        execute(owned)
    assert owned.server.ready == 0
    owned.settings.disabled.add(audit_feature)
    owned.server.required = [{"context": "Required CI", "integration_id": 42}]
    with pytest.raises(ValueError, match="Required CI.*missing"):
        execute(owned)
    assert owned.server.ready == 0
    hosted = {"__typename": "CheckRun", "name": "Required CI", "isRequired": True, "databaseId": 1,
              "checkSuite": {"app": {"databaseId": 42, "slug": "github-actions"}, "workflowRun": {"event": "push"}},
              "status": "COMPLETED", "conclusion": "SUCCESS"}
    wrong_app = {**hosted, "checkSuite": {"app": {"databaseId": 23}}}
    owned.server.checks = [wrong_app]
    with pytest.raises(ValueError, match="Required CI.*missing"):
        execute(owned)
    manual = {**hosted, "databaseId": 4,
              "checkSuite": {**hosted["checkSuite"], "workflowRun": {"event": "workflow_dispatch"}}}
    owned.server.checks = [manual]
    with pytest.raises(ValueError, match="Required CI.*missing"):
        execute(owned)
    owned.server.checks.append(hosted)
    owned.server.merge = "c" * 40
    pending = {**hosted, "status": "IN_PROGRESS", "conclusion": None}
    owned.server.merge_checks = [pending, manual]
    with pytest.raises(ValueError, match="Required CI.*pending"):
        execute(owned)
    assert owned.server.ready == 0
    owned.server.merge_checks.append({**hosted, "databaseId": 2})
    result = execute(owned)
    assert result["data"]["state"] == "ready"
    assert execute(owned) == result
    assert owned.server.ready == 1


def test_current_audit_requires_the_live_wiki_bytes_and_pr_links(owned, tmp_path, monkeypatch):
    audit = publication.audit
    commit = owned.request["commit"]
    seed_draft(owned, commit)
    title = "Fixture"
    metadata = {"title": title, "head": commit, "date": "2025-11-14", "pr_url": URL}
    owned.server.pull["title"] = title
    assigned = {**owned.assignment, "role": "audit-final", "id": "A2", "outcome": "complete"}
    owned.state["history"] = [assigned]
    links = audit.publication_links(owned.state, assigned, title)
    body = audit.pr_body("Human text", links)
    owned.server.pull["body"] = body
    bundle = {"schema": 2, "stage": "audit-final", "run": owned.state["id"],
              "code_commit": commit, "publication": metadata}
    files = {"audit.json": publication.plan.encode(bundle), "AUDIT.md": b"Reviewed audit.\n"}
    wiki = tmp_path / "wiki-work"
    owned.git(owned.root, "init", "--initial-branch=main", str(wiki))
    owned.git(wiki, "config", "user.name", "Offline Fixture")
    owned.git(wiki, "config", "user.email", "fixture@example.invalid")
    for name, content in audit.wiki_files(wiki, links | metadata, files).items():
        (wiki / name).write_bytes(content)
    owned.git(wiki, "add", ".")
    owned.git(wiki, "commit", "-m", "publish audit")
    wiki_remote = str(owned.state["manifest"]["repository"]["url"]).removesuffix(".git") + ".wiki.git"
    owned.git(wiki, "clone", "--bare", str(wiki), wiki_remote)
    receipt = {"stage": "audit-final", "code_commit": commit, "bundle": audit.bundle_identity(files),
               "wiki_commit": owned.git(wiki, "rev-parse", "HEAD"),
               **{key: value for key, value in links.items() if key != "page"}}
    assigned["report"] = {"data": receipt}
    private = audit.directory(owned.state, assigned)
    private.mkdir(parents=True)
    for name, content in files.items():
        (private / name).write_bytes(content)
    (private / "receipt.json").write_bytes(publication.plan.encode(receipt))
    wiki_head = audit.wiki_head

    def bound_to_publisher_credentials(root, remote):
        assert audit.command(["git", "config", "--local", "--get-all", "credential.https://github.com.helper"],
                             cwd=root).splitlines() == [b"", b"!gh auth git-credential"]
        return wiki_head(root, remote)

    monkeypatch.setattr(audit, "wiki_head", bound_to_publisher_credentials)
    publication.confirm_audit(owned.state, owned.assignment, receipt)
    owned.server.pull["body"] = "Human text without audit links"
    with pytest.raises(ValueError, match="audit links are stale"):
        publication.confirm_audit(owned.state, owned.assignment, receipt)
    owned.server.pull["body"] = body
    (wiki / (links["page"] + ".md")).write_text("New unreviewed wiki bytes.\n")
    owned.git(wiki, "commit", "-am", "change audit")
    owned.git(wiki, "push", wiki_remote, "main")
    with pytest.raises(ValueError, match="Published audit pair changed"):
        publication.confirm_audit(owned.state, owned.assignment, receipt)


def test_job_selects_pinned_helper_or_existing_manual_workflow(owned):
    assignment = {**owned.assignment, "lifecycle": 2, "store": owned.state["store"]}
    manual = jobs.lifecycle_instructions(assignment, "publish")
    switched = jobs.lifecycle_instructions({**assignment, "owned_publication_enabled": True}, "publish")
    assert "Push the accepted correction" in manual
    assert str(Path(owned.state["store"]) / "executor/scripts/development_publication.py") in switched
    assert "Push the accepted correction" not in switched
