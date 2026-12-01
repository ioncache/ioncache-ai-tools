"""Exercise the ordinary review entry, including racing preparation and native routing."""

import copy
import json
from pathlib import Path
import sys

import pytest

import review_entry as entry
import review_dispatch
import review_run
import review_setup as setup
from review_dispatch_self_check import Fixture
from review_runner_self_check import install_launch, native
from review_setup_self_check import decisions_for, source


def start(source, **kwargs):
    return entry.start(source, "HEAD", "fixture", [], host="claude",
                       intent=kwargs.pop("intent", "Review the fixture"), **kwargs)


def test_concurrent_preparation_reuses_one_definition_not_workers_or_results(source):
    first, second = start(source), start(source)
    original, alternative = decisions_for(first), decisions_for(second)
    original["project_sources"] = [{"category": "correctness", "path": str(source / "app.txt"),
                                    "applicability": "Fixture requirements", "exceptions": []}]
    alternative["project_sources"] = [{"category": "security", "path": str(source / "app.txt"),
                                       "applicability": "Different coordinator choice", "exceptions": []}]
    a = entry.prepare(first["setup_file"], original)
    b = entry.prepare(second["setup_file"], alternative)
    assert a["input_bundle"] == b["input_bundle"]
    assert a["plan_identity"] != b["plan_identity"]
    assert setup.read(a["plan"])["request"]["project_sources"] == setup.read(b["plan"])["request"]["project_sources"]
    assert setup.read(Path(second["setup_file"]).parent / "proposed-decisions.json") == alternative
    assert all(row["worker"] is None for row in review_run.load(b["run_log"])["assignments"].values())
    assert {row["result_file"] for row in a["launches"]}.isdisjoint(
        row["result_file"] for row in b["launches"])
    third = start(source)
    assert third["status"] == "inputs-reused"
    assert setup.read(third["decisions_file"])["project_sources"] == original["project_sources"]
    assert entry.prepare(third["setup_file"], setup.read(third["decisions_file"]))["input_bundle"] == a["input_bundle"]


def test_entry_routes_normal_run_through_real_runner_and_keeps_resume_idempotent(
        source, native, monkeypatch, capsys):
    started = start(source)
    decisions = decisions_for(started)
    setup.save(Path(started["decisions_file"]), decisions)
    manifest = entry.prepare(started["setup_file"], decisions)
    review = Fixture(source, manifest=manifest)
    launches = install_launch(monkeypatch, review)
    monkeypatch.setattr(entry, "native_profile", lambda host: native)
    args = ["run", started["setup_file"], "--decisions", started["decisions_file"]]
    assert entry.main(args) == 0
    output = capsys.readouterr().out
    assert len(launches) == 5
    assert "## Findings" in output and "Canonical report:" in output
    assert "| Input definition | " + manifest["input_bundle"] + " |" in output
    assert "Input definition: " + manifest["input_bundle"] in output
    route = setup.read(Path(started["setup_file"]).parent / "execution-route.json")
    assert route["mode"] == "native-cli"
    assert route["profile"] == native
    assert (review.private / "runner/comparison.json").exists()
    assert setup.read(review.private / "runner/comparison.json")["context"]["input_definition"] == manifest["input_bundle"]
    before = Path(manifest["run_log"]).read_bytes()
    assert entry.main(args) == 0
    assert capsys.readouterr().out == output
    assert len(launches) == 5 and Path(manifest["run_log"]).read_bytes() == before


def test_missing_cli_leaves_executable_direct_fallback_and_rechecks_after_repair(source, monkeypatch):
    started = start(source)
    manifest = entry.prepare(started["setup_file"], decisions_for(started))

    def unavailable(host):
        raise FileNotFoundError("offline missing CLI")

    monkeypatch.setattr(entry, "native_profile", unavailable)
    route = entry.route(manifest, "claude")
    assert route["mode"] == "direct"
    assert "offline missing CLI" in route["reason"]
    assert route["next_command"][-1] == manifest["manifest_file"]
    assert review_dispatch.main(route["next_command"][3:]) == 0
    assert all(row["worker"] is None for row in review_run.load(manifest["run_log"])["assignments"].values())
    monkeypatch.setattr(entry, "native_profile", lambda host: {"host": host})
    assert entry.route(manifest, "claude")["mode"] == "native-cli"
    review_run.record(manifest["run_log"], {"id": "native-direct", "type": "register", "data": {
        "assignment": "correctness-initial", "worker": "direct-owned", "source": "Offline native tool"}})
    assert entry.route(manifest, "claude")["mode"] == "direct"


