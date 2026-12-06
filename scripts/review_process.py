#!/usr/bin/env python3
"""Own one fresh native CLI process and retain its terminal evidence."""

import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time
from uuid import uuid4

import report_json
import review_assignments as records
import review_correction
import review_ledger as storage
import review_run
import review_setup
import review_source


HOSTS = ("claude", "copilot", "codex")


def claude_helper_rules(helpers):
    rules = []
    for path in helpers.values():
        single = "'" + path.replace("'", "'\"'\"'") + "'"
        double = '"' + re.sub(r'([\\$`"])', r'\\\1', path) + '"'
        rules.extend(f"Bash({prefix}{spelling} *)"
                     for spelling in (path, single, double)
                     for prefix in ("", "python3 ", "python3 -B "))
    return rules


def copilot_helper_rules(helpers):
    rules = []
    for path in helpers.values():
        single = "'" + path.replace("'", "'\"'\"'") + "'"
        double = '"' + re.sub(r'([\\$`"])', r'\\\1', path) + '"'
        rules.extend(f"shell({spelling}:*)" for spelling in (path, single, double))
    return rules


def profile(host, allow=(), plugin_dir=None):
    records.require(host in HOSTS, "Choose claude, copilot or codex")
    executable = shutil.which(host)
    records.require(executable is not None, f"{host} is unavailable; use a supported native host")
    version = subprocess.run([executable, "--version"], capture_output=True, text=True, timeout=15, check=True)
    records.require(host != "codex" or not allow, "Codex uses its configured permission profile, not tool rules")
    records.require(all(isinstance(rule, str) and rule.strip() and "\0" not in rule for rule in allow),
                    "Native tool approval rules must be nonempty strings")
    value = {"host": host, "executable": str(Path(executable).absolute()),
             "version": version.stdout.strip(), "allow_tools": list(allow)}
    if host == "claude":
        value["subagent_model"] = os.environ.get("CLAUDE_CODE_SUBAGENT_MODEL") or None
    if plugin_dir is not None:
        records.require(host == "copilot", "Loaded-source receipts currently support only Copilot")
        source = review_source.describe(plugin_dir)
        records.require(Path(source["root"]) == Path(__file__).resolve().parents[1],
                        "Run the helper from the same plugin source that native workers will load")
        value["plugin_source"] = source
    return value


def model_configuration(configuration, directory, *, capture=False):
    records.verify_identity(configuration)
    native = configuration["profile"]
    if native["host"] != "claude" or "subagent_model" in native:
        return configuration
    path = storage.safe_path(directory, "model-defaults.json")
    if capture and not path.exists():
        review_setup.retain(path, records.seal({
            "configuration": configuration["identity"],
            "subagent_model": os.environ.get("CLAUDE_CODE_SUBAGENT_MODEL") or None,
        }))
    if not path.exists():
        return configuration
    saved = review_setup.read(path)
    records.verify_identity(saved)
    records.require(saved["configuration"] == configuration["identity"],
                    "Retained model default belongs to another runner configuration")
    return records.seal({
        **{key: value for key, value in configuration.items() if key != "identity"},
        "profile": {**native, "subagent_model": saved["subagent_model"]},
    })


def model_resolution(native_profile, choice):
    if choice["model"]:
        return {"model": choice["model"], "source": "explicit role selection"}
    if native_profile["host"] == "claude":
        configured = native_profile.get("subagent_model")
        if configured:
            return {"model": configured, "source": "CLAUDE_CODE_SUBAGENT_MODEL"}
    return {"model": None, "source": "native default; resolved name unavailable before execution"}


