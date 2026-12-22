"""Verify native process ownership offline with isolated fake CLI executables."""

import fnmatch
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

import review_dispatch
import review_options
import review_process
import review_process_probe
import review_setup
from review_dispatch_self_check import Fixture
from review_setup_self_check import source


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
        "session = sys.argv[sys.argv.index('--resume' if '--resume' in sys.argv else '--session-id') + 1]\n"
        "if 'wrong-session' in ' '.join(sys.argv):\n"
        "    session = 'wrong-session'\n"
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


def test_cancellation_during_followup_prevents_the_next_native_launch(source, tmp_path, monkeypatch):
    review = Fixture(source)
    runtime = review_dispatch.Dispatch(review.path)
    action = review.manifest["launches"][0]
    directory = tmp_path / "job"
    profile = {"host": "copilot", "executable": "/offline/copilot", "version": "fixture", "allow_tools": []}
    job = review_process.prepare(directory, action, runtime, profile)
    calls = []

    def process(directory, job, receipt, correction, prompt, **kwargs):
        calls.append(prompt)
        receipt.update(worker=job["session"], failure_kind=None, shutdown_confirmed=True,
                       status="cancelled" if (directory / "cancel.json").exists() else "completed")

    def followup(*args, **kwargs):
        review_setup.retain(directory / "cancel.json", {"requested": True})
        return "Finish the original source reads"

    monkeypatch.setattr(review_process, "run_process", process)
    monkeypatch.setattr(review_process.review_correction.Correction, "submission", lambda *args: {})
    monkeypatch.setattr(review_process.review_correction.Correction, "followup", followup)
    review_process.supervise(directory)
    assert calls == [job["prompt"]]
    assert review_setup.read(directory / "receipt.json")["status"] == "cancelled"

@pytest.mark.process
@pytest.mark.parametrize("host, interrupted, disabled", [
    *((host, interrupted, None) for host in ("claude", "copilot", "codex") for interrupted in (False, True)),
    ("claude", False, "review-native-continuation"),
    ("claude", True, "review-native-continuation"),
    ("claude", False, "review-native-report-correction"),
])
def test_partial_or_interrupted_review_continues_the_original_native_session(
        source, tmp_path, monkeypatch, host, interrupted, disabled):
    defaults = review_options.plugin_config.defaults
    if disabled:
        monkeypatch.setattr(review_options.plugin_config, "defaults",
                            lambda: {**defaults(), disabled: False})
    review = Fixture(source)
    runtime = review_dispatch.Dispatch(review.path)
    action = review.manifest["launches"][0]
    complete = review.report(action["assignment"])
    partial = {**complete, "outcome": "partial", "limitations": ["One owned source read remains"],
               "coverage": {**complete["coverage"], "read_log": []}}
    calls = tmp_path / "native-calls.json"
    executable = tmp_path / ("fake-" + host)
    executable.write_text(
        "#!" + sys.executable + "\n"
        "import json, pathlib, sys\n"
        f"host, interrupted = {host!r}, {interrupted!r}\n"
        f"calls, output = pathlib.Path({str(calls)!r}), pathlib.Path({action['result_file']!r})\n"
        f"partial, complete = {partial!r}, {complete!r}\n"
        "saved = json.loads(calls.read_text()) if calls.exists() else []\n"
        "session = ('11111111-1111-4111-8111-111111111111' if host == 'codex' else\n"
        "           sys.argv[sys.argv.index('--resume' if '--resume' in sys.argv else '--session-id') + 1])\n"
        "if host == 'codex' and 'resume' in sys.argv:\n"
        "    assert sys.argv[sys.argv.index('resume') + 1] == session\n"
        "if host == 'claude':\n"
        "    print(json.dumps({'type':'system','subtype':'init','session_id':session}), flush=True)\n"
        "elif host == 'codex':\n"
        "    print(json.dumps({'type':'thread.started','thread_id':session}), flush=True)\n"
        "else:\n"
        "    print(json.dumps({'type':'session.start','data':{'sessionId':session}}), flush=True)\n"
        "inputs = sys.stdin if host == 'claude' and '--input-format' in sys.argv else ['{}']\n"
        "for line in inputs:\n"
        "    message = json.loads(line)\n"
        "    index = len(saved)\n"
        "    saved.append({'session':session,'args':sys.argv,'message':message})\n"
        "    calls.write_text(json.dumps(saved))\n"
        "    output.write_text(json.dumps(partial if index == 0 else complete))\n"
        "    if interrupted and index == 0:\n"
        "        sys.exit(1)\n"
        "    event = ({'type':'result','session_id':session,'uuid':str(index), 'subtype':'success',\n"
        "              'is_error':False, 'user_message_uuid':message.get('uuid')} if host == 'claude' else\n"
        "             {'type':'turn.completed','usage':{}} if host == 'codex' else\n"
        "             {'type':'result','sessionId':session,'exitCode':0})\n"
        "    print(json.dumps(event), flush=True)\n")
    executable.chmod(0o700)
    directory = tmp_path / "job"
    profile = {"host": host, "executable": str(executable), "version": "fixture", "allow_tools": []}
    review_process.prepare(directory, action, runtime, profile)
    review_process.supervise(directory)
    observed = json.loads(calls.read_text())
    continued = disabled != "review-native-continuation"
    assert len(observed) == (2 if continued else 1)
    assert len({row["session"] for row in observed}) == 1
    assert review_setup.read(Path(action["result_file"])) == (complete if continued else partial)
    assert review_setup.read(directory / "receipt.json")["status"] == (
        "failed" if interrupted and not continued else "completed")
    if continued:
        assert list(directory.glob("submission-*.original"))
    review_process.supervise(directory)
    assert json.loads(calls.read_text()) == observed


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


