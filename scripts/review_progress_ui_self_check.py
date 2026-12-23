"""Exercise the native display's read-only bridge with real review records."""

import io
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

import pytest

import review_options
import review_progress_ui as display
import review_run
import review_runner
import review_setup
from review_dispatch_self_check import Fixture, review
from review_runner_self_check import install_launch, native, pending_report
from review_setup_self_check import source, decisions_for


def command(script, path):
    return shlex.join(["python3", "-B", f"/plugin with spaces/scripts/{script}", "run", str(path)])


def test_discovers_only_invoked_review_commands_and_preserves_quoted_paths(review, tmp_path):
    entry = command("review_entry.py", review.manifest["setup_file"])
    runner = command("review_runner.py", review.path)
    assert display.discover(entry, tmp_path) == [review.path]
    assert display.discover(f"cd {shlex.quote(str(review.private))} && python3 -u "
                            "/plugin/scripts/review_runner.py run launches.json", tmp_path) == [review.path]
    assert display.discover(f"{entry} && {runner}", tmp_path) == [review.path]
    assert display.discover(shlex.join(["printf", "%s", entry]), tmp_path) == []
    assert display.discover(f"cat <<'EOF'\n{entry}\nEOF", tmp_path) == []
    assert display.discover(runner.replace(" run ", " inspect "), tmp_path) == []
    replay = command("review_report.py", review.path).replace(" run ", " report ")
    assert display.discover(replay, tmp_path) == [review.path]
    assert display.discover(replay + " --format=json", tmp_path) == []
    assert display.discover(replay + " --format json", tmp_path) == []


def test_rejects_only_review_runs_whose_path_the_shell_would_expand(review, tmp_path):
    path = review.manifest["setup_file"]
    entry = command("review_entry.py", path)
    assert display.rejection(entry, tmp_path) is None
    altered = 'python3 -B /plugin/scripts/review_entry.py run "$D/setup.json"'
    assert "next_command_line" in display.rejection(f"D=/private; {altered}", tmp_path)
    assert display.rejection('cd "$D" && python3 /plugin/scripts/review_runner.py run launches.json', tmp_path)
    assert display.rejection('echo "$HOME" && ' + entry, tmp_path) is None
    literal = tmp_path / "$dollar.json"
    literal.write_text("{}")
    assert display.rejection(command("review_runner.py", literal), tmp_path) is None


def test_check_command_reports_the_reason_the_hook_reads(tmp_path, monkeypatch, capsys):
    altered = 'python3 -B /plugin/scripts/review_entry.py run "$D/setup.json"'
    monkeypatch.setattr("sys.stdin", io.StringIO(altered))
    assert display.main(["check", "--cwd", str(tmp_path)]) == 0
    assert "next_command_line" in json.loads(capsys.readouterr().out)["reason"]


def test_preparation_transitions_to_observed_workers_without_writing_records(source):
    started = review_setup.start(source, "HEAD", "fixture", [])
    manifest = Path(started["setup_file"]).parent / "reports" / "launches.json"
    assert display.read(manifest) == {"enabled": True, "report_enabled": True, "pending": True}
    before = {path: path.read_bytes() for path in manifest.parent.parent.rglob("*") if path.is_file()}
    display.read(manifest)
    assert before == {path: path.read_bytes() for path in manifest.parent.parent.rglob("*") if path.is_file()}
    review_setup.finish(started["setup_file"], decisions_for(started))
    snapshot = display.read(manifest)
    assert snapshot["enabled"] and not snapshot["done"]
    assert snapshot["view"]["queued"] == 2 and snapshot["view"]["running"] == []


def test_projection_matches_runner_and_tracks_native_status_changes(review):
    first = display.read(Path(review.path))
    before = Path(review.manifest["run_log"]).read_bytes()
    assert review.started["scope"]["root"] in first["view"]["title"]
    assert first["view"]["title"].endswith("(fixture)")
    assert first["view"]["queued"] == 2 and first["view"]["running"] == [] and first["view"]["failed"] == []
    assert [(row["label"], row["done"], row["total"]) for row in first["view"]["groups"]] == [("reviewers", 0, 2)]
    assert Path(review.manifest["run_log"]).read_bytes() == before
    review.register("security-initial")
    active = display.read(Path(review.path))
    assert [row["name"] for row in active["view"]["running"]] == ["security"]
    assert isinstance(active["view"]["running"][0]["seconds"], int) and active["view"]["queued"] == 1
    review.terminal("security-initial", status="failed", failure="runtime")
    failed = display.read(Path(review.path))
    assert [row["name"] for row in failed["view"]["failed"]] == ["security"]
    assert isinstance(failed["view"]["failed"][0]["seconds"], int) and failed["view"]["running"] == []
    assert not failed["done"]


