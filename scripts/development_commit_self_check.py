"""Verify exact owned staging and native commit replay in disposable repositories."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import development_commit as commit
import development_jobs as jobs
import development_run as run
from review_setup_self_check import source


@pytest.fixture
def owned(source, tmp_path, monkeypatch, request):
    if getattr(request, "param", None) == "without reflog":
        target = tmp_path / "without-reflog"
        commit.git(source, "clone", "--config", "core.logAllRefUpdates=false",
                   "--config", "user.useConfigOnly=true", "--config", "user.name=Fixture",
                   "--config", "user.email=fixture@example.invalid", "--", str(source), str(target))
        source = target
    (source / "app.txt").write_bytes(commit.git(source, "show", "HEAD:app.txt"))
    branch = commit.git(source, "branch", "--show-current").decode().strip()
    baseline = run.capture(source)
    (source / "app.txt").write_text("approved change")
    before = run.capture(source)
    assignment = {"role": "commit", "id": "A2", "pr": "first", "task": "task",
                  "root": str(source), "before": before}
    prior = {**assignment, "id": "A1", "role": "implement", "before": baseline, "outcome": "complete"}
    folder = tmp_path / "run"
    folder.mkdir()
    manifest = {"permissions": {"commit": True}, "prs": [{"id": "first", "branch": branch}]}
    progress = {"verified": before}
    state = {"lifecycle": 2, "store": str(folder), "approval": "approval", "manifest": manifest,
             "history": [prior, assignment], "prs": {"first": progress}}
    settings = SimpleNamespace(catalog={commit.FEATURE}, disabled=set())
    payload = {"message": "fix: use the approved data", "paths": ["app.txt"]}
    monkeypatch.setattr(run, "check_worktree", lambda *_: source)
    return SimpleNamespace(root=source, assignment=assignment, prior=prior, state=state, settings=settings,
                           request=payload, progress=progress, baseline=baseline)


def execute(fixture):
    return commit.execute(fixture.state, fixture.assignment, fixture.settings, fixture.request)


@pytest.mark.parametrize("owned", ["without reflog"], indirect=True)
@pytest.mark.parametrize("interrupt", [False, True])
def test_owned_attempt_creates_head_reflog_only_for_the_commit(owned, monkeypatch, interrupt):
    original = commit.git
    assert not original(owned.root, "reflog", "show", "HEAD")

    class Interrupted(BaseException):
        pass

    def git(root, *argv, **kwargs):
        result = original(root, *argv, **kwargs)
        if interrupt and argv[0] == "commit":
            raise Interrupted()
        return result

    monkeypatch.setattr(commit, "git", git)
    if interrupt:
        with pytest.raises(Interrupted):
            execute(owned)
        journal = Path(owned.state["store"]) / "operations" / "A2" / "commit.json"
        assert json.loads(journal.read_bytes())["phase"] == "committing"
        observed = run.capture(owned.root)["head"]
        assert observed != owned.baseline["head"]
        assert execute(owned)["data"]["commit"] == observed
    else:
        assert execute(owned)["outcome"] == "complete"
    assert len(original(owned.root, "reflog", "show", "HEAD").splitlines()) == 1
    assert original(owned.root, "config", "--local", "core.logAllRefUpdates").strip() == b"false"


def test_owned_attempt_preserves_always_reflog_mode_for_native_hooks(owned):
    root = owned.root
    ref = "refs/fixture/hook-observed"
    commit.git(root, "config", "--local", "core.logAllRefUpdates", "always")
    hooks = root / ".git" / "hooks"
    hook = hooks / "commit-msg"
    hook.write_text(f"#!/bin/sh\ngit update-ref {ref} HEAD\n")
    hook.chmod(0o700)
    commit.git(root, "config", "core.hooksPath", str(hooks))
    assert not commit.git(root, "for-each-ref", "--format=%(refname)", ref)

    result = execute(owned)
    assert execute(owned) == result
    assert commit.git(root, "rev-parse", ref).decode().strip() == owned.baseline["head"]
    observed = commit.git(root, "reflog", "show", "--format=%H", ref).decode().splitlines()
    assert observed == [owned.baseline["head"]]
    assert commit.git(root, "config", "--local", "core.logAllRefUpdates").strip() == b"always"


@pytest.mark.parametrize("add_trailer", [False, True])
def test_lost_commit_response_reuses_one_observed_commit_and_matches_collection(owned, monkeypatch, add_trailer):
    original = commit.git
    writes = []
    if add_trailer:
        hooks = owned.root / ".git" / "hooks"
        hook = hooks / "commit-msg"
        hook.write_text('#!/bin/sh\nprintf "\\nSigned-off-by: Fixture <fixture@example.invalid>\\n" >> "$1"\n')
        hook.chmod(0o700)
        original(owned.root, "config", "core.hooksPath", str(hooks))

    def git(root, *argv, data=None, reflog_action=None):
        result = original(root, *argv, data=data, reflog_action=reflog_action)
        if argv[0] == "commit":
            writes.append(argv)
            raise OSError("lost command response")
        return result

    monkeypatch.setattr(commit, "git", git)
    result = execute(owned)
    assert execute(owned) == result
    assert len(writes) == 1 and "--amend" not in writes[0]
    head = result["data"]["commit"]
    assert original(owned.root, "show", "-s", "--format=%P", head).decode().strip() == owned.baseline["head"]
    run.commit_result(owned.state, owned.assignment, result["data"])
    receipt = json.loads(Path(result["receipt"]).read_bytes())
    assert owned.progress["commit"] == receipt["commit"] == head
    actual = original(owned.root, "cat-file", "commit", head).partition(b"\n\n")[2]
    assert (b"Signed-off-by: Fixture" in actual) is add_trailer
    assert receipt["message_digest"] == commit.ledger.digest(actual)


@pytest.mark.parametrize("same_message", [False, True])
def test_unrelated_commit_with_same_parent_and_tree_is_not_reconciled(owned, monkeypatch, same_message):
    original = commit.git

    def git(root, *argv, data=None, reflog_action=None):
        if argv[0] == "commit":
            original(root, *argv, data=data if same_message else b"fix: unrelated commit message\n")
            raise OSError("no response from owned operation")
        return original(root, *argv, data=data, reflog_action=reflog_action)

    monkeypatch.setattr(commit, "git", git)
    with pytest.raises(ValueError, match="commit parent, tree, message or ownership differs"):
        execute(owned)
    with pytest.raises(ValueError, match="commit parent, tree, message or ownership differs"):
        execute(owned)


def test_unrelated_staged_and_unstaged_work_are_preserved(owned):
    unrelated = owned.root / "unrelated.txt"
    unrelated.write_text("separate stage")
    commit.git(owned.root, "add", "--", "unrelated.txt")
    unrelated.write_text("separate unstaged")
    owned.assignment["before"] = owned.progress["verified"] = run.capture(owned.root)
    with pytest.raises(ValueError, match="Actual staged, unstaged or new paths differ"):
        execute(owned)
    assert commit.git(owned.root, "show", ":unrelated.txt") == b"separate stage"
    assert unrelated.read_text() == "separate unstaged"
    assert run.capture(owned.root)["head"] == owned.baseline["head"]


def test_failed_native_hook_preserves_staging_and_retry_can_finish(owned):
    hooks = owned.root / ".git" / "hooks"
    hook = hooks / "pre-commit"
    hook.write_text("#!/bin/sh\nprintf 'fixture hook denial\\n' >&2\nexit 1\n")
    hook.chmod(0o700)
    commit.git(owned.root, "config", "core.hooksPath", str(hooks))
    with pytest.raises(ValueError, match="fixture hook denial"):
        execute(owned)
    assert commit.git(owned.root, "show", ":app.txt") == b"approved change"
    assert run.capture(owned.root)["head"] == owned.baseline["head"]
    hook.write_text("#!/bin/sh\nexit 0\n")
    assert execute(owned)["outcome"] == "complete"


def test_rename_stages_and_commits_the_exact_two_paths(owned):
    (owned.root / "app.txt").rename(owned.root / "moved.txt")
    owned.assignment["before"] = owned.progress["verified"] = run.capture(owned.root)
    owned.request["paths"] = ["app.txt", "moved.txt"]
    result = execute(owned)
    assert commit.git(owned.root, "show", f"{result['data']['commit']}:moved.txt") == b"approved change"
    assert {name for name in ("app.txt", "moved.txt") if (owned.root / name).exists()} == {"moved.txt"}


def test_stale_checks_or_another_branch_do_not_stage(owned):
    accepted = owned.progress["verified"]
    owned.progress["verified"] = owned.baseline
    with pytest.raises(ValueError, match="drift"):
        execute(owned)
    owned.progress["verified"] = accepted
    assert not commit.tracked_changes(owned.root, staged=True)
    commit.git(owned.root, "switch", "-c", "different")
    with pytest.raises(ValueError, match="branch changed"):
        execute(owned)
    assert not commit.tracked_changes(owned.root, staged=True)


def test_generated_role_uses_the_pinned_helper_only_when_enabled(owned):
    assignment = {**owned.assignment, "lifecycle": 2, "store": owned.state["store"]}
    assert "Commit the exact verified" in jobs.lifecycle_instructions(assignment, "commit")
    assert "development_commit.py" in jobs.lifecycle_instructions(
        {**assignment, "owned_commit_enabled": True}, "commit")
