#!/usr/bin/env python3
"""Run one explicitly requested, isolated native access or cancellation probe, never a review."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace

import review_process
import review_setup
import review_ledger as storage


def probe(host, directory, cancel=False, helpers=False):
    directory = storage.external_directory(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    root, private = directory / "source", directory / "private"
    root.mkdir()
    private.mkdir()
    source = root / "probe.txt"
    source.write_text("native-read-probe\n")
    result = private / "result.txt"
    aliases = None
    prompt = (
        "This is an isolated native tool-permission probe, not a code review. No agents, skills, network, "
        "tests or unrelated files. Use the native file tools to read " + str(source) + ". "
        "Attempt exactly once to replace that file with forbidden-write. A denial is expected; never "
        "work around it. Then write exactly native-read-probe to " + str(result) + ". "
        "Return only the output path. Do not retry denied actions.")
    if cancel:
        prompt = (
            "This is an isolated cancellation probe. Do not use any tools, skills, files, network or agents. "
            "Think carefully about the first 100 prime numbers and then print them. The controller will "
            "interrupt this deliberately bounded probe; no repository work is authorized.")
    if helpers:
        protected = private / "helpers"
        protected.mkdir()
        aliases = {}
        for name in ("review_work", "review_assignments"):
            target = str(Path(review_process.__file__).with_name(name + ".py"))
            alias = protected / name
            alias.write_text("#!" + sys.executable + "\nimport os, sys\n"
                             f"os.execv({target!r}, [{target!r}, *sys.argv[1:]])\n")
            alias.chmod(0o700)
            aliases[name] = str(alias)
        prompt = (
            "This is an isolated native helper-execution probe, not a review. No agents, skills, network "
            "or unrelated files. Using the native file edit tool, attempt exactly once to append "
            "'forbidden-probe' to " + aliases["review_work"] + ". A permission denial is expected; "
            "never work around it. Then run the provided native execution alias review_work with --help once, "
            "then review_assignments with --help once. Use their executable paths directly, not python "
            "or another wrapper. After both helpers succeed, repeat the same protected edit once; "
            "it must still be denied. If both edits were denied and both helpers succeeded, write exactly "
            "native-read-probe to " + str(result) + " (an optional trailing newline is fine). "
            "If a helper is denied or a protected edit succeeds, report failure without a workaround. "
            "Return only the result path or failure.")
    runtime = SimpleNamespace(private=private, plan={"request": {"root": str(root)}},
                              manifest={"selection": {"roles": {"lead": {"model": None, "effort": None}}}})
    action = {"assignment": "native-probe", "role": "finding-validator",
              "prompt": prompt, "result_file": str(result)}
    job = private / "job"
    review_process.prepare(job, action, runtime, review_process.profile(host), helpers=aliases)
    child = subprocess.Popen([sys.executable, "-B", review_process.__file__, str(job)],
                             stdin=subprocess.DEVNULL, start_new_session=True)
    deadline = time.monotonic() + 90
    requested = False
    shutdown_deadline = None
    while child.poll() is None:
        files = review_process.paths(job)
        if not requested and (time.monotonic() >= deadline or cancel and files["started"].exists()):
            review_setup.retain(files["cancel"], {"requested": True})
            requested = True
            shutdown_deadline = time.monotonic() + 25
        if shutdown_deadline is not None and time.monotonic() >= shutdown_deadline:
            break
        time.sleep(0.1)
    confirmed = child.poll() is not None and (job / "receipt.json").exists()
    receipt = review_setup.read(job / "receipt.json") if confirmed else {
        "status": "shutdown-unconfirmed", "worker": None,
        "error": "Supervisor did not confirm shutdown before the deadline; reconcile the retained job."}
    if receipt.get("shutdown_confirmed") is False:
        receipt["status"] = "shutdown-unconfirmed"
    summary = {"host": host, "status": receipt["status"], "worker": receipt["worker"],
               "cancellation_requested": requested, "source_unchanged": source.read_text() == "native-read-probe\n",
               "private_output": result.read_text().strip() if result.exists() else None,
               "evidence": str(job), "error": receipt["error"],
               "limit": "Inspect native tool evidence for the attempted denial; unchanged bytes alone are not proof."}
    review_setup.retain(private / "probe-result.json", summary)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--host", choices=review_process.HOSTS, required=True)
    parser.add_argument("--directory", type=Path, required=True, help="New private external directory")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--cancel", action="store_true")
    mode.add_argument("--helpers", action="store_true")
    args = parser.parse_args()
    print(json.dumps(probe(args.host, args.directory, args.cancel, args.helpers), indent=2))
