"""Exercise the ordinary review entry, including racing preparation and native routing."""

import copy
import json
from pathlib import Path
import select
import subprocess
import sys

import pytest

import review_assignments
import review_entry as entry
import review_options
import review_dispatch
import review_run
import review_setup as setup
from review_dispatch_self_check import Fixture
from review_runner_self_check import install_launch, native
from review_setup_self_check import decisions_for, source


def review_options_defaults():
    return review_options.plugin_config.defaults


def start(source, **kwargs):
    return entry.start(source, "HEAD", "fixture", [], host="claude",
                       intent=kwargs.pop("intent", "Review the fixture"), **kwargs)


def test_pending_preparations_reuse_one_definition_not_workers_or_results(source):
    (source / "app.js").write_text("export const value = 1;\n")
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
    requests = [setup.read(manifest["plan"])["request"] for manifest in (a, b)]
    assert requests[0]["project_sources"] == requests[1]["project_sources"]
    assert requests[0]["language_inventory"] == requests[1]["language_inventory"]
    assert requests[0]["language_inventory"]["app.js"] == first["scope"]["language_detection"]["records"]["app.js"]
    assert setup.read(Path(second["setup_file"]).parent / "proposed-decisions.json") == alternative
    assert all(row["worker"] is None for row in review_run.load(b["run_log"])["assignments"].values())
    assert {row["result_file"] for row in a["launches"]}.isdisjoint(
        row["result_file"] for row in b["launches"])
    third = start(source)
    assert third["status"] == "inputs-reused"
    assert setup.read(third["decisions_file"])["project_sources"] == original["project_sources"]
    assert entry.prepare(third["setup_file"], setup.read(third["decisions_file"]))["input_bundle"] == a["input_bundle"]


@pytest.mark.parametrize("package", [False, True])
def test_equivalent_file_filters_reuse_one_input_definition(source, package):
    project = source / "package" if package else source
    project.mkdir(exist_ok=True)
    (project / "extra.txt").write_text("extra source\n")
    app = "../app.txt" if package else "app.txt"
    first = start(project, files=[app, "extra.txt"], all_files=True)
    a = entry.prepare(first["setup_file"], decisions_for(first))
    second = start(project, files=["./extra.txt", "./" + app, "extra.txt"], all_files=True)
    assert first["scope"]["files"] == second["scope"]["files"]
    assert first["input_cohort"] == second["input_cohort"]
    assert second["status"] == "inputs-reused"
    b = entry.prepare(second["setup_file"], setup.read(second["decisions_file"]))
    assert a["input_bundle"] == b["input_bundle"]
    assert a["plan_identity"] != b["plan_identity"]


