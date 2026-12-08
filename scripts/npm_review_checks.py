#!/usr/bin/env python3
"""Run explicitly authorized npm comparison checks and render evidence coverage."""

import argparse
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import sys
import tarfile
import time
from uuid import uuid4

import npm_review_inventory as inventory
from report_json import strict_loads
import review_ledger as ledger


FEATURE = "npm-review-paired-checks"
ROLES = ("comparison_base", "target_tip", "head")
IMAGE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9./:_-]*@sha256:[a-f0-9]{64}\Z")
IDENTITY = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*\Z")
MAX_LOG = 128 * 1024
MAX_SNAPSHOT = 64 * 1024 * 1024
require = ledger.require
SHELL = 'mkdir -p /work/.home && tar -xf - -C /work && cd "/work/$1" || exit 125; shift; exec "$@"'
RUNNER_PROTOCOL = 2


def checked_environment(value):
    ledger.fields(value, "image toolchain")
    require(isinstance(value["image"], str) and IMAGE.fullmatch(value["image"]), "Use a pinned OCI image digest")
    ledger.text(value["toolchain"])
    return value


def check_plan(plan, pins):
    ledger.fields(plan, "authorization context checks")
    ledger.text(plan["authorization"])
    require(IDENTITY.fullmatch(plan["context"]), "Use an explicitly selected local Docker context")
    require(isinstance(plan["checks"], list), "Supply an explicit check plan")
    result, names = {}, set()
    for check in plan["checks"]:
        ledger.fields(check, "name argv cwd environments timeout required")
        name = ledger.text(check["name"])
        require(name not in names, "Check names must be distinct")
        names.add(name)
        argv = check["argv"]
        require(isinstance(argv, list) and argv and all(isinstance(item, str) and "\0" not in item for item in argv)
                and bool(argv[0]), "Supply a literal executable and argument list")
        cwd = inventory.safe_relative(check["cwd"], empty=True)
        require(type(check["timeout"]) is int and 1 <= check["timeout"] <= 1800
                and type(check["required"]) is bool, "Invalid bounded check timeout or required flag")
        require(set(check["environments"]) == set(ROLES), "Record a pinned environment or explicit skip for every role")
        for role in ROLES:
            environment = check["environments"][role]
            if not isinstance(environment, dict):
                reason = ledger.text(environment)
                execution = {"name": name, "roles": [role], "required": check["required"],
                             "snapshot": pins[role], "skip": reason}
                result[ledger.digest(ledger.encode(execution))] = execution
                continue
            expected = {"snapshot": pins[role], "environment": checked_environment(environment), "argv": argv,
                        "cwd": cwd, "context": plan["context"], "timeout": check["timeout"]}
            key = ledger.digest(ledger.encode(expected))
            execution = result.setdefault(key, {"operation": expected, "names": [], "roles": [], "required": False,
                                               "requests": []})
            if name not in execution["names"]:
                execution["names"].append(name)
            if role not in execution["roles"]:
                execution["roles"].append(role)
            execution["required"] |= check["required"]
            execution["requests"].append({"name": name, "role": role, "required": check["required"]})
    return result


def snapshot_archive(root, snapshot):
    entries = inventory.tree(root, snapshot)
    require(all(mode in ("100644", "100755") and kind == "blob" for mode, kind, _ in entries.values()),
            "Snapshot contains links or submodules; use a separately verified isolated environment")
    sizes = ledger.git(root, ["ls-tree", "-rlz", snapshot]).split(b"\0")
    total = sum(int(item.split(b"\t", 1)[0].split()[-1]) for item in sizes if item)
    require(total <= MAX_SNAPSHOT, "Snapshot exceeds the execution input limit")
    data = ledger.git(root, ["archive", "--format=tar", snapshot])
    require(len(data) <= MAX_SNAPSHOT + 16 * 1024 * 1024, "Snapshot archive exceeds the execution input limit")
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
        for member in archive:
            path = inventory.safe_relative(member.name.rstrip("/") if member.isdir() else member.name)
            if member.isdir():
                continue
            require(path in entries and path not in seen and member.isfile(), "Git archive contains an unexpected member")
            mode, _, expected = entries[path]
            payload = archive.extractfile(member).read()
            algorithm = hashlib.sha1 if len(expected) == 40 else hashlib.sha256
            actual = algorithm(f"blob {len(payload)}\0".encode() + payload).hexdigest()
            require(expected == actual and (mode == "100755") == bool(member.mode & 0o111),
                    "Git archive differs from the pinned executable snapshot")
            seen.add(path)
    require(seen == entries.keys(), "Git archive omitted tracked files; check export-ignore or manual isolation")
    return data


