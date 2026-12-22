"""Offline setup boundaries and interrupted preparation; never launch native agents."""

import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

import review_assignments
import review_ledger
import review_options
import review_run
import review_setup as setup
from self_check_support import language_gated_catalog


@pytest.fixture
def source(tmp_path, repository_seeds, monkeypatch):
    root = tmp_path / "source"
    shutil.copytree(repository_seeds["ReviewLedgerTests"], root)
    (root / "app.txt").write_text("after\n")
    original = review_options.plugin_config.defaults

    def defaults():
        catalog = original()
        for row in review_assignments.catalog()["categories"]:
            catalog[row["feature"]] = row["id"] in ("correctness", "security", "js-fixture")
        return catalog

    monkeypatch.setattr(review_options.plugin_config, "defaults", defaults)
    return root


@pytest.fixture
def gated_catalog():
    """Add a JavaScript-gated category to the catalog; no shipped category is gated.

    Only in-process tests may use it; a child process would not see the patch.
    """
    with language_gated_catalog(review_assignments):
        yield


def decisions_for(result, *, plain_text=True):
    decisions = setup.read(result["decisions_file"])
    decisions["objective"] = "Review the requested fixture changes"
    for group in decisions["language_groups"]:
        group.update(languages=[], evidence="Read the fixture's plain-text source")
    if plain_text and "app.txt" in result["scope"].get("language_detection", {}).get("unknown", {}):
        decisions["language_groups"].append(
            {"files": ["app.txt"], "languages": [], "evidence": "Read the fixture's plain-text source"})
    decisions["readiness"] = {
        "mode": "flat", "delegation": "Offline fake native-tool declaration, not a live-host claim",
        "collection": "Offline terminal notice fixture", "cancellation": "Offline native stop fixture",
        "worker_storage": "Fixture allows the assigned private paths",
        "requirements": "No separate governing design in this fixture",
    }
    decisions["selection"].update(
        mode="configured", evidence="Offline configured-default fixture",
        disclosure="Configured defaults; no observed worker identity until native dispatch")
    return decisions


def started(source, **kwargs):
    return setup.start(source, "HEAD", "branch:fixture", [], **kwargs)


def test_setup_freezes_bound_launches_without_changing_source(source):
    before = review_ledger.fingerprint(None, source)
    result = started(source)
    decisions = decisions_for(result)
    manifest = setup.finish(result["setup_file"], decisions)
    plan = setup.read(manifest["plan"])
    review_assignments.verify_plan(plan)
    assert set(plan["required"]) == {"correctness", "security"}
    assert plan["request"]["files"] == ["app.txt"]
    assert manifest["delivery"] == "prepared"
    assert manifest["selection"] == decisions["selection"]
    assert manifest["readiness"] == decisions["readiness"]
    state = review_run.load(manifest["run_log"])
    assert set(state["assignments"]) == {"correctness-initial", "security-initial"}
    for row in manifest["launches"]:
        packet = setup.read(row["packet"])
        review_assignments.verify_packet(plan, packet)
        assert packet["scope_files"] == ["app.txt"]
        binding = json.loads(row["prompt"].splitlines()[0].split("=", 1)[1])
        assert binding == {"packet": row["packet"], "role": "category-reviewer"}
        assert row["result_file"] == packet["result_file"]
        assert not Path(row["result_file"]).exists()
        assert "Compaction continues this same assignment" in packet["execution_instructions"]["contract"]
        assert state["assignments"][row["assignment"]]["worker"] is None
    assert review_ledger.fingerprint(None, source) == before


def test_resume_preserves_identity_and_registered_workers(source):
    result = started(source)
    decisions = decisions_for(result)
    first = setup.finish(result["setup_file"], decisions)
    log = Path(first["run_log"])
    review_run.record(log, {
        "id": "native-register", "type": "register",
        "data": {"assignment": "correctness-initial", "worker": "actual-native-fixture-id",
                 "source": "Offline native dispatch result"},
    })
    original = log.read_bytes()
    second = setup.finish(result["setup_file"], decisions)
    assert second["plan_identity"] == first["plan_identity"]
    assert second["launches"] == first["launches"]
    assert second["delivery"] == "resume-reconcile-native-state"
    assert log.read_bytes() == original
    inspected = setup.inspect(result["setup_file"])
    assert inspected["assignments"]["correctness-initial"]["worker"] == "actual-native-fixture-id"
    changed = copy.deepcopy(decisions)
    changed["objective"] = "Different review"
    with pytest.raises(ValueError, match="Prepared decisions changed"):
        setup.finish(result["setup_file"], changed)
    assert log.read_bytes() == original