@pytest.mark.parametrize("frozen", [False, True])
def test_live_progress_opt_out_applies_to_display_not_inspection(source, monkeypatch, frozen):
    original = review_options.plugin_config.defaults
    if frozen:
        monkeypatch.setattr(review_options.plugin_config, "defaults",
                            lambda: {**original(), "review-live-progress": False})
    started = review_setup.start(source, "HEAD", "fixture", [])
    manifest = Path(started["setup_file"]).parent / "reports" / "launches.json"
    if not frozen:
        monkeypatch.setattr(review_options.plugin_config, "defaults",
                            lambda: {**original(), "review-live-progress": False})
    assert display.read(manifest)["enabled"] is False
    if not frozen:
        monkeypatch.setattr(review_options.plugin_config, "defaults", original)
    review_setup.finish(started["setup_file"], decisions_for(started))
    monkeypatch.setattr(review_options.plugin_config, "defaults", original)
    if not frozen:
        monkeypatch.setattr(review_options.plugin_config, "defaults",
                            lambda: {**original(), "review-live-progress": False})
    snapshot = display.read(manifest)
    assert snapshot["enabled"] is False and snapshot["report_enabled"]
    assert review_runner.Runner(manifest).progress_snapshot()["workers"]


def test_finished_runner_displays_closure_without_relaunching_workers(source, native, monkeypatch, capsys):
    review = Fixture(source)
    launches = install_launch(monkeypatch, review)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 0
    capsys.readouterr()
    before = list(launches)
    snapshot = display.read(Path(review.path))
    view = snapshot["view"]
    assert snapshot["done"] and view["ended"] == "complete"
    assert view["queued"] == 0 and view["running"] == [] and view["failed"] == []
    assert sum(row["total"] for row in view["groups"]) == 5
    assert all(row["done"] == row["total"] for row in view["groups"])
    text = (review.private / "runner/report.md").read_text()
    assert snapshot["report"]["text"] == text
    defaults = review_options.plugin_config.defaults
    with monkeypatch.context() as patch:
        patch.setattr(review_options.plugin_config, "defaults", lambda: {**defaults(), "review-live-progress": False})
        quiet = display.read(Path(review.path))
        assert quiet["enabled"] is False and quiet["report_enabled"]
        assert quiet["report"]["text"] == text
    with monkeypatch.context() as patch:
        patch.setattr(review_options.plugin_config, "defaults", lambda: {**defaults(), "review-canonical-output": False})
        disabled = display.read(Path(review.path))
        assert disabled["enabled"] and disabled["report_enabled"] is False
        assert disabled.get("report") is None
    assert launches == before


def test_closed_lifecycle_waits_for_retained_report_and_never_displays_changed_bytes(pending_report, capsys):
    review, launches = pending_report
    snapshot = display.read(Path(review.path))
    assert snapshot["report_enabled"] and not snapshot["done"]
    assert snapshot.get("report") is None
    before = list(launches)
    assert review_runner.main(["run", review.path]) == 0
    capsys.readouterr()
    report = display.read(Path(review.path))["report"]
    assert report["text"] == Path(report["path"]).read_text()
    assert launches == before
    Path(report["path"]).write_text("Changed after finalization\n")
    assert display.main(["read", review.path]) == 1
    assert not capsys.readouterr().out


def test_invalid_or_missing_records_report_unavailability_without_repairing_them(review, capsys):
    path = Path(review.path)
    path.write_text("{")
    assert display.main(["read", str(path)]) == 1
    assert path.read_text() == "{"
    result = capsys.readouterr()
    assert not result.out and "native work" in result.err
    assert display.main(["read", str(path.parent / "missing.json")]) == 1


def test_bridge_cli_treats_command_as_data_and_rejects_oversized_input(review, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO(command("review_entry.py", review.manifest["setup_file"])))
    assert display.main(["discover", "--cwd", str(review.private)]) == 0
    assert review.path in capsys.readouterr().out
    monkeypatch.setattr(sys, "stdin", io.StringIO("x" * 131073))
    assert display.main(["discover", "--cwd", str(review.private)]) == 1
    assert not capsys.readouterr().out
    assert all(row["status"] == "reserved" for row in review_run.load(review.manifest["run_log"])["assignments"].values())