def docker_context(context):
    env = {key: value for key, value in os.environ.items() if key not in ("DOCKER_CONTEXT", "DOCKER_HOST")}
    binary = ["docker", "--context", context]
    probe = subprocess.run(["docker", "context", "inspect", context, "--format", "{{.Endpoints.docker.Host}}"],
                           env=env, capture_output=True, timeout=15)
    require(probe.returncode == 0 and probe.stdout.decode().strip().startswith("unix:///"),
            "An available, local Unix-socket Docker engine is required")
    return binary, env


def image_identity(binary, env, image):
    probe = subprocess.run([*binary, "image", "inspect", "--format", "{{.Id}}", image],
                           env=env, capture_output=True, timeout=15)
    observed = probe.stdout.decode().strip()
    require(probe.returncode == 0 and re.fullmatch(r"sha256:[a-f0-9]{64}", observed),
            "Pinned image is not available locally; no image will be pulled")
    return observed


def container_command(binary, operation, name):
    return [*binary, "run", "--pull=never", "--rm", "--interactive", "--name", name,
            "--label", f"ioncache.review-check={name}", "--network", "none", "--read-only",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", "65534:65534",
            "--pids-limit", "256", "--memory", "2g", "--cpus", "2",
            "--tmpfs", "/work:rw,exec,nosuid,nodev,size=1073741824,mode=1777",
            "--tmpfs", "/tmp:rw,nosuid,nodev,size=134217728,mode=1777",
            "--env", "CI=1", "--env", "HOME=/work/.home", "--entrypoint", "/bin/sh",
            operation["environment"]["image"], "-c", SHELL, "ioncache-check", operation["cwd"], *operation["argv"]]


def cleanup(binary, env, name):
    probe = subprocess.run([*binary, "container", "inspect", "--format",
                            '{{ index .Config.Labels "ioncache.review-check" }}', name],
                           env=env, capture_output=True, timeout=10)
    if probe.returncode != 0:
        return "not confirmed; inspect the exact container before retrying"
    if probe.stdout.decode().strip() != name:
        return "container label mismatch; not removed"
    stopped = subprocess.run([*binary, "container", "rm", "--force", name],
                             env=env, capture_output=True, timeout=10)
    return "removed" if stopped.returncode == 0 else "removal unconfirmed"


def verify_not_running(operation, name):
    require(re.fullmatch(r"ioncache-check-[a-f0-9]{32}", name), "Saved container identity is invalid")
    binary, env = docker_context(operation["context"])
    probe = subprocess.run([*binary, "container", "ls", "--all", "--filter", f"name=^/{name}$", "--quiet"],
                           env=env, capture_output=True, timeout=15)
    require(probe.returncode == 0 and not probe.stdout.strip(),
            "Prior container may still exist; reconcile the exact container before retrying")


def capture(command, environment, archive, timeout):
    import tempfile

    with tempfile.TemporaryFile() as source:
        source.write(archive)
        source.seek(0)
        with subprocess.Popen(command, env=environment, stdin=source, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT) as process, selectors.DefaultSelector() as ready:
            ready.register(process.stdout, selectors.EVENT_READ)
            deadline = time.monotonic() + timeout
            output, truncated = bytearray(), False
            while ready.select(max(0, deadline - time.monotonic())):
                chunk = os.read(process.stdout.fileno(), 16384)
                if not chunk:
                    break
                remaining = MAX_LOG - len(output)
                output.extend(chunk[:remaining])
                truncated |= len(chunk) > remaining
                if time.monotonic() >= deadline:
                    break
            try:
                status = process.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                status = None
    return status, output.decode(errors="replace"), truncated


def run_container(root, operation, name):
    binary, env = docker_context(operation["context"])
    image = image_identity(binary, env, operation["environment"]["image"])
    source = snapshot_archive(root, operation["snapshot"])
    command = container_command(binary, operation, name)
    status, log, truncated = capture(command, env, source, operation["timeout"])
    if status is None:
        try:
            detail = cleanup(binary, env, name)
        except (OSError, subprocess.TimeoutExpired):
            detail = "cleanup unavailable"
        outcome = "interrupted"
        reason = "Timeout; exact container cleanup: " + detail
    elif status in (125, 126, 127):
        outcome, reason = "unavailable", "Docker, container setup or the isolated executable could not start"
    else:
        outcome, reason = ("passed" if status == 0 else "failed"), None
    return {"status": outcome, "exit": status, "image_config": image, "runner_argv": command,
            "log": log, "truncated": truncated, "reason": reason}