def test_interrupted_reservations_recover_same_plan(source, monkeypatch):
    result = started(source)
    decisions = decisions_for(result)
    original = review_run.record
    count = 0

    def fail_second(log, event):
        nonlocal count
        count += 1
        if count == 2:
            raise OSError("fixture disk unavailable")
        return original(log, event)

    with monkeypatch.context() as patch:
        patch.setattr(review_run, "record", fail_second)
        with pytest.raises(OSError, match="disk unavailable"):
            setup.finish(result["setup_file"], decisions)
    retained = setup.inspect(result["setup_file"])
    identity = setup.read(retained["plan"])["identity"]
    manifest = setup.finish(result["setup_file"], decisions)
    assert manifest["plan_identity"] == identity
    state = review_run.load(manifest["run_log"])
    assert len(state["assignments"]) == 2
    assert Path(manifest["run_log"]).read_text().count('"type":"reserve"') == 2


def test_invalid_decisions_recover_without_allocating_a_plan(source):
    result = started(source)
    decisions = decisions_for(result)
    decisions["language_groups"] = [{"files": ["app.txt"], "languages": None, "evidence": "Read fixture"}]
    with pytest.raises(ValueError, match="needs a list"):
        setup.finish(result["setup_file"], decisions)
    assert setup.inspect(result["setup_file"])["plan"] is None
    decisions["language_groups"][0]["languages"] = []
    assert setup.finish(result["setup_file"], decisions)["delivery"] == "prepared"


def test_detected_inventory_selects_same_categories_as_manual_evidence(source, gated_catalog):
    bodies = {
        "src/app.js": "export function app() { return 1 }\n",
        "src/app.jsx": "const app = <Widget />;\n",
        "src/app.ts": "export interface Widget { value: string }\n",
        "src/app.tsx": "const app: Widget = <Panel />;\n",
        "src/type-binding.js": 'import type from "./values";\n',
        "src/type-only.js": 'import type { Widget } from "./types";\n',
        "src/types.ts": 'export type { Widget } from "./types";\n',
        "src/app.py": "def app():\n    return 1\n",
        "src/view.html": "<script type=module>export const app = 1;</script>",
        "src/view.vue": "<script setup lang=ts>let app: number = 1</script>",
        "src/view.svelte": "<script lang=coffee>app = -> 1</script>",
        "src/mixed.html": "<script>const x = 1;</script><script lang=coffee>x = -> 1</script>",
        "src/styled.html": "<script>const x = 1;</script><style>p { color: red }</style>",
        "src/styled.vue": '<template><p style="color: red">Text</p></template><script>const x = 1;</script>',
        "src/style-dialect.svelte": "<script>const x = 1;</script><style lang=scss>p { color: red }</style>",
        "src/style-example.html": "<!-- <style>example</style> --><script>const x = 1;</script>",
        "src/misleading.js": "export interface Widget { value: string }\n",
        "src/script": "#!/usr/bin/env python3\nimport sys\n",
        "src/ambiguous": "run()\n",
        "src/attributed.js": "const app = 1;\n",
        ".gitattributes": "src/attributed.js linguist-language=TypeScript\n",
    }
    (source / "src").mkdir()
    for name, body in bodies.items():
        (source / name).write_text(body)
    expected = {
        "src/app.js": ["javascript"], "src/app.jsx": ["javascript"], "src/app.ts": ["typescript"],
        "src/app.tsx": ["typescript"], "src/app.py": ["python"], "src/view.html": ["html", "javascript"],
        "src/view.vue": ["typescript", "vue"], "src/script": ["python"],
        "src/type-binding.js": ["javascript"], "src/types.ts": ["typescript"],
        "src/style-example.html": ["html", "javascript"],
    }
    automatic = started(source)
    proposed = decisions_for(automatic, plain_text=False)
    assert proposed["language_groups"] == []
    detection = automatic["scope"]["language_detection"]
    assert {name: record["languages"] for name, record in detection["records"].items()} == expected
    assert "conflicts" in detection["unknown"]["src/attributed.js"]
    assert "conflicts" in detection["unknown"]["src/type-only.js"]
    for name in ("src/styled.html", "src/styled.vue", "src/style-dialect.svelte"):
        assert "style" in detection["unknown"][name]
    assert set(detection["unknown"]) == set(automatic["scope"]["files"]) - expected.keys()
    plan = setup.read(setup.finish(automatic["setup_file"], proposed)["plan"])
    assert set(plan["required"]) == {"correctness", "security", "js-fixture"}
    assert plan["packets"]["js-fixture"]["technical_applicability"]["matching_files"] == [
        "src/app.js", "src/app.jsx", "src/style-example.html", "src/type-binding.js", "src/view.html"]

    manual = started(source)
    judgment = decisions_for(manual, plain_text=False)
    judgment["language_groups"] = [
        {"files": [name], "languages": languages, "evidence": "Independently read the fixture source"}
        for name, languages in expected.items()
    ]
    other = setup.read(setup.finish(manual["setup_file"], judgment)["plan"])
    assert other["technical_applicability"] == plan["technical_applicability"]