@pytest.mark.parametrize("change", ["intent", "source", "fresh"])
def test_changed_request_or_explicit_fresh_inputs_never_reuses_previous_definition(source, change):
    first = start(source)
    a = entry.prepare(first["setup_file"], decisions_for(first))
    kwargs = {}
    if change == "intent":
        kwargs["intent"] = "Review the fixture without executing checks"
    elif change == "source":
        (source / "app.txt").write_text("different request source\n")
    else:
        kwargs["fresh_inputs"] = True
    second = start(source, **kwargs)
    assert second["status"] == "needs-decisions"
    b = entry.prepare(second["setup_file"], decisions_for(second))
    assert a["input_cohort"] != b["input_cohort"]


def test_external_requirements_drift_requires_distinct_inputs_not_silent_reuse(source, tmp_path):
    document = tmp_path / "requirements.txt"
    document.write_text("Original requirements\n")
    first = start(source)
    decisions = decisions_for(first)
    decisions["project_sources"] = [{"category": "correctness", "path": str(document),
                                    "applicability": "All fixture behavior", "exceptions": []}]
    manifest = entry.prepare(first["setup_file"], decisions)
    before = Path(manifest["run_log"]).read_bytes()
    document.write_text("Changed requirements\n")
    with pytest.raises(ValueError, match="governing sources changed"):
        start(source)
    fresh = start(source, fresh_inputs=True)
    assert entry.prepare(fresh["setup_file"], decisions_for(fresh))["input_cohort"] != manifest["input_cohort"]
    assert Path(manifest["run_log"]).read_bytes() == before


@pytest.mark.parametrize("feature", ["review-input-reuse", "review-runner"])
def test_new_entry_preserves_independent_opt_outs(source, monkeypatch, feature):
    defaults = setup.review_options.plugin_config.defaults
    monkeypatch.setattr(setup.review_options.plugin_config, "defaults",
                        lambda: {**defaults(), feature: False})
    a, b = start(source), start(source)
    first = entry.prepare(a["setup_file"], decisions_for(a))
    second = entry.prepare(b["setup_file"], decisions_for(b))
    if feature == "review-input-reuse":
        assert first["input_cohort"] != second["input_cohort"]
    else:
        assert first["input_bundle"] == second["input_bundle"]
        monkeypatch.setattr(entry, "native_profile",
                            lambda host: pytest.fail("Disabled runner must not inspect a native executable"))
        assert entry.route(first, "claude")["mode"] == "direct"


def test_interrupted_entry_recovers_same_manifest_and_bundle(source, monkeypatch):
    started = start(source)
    decisions = decisions_for(started)
    retain = setup.retain

    def interrupted(path, value):
        if path.name == "input-bundle.json":
            raise OSError("offline interrupted entry after freeze")
        return retain(path, value)

    with monkeypatch.context() as patch:
        patch.setattr(setup, "retain", interrupted)
        with pytest.raises(OSError, match="interrupted entry"):
            entry.prepare(started["setup_file"], decisions)
    before = setup.inspect(started["setup_file"])
    result = entry.prepare(started["setup_file"], decisions)
    assert result["manifest_file"] == str(Path(before["records"]["scratch_directory"]) / "launches.json")
    assert len(review_run.load(result["run_log"])["assignments"]) == 2
    assert entry.prepare(started["setup_file"], copy.deepcopy(decisions))["plan_identity"] == result["plan_identity"]


@pytest.mark.process
@pytest.mark.parametrize("missing", [False, True])
def test_native_readiness_uses_only_executable_version_and_help(tmp_path, monkeypatch, missing):
    executable = tmp_path / "claude"
    calls = tmp_path / "calls.jsonl"
    flags = "--output-format --permission-mode --tools --disallowedTools --session-id"
    if missing:
        flags = flags.replace("--permission-mode", "")
    executable.write_text(
        "#!" + sys.executable + "\n"
        "import json, sys\n"
        f"with open({str(calls)!r}, 'a') as log: log.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "assert sys.argv[1:] in (['--version'], ['--help']), 'No model probe is authorized'\n"
        f"print('offline-cli' if sys.argv[1:] == ['--version'] else {flags!r})\n")
    executable.chmod(0o700)
    monkeypatch.setattr(entry.review_process.shutil, "which", lambda host: str(executable))
    if missing:
        with pytest.raises(ValueError, match="lacks required flags: --permission-mode"):
            entry.native_profile("claude")
    else:
        assert entry.native_profile("claude")["version"] == "offline-cli"
    assert [json.loads(line) for line in calls.read_text().splitlines()] == [["--version"], ["--help"]]