@pytest.mark.parametrize("configured", [None, "", "sonnet", "provider-model-id"])
@pytest.mark.parametrize("explicit", [None, "opus"])
@pytest.mark.parametrize("role", ["lead", "reviewer", "validator"])
def test_claude_null_model_uses_subagent_setting_without_changing_requested_choice(
        process_job, monkeypatch, configured, explicit, role):
    runtime, action, directory = process_job
    if configured is None:
        monkeypatch.delenv("CLAUDE_CODE_SUBAGENT_MODEL", raising=False)
    else:
        monkeypatch.setenv("CLAUDE_CODE_SUBAGENT_MODEL", configured)
    runtime.manifest["selection"]["roles"][role] = {"model": explicit, "effort": None}
    action["selection_role"] = role
    profile = review_process.profile("claude")
    job = review_process.prepare(directory, action, runtime, profile)
    args = review_process.command(job)
    expected = explicit or configured or None
    assert (args[args.index("--model") + 1] if "--model" in args else None) == expected
    assert job["selection"] == {"model": explicit, "effort": None}
    assert "--effort" not in args
    monkeypatch.setenv("CLAUDE_CODE_SUBAGENT_MODEL", "changed-after-preparation")
    assert review_process.command(job) == args


@pytest.mark.parametrize("host", ["copilot", "codex"])
def test_claude_subagent_setting_does_not_override_other_hosts(process_job, monkeypatch, host):
    runtime, action, directory = process_job
    monkeypatch.setenv("CLAUDE_CODE_SUBAGENT_MODEL", "sonnet")
    job = review_process.prepare(directory, action, runtime, review_process.profile(host))
    assert "--model" not in review_process.command(job)