def test_deleted_evidence_unknown_recovery_and_source_configuration_drift(source, gated_catalog):
    (source / "removed.jsx").write_text("const app = <Panel />;\n")
    (source / ".gitattributes").write_text("*.jsx linguist-language=JavaScript\n")
    review_ledger.git(source, ["add", "removed.jsx", ".gitattributes"])
    review_ledger.git(source, ["commit", "-qm", "Pin comparison language evidence"])
    (source / "removed.jsx").unlink()
    (source / ".gitattributes").write_text("*.jsx linguist-language=TypeScript\n")
    result = started(source, files=["removed.jsx"])
    detected = result["scope"]["language_detection"]["records"]["removed.jsx"]
    assert "linguist-language=javascript" in detected["evidence"] and "comparison blob" in detected["evidence"]
    manifest = setup.finish(result["setup_file"], decisions_for(result))
    plan = setup.read(manifest["plan"])
    frozen = plan["request"]["language_inventory"]
    assert list(frozen.values()) == [detected]
    assert plan["technical_applicability"]["js-fixture"]["matching_files"] == list(frozen)
    (source / ".gitattributes").write_text("*.jsx linguist-language=Vue\n")
    with pytest.raises(ValueError, match="Source snapshot changed"):
        setup.finish(result["setup_file"], decisions_for(result))
    assert setup.read(manifest["plan"])["request"]["language_inventory"] == frozen

    unknown = started(source, files=["app.txt"])
    first = setup.finish(unknown["setup_file"], decisions_for(unknown, plain_text=False))
    assert first["deferred_categories"] == ["js-fixture"]
    assert {item["category"] for item in first["launches"]} == {"correctness", "security"}
    correction = started(source, files=["app.txt"])
    judgment = decisions_for(correction)
    judgment["language_groups"] = [{"files": ["app.txt"], "languages": [], "evidence": "Read plain-text fixture"}]
    corrected = setup.read(setup.finish(correction["setup_file"], judgment)["plan"])
    assert corrected["technical_applicability"]["js-fixture"]["status"] == "not_applicable"


def test_detection_empty_scope_and_opt_out(source, gated_catalog, monkeypatch):
    empty = started(source, files=[".gitignore"])
    assert empty["scope"]["language_detection"] == {"records": {}, "unknown": {}}
    assert not setup.read(empty["decisions_file"])["language_groups"]
    settings = review_options.plugin_config
    root = source.parent / "settings"
    monkeypatch.setenv("COPILOT_HOME", str(root))
    config, _ = settings.paths(str(source))["copilot"]
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text('{"features": {"review-source-languages": false}}')
    (source / "app.js").write_text("const app = 1;\n")
    fallback = started(source, files=["app.js"])
    assert "language_detection" not in fallback["scope"]
    decisions = decisions_for(fallback)
    decisions["language_groups"][0].update(languages=["javascript"], evidence="Read the app declaration")
    plan = setup.read(setup.finish(fallback["setup_file"], decisions)["plan"])
    assert plan["technical_applicability"]["js-fixture"]["status"] == "applicable"