@pytest.mark.process
@pytest.mark.parametrize(("details", "state_directory"), [
    (False, None), (True, None), (True, 'r\u00e9sum\u00e9 "quoted" \\space'),
])
def test_real_claude_delivers_background_progress_as_ui_events_without_a_model(
        review, source, native, monkeypatch, capsys, tmp_path, details, state_directory):
    if details:
        if state_directory:
            monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / state_directory))
        review = Fixture(source, ["--run-details"])
        if state_directory:
            assert review.private.is_relative_to(tmp_path / state_directory)
        install_launch(monkeypatch, review)
        assert review_runner.main(["run", review.path, "--host", "claude"]) == 0
        capsys.readouterr()
    root = Path(__file__).resolve().parent.parent
    cli = root / "node_modules/.bin/claude"
    assert cli.exists(), "Install contributor tooling with npm ci"
    plugin = tmp_path / "native-plugin"
    for directory in (".claude-plugin", "hooks", "skills/progress"):
        (plugin / directory).mkdir(parents=True)
    (plugin / ".claude-plugin/plugin.json").write_text(json.dumps({
        "name": "ioncache-ai-tools", "version": "1.0.0",
        "description": "Offline progress delivery fixture",
    }))
    (plugin / "hooks/hooks.json").write_text('{"modules":["./register.mjs"],"hooks":{}}')
    (plugin / "skills/progress/SKILL.md").write_text(
        "---\nname: progress\ndescription: Offline native delivery fixture\n---\nNative command fixture.\n")
    (plugin / "scripts").symlink_to(root / "scripts", target_is_directory=True)
    shutil.copyfile(root / "hooks/review-progress.mjs", plugin / "hooks/review-progress.mjs")
    update = tmp_path / "update.py"
    update.write_text("pass\n" if details else
        f"import sys\nsys.path.insert(0, {str(root / 'scripts')!r})\nimport review_dispatch\n"
        f"review_dispatch.operate({review.path!r}, " + repr({
            "id": "native-progress-fixture", "type": "register",
            "data": {"assignment": "security-initial", "worker": "offline-observed-worker",
                     "source": "Offline native display fixture, not a real worker"},
        }) + ")\n")
    release = tmp_path / "release"
    capture = tmp_path / "displayed-reports.json"
    completion = tmp_path / "completion-wire.json"
    controller = tmp_path / "review_runner.py"
    controller.write_text(
        "from pathlib import Path\nimport time\n"
        f"release = Path({str(release)!r})\ndeadline = time.monotonic() + 12\n"
        "while not release.exists() and time.monotonic() < deadline:\n    time.sleep(0.05)\n")
    (plugin / "hooks/register.mjs").write_text("""
import { register as registerDisplay } from './review-progress.mjs';
export function register(on) {
  let launchReads = 0;
  on('session.messages', { name: 'ioncache-ai-tools.reviewlaunch' }, ($, event, next) => {
    launchReads++;
    return next(event);
  });
  on('prompt.submit', { origin: { kind: 'task-notification' } }, ($, event, next) =>
    next({ ...event, text: event.text.replace(new RegExp('<tool-use-id>[^<]*</tool-use-id>', 'g'), '') }));
  registerDisplay(on);
  on('command.run', { command: 'ioncache-ai-tools:progress' }, async ($) => {
    try {
      const launched = await $.tool.call({ tool: 'Bash', command: FIXTURE_COMMAND, run_in_background: true });
      if (!launched.result?.backgroundTaskId) throw new Error('Background Bash did not start');
      const updated = await $.process.run(['python3', '-B', FIXTURE_UPDATE], { timeoutMs: 4000 });
      if (updated.exitCode !== 0) throw new Error(updated.stderr);
      await $.clock.sleep(FIXTURE_WAIT);
      const reports = await $.session.messages({ name: 'ioncache-ai-tools.reviewreport' });
      const launches = await $.session.messages({ name: 'ioncache-ai-tools.reviewlaunch' });
      const wire = await $.session.messages({ as: 'api' });
      await $.fs.write(FIXTURE_CAPTURE, JSON.stringify({ reports, launches, taskId: launched.result.backgroundTaskId, wire }));
    } finally {
      await $.fs.write(FIXTURE_RELEASE, 'done');
    }
    return { text: 'PROBE_DONE', isTextDisplayOnly: true };
  }).catch(($, event, next) => ({ text: 'PROBE_FAILED ' + JSON.stringify(next.error), isTextDisplayOnly: true }));
  on('turn.step', async function* ($, event) {
    await $.fs.write(FIXTURE_COMPLETION, JSON.stringify({
      wire: await $.session.messages({ as: 'api' }), launchReads,
    }));
    yield { kind: 'text', index: 0, text: 'OFFLINE_NOTIFICATION' };
    return {
      turnId: event.turnId, index: event.index, answer: 'OFFLINE_NOTIFICATION',
      toolUses: [], stopReason: 'end_turn', usage: null,
    };
  });
}
""".replace("FIXTURE_COMMAND", json.dumps(shlex.join(["python3", "-B", str(controller), "run", review.path])))
        .replace("FIXTURE_UPDATE", json.dumps(str(update)))
        .replace("FIXTURE_WAIT", str(100 if details else 5500))
        .replace("FIXTURE_CAPTURE", json.dumps(str(capture)))
        .replace("FIXTURE_COMPLETION", json.dumps(str(completion)))
        .replace("FIXTURE_RELEASE", json.dumps(str(release))))
    home = tmp_path / "native-home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/.claude.json").write_text("{}")
    env = {key: value for key, value in os.environ.items()
           if not any(word in key for word in ("TOKEN", "API_KEY", "AUTH", "CLAUDE", "ANTHROPIC"))}
    env.update({
        "HOME": str(home), "CLAUDE_CONFIG_DIR": str(home / ".claude"),
        "COPILOT_HOME": str(home / ".copilot"), "CODEX_HOME": str(home / ".codex"),
        "XDG_CACHE_HOME": str(home / ".cache"), "PWD": review.started["scope"]["root"],
        "ANTHROPIC_API_KEY": "offline-test-key", "ANTHROPIC_BASE_URL": "http://127.0.0.1:1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1",
        "NO_PROXY": "127.0.0.1",
    })
    debug = tmp_path / "native-debug.log"
    try:
        result = subprocess.run([
            str(cli), "--plugin-dir", str(plugin), "--setting-sources", "",
            "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', "--no-chrome",
            "--output-format", "stream-json", "--verbose", "--max-turns", "1",
            "--debug-file", str(debug),
            "-p", "/ioncache-ai-tools:progress",
        ], cwd=review.started["scope"]["root"], env=env, text=True, capture_output=True, timeout=20)
    except subprocess.TimeoutExpired as error:
        pytest.fail("Native display probe timed out:\n" + (error.stdout or b"").decode()[-8000:]
                    + "\n" + debug.read_text()[-8000:])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PROBE_DONE" in result.stdout, result.stdout
    events = [json.loads(line) for line in result.stdout.splitlines()]
    messages = [json.dumps(row) for row in events if row.get("type") == "ui_log" or row.get("subtype") == "ui_log"]
    if details:
        captured = json.loads(capture.read_text())
        rows = captured["reports"]
        expected = (review.private / "runner/report.md").read_text()
        assert "".join(row["text"] for row in rows) == expected, rows
        assert all(not row["data"].get("taskId") for row in rows)
        assert len(captured["launches"]) == 1
        launch = captured["launches"][0]
        assert launch["text"] == ""
        assert launch["data"]["taskId"] == captured["taskId"]
        assert all(row["data"]["toolUseId"] == launch["data"]["toolUseId"] for row in rows)
        assert "### Agents" in expected and "### Timeline" in expected and "### Recorded waits" in expected
        assert len(expected) > 2000
        wire_text = "\n".join(block["text"] for message in captured["wire"]
                              for block in message["content"] if block.get("type") == "text")
        assert "### Agents" not in wire_text
        completed = json.loads(completion.read_text())
        assert completed["launchReads"] >= 2
        completion_text = "\n".join(block["text"] for message in completed["wire"]
                                    for block in message["content"] if block.get("type") == "text")
        assert "already displayed in full" in completion_text
        receipt, _ = json.JSONDecoder().raw_decode(completion_text[completion_text.index('{"report":'):])
        assert receipt["report"] == str(review.private / "runner/report.md")
        assert "### Agents" not in completion_text
    else:
        assert len(messages) == 1 and "without a retained final report or closed review lifecycle" in messages[0], messages
    log = debug.read_text()
    assert "failed to load" not in log and "hook skipped" not in log, log
    assert "[API REQUEST]" not in log