@pytest.mark.process
@pytest.mark.parametrize("configured", [None, "sonnet"])
def test_claude_native_launch_uses_configured_model_and_retains_actual_model(
        process_job, monkeypatch, configured):
    runtime, action, directory = process_job
    executable = runtime.private / "claude"
    executable.write_text(
        "#!" + sys.executable + "\n"
        "import json, os, sys\n"
        "if '--version' in sys.argv:\n"
        "    print('fixture-cli'); sys.exit(0)\n"
        f"assert os.environ.get('CLAUDE_CODE_SUBAGENT_MODEL') == {configured!r}\n"
        "session = sys.argv[sys.argv.index('--session-id') + 1]\n"
        "selected = sys.argv[sys.argv.index('--model') + 1] if '--model' in sys.argv else 'opus'\n"
        "print(json.dumps({'type':'assistant','session_id':session,\n"
        "                  'message':{'model':'fixture-' + selected}}))\n"
        "print(json.dumps({'type':'result','session_id':session,'subtype':'success','is_error':False}))\n")
    executable.chmod(0o700)
    monkeypatch.setattr(review_process.shutil, "which", lambda host: str(executable))
    if configured is None:
        monkeypatch.delenv("CLAUDE_CODE_SUBAGENT_MODEL", raising=False)
    else:
        monkeypatch.setenv("CLAUDE_CODE_SUBAGENT_MODEL", configured)
    job = review_process.prepare(directory, action, runtime, review_process.profile("claude"))
    monkeypatch.setenv("CLAUDE_CODE_SUBAGENT_MODEL", "changed-before-native-launch")
    review_process.supervise(directory)
    receipt = review_setup.read(directory / "receipt.json")
    assert receipt["status"] == "completed"
    assert receipt["model"] == "fixture-" + (configured or "opus")
    assert job["selection"]["model"] is None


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


@pytest.mark.parametrize("permission_mode", [None, "auto", "dontAsk"])
def test_claude_approves_packet_helper_commands_without_approving_arbitrary_python(process_job, permission_mode):
    runtime, action, directory = process_job
    job = review_process.prepare(directory, action, runtime, review_process.profile("claude"))
    if permission_mode is None:
        job.pop("permission_mode")
    else:
        job["permission_mode"] = permission_mode
    command = review_process.command(job)
    rules = [command[index + 1] for index, value in enumerate(command) if value == "--allowedTools"]
    patterns = [rule[5:-1] for rule in rules if rule.startswith("Bash(")]
    for helper in job["helpers"].values():
        for executable in (helper, f"'{helper}'", f'"{helper}"'):
            for prefix in ("", "python3 ", "python3 -B "):
                assert any(fnmatch.fnmatchcase(prefix + executable + " --help", pattern) for pattern in patterns)
    assert not any(fnmatch.fnmatchcase("python3 -c 'print(1)'", pattern) for pattern in patterns)
    assert not any(fnmatch.fnmatchcase("python3 -B /tmp/unapproved.py --help", pattern) for pattern in patterns)
    assert ("WebFetch" in rules) is (permission_mode != "auto")
    assert "Bash" not in rules and "Bash(*)" not in rules
    assert f"Edit(/{job['root']}/**)" in command[command.index("--disallowedTools") + 1]
    assert f"Edit(/{job['directory']}/**)" in command
    assert f"Edit(/{job['plugin_root']}/**)" in command
    assert "--dangerously-skip-permissions" not in command


@pytest.mark.parametrize("disabled", [None, "current", "frozen"])
def test_claude_auto_mode_keeps_helper_approvals_independent_of_opt_out(source, tmp_path, disabled):
    review = Fixture(source)
    runtime = review_dispatch.Dispatch(review.path)
    if disabled == "current":
        runtime.config["claude_auto_permissions_enabled"] = False
    if disabled == "frozen":
        runtime.plan["request"]["review_options"]["configuration"]["claude_auto_permissions_enabled"] = False
    profile = {"host": "claude", "executable": "/offline/claude", "version": "fixture", "allow_tools": []}
    job = review_process.prepare(tmp_path / "job", review.manifest["launches"][0], runtime, profile)
    command = review_process.command(job)
    assert command[command.index("--permission-mode") + 1] == ("dontAsk" if disabled else "auto")
    rules = [command[index + 1] for index, value in enumerate(command) if value == "--allowedTools"]
    for helper in job["helpers"].values():
        assert f"Bash(python3 -B {helper} *)" in rules
    assert ("WebFetch" in rules) is bool(disabled)
    assert "Bash" not in rules and "Bash(*)" not in rules
    assert "--dangerously-skip-permissions" not in command
    assert f"Edit(/{job['root']}/**)" in command[command.index("--disallowedTools") + 1]
    assert f"Edit(/{job['directory']}/**)" in command
    assert f"Edit(/{job['plugin_root']}/**)" in command


