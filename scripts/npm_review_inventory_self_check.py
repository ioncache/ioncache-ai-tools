"""Verify pinned npm graphs and checkpoint recovery without running npm."""

import json
from pathlib import Path

import pytest

import npm_review_inventory as npm
import review_ledger as ledger
from review_setup_self_check import source


def lock(leaf_integrity="sha512-old", extra=True):
    packages = {
        "": {"name": "fixture", "dependencies": {"parent": "1", "workspace": "file:packages/workspace"}},
        "packages/workspace": {"name": "workspace", "dependencies": {"leaf": "0.2.0"}},
        "node_modules/workspace": {"resolved": "packages/workspace", "link": True},
        "node_modules/parent": {"version": "1.0.0", "dependencies": {"leaf": "0.1.0"}},
        "node_modules/leaf": {"version": "0.2.0"},
        "node_modules/parent/node_modules/leaf": {"version": "0.1.0", "integrity": leaf_integrity,
                                               "resolved": "https://registry.npmjs.org/leaf/-/leaf-0.1.0.tgz",
                                               "optional": True, "os": ["linux"]},
    }
    if extra:
        packages["node_modules/unused"] = {"version": "file:local.tgz"}
    return {"lockfileVersion": 3, "packages": packages}


def commit(root, files):
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content))
    ledger.git(root, ["add", "--", *files])
    ledger.git(root, ["commit", "-m", "offline lockfile fixture"])
    return ledger.git(root, ["rev-parse", "HEAD"]).decode().strip()


@pytest.fixture
def snapshots(source):
    base = commit(source, {"package-lock.json": lock(), "package.json": {"name": "fixture"}})
    target = commit(source, {"package-lock.json": lock("sha512-target")})
    head_lock = lock("sha512-head", extra=False)
    head_lock["packages"]["node_modules/new"] = {"version": "1.1.1"}
    head = commit(source, {"package-lock.json": head_lock, "pnpm-lock.yaml": {"unsupported": True}})
    return source, {"comparison_base": base, "target_tip": target, "head": head}


def test_actual_git_roles_keep_transitive_artifact_changes_separate(snapshots):
    root, pins = snapshots
    data = npm.inventory(root, npm.roles(root, pins))
    assert data["pins"] == pins
    units = {row["location"]: row for row in data["packages"].values()}
    nested = units["node_modules/parent/node_modules/leaf"]
    assert nested["change"] == "artifact-only" and nested["before"]["descriptor"]["integrity"] == "sha512-old"
    assert nested["after"]["descriptor"]["integrity"] == "sha512-head"
    assert nested["before"]["version_kind"] == "pre-1.0" and nested["before"]["descriptor"]["os"] == ["linux"]
    path, = nested["before"]["root_paths"]
    assert path["dependency"] == "parent" and not path["direct"]
    assert path["locations"] == ["node_modules/parent", nested["location"]]
    snapshots = data["projects"][""]
    assert snapshots["target_tip"]["packages"][nested["location"]]["descriptor"]["integrity"] == "sha512-target"
    assert "node_modules/leaf" not in units
    assert units["node_modules/new"]["before"] is None
    assert units["node_modules/unused"]["after"] is None
    assert units["node_modules/unused"]["before"]["version_kind"] == "non-semver"
    leaf_paths = snapshots["head"]["packages"]["node_modules/leaf"]["root_paths"]
    assert any(row["root"] == "packages/workspace" and row["direct"] for row in leaf_paths)
    assert data["gaps"] == ["Unsupported ecosystem input: pnpm-lock.yaml"]


def test_unsupported_lock_version_does_not_imply_empty_supported_changes(source):
    start = commit(source, {"package-lock.json": lock()})
    end = commit(source, {"npm-shrinkwrap.json": {"lockfileVersion": 1, "dependencies": {}}})
    data = npm.inventory(source, {"comparison_base": start, "target_tip": start, "head": end})
    assert not data["packages"]
    assert data["projects"][""]["head"]["lock"]["path"] == "npm-shrinkwrap.json"
    assert any("Only npm lockfile versions 2 and 3" in gap for gap in data["gaps"])


@pytest.mark.parametrize("missing_role", ["comparison_base", "head"])
def test_missing_lock_does_not_invent_package_additions_or_removals(source, missing_role):
    unlocked = commit(source, {"package.json": {"dependencies": {"parent": "1"}}})
    locked = commit(source, {"package-lock.json": lock()})
    pins = {"comparison_base": locked, "target_tip": locked, "head": locked}
    pins[missing_role] = unlocked
    data = npm.inventory(source, pins)
    assert not data["packages"]
    assert data["projects"][""][missing_role]["lock"] is None
    assert any(f"[{missing_role}]" in gap and "missing npm lockfile" in gap for gap in data["gaps"])


@pytest.mark.parametrize("field", ["dependencies", "devDependencies", "optionalDependencies",
                                  "peerDependencies", "description"])