def command(job):
    host = job["profile"]["host"]
    executable = job["profile"]["executable"]
    choice = job["selection"]
    if host == "claude":
        permission_mode = job.get("permission_mode", "dontAsk")
        records.require(permission_mode in ("auto", "dontAsk"), "Unsupported Claude worker permission mode")
        args = [executable, "--output-format", "stream-json", "--verbose",
                "--permission-mode", permission_mode, "--session-id", job["session"],
                "--add-dir", job["private"], "--strict-mcp-config",
                "--tools", "Read,Glob,Grep,Bash,Write,Edit,WebFetch",
                "--disallowedTools", f"Agent,Task,Edit(/{job['root']}/**)"]
        rules = [f"Edit(/{job['private']}/**)", *claude_helper_rules(job.get("helpers", {}))]
        if permission_mode == "dontAsk":
            rules += ["WebFetch"]
        for rule in rules:
            args += ["--allowedTools", rule]
        for rule in job["profile"]["allow_tools"]:
            args += ["--allowedTools", rule]
        if choice["effort"]:
            args += ["--effort", choice["effort"]]
        args += (["--input-format", "stream-json", "--print"] if job.get("report_correction") else
                 ["--print", job["prompt"]])
    elif host == "copilot":
        args = [executable, "--output-format", "json", "--session-id", job["session"],
                "--no-ask-user", "--no-custom-instructions", "--add-dir", job["private"],
                "--disable-builtin-mcps", "--available-tools", "view", "glob", "rg", "bash",
                "apply_patch", "web_fetch", "--deny-tool", f"write({job['root']}/**)"]
        for rule in [f"write({job['private']}/**)",
                     *copilot_helper_rules(job.get("helpers", {}))]:
            args += ["--allow-tool", rule]
        for rule in job["profile"]["allow_tools"]:
            args += ["--allow-tool", rule]
        if choice["effort"]:
            args += ["--reasoning-effort", choice["effort"]]
        args += ["--prompt", job["prompt"]]
    else:
        args = [executable, "--ask-for-approval", "never", "exec", "--json",
                "--sandbox", "workspace-write", "--cd", job["private"], "--skip-git-repo-check",
                "-c", "sandbox_workspace_write.network_access=false",
                "-c", "sandbox_workspace_write.exclude_tmpdir_env_var=true",
                "-c", "sandbox_workspace_write.exclude_slash_tmp=true"]
        if choice["effort"]:
            args += ["-c", "model_reasoning_effort=" + json.dumps(choice["effort"])]
        args += [job["prompt"]]
    resolved = job.get("model_resolution") or model_resolution(job["profile"], choice)
    if resolved["model"]:
        args += ["--model", resolved["model"]]
    if job["profile"].get("plugin_source"):
        args += ["--plugin-dir", job["profile"]["plugin_source"]["root"]]
    if job.get("plugin_root") and host in ("copilot", "claude"):
        args += ["--add-dir", job["plugin_root"]]
        args += (["--deny-tool", f"write({job['plugin_root']}/**)"] if host == "copilot" else
                 ["--disallowedTools", f"Edit(/{job['plugin_root']}/**)"])
    for folder in dict.fromkeys(str(Path(path).parent) for path in job.get("helpers", {}).values()):
        if host == "copilot":
            args += ["--deny-tool", f"write({folder}/**)"]
        elif host == "claude":
            args += ["--disallowedTools", f"Edit(/{folder}/**)"]
    if host == "claude" and job.get("directory"):
        args += ["--disallowedTools", f"Edit(/{job['directory']}/**)"]
    return args


def observations(path, host, *, details=False):
    worker, model, finished = None, None, False
    metadata = {"effort": None, "version": None, "usage": {}, "turns": None}
    if host == "claude":
        metadata.update(permission_mode=None, permission_denials=[], tools=[], plugins=[], plugin_errors=[])
    claude_turns = []
    selected, effort, turns = None, None, set()
    with path.open("rb") as stream:
        while line := stream.readline(16 * 1024 * 1024 + 1):
            if len(line) > 16 * 1024 * 1024:
                raise ValueError("Native event exceeds the supported size; retain raw evidence")
            try:
                event = report_json.strict_loads(line.decode())
            except (ValueError, UnicodeError):
                continue
            if not isinstance(event, dict):
                continue
            previous = worker
            if host == "claude":
                worker = event.get("session_id") or worker
                if event.get("type") == "system" and event.get("subtype") == "init":
                    metadata.update(version=event.get("claude_code_version"),
                                    permission_mode=event.get("permissionMode"),
                                    tools=event.get("tools", []), plugins=event.get("plugins", []),
                                    plugin_errors=event.get("plugin_errors", []))
                if event.get("type") == "assistant":
                    finished = False
                    message = event.get("message")
                    records.require(isinstance(message, dict), "Malformed native assistant event")
                    model = message.get("model") or model
                if event.get("type") == "result":
                    finished = event.get("subtype") == "success" and not event.get("is_error")
                    claude_turns.append({"usage": event.get("usage", {}), "turns": event.get("num_turns")})
                    metadata["usage"] = (claude_turns[0]["usage"] if len(claude_turns) == 1 else
                                         {"native_turns": claude_turns})
                    counts = [turn["turns"] for turn in claude_turns]
                    metadata["turns"] = sum(counts) if all(type(count) is int for count in counts) else None
                    for denial in event.get("permission_denials", []):
                        if denial not in metadata["permission_denials"]:
                            metadata["permission_denials"].append(denial)
            elif host == "codex":
                if event.get("type") == "thread.started":
                    worker = event.get("thread_id")
                if event.get("type") == "turn.completed":
                    finished = True
                    metadata["usage"] = event.get("usage", {})
                if event.get("type") == "turn.failed":
                    finished = False
                if event.get("type") == "turn.started":
                    finished = False
            else:
                data = event.get("data", {})
                records.require(isinstance(data, dict), "Malformed native event data")
                if event.get("type") == "session.start":
                    worker = data.get("sessionId")
                    selected, effort = data.get("selectedModel"), data.get("reasoningEffort")
                    metadata["version"] = data.get("copilotVersion")
                if event.get("type") == "assistant.message":
                    model = data.get("model") or model
                if event.get("type") == "assistant.turn_end" and data.get("turnId") is not None:
                    turns.add(str(data.get("turnId")))
                    metadata["turns"] = len(turns)
                if event.get("type") == "result":
                    worker = event.get("sessionId") or worker
                    finished = event.get("exitCode") == 0
                    metadata["usage"] = event.get("usage", {})
            records.require(previous is None or worker == previous, "Conflicting native session identities")
    records.require(worker is None or isinstance(worker, str) and bool(worker.strip()),
                    "Invalid native session identity")
    if model is not None and model == selected:
        metadata["effort"] = effort
    return {"worker": worker, "model": model, "finished": finished, **(metadata if details else {})}