@pytest.mark.process
def test_isolated_python_helpers_execute_real_packet_operations(source):
    review = Fixture(source)
    action = review.manifest["launches"][0]
    review.write(action["assignment"], review.report(action["assignment"]))
    for name, arguments in (
            ("review_work", ["status", action["packet"]]),
            ("review_assignments", ["check-result", action["packet"], action["result_file"]])):
        helper = Path(review_process.__file__).with_name(name + ".py")
        result = subprocess.run([sys.executable, "-I", str(helper), *arguments],
                                cwd=source, capture_output=True, text=True, timeout=10)
        assert result.returncode == 0, result.stderr
        assert isinstance(json.loads(result.stdout), dict)


@pytest.mark.process
@pytest.mark.parametrize("mode", ["correct", "claim", "partial", "assessment", "merge", "exhaust", "disabled",
                                 "frozen-disabled", "unavailable", "error"])
def test_claude_report_correction_keeps_one_session_and_preserves_submissions(
        source, tmp_path, monkeypatch, mode):
    review = Fixture(source)
    runtime = review_dispatch.Dispatch(review.path)
    action = review.manifest["launches"][0]
    valid = review.report(action["assignment"])
    if mode == "partial":
        valid["outcome"] = "partial"
        valid["limitations"] = ["Source evidence unavailable in this fixture"]
    invalid = {**valid, "run_id": "incorrect-phase-id"}
    if mode == "assessment":
        action = review.finish_review(action["assignment"])
        runtime = review_dispatch.Dispatch(review.path)
        valid = {"coverage": "complete", "evidence": ["Retained assessment"], "decisions": []}
        invalid = {**valid, "coverage": {"status": "complete", "coverage": [], "notes": []}}
    if mode == "merge":
        for key in ("security-initial", "correctness-initial"):
            judge = review.finish_review(key, candidate={"key": key, "origin": "specialist"})
            completed = review.finish_assessment(judge, assessments=[{"key": key}])
        action = next(row for row in completed["actions"] if row.get("role") == "merge-adjudicator")
        runtime = review_dispatch.Dispatch(review.path)
        merge_input = review_setup.read(completed["merge_input"])
        valid = {
            "schema": 1, "input_identity": merge_input["identity"], "worker": None,
            "outcome": "complete", "summary": "Retained merge decisions", "evidence": ["Fixture evidence"],
            "decisions": [{"record": row["ref"], "reason": "Retained judgment"}
                          for row in merge_input["records"]],
        }
        invalid = {**valid, "decisions": [{**row, "reason_code": "duplicate"} for row in valid["decisions"]]}
    if mode == "claim":
        valid["coverage"].update(
            rejected_hypotheses=[{"key": "existing-claim", "reason": "Fixture disproves the hypothesis"}],
            claim_sources=[{"key": "existing-claim", "paths": valid["coverage"]["files"],
                            "status": "complete", "reason": "Fixture source read"}])
        invalid = {**valid, "coverage": {**valid["coverage"], "claim_sources": [
            {**valid["coverage"]["claim_sources"][0], "key": "invented-topic"}]}}
    executable = tmp_path / "claude"
    executable.write_text(
        "#!" + sys.executable + "\n"
        "import json, pathlib, sys\n"
        f"valid, invalid, mode = {valid!r}, {invalid!r}, {mode!r}\n"
        f"output = pathlib.Path({action['result_file']!r})\n"
        "session = sys.argv[sys.argv.index('--session-id') + 1]\n"
        "print(json.dumps({'type':'system','subtype':'init','session_id':session,\n"
        " 'permissionMode':'dontAsk','claude_code_version':'fixture'}), flush=True)\n"
        "inputs = sys.stdin if '--input-format' in sys.argv else ['{}']\n"
        "for index, line in enumerate(inputs):\n"
        "    message = json.loads(line)\n"
        "    output.write_text(json.dumps(valid if mode in ('correct', 'claim', 'partial', 'assessment', 'merge') and index else invalid))\n"
        "    print(json.dumps({'type':'result','session_id':session,'uuid':str(index),\n"
        "     'user_message_uuid':message.get('uuid'), 'num_turns':1,\n"
        "     'subtype':'error_during_execution' if mode == 'error' else 'success',\n"
        "     'is_error':mode == 'error','permission_denials':[]}), flush=True)\n")
    executable.chmod(0o700)
    profile = {"host": "claude", "executable": str(executable), "version": "fixture", "allow_tools": []}
    if mode == "disabled":
        runtime.config["native_report_correction_enabled"] = False
    if mode == "frozen-disabled":
        runtime.plan["request"]["review_options"]["configuration"]["native_report_correction_enabled"] = False
    directory = tmp_path / "job"
    job = review_process.prepare(directory, action, runtime, profile)
    assert f"Edit(/{job['directory']}/**)" in review_process.command(job)
    if mode == "unavailable":
        Path(action["packet"]).unlink()
    review_process.supervise(directory)
    receipt = review_setup.read(directory / "receipt.json")
    assert receipt["worker"] == job["session"]
    assert receipt["status"] == ("failed" if mode == "error" else "completed")
    inputs = sorted(directory.glob("input-*.json"))
    assert len(inputs) == {"correct": 2, "claim": 2, "partial": 3, "assessment": 2, "merge": 2, "exhaust": 2,
                           "disabled": 1, "frozen-disabled": 1, "unavailable": 1, "error": 2}[mode]
    if mode in ("correct", "claim", "partial", "assessment", "merge", "exhaust"):
        first = review_setup.read(directory / "submission-0.json")
        expected = {"claim": "invented-topic", "assessment": "Missing assessed coverage",
                    "merge": "Decision needs record and reason"}
        assert expected.get(mode, "identity mismatch") in first["error"]
        assert Path(first["original"]).read_bytes() == json.dumps(invalid).encode()
        correction = review_setup.read(inputs[1])["message"]["content"]
        assert "Never restart discovery" in correction
        assert str(action["result_file"]) in correction
        last = review_setup.read(directory / f"submission-{len(inputs) - 1}.json")
        assert last["status"] == {"exhaust": "invalid", "partial": "partial"}.get(mode, "valid")
        if mode == "partial":
            assert last["check"]["structurally_complete"] is False
    if mode == "unavailable":
        assert review_setup.read(directory / "submission-0.json")["status"] == "unavailable"
    result = review_setup.read(Path(action["result_file"]))
    assert result == (valid if mode in ("correct", "claim", "partial", "assessment", "merge") else invalid)
    if mode in ("assessment", "merge"):
        review.register(action["assignment"], worker=job["session"])
        collected = review.terminal(action["assignment"])
        assert not any(row["action"] == "recover-report" for row in collected["actions"])
        if mode == "assessment":
            assert len(review_setup.read(collected["adjudication"])["reports"]) == 1
        else:
            final = next(row for row in collected["actions"] if row["action"] == "finalize")
            assert final["outcome"] == "complete"