def test_snapshot_drift_does_not_replace_prepared_work(source):
    result = started(source)
    decisions = decisions_for(result)
    manifest = setup.finish(result["setup_file"], decisions)
    before = Path(manifest["run_log"]).read_bytes()
    (source / "app.txt").write_text("concurrent change\n")
    with pytest.raises(ValueError, match="Source snapshot changed"):
        setup.finish(result["setup_file"], decisions)
    assert Path(manifest["run_log"]).read_bytes() == before
    (source / "app.txt").write_text("after\n")
    assert setup.finish(result["setup_file"], decisions)["plan_identity"] == manifest["plan_identity"]


def test_deleted_and_symlink_inputs_are_readable_without_following_targets(source, tmp_path):
    import review_work

    (source / "app.txt").unlink()
    outside = tmp_path / "outside.txt"
    outside.write_text("not in the snapshot\n")
    (source / "pointer").symlink_to(outside)
    result = started(source)
    manifest = setup.finish(result["setup_file"], decisions_for(result))
    plan = setup.read(manifest["plan"])
    files = plan["request"]["files"]
    assert len(files) == 2
    assert all(Path(path).is_relative_to(Path(manifest["records"]["scratch_directory"])) for path in files)
    assert {Path(path).read_text() for path in files} == {"before\n", str(outside)}
    assert any("original path app.txt" in item for item in plan["request"]["constraints"])
    assert any("not target content" in item for item in plan["request"]["constraints"])
    assert outside.read_text() == "not in the snapshot\n"
    packet = setup.read(manifest["launches"][0]["packet"])
    for path in files:
        assert review_work.source(packet, path)["lines"] >= 1
    state = setup.load(result["setup_file"])
    assert setup.verify_sources(state)["source_integrity"] == "unchanged"
    original = Path(files[0]).read_bytes()
    Path(files[0]).write_text("corrupted private source")
    with pytest.raises(ValueError, match="baseline/link source changed"):
        setup.verify_sources(state)
    Path(files[0]).write_bytes(original)
    assert setup.verify_sources(state)["source_integrity"] == "unchanged"


def test_pinned_head_base_and_explicit_scope(source):
    (source / "new.py").write_text("value = 1\n")
    (source / "ignored.txt").write_text("excluded\n")
    head = review_ledger.snapshot(source)["head"]
    result = started(source, files=["new.py"], head=head)
    assert result["scope"]["base"] == head
    assert set(result["scope"]["files"]) == {"new.py"}
    for kwargs, message in (
        ({"head": "wrong-head"}, "Requested head"),
        ({"files": ["../outside"]}, "inside the worktree"),
        ({"files": ["ignored.txt"]}, "excluded from the snapshot"),
    ):
        with pytest.raises(ValueError, match=message):
            started(source, **kwargs)
    all_files = started(source, all_files=True)
    assert ".gitignore" in all_files["scope"]["files"]
    assert "ignored.txt" not in all_files["scope"]["files"]

