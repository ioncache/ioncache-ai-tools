"""Verify preflight reports probe evidence without publishing or launching agents."""

from contextlib import nullcontext
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import development_jobs as jobs
import development_preflight as preflight
import development_run as run
from review_setup_self_check import source


URL = "https://github.com/example/project.git"
WIKI = "https://github.com/example/project.wiki.git"


@pytest.fixture
def prepared(source, tmp_path, monkeypatch):
    original = preflight.audit.command
    branch = "release+stable"
    original(["git", "switch", "-c", branch], cwd=source)
    remote, wiki = (tmp_path / name for name in ("repository.git", "wiki.git"))
    for destination in (remote, wiki):
        original(["git", "clone", "--bare", str(source), str(destination)], cwd=source)
    original(["git", "remote", "add", "approved", URL], cwd=source)
    folder = tmp_path / "run"
    inputs = folder / "inputs"
    inputs.mkdir(parents=True)
    artifacts = []
    for item in ("requirements", "plan", "design"):
        data = item.encode()
        (inputs / item).write_bytes(data)
        artifacts.append({"id": item, "role": item, "source": "fixture", "snapshot": item,
                          "sha256": preflight.plan.digest(data)})
    sentinel = tmp_path / "check-must-not-run"
    check = {"name": "retained future command", "command": f"printf x > '{sentinel}'", "cwd": ".",
             "expected": "only execute during its own assignment"}
    first = {"id": "first", "branch": "first", "target": branch, "dependencies": [], "checks": [check]}
    second = {"id": "second", "branch": "second", "target": "first", "dependencies": ["first"], "checks": []}
    manifest = {"repository": {"remote": "approved", "url": URL, "default_branch": branch},
                "tasks": [], "prs": [first, second], "artifacts": artifacts, "permissions": {"publish_audit": True}}
    active = {"role": "preflight", "id": "A1"}
    state = {"id": "fixture", "approval": "same approval", "root": str(source), "store": str(folder),
             "manifest": manifest, "outcome": "running", "active": active}
    settings = SimpleNamespace(catalog={preflight.FEATURE, preflight.stacks.FEATURE, "autonomous-development-audit"},
                               disabled=set())
    fake = SimpleNamespace(deny_repo=False, deny_wiki=False, deny_stacks=False, seen=[])

    def command(argv, *, cwd=None, data=None):
        fake.seen.append(argv)
        if argv[0] == "gh":
            endpoint = argv[-1]
            if endpoint == "user":
                return b'{"login":"fixture"}'
            if endpoint == "repos/example/project":
                if fake.deny_repo:
                    raise ValueError("repo credentials denied")
                return json.dumps({"full_name": "example/project", "default_branch": branch}).encode()
            assert endpoint == "repos/example/project/stacks?per_page=1"
            if fake.deny_stacks:
                raise ValueError("404 Unsupported endpoint")
            return b"[]"
        if WIKI in argv:
            helpers = original(["git", "config", "--local", "--get-all", "credential.https://github.com.helper"],
                               cwd=cwd)
            assert helpers.splitlines() == [b"", b"!gh auth git-credential"]
            if argv[:2] == ["git", "push"]:
                assert "--dry-run" in argv
                if fake.deny_wiki:
                    raise ValueError("wiki credentials denied")
            argv = [str(wiki) if item == WIKI else item for item in argv]
        if argv[:2] == ["git", "ls-remote"] and "approved" in argv:
            argv = [str(remote) if item == "approved" else item for item in argv]
        return original(argv, cwd=cwd, data=data)

    monkeypatch.setattr(preflight.audit, "command", command)
    return SimpleNamespace(state=state, active=active, settings=settings, fake=fake, folder=folder,
                           sentinel=sentinel, inputs=inputs)


def observe(fixture):
    return preflight.observe(fixture.state, fixture.active, fixture.settings, preflight.Probes())


def test_supported_probes_match_the_existing_controller_contract(prepared):
    result = observe(prepared)
    data = result["data"]
    assert jobs.preflight_capabilities(data, audit=True) == data
    assert data["artifact_access"]["status"] == "verified"
    assert data["native_permissions"]["status"] == "available"
    assert data["audit_publication"]["status"] == "verified"
    assert all(data[k]["status"] == "deferred" for k in
               ("fresh_workers", "result_delivery", "independent_review", "cancellation"))
    assert result["native_stack"]["status"] == "available" and result["configured_checks"][0]["syntax"] == "observed"
    assert not prepared.sentinel.exists()
    assert any("--dry-run" in row["argv"] for row in result["probes"])