@pytest.mark.parametrize("initial_error", [None, "Original prompt failure"])
def test_broken_claude_input_pipe_retains_failed_receipt(source, tmp_path, monkeypatch, initial_error):
    review = Fixture(source)
    runtime = review_dispatch.Dispatch(review.path)
    action = review.manifest["launches"][0]
    directory = tmp_path / "job"
    profile = {"host": "claude", "executable": "/offline/claude", "version": "fixture", "allow_tools": []}
    job = review_process.prepare(directory, action, runtime, profile)
    buffer_size = 1024 * 1024
    assert len(json.dumps(job["prompt"]).encode()) < buffer_size // 2
    if initial_error:
        def fail_send(self, process, prompt):
            process.stdin.write(b"buffered prompt")
            raise ValueError(initial_error)

        monkeypatch.setattr(review_process.review_correction.Correction, "send", fail_send)
    reader, writer = os.pipe()
    os.close(reader)
    shutdowns = []
    with os.fdopen(writer, "wb", buffering=buffer_size) as stdin:
        process = SimpleNamespace(pid=4321, stdin=stdin, poll=lambda: 1)
        monkeypatch.setattr(review_process, "subprocess", SimpleNamespace(
            Popen=lambda *args, **kwargs: process, PIPE=subprocess.PIPE, DEVNULL=subprocess.DEVNULL))

        def shutdown(child):
            shutdowns.append(child)
            return True

        monkeypatch.setattr(review_process, "shutdown_group", shutdown)
        review_process.supervise(directory)
        assert stdin.closed
    receipt, path = review_process.terminal_receipt(directory)
    assert path == directory / "receipt.json"
    assert receipt["status"] == "failed" and receipt["failure_kind"] == "runtime"
    if initial_error:
        assert receipt["error"] == initial_error
    else:
        assert "Broken pipe" in receipt["error"]
    assert receipt["exit_code"] == 1 and receipt["shutdown_confirmed"]
    assert receipt["job"] == job["identity"] and receipt["finished"]
    assert shutdowns == [process]
    assert not review_process.active(directory)
    original = path.read_bytes()
    review_process.supervise(directory)
    assert path.read_bytes() == original