@pytest.mark.parametrize("recovery", ["none", "pull-ref", "interrupted", "mid-blob"])
def test_pr_source_preserves_original_commits_without_touching_the_callers_worktree(
        source, tmp_path, monkeypatch, recovery):
    import review_comments
    import review_inputs

    remote = tmp_path / "remote"
    shutil.copytree(source, remote)
    base = review_ledger.git(remote, ["rev-parse", "HEAD"]).decode().strip()
    (remote / "tracked.secret").write_bytes(b"tracked despite global excludes\x00\n")
    (remote / ".gitattributes").write_text("app.txt export-ignore\n")
    (remote / "pointer").symlink_to("missing")
    (remote / "script.sh").write_text("exit 0\n")
    (remote / "script.sh").chmod(0o755)
    review_ledger.git(remote, ["add", "-f", "app.txt", "tracked.secret", ".gitattributes", "pointer", "script.sh"])
    review_ledger.git(remote, ["commit", "-qm", "PR source fixture"])
    head = review_ledger.git(remote, ["rev-parse", "HEAD"]).decode().strip()
    review_ledger.git(remote, ["update-ref", "refs/pull/123/head", head])
    url = "https://github.com/fixture/project/pull/123"
    original = review_comments.command
    commands = []

    def command(argv, **kwargs):
        commands.append(argv)
        if argv[:3] == ["gh", "pr", "view"]:
            assert argv[3] == "123" and argv[-2:] == ["--repo", "fixture/project"]
            return json.dumps({"url": url, "headRefOid": head, "baseRefOid": base,
                               "baseRefName": "main"}).encode()
        if argv[:2] == ["git", "fetch"] and argv[-1] == head and recovery == "pull-ref":
            raise review_comments.ApiError("Direct object fetch unavailable", None)
        argv = [str(remote) if arg == "https://github.com/fixture/project.git" else arg for arg in argv]
        return original(argv, **kwargs)

    monkeypatch.setattr(review_comments, "command", command)
    before = review_ledger.fingerprint(None, source)
    branches = review_ledger.git(source, ["show-ref"])
    if recovery == "interrupted":
        write = setup.review_pr_source.write_blobs

        def interrupt(*args):
            write(*args)
            raise OSError("Interrupted before retaining source receipt")

        with monkeypatch.context() as patch:
            patch.setattr(setup.review_pr_source, "write_blobs", interrupt)
            with pytest.raises(OSError, match="Interrupted"):
                setup.start(source, None, url, [], head=head)
    if recovery == "mid-blob":
        write_bytes = Path.write_bytes

        def interrupt_blob(path, body):
            if body == b"after\n":
                write_bytes(path, body[:2])
                raise OSError("Interrupted mid-blob")
            return write_bytes(path, body)

        with monkeypatch.context() as patch:
            patch.setattr(Path, "write_bytes", interrupt_blob)
            with pytest.raises(OSError, match="Interrupted mid-blob"):
                setup.start(source, None, url, [], head=head)
    result = setup.start(source, None, url, [], head=head)
    scope = result["scope"]
    assert scope["head"] == head and scope["base"] == base
    assert scope["pr"]["url"] == url
    assert scope["pr"]["head"] == head and scope["pr"]["base"] == base
    root = Path(scope["root"])
    assert root != source and not root.is_relative_to(source)
    assert (root / "app.txt").read_text() == "after\n"
    assert (root / "tracked.secret").read_bytes() == (remote / "tracked.secret").read_bytes()
    assert (root / "script.sh").stat().st_mode & 0o111
    assert os.readlink(root / "pointer") == "missing"
    assert review_ledger.git(root, ["rev-parse", "HEAD"]).decode().strip() == head
    assert not review_ledger.git(root, ["status", "--porcelain"]).strip()
    assert review_ledger.fingerprint(None, source) == before
    assert review_ledger.git(source, ["show-ref"]) == branches
    assert not any("checkout" in argv or "switch" in argv or "worktree" in argv for argv in commands)
    manifest = setup.finish(result["setup_file"], decisions_for(result))
    assert setup.read(manifest["plan"])["request"]["root"] == str(root)
    assert setup.verify_sources(setup.load(result["setup_file"]))["source_integrity"] == "unchanged"
    bundle = tmp_path / "inputs.json"
    review_inputs.freeze(result["setup_file"], bundle)
    assert review_inputs.reuse(bundle)["plan_identity"] != manifest["plan_identity"]
    assert review_ledger.fingerprint(None, source) == before
    (root / "app.txt").write_text("changed private source\n")
    with pytest.raises(ValueError, match="Pinned PR source changed"):
        setup.start(source, None, url, [], head=head)