def paths(directory):
    return {key: storage.safe_path(directory, name) for key, name in {
        "job": "job.json", "claim": "claim.json", "receipt": "receipt.json", "stdout": "stdout.jsonl",
        "stderr": "stderr.txt", "cancel": "cancel.json", "lock": "worker.lock",
        "started": "started.json", "launch": "launch.json",
    }.items()}


def active(directory):
    target = paths(directory)["lock"]
    if not target.exists():
        return False
    with os.fdopen(review_run.regular_fd(target, os.O_RDWR), "a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def reconcile_unlaunched(directory):
    files = paths(directory)
    with os.fdopen(review_run.regular_fd(files["lock"], os.O_CREAT | os.O_RDWR), "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        if files["receipt"].exists() or files["launch"].exists():
            return False
        job = review_setup.read(files["job"])
        records.verify_identity(job)
        if files["claim"].exists():
            claim = review_setup.read(files["claim"])
            if claim.get("launch_protocol") != 1 or claim.get("job") != job["identity"]:
                return False
        review_setup.retain(files["receipt"], {
            "job": job["identity"], "worker": None, "model": None, "status": "failed",
            "failure_kind": "startup", "work_started": False, "exit_code": None,
            "started": None, "finished": review_run.now(), "shutdown_confirmed": True,
            "error": "Supervisor stopped before the durable launch boundary; native work never started."})
        return True


def signal_group(pid, sig):
    try:
        os.killpg(pid, sig)
        return True
    except ProcessLookupError:
        return False


def shutdown_group(process):
    deadline = time.monotonic() + 10
    signal_group(process.pid, signal.SIGINT)
    killed = False
    while True:
        process.poll()
        if not signal_group(process.pid, 0):
            return True
        if time.monotonic() >= deadline:
            if killed:
                return False
            signal_group(process.pid, signal.SIGKILL)
            deadline, killed = time.monotonic() + 2, True
        time.sleep(0.1)


def verify_session(job, observed):
    records.require(job["profile"]["host"] == "codex" or observed["worker"] in (None, job["session"]),
                    "Native CLI returned a different session identity")


def terminal_receipt(directory):
    files = paths(directory)
    receipt = review_setup.read(files["receipt"])
    if receipt.get("shutdown_confirmed") is not False:
        return receipt, files["receipt"]
    pid = receipt.get("pid")
    records.require(type(pid) is int and pid > 0 and not active(directory),
                    "Supervisor shutdown is unconfirmed; retry collection after native shutdown")
    records.require(not signal_group(pid, 0),
                    "Owned process group remains active; reconcile native shutdown before retrying collection")
    path = storage.safe_path(directory, "shutdown-confirmation.json")
    if path.exists():
        confirmation = review_setup.read(path)
        records.require(confirmation["original"] == receipt, "Shutdown confirmation belongs to another receipt")
    else:
        confirmation = {"original": receipt, "confirmed": review_run.now(),
                        "source": "Owned process group no longer exists; no process was signalled"}
        review_setup.retain(path, confirmation)
    return {**receipt, "shutdown_confirmed": True, "finished": confirmation["confirmed"]}, path


def capture_observations(job, directory, receipt):
    observed = observations(paths(directory)["stdout"], job["profile"]["host"], details=True)
    verify_session(job, observed)
    receipt.update({key: observed[key] for key in ("worker", "model", "effort", "version", "usage", "turns")})
    if job["profile"]["host"] == "claude":
        receipt.update({key: observed[key] for key in (
            "permission_mode", "permission_denials", "tools", "plugins", "plugin_errors")})
    receipt["plugin_source"] = review_source.observation(job, directory)
    return observed


def supervise(directory):
    files = paths(directory)
    job = review_setup.read(files["job"])
    records.verify_identity(job)
    storage.external_directory(directory, Path(job["root"]))
    with os.fdopen(review_run.regular_fd(files["lock"], os.O_CREAT | os.O_RDWR), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if files["receipt"].exists() or files["claim"].exists():
            return
        review_setup.retain(files["claim"], {
            "job": job["identity"], "supervisor": os.getpid(), "launch_protocol": 1})
        receipt = {"job": job["identity"], "worker": None, "model": None, "status": "failed",
                   "failure_kind": "startup", "work_started": False, "exit_code": None,
                   "started": review_run.now(), "finished": None, "error": None}
        process = correction = None
        try:
            if files["cancel"].exists():
                receipt.update(status="cancelled", failure_kind=None)
                receipt["finished"] = review_run.now()
                review_setup.retain(files["receipt"], receipt)
                return
            with os.fdopen(review_run.regular_fd(files["stdout"], os.O_CREAT | os.O_EXCL | os.O_WRONLY), "wb") as out, \
                    os.fdopen(review_run.regular_fd(files["stderr"], os.O_CREAT | os.O_EXCL | os.O_WRONLY), "wb") as err:
                environment = os.environ.copy()
                if job["profile"]["host"] == "claude" and "subagent_model" in job["profile"]:
                    configured = job["profile"]["subagent_model"]
                    if configured:
                        environment["CLAUDE_CODE_SUBAGENT_MODEL"] = configured
                    else:
                        environment.pop("CLAUDE_CODE_SUBAGENT_MODEL", None)
                environment.pop(review_source.JOB_ENV, None)
                if job["profile"].get("plugin_source"):
                    environment[review_source.JOB_ENV] = str(files["job"])
                arguments = command(job)
                correction = review_correction.Correction(directory, job) if job.get("report_correction") else None
                review_setup.retain(files["launch"], {"job": job["identity"], "supervisor": os.getpid()})
                process = subprocess.Popen(arguments, cwd=job["root"],
                                           stdin=subprocess.PIPE if correction else subprocess.DEVNULL, env=environment,
                                           stdout=out, stderr=err, start_new_session=True)
                receipt.update(pid=process.pid, failure_kind="runtime", work_started=None)
                if correction:
                    correction.send(process, job["prompt"])
                cancelled = False
                while process.poll() is None:
                    if not files["started"].exists():
                        observed = observations(files["stdout"], job["profile"]["host"])
                        verify_session(job, observed)
                        if observed["worker"]:
                            review_setup.retain(files["started"], {
                                "worker": observed["worker"], "job": job["identity"],
                                "source": "Native session identity in " + str(files["stdout"])})
                    if files["cancel"].exists() and not cancelled:
                        cancelled = True
                        break
                    if correction:
                        correction.advance(process)
                    time.sleep(0.1)
                cancelled = cancelled or files["cancel"].exists()
                receipt["shutdown_confirmed"] = (
                    not signal_group(process.pid, 0) or shutdown_group(process))
                receipt["exit_code"] = process.poll()
                if not receipt["shutdown_confirmed"]:
                    try:
                        capture_observations(job, directory, receipt)
                    except (OSError, ValueError, TypeError):
                        pass
                records.require(receipt["shutdown_confirmed"],
                                "Owned process-group shutdown is unconfirmed; retain this job for reconciliation")
            observed = capture_observations(job, directory, receipt)
            if cancelled:
                receipt.update(status="cancelled", failure_kind=None)
            elif receipt["exit_code"] == 0 and observed["finished"] and observed["worker"]:
                receipt.update(status="completed", failure_kind=None)
            else:
                receipt["error"] = "Native process failed or lacks a recognized successful terminal event"
        except (OSError, ValueError, TypeError) as error:
            receipt["error"] = str(error)
            if process is not None and "shutdown_confirmed" not in receipt:
                receipt["shutdown_confirmed"] = shutdown_group(process)
                receipt["exit_code"] = process.poll()
        receipt["finished"] = review_run.now()
        if correction is not None and process is not None and not process.stdin.closed:
            try:
                process.stdin.close()
            except OSError as error:
                receipt["error"] = receipt["error"] or str(error)
                if receipt["status"] == "completed":
                    receipt.update(status="failed", failure_kind="runtime")
        review_setup.retain(files["receipt"], receipt)


def prepare(directory, launch, runtime, native_profile, *, helpers=None):
    if native_profile.get("plugin_source"):
        records.require(review_source.describe(native_profile["plugin_source"]["root"]) == native_profile["plugin_source"],
                        "Pinned plugin source changed; restore it before remaining native launches")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = paths(directory)["job"]
    if target.exists():
        job = review_setup.read(target)
        records.verify_identity(job)
        records.require(job["assignment"] == launch["assignment"] and job["assignment_prompt"] == launch["prompt"] and
                        job["profile"] == native_profile, "Native assignment changed; retain the original job")
        return job
    role = launch.get("selection_role", "reviewer" if launch["role"] == "category-reviewer" else "lead")
    choice = runtime.manifest["selection"]["roles"][role]
    helpers = helpers or {name: str(Path(__file__).with_name(name + ".py").resolve())
                          for name in ("review_work", "review_assignments")}
    prompt = launch["prompt"] + "\nNative execution aliases (same helpers and arguments): " + json.dumps(helpers)
    correction = {}
    frozen = runtime.plan["request"].get("review_options", {}).get("configuration", {})
    current = getattr(runtime, "config", frozen)
    permissions = {}
    if native_profile["host"] == "claude":
        permissions["permission_mode"] = ("auto" if all(
            config.get("claude_auto_permissions_enabled", False) for config in (frozen, current)) else "dontAsk")
        prompt += (
            "\nNative permission mode: " + permissions["permission_mode"] + ". "
            "Native deny rules remain in force. A denied command is not evidence that all Bash is "
            "unavailable; inspect its reason and use an allowed alternative within this assignment. "
            "Never bypass a denial, change permissions or edit the reviewed source.")
    if native_profile["host"] == "claude" and launch["role"] in (
            "category-reviewer", "report-adjudicator", "merge-adjudicator") and (
            launch["role"] != "report-adjudicator" or runtime.plan.get("assessment_contract", 0) == 1) and all(
            config.get("native_report_correction_enabled", False) for config in (frozen, current)):
        packet = review_setup.read(launch["packet"])
        records.verify_identity(packet)
        if launch["role"] == "category-reviewer":
            prompt += ("\nReport identity fields (copy these literal values, not research.run_id): " +
                       json.dumps(review_correction.report_binding(packet)))
        correction = {"report_correction": {
            "packet": launch["packet"], "packet_identity": packet["identity"], "limit": 2,
            "json_recovery": current.get("report_json_recovery_enabled", False)}}
        if launch["role"] == "report-adjudicator":
            correction["report_correction"]["attempt"] = str(
                runtime.path("attempt", packet["assessment_binding"]["attempt"]))
        if launch["role"] == "merge-adjudicator":
            merge_input = review_setup.read(packet["inputs"][0])
            records.verify_identity(merge_input)
            correction["report_correction"].update(
                merge_input=packet["inputs"][0], input_identity=merge_input["identity"])
    job = records.seal({
        "schema": 1, **{key: launch[key] for key in ("assignment", "role", "prompt", "result_file")},
        "prompt": prompt, "assignment_prompt": launch["prompt"], "helpers": helpers,
        "session": str(uuid4()), "profile": native_profile, "root": runtime.plan["request"]["root"],
        "private": str(runtime.private), "selection": choice,
        "model_resolution": model_resolution(native_profile, choice),
        "plugin_root": str(Path(__file__).resolve().parents[1]),
        "directory": str(directory), **permissions, **correction,
    })
    review_setup.retain(target, job)
    return job


if __name__ == "__main__":
    supervise(Path(sys.argv[1]).absolute())
