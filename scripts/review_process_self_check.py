"""Verify native process ownership offline with isolated fake CLI executables."""

import json
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

import review_process
import review_setup


@pytest.fixture
def process_job(tmp_path, monkeypatch):
    root, private = tmp_path / "source", tmp_path / "private"
    root.mkdir()
    private.mkdir()
    shim = private / "shim.py"
    shim.write_text(
        "#!" + sys.executable + "\n"
        "import json, pathlib, sys, time\n"
        "assert pathlib.Path(sys.argv[0]).name == 'copilot', 'shim name was resolved away'\n"
        "if '--version' in sys.argv:\n"
        "    print('fixture-cli'); sys.exit(0)\n"
        "session = sys.argv[sys.argv.index('--session-id') + 1]\n"
        "print(json.dumps({'type':'session.start','data':{'sessionId':session}}), flush=True)\n"
        "if 'wait-for-cancel' in ' '.join(sys.argv):\n"
        "    time.sleep(30)\n"
        "print(json.dumps({'type':'result','sessionId':session,'exitCode':0}), flush=True)\n")
    shim.chmod(0o700)
    executable = private / "copilot"
    executable.symlink_to(shim)
    monkeypatch.setattr(review_process.shutil, "which", lambda host: str(executable))
    runtime = SimpleNamespace(private=private, plan={"request": {"root": str(root)}},
                              manifest={"selection": {"roles": {"lead": {"model": None, "effort": None}}}})
    action = {"assignment": "offline-native", "role": "finding-validator", "prompt": "offline",
              "result_file": str(private / "result.json")}
    return runtime, action, private / "job"


@pytest.mark.process
def test_native_executable_shim_completes_once_and_retains_observed_identity(process_job):
    runtime, action, directory = process_job
    profile = review_process.profile("copilot")
    job = review_process.prepare(directory, action, runtime, profile)
    review_process.supervise(directory)
    receipt = review_setup.read(directory / "receipt.json")
    assert receipt["status"] == "completed" and receipt["worker"] == job["session"]
    before = {path.name: path.read_bytes() for path in directory.iterdir()}
    review_process.supervise(directory)
    assert before == {path.name: path.read_bytes() for path in directory.iterdir()}


@pytest.mark.process
def test_owned_native_process_cancels_and_releases_supervisor_lock(process_job):
    runtime, action, directory = process_job
    action["prompt"] = "wait-for-cancel"
    review_process.prepare(directory, action, runtime, review_process.profile("copilot"))
    child = subprocess.Popen([sys.executable, "-B", review_process.__file__, str(directory)])
    try:
        deadline = time.monotonic() + 10
        while not (directory / "started.json").exists() and child.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        assert review_process.active(directory)
        assert (directory / "started.json").exists()
    finally:
        review_setup.retain(directory / "cancel.json", {"requested": True})
        child.wait(timeout=15)
    receipt = review_setup.read(directory / "receipt.json")
    assert receipt["status"] == "cancelled" and receipt["worker"]
    assert not review_process.active(directory)
    with pytest.raises(ProcessLookupError):
        os.kill(receipt["pid"], 0)


@pytest.mark.parametrize("events,host,finished", [
    ([{"type": "system", "session_id": "native"},
      {"type": "result", "session_id": "native", "subtype": "success", "is_error": False}], "claude", True),
    ([{"type": "thread.started", "thread_id": "native"}, {"type": "turn.completed"},
      {"type": "turn.started"}, {"type": "turn.failed"}], "codex", False),
    ([{"type": "session.start", "data": {"sessionId": "native"}},
      {"type": "result", "sessionId": "native", "exitCode": 1}], "copilot", False),
])
def test_native_terminal_events_do_not_turn_failed_or_unfinished_work_into_success(tmp_path, events, host, finished):
    path = tmp_path / "events.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in events))
    observed = review_process.observations(path, host)
    assert observed["worker"] == "native" and observed["finished"] is finished


def test_conflicting_native_identities_are_not_silently_adopted(tmp_path):
    path = tmp_path / "events.jsonl"
    path.write_text('{"type":"session.start","data":{"sessionId":"first"}}\n'
                    '{"type":"result","sessionId":"different","exitCode":0}\n')
    with pytest.raises(ValueError, match="Conflicting"):
        review_process.observations(path, "copilot")