def test_claude_retains_permission_diagnostics_and_does_not_reuse_an_earlier_success(tmp_path):
    path = tmp_path / "events.jsonl"
    denial = {"tool_name": "Bash", "tool_use_id": "denied", "tool_input": {"command": "helper"}}
    events = [
        {"type": "system", "subtype": "init", "session_id": "native", "permissionMode": "dontAsk",
         "claude_code_version": "fixture", "tools": ["Read", "Bash"], "plugins": []},
        {"type": "result", "session_id": "native", "subtype": "success",
         "is_error": False, "permission_denials": [denial], "num_turns": 3,
         "usage": {"input_tokens": 200, "output_tokens": 50}},
        {"type": "result", "session_id": "native", "subtype": "success",
         "is_error": False, "permission_denials": [denial], "num_turns": 2,
         "usage": {"input_tokens": 100, "output_tokens": 20}},
        {"type": "assistant", "session_id": "native", "message": {"model": "actual"}},
    ]
    path.write_text("".join(json.dumps(row) + "\n" for row in events))
    observed = review_process.observations(path, "claude", details=True)
    assert observed["finished"] is False
    assert observed["version"] == "fixture" and observed["permission_mode"] == "dontAsk"
    assert observed["permission_denials"] == [denial]
    assert observed["turns"] == 5
    assert observed["usage"] == {"native_turns": [
        {"usage": {"input_tokens": 200, "output_tokens": 50}, "turns": 3},
        {"usage": {"input_tokens": 100, "output_tokens": 20}, "turns": 2}]}


@pytest.mark.process
@pytest.mark.parametrize("host", ["claude", "copilot"])
def test_approved_helpers_are_not_worker_writable_and_remain_executable(process_job, host):
    runtime, action, directory = process_job
    job = review_process.prepare(directory, action, runtime, review_process.profile(host))
    command = review_process.command(job)
    private = Path(job["private"])
    flag = "--deny-tool" if host == "copilot" else "--disallowedTools"
    denied = [command[index + 1] for index, value in enumerate(command) if value == flag]
    for helper in job["helpers"].values():
        path = Path(helper)
        assert not path.is_relative_to(private), "An approved executable must not share the worker write grant"
        assert path.is_relative_to(Path(job["plugin_root"]))
        rule = f"write({path.parent}/**)" if host == "copilot" else f"Edit(/{path.parent}/**)"
        assert rule in denied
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