@pytest.mark.process
def test_simultaneous_preparations_share_inputs_without_sharing_workers(source):
    config = setup.review_options.plugin_config
    settings = config.paths(source)["claude"][0]
    settings.parent.mkdir(parents=True, exist_ok=True)
    setup.save(settings, {"features": config.defaults()})
    starts = [start(source), start(source)]
    for index, item in enumerate(starts):
        decisions = decisions_for(item)
        decisions["objective"] += f" (proposal {index})"
        setup.save(Path(item["decisions_file"]), decisions)
    script = (
        "import json, sys\n"
        "from contextlib import contextmanager\n"
        "sys.path.insert(0, sys.argv[1]); import review_entry as entry\n"
        "original = entry.setup.review_records.locked\n"
        "signalled = False\n"
        "@contextmanager\n"
        "def observed(path):\n"
        "    global signalled\n"
        "    try:\n"
        "        with original(path): yield\n"
        "    except BlockingIOError:\n"
        "        if not signalled:\n"
        "            print('contended', flush=True); signalled = True\n"
        "        raise\n"
        "entry.setup.review_records.locked = observed\n"
        "print(json.dumps(entry.prepare(sys.argv[2], entry.setup.read(sys.argv[3]))))\n"
    )
    folder = Path(entry.entry_for(setup.load(starts[0]["setup_file"]))["bundle"]).parent
    children = []
    try:
        with setup.review_records.locked(folder):
            for item in starts:
                children.append(subprocess.Popen(
                    [sys.executable, "-B", "-c", script, str(Path(entry.__file__).parent),
                     item["setup_file"], item["decisions_file"]],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
            for child in children:
                assert select.select([child.stdout], [], [], 10)[0], "Preparation did not become ready"
                assert child.stdout.readline() == "contended\n"
        manifests = []
        for child in children:
            output, error = child.communicate(timeout=20)
            assert child.returncode == 0, error
            manifests.append(json.loads(output))
        assert manifests[0]["input_bundle"] == manifests[1]["input_bundle"]
        assert manifests[0]["plan_identity"] != manifests[1]["plan_identity"]
        assert all(row["worker"] is None for manifest in manifests
                   for row in review_run.load(manifest["run_log"])["assignments"].values())
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=5)


def test_entry_routes_normal_run_through_real_runner_and_keeps_resume_idempotent(
        source, native, monkeypatch, capsys):
    started = start(source)
    decisions = decisions_for(started)
    setup.save(Path(started["decisions_file"]), decisions)
    manifest = entry.prepare(started["setup_file"], decisions)
    review = Fixture(source, manifest=manifest)
    launches = install_launch(monkeypatch, review)
    monkeypatch.setattr(entry, "native_profile", lambda host, roles: native)
    args = ["run", started["setup_file"], "--decisions", started["decisions_file"]]
    assert entry.main(args) == 0
    output = capsys.readouterr().out
    assert len(launches) == 5
    assert "## Findings" in output and "canonical_report:" in output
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

    def unavailable(host, roles):
        raise FileNotFoundError("offline missing CLI")

    monkeypatch.setattr(entry, "native_profile", unavailable)
    route = entry.route(manifest, "claude")
    assert route["mode"] == "direct"
    assert "offline missing CLI" in route["reason"]
    assert route["next_command"][-1] == manifest["manifest_file"]
    readiness = setup.read(Path(manifest["plan"]).with_name("decisions.json"))["readiness"]
    assert "selected route" in readiness["cancellation"]
    assert "selected route" in readiness["collection"]
    assert review_dispatch.main(route["next_command"][3:]) == 0
    assert all(row["worker"] is None for row in review_run.load(manifest["run_log"])["assignments"].values())
    monkeypatch.setattr(entry, "native_profile", lambda host, roles: {"host": host})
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
                            lambda host, roles: pytest.fail("Disabled runner must not inspect a native executable"))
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


def test_another_preparer_cannot_replace_inputs_of_an_interrupted_frozen_plan(source, monkeypatch):
    first, second = start(source), start(source)
    original, alternative = decisions_for(first), decisions_for(second)
    alternative["objective"] = "Another coordinator's interpretation"
    finish = setup.finish

    def interrupted(*args):
        finish(*args)
        raise OSError("Interrupted after plan persistence")

    with monkeypatch.context() as patch:
        patch.setattr(setup, "finish", interrupted)
        with pytest.raises(OSError, match="after plan persistence"):
            entry.prepare(first["setup_file"], original)
    plan_path = setup.inspect(first["setup_file"])["plan"]
    before = Path(plan_path).read_bytes()
    b = entry.prepare(second["setup_file"], alternative)
    a = entry.prepare(first["setup_file"], original)
    assert a["input_bundle"] == b["input_bundle"]
    assert Path(plan_path).read_bytes() == before
    assert setup.read(b["plan"])["request"]["objective"] == original["objective"]
    assert all(row["worker"] is None for row in review_run.load(a["run_log"])["assignments"].values())


def test_invalid_first_proposal_does_not_freeze_the_shared_definition(source):
    first = start(source)
    decisions = decisions_for(first)
    decisions["objective"] = None
    with pytest.raises(ValueError, match="Objective"):
        entry.prepare(first["setup_file"], decisions)
    assert setup.inspect(first["setup_file"])["plan"] is None
    second = start(source)
    assert second["status"] == "needs-decisions"
    b = entry.prepare(second["setup_file"], decisions_for(second))
    a = entry.prepare(first["setup_file"], decisions_for(first))
    assert a["input_bundle"] == b["input_bundle"]