def test_root_manifest_dependency_edits_with_the_same_lock_are_reported(source, field):
    before, after = ("Old description", "New description") if field == "description" else ({"parent": "1"}, {"parent": "2"})
    base = commit(source, {"package-lock.json": lock(), "package.json": {field: before}})
    head = commit(source, {"package.json": {field: after}})
    data = npm.inventory(source, {"comparison_base": base, "target_tip": base, "head": head})
    unit, = data["packages"].values()
    assert unit["change"] == "project-metadata"
    assert data["gaps"] == ([] if field == "description" else [
        "package.json: root dependency manifest changed without a change to the selected npm lockfile"])


def test_workspace_manifest_change_without_lock_update_is_not_silent(source):
    name = "packages/workspace/package.json"
    base = commit(source, {"package-lock.json": lock(), name: {"dependencies": {"leaf": "0.2.0"}}})
    head = commit(source, {name: {"dependencies": {"leaf": "0.3.0"}}})
    data = npm.inventory(source, {"comparison_base": base, "target_tip": base, "head": head})
    unit, = data["packages"].values()
    assert unit["change"] == "project-metadata"
    assert unit["before"]["workspace_manifests"][name] != unit["after"]["workspace_manifests"][name]
    assert data["gaps"] == [f"{name}: workspace manifest changed without a change to the selected npm lockfile"]


@pytest.mark.parametrize("pattern", ["packages/*", "./packages/**/"])
def test_new_globbed_workspace_missing_from_lockfile_is_retained(source, pattern):
    path = "packages/new/package.json"
    unrelated = "examples/new/package.json"
    base = commit(source, {"package-lock.json": lock(), "package.json": {"workspaces": [pattern]}})
    head = commit(source, {path: {"name": "new"}, unrelated: {"name": "example"}})
    data = npm.inventory(source, {"comparison_base": base, "target_tip": base, "head": head})
    unit, = data["packages"].values()
    assert unit["change"] == "project-metadata"
    assert path in unit["after"]["workspace_manifests"]
    assert unrelated not in unit["after"]["workspace_manifests"]
    assert any(path in gap and "missing from the selected npm lockfile" in gap for gap in data["gaps"])


def test_standalone_unlocked_dependency_change_is_a_gap_alongside_locked_work(source):
    unlocked = "tools/demo/package.json"
    metadata = "examples/demo/package.json"
    vendor = "node_modules/vendor/package.json"
    base = commit(source, {"package-lock.json": lock(), unlocked: {"dependencies": {"leaf": "1"}},
                           metadata: {"description": "Old"}, vendor: {"dependencies": {"leaf": "1"}}})
    head = commit(source, {"package-lock.json": lock("sha512-updated"),
                           unlocked: {"dependencies": {"leaf": "2"}},
                           metadata: {"description": "New"}, vendor: {"dependencies": {"leaf": "2"}}})
    report = npm.inventory(source, {"comparison_base": base, "target_tip": base, "head": head})
    assert any(item["change"] == "artifact-only" for item in report["packages"].values())
    assert report["gaps"] == [f"{unlocked}: dependency manifest changed without a selected npm lockfile"]


def test_index_recovery_and_scoped_invalidation_keep_unchanged_work(snapshots, monkeypatch):
    root, pins = snapshots
    directory, data = npm.initialize(root, pins)
    package = next(iter(data["packages"]))
    record = {"package": package, "name": None, "step": "usage", "status": "complete", "evidence": ["app.txt:1"]}
    write = npm.write
    with monkeypatch.context() as patch:
        def interrupt(path, value):
            if path.name == "INDEX.json":
                raise OSError("index write interrupted")
            write(path, value)

        patch.setattr(npm, "write", interrupt)
        with pytest.raises(OSError, match="index write interrupted"):
            npm.operate(root, directory, pins, record=record)
    recovered = npm.operate(root, directory, pins)
    key, = recovered["records"]
    assert recovered["records"][key] == record and package in recovered["pending_packages"]
    shared = {"package": None, "name": "paired checks", "step": "shared-check",
              "status": "gap", "evidence": ["Target environment unavailable"]}
    npm.operate(root, directory, pins, record=shared)
    outcome = npm.operate(root, directory, pins, invalidate={"records": [key], "reason": "Usage evidence changed"})
    assert outcome["shared_checks"] == [shared]
    archived, = (directory / "invalidated").iterdir()
    assert npm.read(archived)["record"] == record
    with pytest.raises(ValueError, match="Snapshot roles changed"):
        npm.operate(root, directory, {**pins, "target_tip": pins["head"]})


def test_cli_opt_out_leaves_private_storage_uncreated(source, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(source)
    monkeypatch.setattr(npm.plugin_config, "synchronize", lambda *args, **kwargs: {npm.FEATURE})
    storage = tmp_path / "outside"
    assert npm.main(["inventory", "--comparison-base", "HEAD", "--target-tip", "HEAD", "--head", "HEAD",
                     "--storage", str(storage)]) == 0
    assert json.loads(capsys.readouterr().out)["enabled"] is False and not storage.exists()