@pytest.mark.parametrize("boundary", ["claim", "launch"])
def test_crash_reconciliation_only_recovers_proven_nonlaunch(process_job, monkeypatch, boundary):
    runtime, action, directory = process_job
    job = review_process.prepare(directory, action, runtime, review_process.profile("copilot"))
    retain = review_setup.retain
    launched = []

    def crash(path, value):
        retain(path, value)
        if path.name == boundary + ".json":
            raise SystemExit("simulated supervisor crash")

    monkeypatch.setattr(review_setup, "retain", crash)
    monkeypatch.setattr(review_process, "subprocess", SimpleNamespace(
        Popen=lambda *args, **kw: launched.append(args), DEVNULL=subprocess.DEVNULL))
    with pytest.raises(SystemExit):
        review_process.supervise(directory)
    monkeypatch.setattr(review_setup, "retain", retain)
    assert not launched
    assert review_process.reconcile_unlaunched(directory) is (boundary == "claim")
    if boundary == "claim":
        receipt = review_setup.read(directory / "receipt.json")
        assert receipt["job"] == job["identity"] and receipt["work_started"] is False
        assert receipt["failure_kind"] == "startup"
    review_process.supervise(directory)
    assert not launched


@pytest.mark.process
def test_wrong_requested_identity_is_never_published_as_started(process_job):
    runtime, action, directory = process_job
    action["prompt"] = "wait-for-cancel wrong-session"
    review_process.prepare(directory, action, runtime, review_process.profile("copilot"))
    review_process.supervise(directory)
    assert not (directory / "started.json").exists()
    receipt = review_setup.read(directory / "receipt.json")
    assert "different session" in receipt["error"]
    assert receipt["status"] == "failed" and receipt["shutdown_confirmed"]
    assert not review_process.active(directory)
    with pytest.raises(ProcessLookupError):
        os.killpg(receipt["pid"], 0)
    events = [json.loads(line) for line in (directory / "stdout.jsonl").read_text().splitlines()]
    assert any(event.get("data", {}).get("sessionId") == "wrong-session" for event in events)


