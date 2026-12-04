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
from review_dispatch_self_check import review
from review_runner_self_check import install_launch, native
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


def test_preparation_transitions_to_observed_workers_without_writing_records(source):
    started = review_setup.start(source, "HEAD", "fixture", [])
    manifest = Path(started["setup_file"]).parent / "reports" / "launches.json"
    assert display.read(manifest) == {"enabled": True, "pending": True}
    before = {path: path.read_bytes() for path in manifest.parent.parent.rglob("*") if path.is_file()}
    display.read(manifest)
    assert before == {path: path.read_bytes() for path in manifest.parent.parent.rglob("*") if path.is_file()}
    review_setup.finish(started["setup_file"], decisions_for(started))
    snapshot = display.read(manifest)
    assert snapshot["enabled"] and not snapshot["done"]
    assert "0 active, 0/2 terminal, 2 queued" in snapshot["message"]


def test_projection_matches_runner_and_tracks_native_status_changes(review):
    first = display.read(Path(review.path))
    before = Path(review.manifest["run_log"]).read_bytes()
    assert review.started["scope"]["root"] in first["message"]
    assert "(fixture): Native CLI workers:" in first["message"]
    assert first["message"].endswith("0 active, 0/2 terminal, 2 queued")
    assert Path(review.manifest["run_log"]).read_bytes() == before
    review.register("security-initial")
    active = display.read(Path(review.path))
    assert "1 active" in active["message"] and "security (registered)" in active["message"]
    assert active["signature"] != first["signature"]
    review.terminal("security-initial", status="failed", failure="runtime")
    failed = display.read(Path(review.path))
    assert "failed/cancelled: security-initial" in failed["message"]
    assert failed["signature"] != active["signature"]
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
    assert display.read(manifest) == {"enabled": False}
    assert review_runner.Runner(manifest).progress_snapshot()["workers"]


def test_finished_runner_displays_closure_without_relaunching_workers(review, native, monkeypatch, capsys):
    launches = install_launch(monkeypatch, review)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 0
    capsys.readouterr()
    before = list(launches)
    snapshot = display.read(Path(review.path))
    assert snapshot["done"] and "review ended: complete" in snapshot["message"]
    assert "0 active, 5/5 terminal, 0 queued" in snapshot["message"]
    assert launches == before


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
def test_real_claude_delivers_background_progress_as_ui_events_without_a_model(review, tmp_path):
    root = Path(__file__).resolve().parent.parent
    cli = root / "node_modules/.bin/claude"
    assert cli.exists(), "Install contributor tooling with npm ci"
    plugin = tmp_path / "native-plugin"
    for directory in (".claude-plugin", "hooks", "skills/progress"):
        (plugin / directory).mkdir(parents=True)
    (plugin / ".claude-plugin/plugin.json").write_text(json.dumps({
        "name": "ioncache-progress-probe", "version": "1.0.0",
        "description": "Offline progress delivery fixture",
    }))
    (plugin / "hooks/hooks.json").write_text('{"modules":["./register.mjs"],"hooks":{}}')
    (plugin / "skills/progress/SKILL.md").write_text(
        "---\nname: progress\ndescription: Offline native delivery fixture\n---\nNative command fixture.\n")
    (plugin / "scripts").symlink_to(root / "scripts", target_is_directory=True)
    shutil.copyfile(root / "hooks/review-progress.mjs", plugin / "hooks/review-progress.mjs")
    update = tmp_path / "update.py"
    update.write_text(
        f"import sys\nsys.path.insert(0, {str(root / 'scripts')!r})\nimport review_dispatch\n"
        f"review_dispatch.operate({review.path!r}, " + repr({
            "id": "native-progress-fixture", "type": "register",
            "data": {"assignment": "security-initial", "worker": "offline-observed-worker",
                     "source": "Offline native display fixture, not a real worker"},
        }) + ")\n")
    release = tmp_path / "release"
    controller = tmp_path / "review_runner.py"
    controller.write_text(
        "from pathlib import Path\nimport time\n"
        f"release = Path({str(release)!r})\ndeadline = time.monotonic() + 12\n"
        "while not release.exists() and time.monotonic() < deadline:\n    time.sleep(0.05)\n")
    (plugin / "hooks/register.mjs").write_text("""
import { register as registerDisplay } from './review-progress.mjs';
export function register(on) {
  registerDisplay(on);
  on('command.run', { command: 'ioncache-progress-probe:progress' }, async ($) => {
    try {
      const launched = await $.tool.call({ tool: 'Bash', command: FIXTURE_COMMAND, run_in_background: true });
      if (!launched.result?.backgroundTaskId) throw new Error('Background Bash did not start');
      const updated = await $.process.run(['python3', '-B', FIXTURE_UPDATE], { timeoutMs: 4000 });
      if (updated.exitCode !== 0) throw new Error(updated.stderr);
      await $.clock.sleep(5500);
    } finally {
      await $.fs.write(FIXTURE_RELEASE, 'done');
    }
    return { text: 'PROBE_DONE', isTextDisplayOnly: true };
  }).catch(() => ({ text: 'PROBE_FAILED', isTextDisplayOnly: true }));
  on('turn.step', async function* ($, event) {
    yield { kind: 'text', index: 0, text: 'OFFLINE_NOTIFICATION' };
    return {
      turnId: event.turnId, index: event.index, answer: 'OFFLINE_NOTIFICATION',
      toolUses: [], stopReason: 'end_turn', usage: null,
    };
  });
}
""".replace("FIXTURE_COMMAND", json.dumps(shlex.join(["python3", "-B", str(controller), "run", review.path])))
        .replace("FIXTURE_UPDATE", json.dumps(str(update)))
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
            "-p", "/ioncache-progress-probe:progress",
        ], cwd=review.started["scope"]["root"], env=env, text=True, capture_output=True, timeout=20)
    except subprocess.TimeoutExpired as error:
        pytest.fail("Native display probe timed out:\n" + (error.stdout or b"").decode()[-8000:]
                    + "\n" + debug.read_text()[-8000:])
    assert result.returncode == 0, result.stdout + result.stderr
    events = [json.loads(line) for line in result.stdout.splitlines()]
    messages = [json.dumps(row) for row in events if row.get("type") == "ui_log" or row.get("subtype") == "ui_log"]
    assert any("0 active, 0/2 terminal, 2 queued" in text for text in messages), result.stdout
    assert any("1 active, 0/2 terminal, 1 queued" in text for text in messages), result.stdout
    assert any("without a closed review lifecycle" in text for text in messages), result.stdout
    assert "PROBE_DONE" in result.stdout
    assert "[API REQUEST]" not in debug.read_text()