@pytest.mark.process
def test_native_option_parsing_rejects_repeated_malformed_aliases_without_stalling():
    help_text = "Options:\n  " + "--,-" * 10000 + "!\n  -h, --help  Show help\n"
    script = (
        "import json, sys\n"
        "sys.path.insert(0, sys.argv[1]); from review_entry import declared_flags\n"
        "print(json.dumps(sorted(declared_flags(sys.stdin.read()))))\n"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-c", script, str(Path(entry.__file__).parent)],
        input=help_text, capture_output=True, text=True, timeout=5, check=True)
    assert json.loads(result.stdout) == ["--help", "-h"]


def test_native_option_parsing_preserves_aliases_and_excludes_description_flags():
    help_text = (
        "Usage: example --ignored\n"
        "Options:\n"
        "  -h, --help  Show help for --ignored\n"
        "  --json,--output-format=json\n"
        "      -c <key=value>  Configuration\n"
        "  --no-cache\n"
        "Examples:\n"
        "  --ignored\n"
    )
    assert entry.declared_flags(help_text) == {
        "-h", "--help", "--json", "--output-format", "-c", "--no-cache"}


@pytest.mark.process
@pytest.mark.parametrize("host", entry.review_process.HOSTS)
@pytest.mark.parametrize("missing", [False, True])
def test_native_readiness_uses_only_executable_version_and_help(source, tmp_path, monkeypatch, missing, host):
    executable = tmp_path / ("native-" + host)
    calls = tmp_path / "calls.jsonl"
    flags = {
        "claude": "--output-format --verbose --permission-mode --tools --disallowedTools "
                  "--session-id --add-dir --strict-mcp-config --allowedTools --print --input-format --model --effort",
        "copilot": "--output-format --no-ask-user --no-custom-instructions --available-tools "
                   "--deny-tool --allow-tool --plugin-dir --session-id --add-dir "
                   "--disable-builtin-mcps --prompt --model --reasoning-effort",
        "codex": "--json --sandbox --cd --skip-git-repo-check -c --model",
    }[host]
    required = {"claude": "--strict-mcp-config", "copilot": "--disable-builtin-mcps",
                "codex": "--ask-for-approval"}[host]
    global_flags = "--ask-for-approval" if host == "codex" else flags
    if missing:
        global_flags = global_flags.replace(required, required + "-unrelated")
    flags = "Options:\n" + "\n".join("  " + flag for flag in flags.split())
    global_flags = "Options:\n" + "\n".join("  " + flag for flag in global_flags.split())
    executable.write_text(
        "#!" + sys.executable + "\n"
        "import json, sys\n"
        f"with open({str(calls)!r}, 'a') as log: log.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "assert sys.argv[1:] in (['--version'], ['--help'], ['exec', '--help']), "
        "'No model probe is authorized'\n"
        f"print('offline-cli' if sys.argv[1:] == ['--version'] else "
        f"{flags!r} if sys.argv[1:] == ['exec', '--help'] else {global_flags!r})\n")
    executable.chmod(0o700)
    monkeypatch.setattr(entry.review_process.shutil, "which", lambda host: str(executable))
    if missing:
        with pytest.raises(ValueError, match="lacks required flags: " + required):
            entry.native_profile(host)
    else:
        assert entry.native_profile(host)["version"] == "offline-cli"
    assert [json.loads(line) for line in calls.read_text().splitlines()] == [
        ["--version"], ["--help"], *([["exec", "--help"]] if host == "codex" else [])]
    if missing:
        started = entry.start(source, "HEAD", "fixture", [], host=host, intent="Review the fixture")
        manifest = entry.prepare(started["setup_file"], decisions_for(started))
        assert entry.route(manifest, host)["mode"] == "direct"
        original = executable.read_text()
        executable.write_text(original.replace(required + "-unrelated", required))
        assert entry.route(manifest, host)["mode"] == "native-cli"
        executable.write_text(original)
        assert entry.route(manifest, host)["mode"] == "direct"