def test_native_session_selection_is_not_substituted_for_observed_model(tmp_path):
    path = tmp_path / "events.jsonl"
    events = [
        {"type": "session.start", "data": {"sessionId": "native", "selectedModel": "requested",
                                         "reasoningEffort": "high", "copilotVersion": "fixture"}},
        {"type": "assistant.message", "data": {"model": "actual"}},
        {"type": "assistant.turn_end", "data": {"turnId": "0"}},
        {"type": "assistant.turn_end", "data": {"turnId": "0"}},
        {"type": "result", "sessionId": "native", "exitCode": 0, "usage": {"premiumRequests": 1}},
    ]
    path.write_text("".join(json.dumps(row) + "\n" for row in events))
    value = review_process.observations(path, "copilot", details=True)
    assert value["model"] == "actual" and value["effort"] is None
    assert value["version"] == "fixture" and value["turns"] == 1
    assert value["usage"] == {"premiumRequests": 1}


def test_explicit_plugin_source_is_passed_to_native_cli_and_drift_prevents_new_launches(process_job):
    runtime, action, directory = process_job
    root = Path(review_process.__file__).resolve().parents[1]
    profile = review_process.profile("copilot", plugin_dir=root)
    job = review_process.prepare(directory, action, runtime, profile)
    command = review_process.command(job)
    assert command[command.index("--plugin-dir") + 1] == str(root)
    profile["plugin_source"]["identity"] = "changed"
    with pytest.raises(ValueError, match="Pinned plugin source changed"):
        review_process.prepare(directory, action, runtime, profile)
    with pytest.raises(ValueError, match="only Copilot"):
        review_process.profile("claude", plugin_dir=root)


def test_native_command_retains_scoped_permissions_for_quoted_helpers(process_job):
    runtime, action, directory = process_job
    job = review_process.prepare(directory, action, runtime, review_process.profile("copilot"))
    command = review_process.command(job)
    permissions = {command[index + 1] for index, value in enumerate(command) if value == "--allow-tool"}
    helper = job["helpers"]["review_work"]
    assert f"shell('{helper}':*)" in permissions
    assert f'shell("{helper}":*)' in permissions
    assert "shell" not in permissions and "write" not in permissions
    assert f"write({job['plugin_root']}/**)" in command
    assert "--allow-all-paths" not in command and "--allow-all-tools" not in command


@pytest.mark.process
@pytest.mark.parametrize("host", ["claude", "copilot"])
def test_approved_helpers_are_not_worker_writable_and_remain_executable(process_job, host):
    runtime, action, directory = process_job
    job = review_process.prepare(directory, action, runtime, review_process.profile(host))
    command = review_process.command(job)
    private = Path(job["private"])
    for helper in job["helpers"].values():
        path = Path(helper)
        assert not path.is_relative_to(private), "An approved executable must not share the worker write grant"
        assert path.is_relative_to(Path(job["plugin_root"]))
        result = subprocess.run([helper, "--help"], capture_output=True, text=True, timeout=15)
        assert result.returncode == 0, result.stderr
        assert "usage:" in result.stdout
    write_rule = f"write({private}/**)" if host == "copilot" else f"Edit(/{private}/**)"
    assert write_rule in command
    result_path = Path(action["result_file"])
    assert result_path.is_relative_to(private)


@pytest.mark.parametrize("host", ["claude", "copilot"])
def test_retained_private_aliases_have_explicit_write_denials(process_job, host):
    runtime, action, directory = process_job
    job = review_process.prepare(directory, action, runtime, review_process.profile(host))
    job["helpers"] = {name: str(directory / name) for name in job["helpers"]}
    command = review_process.command(job)
    flag = "--deny-tool" if host == "copilot" else "--disallowedTools"
    denied = [command[index + 1] for index, value in enumerate(command) if value == flag]
    rule = f"write({directory}/**)" if host == "copilot" else f"Edit(/{directory}/**)"
    assert rule in denied