@pytest.mark.parametrize("group_stops", [False, True])
def test_cancellation_confirms_group_not_just_exited_leader(monkeypatch, group_stops):
    clock, signals = [0], []
    process = SimpleNamespace(pid=4321, poll=lambda: 0)
    monkeypatch.setattr(review_process.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(review_process.time, "sleep", lambda delay: clock.__setitem__(0, clock[0] + delay))

    def signal_group(pid, sig):
        assert pid == process.pid
        if sig == 0 and group_stops and review_process.signal.SIGKILL in signals:
            raise ProcessLookupError
        if sig:
            signals.append(sig)

    monkeypatch.setattr(review_process.os, "killpg", signal_group)
    assert review_process.shutdown_group(process) is group_stops
    assert review_process.signal.SIGKILL in signals
    assert clock[0] < 15


@pytest.mark.parametrize("exit_code", [0, 1])
@pytest.mark.parametrize("group_stops", [False, True])
def test_ordinary_native_exit_confirms_entire_group_before_acceptance(
        process_job, monkeypatch, exit_code, group_stops):
    runtime, action, directory = process_job
    job = review_process.prepare(directory, action, runtime, review_process.profile("copilot"))
    clock, signals = [0], []
    monkeypatch.setattr(review_process.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(review_process.time, "sleep", lambda delay: clock.__setitem__(0, clock[0] + delay))

    def launch(*args, **kwargs):
        events = [{"type": "session.start", "data": {"sessionId": job["session"],
                                                   "selectedModel": "observed", "reasoningEffort": "high"}},
                  {"type": "assistant.message", "data": {"model": "observed"}},
                  {"type": "assistant.turn_end", "data": {"turnId": "0"}},
                  {"type": "result", "sessionId": job["session"], "exitCode": exit_code,
                   "usage": {"premiumRequests": 1}}]
        kwargs["stdout"].write("".join(json.dumps(event) + "\n" for event in events).encode())
        kwargs["stdout"].flush()
        return SimpleNamespace(pid=4321, poll=lambda: exit_code)

    def signal_group(pid, sig):
        assert pid == 4321
        if sig == 0 and group_stops and signals:
            raise ProcessLookupError
        if sig:
            signals.append(sig)

    monkeypatch.setattr(review_process, "subprocess", SimpleNamespace(Popen=launch, DEVNULL=subprocess.DEVNULL))
    monkeypatch.setattr(review_process.os, "killpg", signal_group)
    review_process.supervise(directory)
    receipt = review_setup.read(directory / "receipt.json")
    assert receipt["shutdown_confirmed"] is group_stops
    assert receipt["status"] == ("completed" if group_stops and exit_code == 0 else "failed")
    assert receipt["exit_code"] == exit_code and receipt["worker"] == job["session"]
    assert receipt["model"] == "observed" and receipt["effort"] == "high"
    assert receipt["usage"] == {"premiumRequests": 1} and receipt["turns"] == 1
    assert receipt["plugin_source"]["status"] == "unverified"
    assert signals and clock[0] < 15
    if not group_stops:
        with pytest.raises(ValueError, match="remains active"):
            review_process.terminal_receipt(directory)


@pytest.mark.parametrize("evidence", ["malformed", "wrong-session"])
def test_unconfirmed_shutdown_keeps_its_error_when_native_observations_are_invalid(
        process_job, monkeypatch, evidence):
    runtime, action, directory = process_job
    review_process.prepare(directory, action, runtime, review_process.profile("copilot"))

    def launch(*args, **kwargs):
        kwargs["stdout"].write(b"retained native evidence\n")
        return SimpleNamespace(pid=4321, poll=lambda: 0)

    def observed(*args, **kwargs):
        if evidence == "malformed":
            raise ValueError("Malformed native event")
        return {"worker": "foreign-session"}

    monkeypatch.setattr(review_process, "subprocess", SimpleNamespace(Popen=launch, DEVNULL=subprocess.DEVNULL))
    monkeypatch.setattr(review_process, "signal_group", lambda *args: True)
    monkeypatch.setattr(review_process, "shutdown_group", lambda *args: False)
    monkeypatch.setattr(review_process, "observations", observed)
    review_process.supervise(directory)
    receipt = review_setup.read(directory / "receipt.json")
    assert receipt["error"] == "Owned process-group shutdown is unconfirmed; retain this job for reconciliation"
    assert receipt["status"] == "failed" and receipt["shutdown_confirmed"] is False
    assert receipt["exit_code"] == 0 and receipt["worker"] is None
    assert (directory / "stdout.jsonl").read_bytes() == b"retained native evidence\n"


def test_probe_returns_bounded_unconfirmed_shutdown_instead_of_waiting_forever(tmp_path, monkeypatch):
    clock = [0]
    monkeypatch.setattr(review_process, "prepare", lambda directory, *args, **kw: directory.mkdir())
    monkeypatch.setattr(review_process, "profile", lambda host: {})
    monkeypatch.setattr(review_process_probe, "subprocess", SimpleNamespace(
        Popen=lambda *args, **kw: SimpleNamespace(poll=lambda: None), DEVNULL=subprocess.DEVNULL))
    monkeypatch.setattr(review_process_probe.time, "monotonic", lambda: clock[0])

    def advance(delay):
        clock[0] += 10
        assert clock[0] < 200, "Probe still waits after shutdown deadline"

    monkeypatch.setattr(review_process_probe.time, "sleep", advance)
    result = review_process_probe.probe("copilot", tmp_path / "probe")
    assert result["status"] == "shutdown-unconfirmed"
    assert result["cancellation_requested"] and Path(result["evidence"]).is_relative_to(tmp_path)


def test_unconfirmed_shutdown_can_be_confirmed_later_without_rewriting_original(process_job, monkeypatch):
    _, _, directory = process_job
    directory.mkdir()
    original = {"job": "fixture", "pid": 4321, "status": "failed", "finished": "original",
                "shutdown_confirmed": False}
    path = directory / "receipt.json"
    review_setup.retain(path, original)
    content = path.read_bytes()
    monkeypatch.setattr(review_process, "signal_group", lambda process, sig: True)
    with pytest.raises(ValueError, match="remains active"):
        review_process.terminal_receipt(directory)
    monkeypatch.setattr(review_process, "signal_group", lambda process, sig: False)
    receipt, evidence = review_process.terminal_receipt(directory)
    assert receipt["shutdown_confirmed"] is True and receipt["status"] == "failed"
    assert path.read_bytes() == content
    assert review_setup.read(evidence)["original"] == original
    assert review_process.terminal_receipt(directory) == (receipt, evidence)