def test_failed_wiki_and_stack_probes_do_not_claim_write_access_and_recover(prepared):
    prepared.fake.deny_wiki = prepared.fake.deny_stacks = True
    result = observe(prepared)
    assert result["data"]["native_permissions"]["status"] == "available"
    assert result["data"]["audit_publication"]["status"] == "missing"
    assert "wiki credentials denied" in result["data"]["audit_publication"]["evidence"]
    assert result["native_stack"]["status"] == "missing"
    assert "ordinary dependent branch chain" in result["native_stack"]["evidence"]
    prepared.fake.deny_wiki = False
    prepared.settings.disabled.add(preflight.stacks.FEATURE)
    assert observe(prepared)["data"]["audit_publication"]["status"] == "verified"
    assert not prepared.sentinel.exists()


def test_partial_and_disabled_probes_preserve_remaining_evidence(prepared):
    (prepared.inputs / "design").write_text("changed")
    prepared.fake.deny_repo = True
    result = observe(prepared)
    assert result["data"]["artifact_access"]["status"] == "missing"
    assert result["data"]["native_permissions"]["status"] == "missing"
    assert not any(WIKI in argv for argv in prepared.fake.seen)
    prepared.fake.deny_repo = False
    prepared.settings.disabled.update({preflight.stacks.FEATURE, "autonomous-development-audit"})
    result = observe(prepared)
    assert "audit_publication" not in result["data"] and result["native_stack"]["status"] == "deferred"
    assert not any("/stacks?" in arg for argv in prepared.fake.seen for arg in argv)


def test_valid_but_unapproved_remote_head_is_not_accepted(prepared):
    prepared.state["manifest"]["repository"]["default_branch"] = "different+stable"
    result = observe(prepared)
    assert result["data"]["native_permissions"]["status"] == "missing"
    assert "Remote default branch changed" in result["data"]["native_permissions"]["evidence"]


def test_cli_retains_observed_receipts_and_disables_without_effect(prepared, monkeypatch, capsys):
    monkeypatch.setattr(run, "locked", lambda _: nullcontext())
    monkeypatch.setattr(run, "load", lambda _: prepared.state)
    monkeypatch.setattr(run, "feature", lambda _: prepared.settings)
    monkeypatch.setattr(preflight.sys, "argv", ["preflight", str(prepared.folder), "--assignment", "A1"])
    assignment = {"id": "A1", "store": str(prepared.folder), "preflight_evidence_enabled": True}
    assert "Run the pinned preflight collector" in jobs.preflight_instructions(assignment, "preflight", Path("/p"))
    assert preflight.main() == 0
    output = json.loads(capsys.readouterr().out)
    receipt = json.loads(Path(output["receipt"]).read_bytes())
    assert output["suggested_outcome"] == "complete" and receipt["assignment"] == "A1"
    observe_before_change = preflight.observe

    def change_artifact_after_observation(*args):
        value = observe_before_change(*args)
        assert value["data"]["artifact_access"]["status"] == "verified"
        (prepared.inputs / "design").write_text("changed")
        return value

    monkeypatch.setattr(preflight, "observe", change_artifact_after_observation)
    assert preflight.main() == 0
    output = json.loads(capsys.readouterr().out)
    receipt = json.loads(Path(output["receipt"]).read_bytes())
    assert output["suggested_outcome"] == "blocked" and receipt["data"]["artifact_access"]["status"] == "missing"
    assert receipt["data"]["native_permissions"]["status"] == "available"
    prepared.settings.disabled.add(preflight.FEATURE)
    calls = len(prepared.fake.seen)
    assert preflight.main() == 2 and len(prepared.fake.seen) == calls
    assert "manual preflight" in capsys.readouterr().err


def test_cli_releases_run_lock_during_probe_and_drops_interrupted_receipt(prepared, monkeypatch, capsys):
    prepared.state.update(schema=1, revision=1)
    manifest = preflight.plan.encode(prepared.state["manifest"])
    prepared.state["approval"] = preflight.plan.digest(manifest)
    (prepared.folder / "MANIFEST.json").write_bytes(manifest)
    run.save(prepared.folder, prepared.state)
    monkeypatch.setattr(run, "feature", lambda _: prepared.settings)
    monkeypatch.setattr(run, "feature_settings", lambda _: prepared.settings)
    monkeypatch.setattr(run, "summary", lambda state, _: state)
    monkeypatch.setattr(preflight.sys, "argv", ["preflight", str(prepared.folder), "--assignment", "A1"])
    command = preflight.audit.command

    def interrupt_during_remote(argv, **kwargs):
        if argv[:2] == ["git", "ls-remote"] and "approved" in argv:
            run.mutate(SimpleNamespace(command="interrupt", revision=1, reason="stop fixture"), prepared.folder)
        return command(argv, **kwargs)

    monkeypatch.setattr(preflight.audit, "command", interrupt_during_remote)
    assert preflight.main() == 2
    assert run.load(prepared.folder)["stop_kind"] == "interrupted"
    assert "No matching active preflight assignment" in capsys.readouterr().err
    assert not (prepared.folder / "operations").exists()