@pytest.mark.parametrize("caller_repo,pr_repo,same_repository,path_kind", [
    ("fixture/project", "fixture/project", True, "relative"),
    ("fixture/project", "fixture/project", True, "absolute"),
    ("FIXTURE/project", "fixture/project", True, "absolute"),
    ("other/project", "fixture/project", False, "relative"),
    ("other/project", "fixture/project", False, "absolute"),
])
def test_pr_filters_preserve_caller_paths_only_for_the_same_repository(
        source, tmp_path, monkeypatch, caller_repo, pr_repo, same_repository, path_kind):
    import review_inputs

    (source / "pkg").mkdir()
    (source / "pkg/app.txt").write_text("package\n")
    remote = tmp_path / "remote"
    shutil.copytree(source, remote)
    base = review_ledger.git(remote, ["rev-parse", "HEAD"]).decode().strip()
    review_ledger.git(remote, ["add", "app.txt", "pkg/app.txt"])
    review_ledger.git(remote, ["commit", "-qm", "PR filter fixture"])
    head = review_ledger.git(remote, ["rev-parse", "HEAD"]).decode().strip()
    review_ledger.git(source, ["remote", "add", "origin", f"git@github.com:{caller_repo}.git"])
    facts = {"url": f"https://github.com/{pr_repo}/pull/123", "repository": pr_repo,
             "number": 123, "head": head, "base": base, "merge_base": base}
    monkeypatch.setattr(setup.review_pr_source, "prepare", lambda *args, **kwargs: (remote, facts))
    before = review_ledger.fingerprint(None, source)
    path = str(source / "pkg/app.txt") if path_kind == "absolute" else "app.txt"
    if path_kind == "absolute" and not same_repository:
        with pytest.raises(ValueError, match="scope|repository|worktree"):
            setup.start(source / "pkg", None, facts["url"], [], files=[path])
        return
    result = setup.start(source / "pkg", None, facts["url"], [], files=[path])
    assert setup.review_records.repository(source)["key"] == review_ledger.digest(
        ("github.com/" + caller_repo).encode())
    expected = "pkg/app.txt" if same_repository else "app.txt"
    assert list(result["scope"]["files"]) == [expected]
    assert result["scope"]["path_filters"] == [expected]
    setup.finish(result["setup_file"], decisions_for(result))
    bundle = tmp_path / "input.json"
    review_inputs.freeze(result["setup_file"], bundle)
    review_inputs.reuse(bundle)
    assert review_ledger.fingerprint(None, source) == before


@pytest.mark.parametrize("base_ref", ["fixture-base", "HEAD", "caller-only"])
def test_explicit_pr_base_is_resolved_in_the_caller_repository(source, tmp_path, monkeypatch, base_ref):
    base = review_ledger.git(source, ["rev-parse", "HEAD"]).decode().strip()
    review_ledger.git(source, ["update-ref", "refs/heads/fixture-base", base])
    remote = tmp_path / "remote"
    shutil.copytree(source, remote)
    review_ledger.git(remote, ["add", "app.txt"])
    review_ledger.git(remote, ["commit", "-qm", "PR base fixture"])
    head = review_ledger.git(remote, ["rev-parse", "HEAD"]).decode().strip()
    review_ledger.git(remote, ["update-ref", "-d", "refs/heads/fixture-base"])
    facts = {"url": "https://github.com/fixture/project/pull/123", "repository": "fixture/project",
             "number": 123, "head": head, "base": base, "merge_base": base}
    if base_ref == "caller-only":
        (source / "app.txt").write_text("local comparison\n")
        review_ledger.git(source, ["add", "app.txt"])
        review_ledger.git(source, ["commit", "-qm", "Local comparison commit"])
        base = review_ledger.git(source, ["rev-parse", "HEAD"]).decode().strip()
        review_ledger.git(source, ["update-ref", "refs/heads/caller-only", base])
        assert not setup.review_pr_source.comments.commit_available(remote, base)
    monkeypatch.setattr(setup.review_pr_source, "prepare", lambda *args, **kwargs: (remote, facts))
    before = review_ledger.fingerprint(None, source)
    result = setup.start(source, base_ref, facts["url"], [])
    assert result["scope"]["base"] == base
    assert list(result["scope"]["files"]) == ["app.txt"]
    assert review_ledger.fingerprint(None, source) == before