def launch(root, file, plan_id, execution):
    token = "ioncache-check-" + uuid4().hex
    result = {"plan": plan_id, "execution": execution, "status": "started", "container": token,
              "runner_protocol": RUNNER_PROTOCOL}
    inventory.write(file, result)
    try:
        result.update(run_container(root, execution["operation"], token))
    except (OSError, ValueError, tarfile.TarError, subprocess.TimeoutExpired) as error:
        result.update(status="unavailable", reason=str(error))
    inventory.write(file, result)
    return result


def receipts(root, folder, plan, pins, *, execute, retry=False):
    executions = check_plan(plan, pins)
    plan_id = ledger.digest(ledger.encode(plan))
    area = ledger.safe_path(folder, "paired-checks/" + plan_id)
    area.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = ledger.safe_path(area, ".lock")
    output = {}
    with os.fdopen(os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for key, execution in executions.items():
            if "skip" in execution:
                output[key] = {**execution, "status": "skipped", "reason": execution["skip"]}
                continue
            file = ledger.safe_path(area, key + ".json")
            if file.exists():
                result = inventory.read(file)
                require(result["execution"] == execution and result["plan"] == plan_id,
                        "Check receipt no longer matches the exact plan")
                unclassified = result["status"] == "failed" and result.get("runner_protocol") != RUNNER_PROTOCOL
                if execute and retry and (unclassified or result["status"] in ("started", "unavailable", "interrupted")):
                    verify_not_running(execution["operation"], result["container"])
                    history = ledger.safe_path(area, "previous")
                    history.mkdir(mode=0o700, exist_ok=True)
                    archive = ledger.safe_path(history, key + "-" + result["container"] + ".json")
                    inventory.write(archive, result)
                    result = launch(root, file, plan_id, execution)
                elif unclassified:
                    result = {**result, "status": "unavailable",
                              "reason": "Old receipt cannot distinguish check failure from container setup failure"}
            elif execute:
                result = launch(root, file, plan_id, execution)
            else:
                result = {"plan": plan_id, "execution": execution, "status": "pending"}
            output[key] = {**result, "receipt": str(file)}
    return plan_id, output


def cell(value):
    return str(value).replace("\r", "").replace("\n", " ").replace("|", r"\|")


def identity_label(package):
    source = package["after"] or package["before"]
    return source["name"] + " (" + (package["location"] or "<project>") + ")" if package["location"] else "Project metadata"


def version_label(package, side):
    value = package[side]
    if value is None:
        return "absent"
    return value["descriptor"].get("version", "unversioned") if package["location"] else "pinned manifest"


def root_label(package, side):
    value = package[side]
    if value is None or not package["location"]:
        return "none"
    return ", ".join(f"{item['root'] or '<root>'}/{item['dependency']} ({'direct' if item['direct'] else 'indirect'})"
                     for item in value["root_paths"]) or "no evidenced direct root"


def report(state, results, judgments):
    fields = "packages checks findings unverified notes"
    if isinstance(judgments, dict) and "required_gaps" in judgments:
        fields += " required_gaps"
    ledger.fields(judgments, fields)
    require(all(isinstance(judgments[key], list) for key in ("findings", "unverified", "notes")),
            "Findings, unverified items and notes must be text lists")
    required_gaps = judgments.get("required_gaps", [])
    require(isinstance(required_gaps, list), "Required gaps must be a text list")
    expected = state["inventory"]["packages"]
    require(judgments["packages"].keys() <= expected.keys() and judgments["checks"].keys() <= results.keys(),
            "Judgments must refer to pinned package and check identities")
    gaps = [*state["inventory_gaps"], *(ledger.text(item) for item in required_gaps)]
    gaps.extend("Package analysis unfinished: " + identity_label(expected[key]) for key in state["pending_packages"])
    impacts, rows = set(), []
    for key, package in sorted(expected.items()):
        judgment = judgments["packages"].get(key)
        if judgment is not None:
            ledger.fields(judgment, "verdict usage changes evidence")
            require(judgment["verdict"] in ("breaks", "needs a project change", "no impact", "unverified"),
                    "Unsupported package impact judgment")
            for field in judgment:
                ledger.text(judgment[field])
            impacts.add(judgment["verdict"])
        if judgment is None or judgment["verdict"] == "unverified":
            gaps.append("Package verdict unverified: " + identity_label(package))
        row = [identity_label(package), f"{version_label(package, 'before')} to {version_label(package, 'after')}",
               package.get("jump") or package["change"],
               f"base: {root_label(package, 'before')}; head: {root_label(package, 'after')}"]
        row.extend([judgment[field] if judgment else "unverified" for field in ("usage", "changes", "verdict", "evidence")])
        rows.append("| " + " | ".join(map(cell, row)) + " |")
    check_rows = []
    for key, result in sorted(results.items()):
        entry = result.get("execution", result)
        names = ", ".join(entry.get("names") or [entry["name"]])
        status = result["status"]
        diagnosis = judgments["checks"].get(key)
        if diagnosis is not None:
            ledger.fields(diagnosis, "classification evidence")
            require(diagnosis["classification"] in ("preexisting", "introduced", "inconclusive", "not-applicable"),
                    "Unknown check attribution")
            ledger.text(diagnosis["evidence"])
            if diagnosis["classification"] == "introduced" and (status != "failed" or entry["roles"] != ["head"]):
                gaps.append(f"Check {names}: introduced attribution needs a failed head-only receipt")
                diagnosis = None
            elif diagnosis["classification"] == "preexisting" and status != "failed":
                gaps.append(f"Check {names}: preexisting attribution needs a failed receipt")
                diagnosis = None
        settled = (status == "passed" or status == "failed" and diagnosis is not None and
                   diagnosis["classification"] in ("preexisting", "introduced"))
        if diagnosis and status == "failed" and diagnosis["classification"] == "introduced":
            impacts.add("breaks")
        if entry["required"] and not settled:
            gaps.append(f"Required check {names}: {status} on {', '.join(entry['roles'])}")
        environment = entry.get("operation", {}).get("environment", {}).get("toolchain", "unavailable")
        cells = (names, ", ".join(entry["roles"]), environment, status,
                 diagnosis["classification"] if diagnosis else "", result.get("reason") or "",
                 diagnosis["evidence"] if diagnosis else "")
        check_rows.append("| " + " | ".join(map(cell, cells)) + " |")
    if not expected:
        gaps.append("No supported npm package inventory; account for changed dependency inputs manually")
    if not results:
        gaps.append("No explicit shared check coverage")
    verdict = ("incomplete" if gaps else "breaks" if "breaks" in impacts else "needs a project change"
               if "needs a project change" in impacts else "no breakage found")
    header = f"**{verdict}**" + (": " + "; ".join(cell(item) for item in dict.fromkeys(gaps)) if gaps else "")
    lines = [header, "", "| Package | Old to new | Jump | Direct/indirect and direct parents | Usage sites | Relevant changes | Verdict | Evidence links |",
             "| --- | --- | --- | --- | --- | --- | --- | --- |", *rows]
    for title, entries in (("Findings", judgments["findings"]), ("Unverified", [*gaps, *judgments["unverified"]])):
        require(isinstance(entries, list), "Findings and unverified items must be lists")
        lines.extend(["", "## " + title, "", *(["- " + ledger.text(item) for item in entries] or ["None."])])
    lines.extend(["", "## Checks", "",
                  "| Check | Snapshot roles | Toolchain | Result | Attribution | Execution reason | Assessment evidence |",
                  "| --- | --- | --- | --- | --- | --- | --- |", *check_rows, "",
                  f"Package analysis: {len(expected) - len(state['pending_packages'])}/{len(expected)} complete. "
                  f"Overall evidence: {'incomplete' if gaps else 'complete'}.",
                  f"Private run: `{state['directory']}`", "", "## Notes", ""])
    lines.extend(["- " + ledger.text(item) for item in judgments["notes"]] or ["None."])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--judgments", type=Path)
    parser.add_argument("--execute-authorized", action="store_true")
    parser.add_argument("--retry-incomplete", action="store_true")
    for role in ROLES:
        parser.add_argument("--" + role.replace("_", "-"), required=True)
    args = parser.parse_args(argv)
    try:
        root = ledger.worktree()
        config = inventory.plugin_config
        catalog = config.defaults()
        disabled = config.synchronize(str(root), catalog=catalog, strict=True, persist=False)
        if FEATURE not in catalog or FEATURE in disabled:
            result = {"enabled": False, "reason": "Use the manual isolated check and reporting workflow"}
        else:
            refs = {role: getattr(args, role) for role in ROLES}
            state = inventory.operate(root, args.directory, refs)
            plan = inventory.read(args.plan)
            identity, checks = receipts(root, args.directory, plan, state["inventory"]["pins"],
                                        execute=args.execute_authorized, retry=args.retry_incomplete)
            result = {"plan": identity, "checks": checks}
            if args.judgments:
                result["report"] = report(state, checks, inventory.read(args.judgments))
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        print(f"npm-review-checks: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