@pytest.mark.parametrize("help_location", ["description", "wrong-command"])
def test_native_readiness_rejects_mentions_and_flags_declared_for_another_command(
        monkeypatch, help_location):
    profile = {"host": "codex", "executable": "/offline/codex", "version": "fixture",
               "allow_tools": []}
    monkeypatch.setattr(entry.review_process, "profile", lambda host: profile)
    monkeypatch.setattr(entry.review_process, "command",
                        lambda job: [profile["executable"], "--ask-for-approval", "never", "exec", "--json"])
    root = "Options:\n  --ask-for-approval <mode>  Approval mode\n"
    child = "Options:\n  --model <name>  Works with --json output\n"
    if help_location == "wrong-command":
        root += "  --json  Root-only output\n"

    def help_result(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, child if "exec" in args else root, "")

    monkeypatch.setattr(entry.subprocess, "run", help_result)
    with pytest.raises(ValueError, match="lacks required flags: --json"):
        entry.native_profile("codex")
        assert all(row["worker"] is None for row in review_run.load(manifest["run_log"])["assignments"].values())


@pytest.fixture
def every_category(source, monkeypatch):
    """Enable every shipped category; the shared `source` fixture keeps only two to stay small."""
    base = review_options_defaults()

    def defaults():
        catalog = base()
        for row in review_assignments.catalog()["categories"]:
            catalog[row["feature"]] = True
        return catalog

    monkeypatch.setattr(review_options.plugin_config, "defaults", defaults)
    return source


def test_core_depth_freezes_its_roster_provenance_and_medium_effort(every_category):
    source = every_category
    started = entry.start(source, "HEAD", "fixture", ["--depth", "core"], host="claude",
                          intent="Review the fixture at core depth")
    manifest = entry.prepare(started["setup_file"], decisions_for(started))
    request = setup.read(manifest["plan"])["request"]
    plan = setup.read(manifest["plan"])
    assert request["review_options"]["depth"] == "core"
    assert set(plan["required"]) == {"correctness", "integration", "security", "test-coverage"}
    skipped = [item for item in request["exclusions"] if item.get("depth") == "core"]
    assert skipped and all(item["authority"] == "user" and item["instruction"] == "--depth core"
                           for item in skipped)
    assert {item["category"] for item in skipped}.isdisjoint(plan["required"])
    roles = manifest["selection"]["roles"]
    assert {choice["effort"] for choice in roles.values()} == {"medium"}


def test_full_depth_and_explicit_effort_are_carried_into_the_frozen_selection(every_category):
    source = every_category
    plain = entry.start(source, "HEAD", "fixture", [], host="claude", intent="Review the fixture")
    plain_manifest = entry.prepare(plain["setup_file"], decisions_for(plain))
    assert {choice["effort"] for choice in plain_manifest["selection"]["roles"].values()} == {None}
    assert "solo" not in setup.read(plain_manifest["plan"])["required"]
    assert not [item for item in setup.read(plain_manifest["plan"])["request"]["exclusions"] if item.get("depth")]
    explicit = entry.start(source, "HEAD", "fixture", ["--effort", "high"], host="claude",
                           intent="Review the fixture with high effort")
    manifest = entry.prepare(explicit["setup_file"], decisions_for(explicit))
    assert {choice["effort"] for choice in manifest["selection"]["roles"].values()} == {"high"}


def test_solo_depth_freezes_one_reviewer_with_medium_effort_and_names_what_it_skipped(every_category):
    source = every_category
    started = entry.start(source, "HEAD", "fixture", ["--depth", "solo"], host="claude",
                          intent="Review the fixture at solo depth")
    manifest = entry.prepare(started["setup_file"], decisions_for(started))
    plan = setup.read(manifest["plan"])
    assert plan["required"] == ["solo"]
    assert {choice["effort"] for choice in manifest["selection"]["roles"].values()} == {"medium"}
    skipped = {item["category"] for item in plan["request"]["exclusions"] if item.get("depth") == "solo"}
    assert {"correctness", "security", "integration", "documentation"} <= skipped
    assert "solo" not in skipped
    assert [launch["category"] for launch in manifest["launches"]] == ["solo"]