def test_pr_source_opt_out_keeps_local_review_without_fetch_or_branch_switch(source, monkeypatch):
    defaults = review_options.plugin_config.defaults
    monkeypatch.setattr(review_options.plugin_config, "defaults",
                        lambda: {**defaults(), "review-pr-source": False})
    monkeypatch.setattr(setup.review_pr_source, "prepare",
                        lambda *args, **kwargs: pytest.fail("Disabled source preparation ran"))
    result = setup.start(source, "HEAD", "https://github.com/fixture/project/pull/123", [])
    assert result["scope"]["root"] == str(source)
    assert "pr" not in result["scope"]


def test_storage_refuses_repository_and_symlink_destinations(source, tmp_path, monkeypatch):
    monkeypatch.setattr(setup.review_records, "initialize", lambda *args: {"enabled": False})
    with pytest.raises(review_ledger.LedgerError, match="outside"):
        started(source, scratch_parent=source)
    result = started(source, scratch_parent=tmp_path)
    reports = Path(setup.load(result["setup_file"])["records"]["scratch_directory"])
    reports.rmdir()
    reports.symlink_to(source, target_is_directory=True)
    before = set(source.iterdir())
    with pytest.raises(review_ledger.LedgerError, match="Symlink"):
        setup.finish(result["setup_file"], decisions_for(result))
    assert set(source.iterdir()) == before


@pytest.mark.parametrize("feature", ["review-records", "review-run-log", "review-setup", "skill:review-code"])
def test_feature_opt_outs_are_independent(source, feature, monkeypatch):
    original = review_options.plugin_config.defaults

    def defaults():
        catalog = original()
        catalog[feature] = False
        return catalog

    monkeypatch.setattr(review_options.plugin_config, "defaults", defaults)
    result = started(source)
    if feature in ("review-setup", "skill:review-code"):
        assert result["enabled"] is False
        assert result["skill_enabled"] is (feature != "skill:review-code")
        assert not list(Path(os.environ["XDG_STATE_HOME"]).rglob("RUN.json"))
        return
    manifest = setup.finish(result["setup_file"], decisions_for(result))
    assert len(manifest["launches"]) == 2
    assert manifest["records"]["enabled"] is (feature != "review-records")
    assert (manifest["run_log"] is None) is (feature == "review-run-log")
    if feature == "review-records":
        assert not list(Path(os.environ["XDG_STATE_HOME"]).rglob("RUN.json"))
        shutil.rmtree(manifest["records"]["directory"])


def test_archive_failure_falls_back_without_repeating_scope(source, tmp_path, monkeypatch):
    def unavailable(*args):
        raise OSError("fixture archive unavailable")

    monkeypatch.setattr(setup.review_records, "initialize", unavailable)
    result = started(source, scratch_parent=tmp_path)
    manifest = setup.finish(result["setup_file"], decisions_for(result))
    assert manifest["records"]["enabled"] is False
    assert "archive unavailable" in manifest["limitations"][0]
    assert len(manifest["launches"]) == 2
    assert setup.finish(result["setup_file"], decisions_for(result))["plan_identity"] == manifest["plan_identity"]


def test_project_standards_are_copied_by_code_and_frozen(source, tmp_path):
    standard = tmp_path / "standard.md"
    standard.write_text("Approved fixture requirement.\nUnrelated security purpose.\n")
    result = started(source)
    decisions = decisions_for(result)
    decisions["project_sources"] = [{
        "category": "correctness", "path": str(standard),
        "applicability": "Fixture app", "exceptions": [], "ranges": [{"start": 1, "end": 1}],
    }]
    manifest = setup.finish(result["setup_file"], decisions)
    plan = setup.read(manifest["plan"])
    sources = plan["packets"]["correctness"]["instruction_set"]["project_sources"]
    assert sources[0]["content"] == "Approved fixture requirement.\n"
    assert sources[0]["source_identity"] == review_ledger.digest(standard.read_bytes())
    assert plan["packets"]["security"]["instruction_set"]["project_sources"] == []
    standard.unlink()
    assert setup.finish(result["setup_file"], decisions)["plan_identity"] == plan["identity"]


def test_explicit_choices_and_sweep_order_are_preserved(source):
    result = setup.start(source, "HEAD", "fixture", [
        "--reviewer-model", "explicit-fixture", "--strategy", "sweep-first", "--checks", "source"])
    decisions = decisions_for(result)
    with pytest.raises(ValueError, match="Explicit reviewer model"):
        setup.finish(result["setup_file"], decisions)
    decisions["selection"]["roles"]["reviewer"]["model"] = "explicit-fixture"
    decisions["selection"]["mode"] = "mixed"
    manifest = setup.finish(result["setup_file"], decisions)
    launch = {row["category"]: row for row in manifest["launches"]}
    assert launch["correctness"]["after"] == []
    assert launch["security"]["after"] == ["correctness-initial"]
    assert all(setup.read(row["packet"])["checks"] == "source" for row in manifest["launches"])


def test_option_context_and_package_configuration_are_preserved(source):
    project = source / "package"
    setting = project / ".github/copilot/ioncache-ai-tools.local.json"
    setting.parent.mkdir(parents=True)
    setting.write_text('{"features":{"review-targeted-checks":false}}')
    result = setup.start(project, "HEAD", "fixture", [], option_context={
        "choices": {"reviewer_model": {"value": "conversation-model", "source": "Explicit user choice"}}})
    assert result["review_options"]["effective_checks"] == "source"
    assert result["review_options"]["roles"]["reviewer"]["model"] == "conversation-model"
    assert result["review_options"]["configuration"]["project"] == str(project)
    assert result["scope"]["root"] == str(source)
    assert result["review_options"]["option_sources"]["reviewer_model"] == "Explicit user choice"
    with pytest.raises(ValueError, match="context must contain"):
        setup.start(project, "HEAD", "fixture", [], option_context=[])


def test_configured_selection_cannot_introduce_an_automatic_override(source):
    result = setup.start(source, "HEAD", "fixture", ["--model-selection", "configured"])
    decisions = decisions_for(result)
    decisions["selection"]["roles"]["reviewer"]["model"] = "unrequested-model"
    with pytest.raises(ValueError, match="must not introduce overrides"):
        setup.finish(result["setup_file"], decisions)
    assert setup.inspect(result["setup_file"])["plan"] is None
    decisions["selection"]["roles"]["reviewer"]["model"] = None
    assert setup.finish(result["setup_file"], decisions)["delivery"] == "prepared"


@pytest.mark.process
def test_cli_preparation_and_resume_use_the_same_launch_manifest(source, tmp_path):
    script = Path(setup.__file__)
    began = subprocess.run(
        [sys.executable, "-B", str(script), "start", "--root", str(source),
         "--base", "HEAD", "--target", "branch:fixture", "--", "--model-selection", "configured"],
        cwd=source, capture_output=True, text=True)
    assert began.returncode == 0, began.stderr
    result = json.loads(began.stdout)
    decisions = decisions_for(result)
    setup.save(Path(result["decisions_file"]), decisions)
    command = [sys.executable, "-B", str(script), "finish", result["setup_file"],
               "--decisions", result["decisions_file"]]
    first = subprocess.run(command, cwd=source, capture_output=True, text=True)
    assert first.returncode == 0, first.stderr
    second = subprocess.run(command, cwd=source, capture_output=True, text=True)
    assert second.returncode == 0, second.stderr
    manifest, resumed = json.loads(first.stdout), json.loads(second.stdout)
    assert manifest["plan_identity"] == resumed["plan_identity"]
    assert manifest["launches"] == resumed["launches"]
    assert resumed["delivery"] == "resume-reconcile-native-state"
    assert setup.inspect(result["setup_file"])["assignments"]
    assert not list(source.glob("*-packet.json"))


@pytest.mark.process
def test_cli_help_and_invalid_metadata_do_not_create_records(source, tmp_path):
    script = Path(setup.__file__)
    help_result = subprocess.run(
        [sys.executable, "-B", str(script), "--help"], cwd=source, capture_output=True, text=True)
    assert help_result.returncode == 0
    assert "start" in help_result.stdout
    invalid = subprocess.run(
        [sys.executable, "-B", str(script), "start", "--root", str(source),
         "--base", "missing-ref", "--target", "fixture"],
        cwd=source, capture_output=True, text=True)
    assert invalid.returncode == 2
    assert "review-setup:" in invalid.stderr
    assert not list(tmp_path.rglob("setup.json"))
