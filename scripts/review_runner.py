#!/usr/bin/env python3
"""Execute a frozen standalone review with native CLI workers and no control model."""

import argparse
import fcntl
import json
import os
from datetime import datetime
from pathlib import Path
import subprocess
import sys
import time

import review_assignments as records
import review_compare
import review_dispatch
import review_ledger as storage
import review_process
import review_publication
import review_report
import review_run
import review_setup


ROLE_GROUPS = (
    ("category-reviewer", "reviewers"), ("report-adjudicator", "adjudicators"),
    ("finding-validator", "validators"), ("merge-adjudicator", "merge"),
    ("publication-inspector", "inspectors"), ("coordinator", "coordinators"))
ROLE_NAMES = {
    "category-reviewer": "reviewer", "report-adjudicator": "adjudicator", "finding-validator": "validator",
    "merge-adjudicator": "merge adjudicator", "publication-inspector": "inspector", "coordinator": "coordinator"}
ACTIVE = ("registered", "launching")
BAR_WIDTH = 10


def duration(seconds):
    return f"{seconds // 3600}h {seconds % 3600 // 60:02d}m {seconds % 60:02d}s" if seconds >= 3600 else \
        f"{seconds // 60}m {seconds % 60:02d}s"


def run_seconds(row):
    if row["since"] is None or row["ended"] is None:
        return None
    return max(0, int(review_run.instant(row["ended"]) - review_run.instant(row["since"])))


def worker_name(row):
    name = row["category"] or row["assignment"]
    return f"{name} (supplement for {row['coverage_for']})" if row["coverage_for"] else name


def progress_view(snapshot, label=None):
    """Structured progress that Claude's UI and the plain-text stderr renderer both draw."""
    workers = snapshot["workers"]
    observed = review_run.instant(snapshot["observed_at"])
    groups = []
    for role, name in ROLE_GROUPS:
        rows = [row for row in workers if row["role"] == role]
        if rows:
            done = sum(row["status"] == "completed" for row in rows)
            groups.append({"label": name, "done": done, "total": len(rows),
                           "filled": done * BAR_WIDTH // len(rows), "width": BAR_WIDTH})
    started = datetime.fromisoformat(snapshot["started_at"]).astimezone()
    return {
        "title": label or "", "started": started.strftime("%H:%M"), "elapsed": snapshot["elapsed_seconds"],
        "groups": groups,
        "queued": sum(row["status"] == "reserved" for row in workers),
        "running": [{"role": ROLE_NAMES[row["role"]], "name": worker_name(row),
                     "seconds": None if row["since"] is None else max(0, int(observed - review_run.instant(row["since"])))}
                    for row in workers if row["status"] in ACTIVE],
        "failed": [{"role": ROLE_NAMES[row["role"]], "name": worker_name(row), "seconds": run_seconds(row)}
                   for row in workers if row["status"] in ("failed", "cancelled")],
        "incomplete": [worker_name(row) for row in workers if row["result"] == "incomplete"],
        "ended": None if snapshot["closed"] is None else snapshot["closed"]["outcome"],
    }


def progress_message(snapshot, label=None):
    """Plain multi-line text for hosts that show only command output."""
    view = progress_view(snapshot, label)
    rows = [(group["label"], f"[{'#' * group['filled']}{'-' * (group['width'] - group['filled'])}] "
             f"{group['done']}/{group['total']}") for group in view["groups"]]
    if view["queued"]:
        rows.append(("queued", str(view["queued"])))
    role_width = max([len(item["role"]) for item in view["running"] + view["failed"]], default=0) + 1
    width = max([len(item["name"]) for item in view["running"]], default=0)
    for index, item in enumerate(view["running"]):
        seconds = "starting" if item["seconds"] is None else duration(item["seconds"])
        rows.append(("running" if index == 0 else "",
                     f"{(item['role'] + ':').ljust(role_width)} {item['name'].ljust(width)}  {seconds}"))
    failed_width = max([len(item["name"]) for item in view["failed"]], default=0)
    for index, item in enumerate(view["failed"]):
        ran = "" if item["seconds"] is None else f"  ran {duration(item['seconds'])}"
        rows.append(("failed" if index == 0 else "",
                     f"{(item['role'] + ':').ljust(role_width)} {item['name'].ljust(failed_width)}{ran}"))
    rows += [("incomplete" if index == 0 else "", name) for index, name in enumerate(view["incomplete"])]
    if view["ended"] is not None:
        rows.append(("ended", view["ended"]))
    heading = (f"review: {view['title']} " if view["title"] else "review ") + \
        f"(started {view['started']}, elapsed {duration(view['elapsed'])})"
    return "\n".join([heading, ""] + [f"  {name.ljust(12)}  {value}".rstrip() for name, value in rows])


class Runner:
    def __init__(self, manifest):
        self.runtime = review_dispatch.Dispatch(manifest)
        self.directory = storage.safe_path(self.runtime.private, "runner")
        self.config_path = storage.safe_path(self.directory, "configuration.json")
        self.children = {}
        self.last_progress = None
        self.last_progress_at = None
        self.last_progress_log = None

    def progress_snapshot(self, state=None):
        state = review_run.load(self.runtime.log) if state is None else state
        jobs = {review_setup.read(path / "job.json")["assignment"] for path in self.jobs()}
        workers = [
            {"assignment": key, "role": row["role"], "category": row["category"],
             "worker": row["worker"],
             "coverage_for": row.get("coverage_recovery", {}).get("attempt"),
             "status": "launching" if row["status"] == "reserved" and key in jobs else row["status"],
             "since": (row["work_started"] or (None if row.get("reconstructed") else row["registration"]) or {}).get("at"),
             "ended": row["terminal"]["observed"]["at"] if row["terminal"] else None,
             "result": row["result"]["outcome"] if row["result"] else None}
            for key, row in state["assignments"].items()]
        end = state["closed"]["at"] if state["closed"] is not None else review_run.now()
        elapsed = review_run.instant(end) - review_run.instant(state["started"]["at"])
        return {"started_at": state["started"]["at"], "observed_at": end,
                "elapsed_seconds": max(0, int(elapsed)), "workers": workers,
                "closed": state["closed"],
                "evidence_limit": "Native lifecycle observations, not proof of complete review coverage."}

    def emit_progress(self, state=None):
        frozen = self.runtime.plan["request"]["review_options"]["configuration"]
        if sys.stderr is None or not self.runtime.config.get("live_progress_enabled", False) or not frozen.get(
                "live_progress_enabled", False):
            return
        now = time.monotonic()
        try:
            log_version = Path(self.runtime.log).stat().st_mtime_ns
            if self.last_progress_log == log_version and self.last_progress_at is not None and (
                    now - self.last_progress_at < 30):
                return
            snapshot = self.progress_snapshot(state)
            self.last_progress_log = log_version
            signature = records.digest({"workers": snapshot["workers"], "closed": snapshot["closed"]})
            if signature == self.last_progress and self.last_progress_at is not None and (
                    now - self.last_progress_at < 30):
                return
            print(progress_message(snapshot) + "\n", file=sys.stderr, flush=True)
            self.last_progress, self.last_progress_at = signature, now
        except (OSError, ValueError, KeyError, TypeError) as error:
            if self.last_progress != "unavailable":
                try:
                    print(f"[review] Progress unavailable: {error}; native work continues.", file=sys.stderr, flush=True)
                except (OSError, ValueError):
                    pass
            self.last_progress, self.last_progress_at = "unavailable", now

    def configuration(self, host=None, allow=(), concurrency=None, plugin_dir=None):
        if self.config_path.exists():
            saved = review_setup.read(self.config_path)
            records.verify_identity(saved)
            records.require(host is None or host == saved["profile"]["host"], "Resume the original native host")
            records.require(not allow or list(allow) == saved["profile"]["allow_tools"],
                            "Resume the original tool permissions")
            records.require(concurrency is None or concurrency == saved["concurrency"],
                            "Resume the original scheduling limit")
            records.require(saved["plan"] == self.runtime.plan["identity"], "Runner belongs to another plan")
            records.require(plugin_dir is None or str(Path(plugin_dir).resolve()) ==
                            saved["profile"].get("plugin_source", {}).get("root"),
                            "Resume the original pinned plugin source")
            return review_process.model_configuration(saved, self.directory, capture=True)
        records.require(host is not None, "Choose a native host before starting the runner")
        records.require(concurrency is None or type(concurrency) is int and concurrency > 0,
                        "Concurrency must be a positive caller-supplied limit")
        records.require(all(row["status"] == "reserved" for row in self.runtime.state["assignments"].values()),
                        "Already-dispatched work remains owned by its native caller; do not adopt or relaunch it")
        native = (review_process.profile(host, allow) if plugin_dir is None else
                  review_process.profile(host, allow, plugin_dir))
        value = records.seal({"schema": 1, "plan": self.runtime.plan["identity"],
                              "profile": native, "concurrency": concurrency})
        review_setup.retain(self.config_path, value)
        return review_process.model_configuration(value, self.directory, capture=True)

    def jobs(self):
        return sorted(path.parent for path in self.directory.glob("job-*/job.json"))

    def job_directory(self, assignment):
        return storage.safe_path(self.directory, "job-" + records.digest(assignment))

    def deliver(self, kind, assignment, **data):
        event = {
            "id": "runner-" + kind + "-" + assignment, "type": kind,
            "data": {"assignment": assignment, **data},
        }
        if (self.directory / "publication.json").exists():
            return review_run.record(self.runtime.log, event)
        return review_dispatch.operate(self.runtime.manifest_path, event, posting=getattr(self, "posting", None))

    def collect(self, directory):
        files = review_process.paths(directory)
        job = review_setup.read(files["job"])
        receipt, terminal_evidence = review_process.terminal_receipt(directory)
        records.verify_identity(job)
        records.require(receipt["job"] == job["identity"], "Native receipt belongs to a different launch")
        records.require(receipt.get("shutdown_confirmed") is not False,
                        "Owned process-group shutdown remains unconfirmed; reconcile this retained native job")
        state = review_run.load(self.runtime.log)
        row = state["assignments"][job["assignment"]]
        source = "Owned native CLI process; original JSONL and process exit retained in " + str(directory)
        if row["registration"] is None:
            self.deliver("register", job["assignment"], worker=receipt["worker"], source=source,
                         reconstructed=True)
        provenance = {"harness": {
            "name": job["profile"]["host"], "version": job["profile"]["version"],
            "source": "native-context", "evidence": "Native CLI version query retained in job.json"}}
        if receipt["model"]:
            provenance["observation"] = {
                "model": receipt["model"], "source": "native-transcript", "evidence": str(files["stdout"])}
        self.runtime.archive(review_run.load(self.runtime.log)["assignments"][job["assignment"]],
                             provenance=provenance)
        if row["terminal"] is None:
            model = ({"model": {"name": receipt["model"], "source": str(files["stdout"])}}
                     if receipt["model"] else {})
            return self.deliver(
                "terminal", job["assignment"], status=receipt["status"], source=source, native_at=None,
                evidence_file=str(terminal_evidence), failure_kind=receipt["failure_kind"],
                work_started=receipt["work_started"], **model)
        return None

    def launch(self, action, configuration):
        self.launch_in(self.job_directory(action["assignment"]), action, configuration)

    def launch_in(self, directory, action, configuration):
        files = review_process.paths(directory)
        if files["job"].exists():
            return
        review_process.prepare(directory, action, self.runtime, configuration["profile"])
        handle = subprocess.Popen([sys.executable, "-B", review_process.__file__, str(directory)],
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  start_new_session=True)
        self.children[str(directory)] = handle

    def orphaned(self, directory):
        handle = self.children.get(str(directory))
        if handle is not None and handle.poll() is None:
            return False
        files = review_process.paths(directory)
        if files["receipt"].exists() or review_process.active(directory):
            return False
        if review_process.reconcile_unlaunched(directory):
            return False
        return not files["receipt"].exists() and not review_process.active(directory)

    def stop(self):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        review_setup.retain(self.directory / "cancel.json", {"requested": True})
        for directory in self.jobs():
            if not review_process.paths(directory)["receipt"].exists():
                review_setup.retain(review_process.paths(directory)["cancel"], {"requested": True})
        for attempt in sorted(self.directory.glob("post-*")):
            if attempt.is_dir() and not (attempt / "publication-receipt.json").exists():
                review_setup.retain(attempt / "cancel.json", {"requested": True})
                inspector = review_process.paths(attempt / "inspector")
                if inspector["job"].exists() and not inspector["receipt"].exists():
                    review_setup.retain(inspector["cancel"], {"requested": True})

    def retained_posting(self):
        path = self.directory / "posting-outcome.json"
        if not path.exists():
            return None
        receipt = review_setup.read(path)
        records.require(isinstance(receipt, dict) and receipt.get("outcome") in (
            "posted", "skipped", "failed", "mismatch"), "Invalid retained posting outcome")
        published = self.directory / "publication-receipt.json"
        if published.exists():
            records.require(receipt == review_setup.read(published),
                            "Retained posting outcome differs from the publication receipt")
        else:
            records.require(receipt["outcome"] == "skipped" and isinstance(receipt.get("reason"), str),
                            "Retained publication outcome needs its original receipt")
        return receipt

    def publication(self, result, configuration, facts):
        requested = review_publication.requested(self.runtime)
        path = self.directory / "publication.json"
        if not path.exists():
            final = next((row for row in result["actions"] if row["action"] == "finalize"), None)
            if final is None:
                return False
            if requested:
                review_run.record(self.runtime.log, {
                    "id": "runner-posting-start", "type": "stage", "data": {
                        "id": "runner-publication", "name": "posting", "action": "start",
                        "source": "Native runner publication entry"}})
            try:
                if facts is not None and "skip" not in facts and not requested:
                    prepared = {"skip": review_publication.later_hint(self.runtime)}
                else:
                    prepared = review_publication.prepare(self.runtime, self.directory, final, facts)
            except (OSError, ValueError, KeyError, TypeError) as error:
                prepared = {"skip": f"Publication preparation unavailable: {error}"}
            review_setup.retain(path, {"final": final, **prepared})
        publication = review_setup.read(path)
        final = publication["final"]
        retained = self.retained_posting()
        receipt = retained or {"outcome": "skipped", "reason": publication.get("skip")}
        job = publication.get("job")
        cancelled = (self.directory / "cancel.json").exists()
        if job is not None and retained is None:
            review_run.record(self.runtime.log, {
                "id": "runner-reserve-publication", "type": "reserve", "data": {
                    **{key: job[key] for key in ("assignment", "role", "category", "result_file")},
                    "required": False, "retry_of": None}})
            directory = self.job_directory(job["assignment"])
            files = review_process.paths(directory)
            state = review_run.load(self.runtime.log)
            row = state["assignments"][job["assignment"]]
            if row["status"] == "reserved" and not files["job"].exists():
                if cancelled:
                    self.deliver("abandon", job["assignment"], reason="Publication cancelled before launch")
                else:
                    self.launch(job, configuration)
            if files["job"].exists():
                if cancelled:
                    self.stop()
                if not files["receipt"].exists() and row["terminal"] is None:
                    records.require(not self.orphaned(directory),
                                    "Uncertain publication inspector launch; reconcile its native evidence")
                    return True
                if files["receipt"].exists():
                    self.collect(directory)
                state = review_run.load(self.runtime.log)
                row = state["assignments"][job["assignment"]]
                valid = False
                try:
                    records.require(row["status"] == "completed" and not cancelled,
                                    "Publication inspection failed or was cancelled")
                    review_publication.judgment(publication)
                    valid = True
                    receipt = review_publication.publish(self.runtime, self.directory, publication, facts)
                except (OSError, ValueError, KeyError, TypeError) as error:
                    receipt = {"outcome": "skipped", "reason": str(error)}
                if row["result"] is None:
                    review_run.record(self.runtime.log, {
                        "id": "runner-publication-result", "type": "result", "data": {
                            "assignment": job["assignment"], "outcome": "complete" if valid else "incomplete",
                            "finalized": valid, "output_file": job["result_file"] if Path(job["result_file"]).exists()
                            else None, "source": "Independent publication judgment checked against payload identity"}})
                self.runtime.archive(review_run.load(self.runtime.log)["assignments"][job["assignment"]], result=True)
            else:
                receipt = {"outcome": "skipped", "reason": "Publication cancelled before launch"}
        outcome, checks = final["outcome"], final["checks"]
        try:
            review_setup.verify_sources(self.runtime.setup)
        except (OSError, ValueError, storage.LedgerError) as error:
            outcome = "incomplete"
            checks = self.runtime.projection("publication-source-check", {
                "structurally_complete": False, "original_checks": checks, "source_error": str(error)})
        review_run.record(self.runtime.log, {
            "id": "runner-publication-verification", "type": "verification", "data": {
                "outcome": outcome, "assembly_file": final["handback"], "checks_file": checks,
                "source": "Unchanged finalized review; publication inspection adds no review acceptance"}})
        receipt_path = self.directory / "posting-outcome.json"
        review_setup.retain(receipt_path, receipt)
        review_run.record(self.runtime.log, {
            "id": "runner-posting", "type": "posting", "data": {
                "outcome": "complete" if receipt["outcome"] == "posted" else (
                    "skipped" if receipt["outcome"] == "skipped" else "failed"),
                "receipt_file": str(receipt_path), "source": json.dumps(receipt, sort_keys=True)}})
        if requested:
            review_run.record(self.runtime.log, {
                "id": "runner-posting-finish", "type": "stage", "data": {
                    "id": "runner-publication", "name": "posting", "action": "finish",
                    "source": "Publication terminal outcome retained"}})
        return False

    def posted(self):
        """Return the retained outcome that forbids another publication, if any."""
        paths = [self.directory / "publication-receipt.json",
                 *sorted(self.directory.glob("post-*/publication-receipt.json"))]
        for path in paths:
            if path.exists() and review_setup.read(path)["outcome"] in ("posted", "mismatch"):
                return review_setup.read(path)
        return None

    def attempt_directory(self, exclude):
        key = records.digest(sorted(exclude))
        number = 0
        while (self.directory / f"post-{key}-{number}" / "publication-receipt.json").exists():
            number += 1
        return storage.safe_path(self.directory, f"post-{key}-{number}")

    def inspect_publication(self, directory, job, configuration):
        """Run the disclosure inspector outside the sealed review log and wait for its terminal receipt."""
        work = storage.safe_path(directory, "inspector")
        files = review_process.paths(work)
        self.launch_in(work, job, configuration)
        try:
            while not files["receipt"].exists():
                records.require(not self.orphaned(work), "Publication inspector stopped without a result")
                time.sleep(0.5)
        except KeyboardInterrupt:
            review_setup.retain(files["cancel"], {"requested": True})
            raise
        receipt, _ = review_process.terminal_receipt(work)
        records.require(receipt["status"] == "completed", "Publication inspection failed or was cancelled")

    def post(self, exclude, configuration):
        """Publish a finished review's staged comments after a fresh inspection of the exact payload."""
        state = review_run.load(self.runtime.log)
        records.require(state["closed"] is not None and (self.directory / "publication.json").exists(),
                        "The review has not finished; resume it before posting")
        if not self.runtime.config.get("post_comments_enabled", False):
            return {"outcome": "skipped", "reason": "Posting is disabled by the review-post-comments setting"}
        earlier = self.posted()
        if earlier is not None:
            return {**earlier, "already": True}
        facts_path = self.directory / "posting-context.json"
        facts = review_setup.read(facts_path) if facts_path.exists() else None
        if facts is None or "skip" in facts:
            return {"outcome": "skipped", "reason": (facts or {}).get(
                "skip", "This review did not stage posting; it was not a pull request review or posting is disabled")}
        final = review_setup.read(self.directory / "publication.json")["final"]
        directory = self.attempt_directory(exclude)
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        receipt_path = directory / "publication-receipt.json"
        path = directory / "publication.json"
        if not path.exists():
            try:
                # Only the observed head is refreshed, so the summary can say the PR moved on.
                # The judged commit and posting context stay as reviewed.
                observed = review_publication.posting_facts(self.runtime, facts["url"])["head"]
                prepared = review_publication.prepare(
                    self.runtime, directory, final, {**facts, "head": observed}, exclude)
            except (OSError, ValueError, KeyError, TypeError, review_publication.comments.ApiError,
                    subprocess.TimeoutExpired) as error:
                prepared = {"skip": f"Publication preparation unavailable: {error}"}
            review_setup.retain(path, {"final": final, **prepared})
        publication = review_setup.read(path)
        if "job" not in publication:
            receipt = {"outcome": "skipped", "reason": publication["skip"]}
            review_setup.retain(receipt_path, receipt)
            return receipt
        try:
            self.inspect_publication(directory, publication["job"], configuration)
            records.require(not (directory / "cancel.json").exists(), "Publication cancelled before posting")
            review_publication.judgment(publication)
            return review_publication.publish(self.runtime, directory, publication, facts)
        except (OSError, ValueError, KeyError, TypeError) as error:
            receipt = {"outcome": "skipped", "reason": str(error)}
            review_setup.retain(receipt_path, receipt)
            return receipt

    def finish(self, result, *, cancelled=False):
        runtime = review_dispatch.Dispatch(self.runtime.manifest_path)
        if runtime.state["closed"] is not None:
            return self.output()
        if not any(row["action"] == "finalize" for row in result.get("actions", [])):
            for key, row in runtime.state["assignments"].items():
                if row["status"] == "reserved":
                    records.require(not review_process.paths(self.job_directory(key))["job"].exists(),
                                    "Uncertain native launch; reconcile its retained job before finalization")
                    self.deliver("abandon", key, reason="Cancelled" if cancelled else "No executable continuation")
                elif row["result"] is None:
                    review_run.record(runtime.log, {"id": "runner-unavailable-" + key, "type": "result", "data": {
                        "assignment": key, "outcome": "incomplete", "finalized": False,
                        "output_file": row["result_file"] if Path(row["result_file"]).exists() else None,
                        "source": "Retained terminal output cannot establish complete coverage"}})
            diagnostics = runtime.projection("runner-incomplete", result)
            review_run.record(runtime.log, {"id": "runner-incomplete", "type": "verification", "data": {
                "outcome": "incomplete", "assembly_file": diagnostics, "checks_file": diagnostics,
                "source": "Retained dispatch diagnostics; no invented findings or completion"}})
        state = review_run.load(runtime.log)
        if state["posting"] is None:
            review_run.record(runtime.log, {"id": "runner-posting", "type": "posting", "data": {
                "outcome": "skipped", "receipt_file": None,
                "source": "Posting was not requested." if not state["posting_requested"] else
                          "Publication requires the existing inspected-payload protocol; retained for direct continuation."}})
        state = review_run.load(runtime.log)
        outcome = "systemic" if state["systemic"] else (
            "incomplete" if cancelled else state["verification"]["data"]["outcome"])
        if outcome == "complete" and state["posting_requested"] and state["posting"]["data"]["outcome"] != "complete":
            outcome = "incomplete"
        final = next((row for row in result.get("actions", []) if row["action"] == "finalize"), {})
        inputs = final.get("comparison_inputs")
        if inputs is None and result.get("handoff") and result.get("adjudication"):
            inputs = {"run": state["run"], "plan": runtime.manifest["plan"],
                      "handoff": result["handoff"], "adjudication": result["adjudication"], "run_log": runtime.log}
        if inputs is not None and review_compare.availability(runtime.setup["project"])["status"] == "enabled":
            review_setup.retain(self.directory / "comparison-inputs.json", records.seal(inputs))
        review_run.finalize(runtime.log, "runner-close", outcome)
        return self.output()

    def output(self):
        runtime = review_dispatch.Dispatch(self.runtime.manifest_path)
        receipt_path = self.directory / "final-report.json"
        saved = review_report.retained(runtime, allow_pending=True)
        if saved is not None:
            return saved
        path = self.directory / "report.md"
        value = review_report.pending(runtime)
        if value is None:
            comparison = review_compare.automatic(runtime)
            value = review_report.build_document(runtime)
            if comparison["status"] == "captured":
                value["artifacts"]["comparison"] = comparison["path"]
                value["limitations"].extend(comparison.get("limitations", []))
            elif comparison["status"] == "unavailable":
                value["limitations"].append("Automatic comparison capture unavailable: " + comparison["reason"])
                status_path = self.directory / "comparison-status.json"
                if status_path.exists():
                    value["artifacts"]["comparison_status"] = str(status_path)
            value["artifacts"]["canonical_report"] = str(path)
            value = records.seal({key: item for key, item in value.items() if key != "identity"})
        review_setup.retain(path.with_suffix(".json"), value)
        text = review_report.render(value)
        if path.exists():
            records.require(path.read_text() == text, "Canonical report changed; retain the original")
        else:
            storage.atomic_write(path, text.encode())
        review_setup.retain(receipt_path, records.seal({
            "head": runtime.state["head"], "outcome": value["outcome"], "filename": path.name,
            "sha256": storage.digest(text.encode()), "document_identity": value["identity"]}))
        return {"outcome": value["outcome"], "report": str(path), "text": text}

    def execute(self, configuration):
        if review_run.load(self.runtime.log)["closed"] is not None:
            return self.output()
        result = None
        previous_log = None
        facts = self.posting = review_publication.context(self.runtime, self.directory)
        while True:
            if (self.directory / "publication.json").exists():
                if self.publication(None, configuration, facts):
                    self.emit_progress()
                    time.sleep(0.1)
                    continue
                final = review_setup.read(self.directory / "publication.json")["final"]
                return self.finish({"actions": [final]})
            changed = previous_log != Path(self.runtime.log).stat().st_mtime_ns
            if changed:
                state = review_run.load(self.runtime.log)
                if state["closed"] is not None:
                    return self.output()
            for directory in self.jobs():
                files = review_process.paths(directory)
                job = review_setup.read(files["job"])
                row = state["assignments"][job["assignment"]]
                if row["registration"] is None and files["started"].exists():
                    observed = review_setup.read(files["started"])
                    records.require(observed["job"] == job["identity"], "Native start belongs to another job")
                    self.deliver("register", job["assignment"], worker=observed["worker"], source=observed["source"])
                    changed = True
                if state["assignments"][job["assignment"]]["terminal"] is not None:
                    continue
                if review_process.paths(directory)["receipt"].exists():
                    self.collect(directory)
                    changed = True
                elif self.orphaned(directory):
                    return {"outcome": "unavailable", "job": str(directory),
                            "reason": "Supervisor is absent without terminal evidence. Reconcile this native "
                                      "session through DISPATCH.md; never relaunch its discovery."}
            if changed:
                result = review_dispatch.operate(self.runtime.manifest_path, posting=facts)
                state = review_run.load(self.runtime.log)
                previous_log = Path(self.runtime.log).stat().st_mtime_ns
            cancelled = (self.directory / "cancel.json").exists()
            if cancelled:
                self.stop()
            else:
                for action in result.get("actions", []):
                    if action["action"] != "reconcile-disabled-recovery":
                        continue
                    key = action["assignment"]
                    if not review_process.paths(self.job_directory(key))["job"].exists():
                        result = self.deliver("abandon", key, reason=(
                            "Coverage recovery disabled before this runner created a native launch job"))
                        state = review_run.load(self.runtime.log)
            running = [path for path in self.jobs() if
                       state["assignments"][review_setup.read(path / "job.json")["assignment"]]["terminal"] is None]
            if not cancelled:
                candidates = [*self.runtime.manifest["launches"], *result.get("actions", [])]
                for action in candidates:
                    key = action.get("assignment")
                    if key is None or state["assignments"][key]["status"] != "reserved":
                        continue
                    if action.get("action") not in (None, "launch-native", "reconcile-native"):
                        continue
                    if any(state["assignments"][dependency]["terminal"] is None
                           for dependency in action.get("after", [])):
                        continue
                    if review_process.paths(self.job_directory(key))["job"].exists():
                        continue
                    if configuration["concurrency"] and len(running) >= configuration["concurrency"]:
                        break
                    self.launch(action, configuration)
                    running.append(self.job_directory(key))
            self.emit_progress(state)
            if not running:
                repairable = [row for row in result.get("actions", []) if row["action"] == "recover-report" and
                              state["assignments"][row["assignment"]]["result"] is None]
                if repairable and not cancelled:
                    return {"outcome": "unavailable", "actions": repairable,
                            "reason": "Retained output needs evidence or representation repair. "
                                      "Resume this manifest after repairing the same output; no discovery restart."}
                if not cancelled and self.publication(result, configuration, facts):
                    continue
                return self.finish(result, cancelled=cancelled)
            time.sleep(0.1)


def post_command(runner, args):
    records.require(runner.config_path.exists(),
                    "Posting needs the native runner configuration of the original run; use POSTING.md directly")
    runner.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with os.fdopen(review_run.regular_fd(runner.directory / "controller.lock", os.O_CREAT | os.O_RDWR), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        configuration = runner.configuration(args.host, args.allow_tool, args.concurrency, args.plugin_dir)
        receipt = runner.post(args.exclude, configuration)
    print(json.dumps(receipt, indent=2))
    return 0 if receipt["outcome"] == "posted" else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("command", choices=("run", "inspect", "cancel", "post"))
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--host", choices=review_process.HOSTS)
    parser.add_argument("--allow-tool", action="append", default=[])
    parser.add_argument("--concurrency", type=int)
    parser.add_argument("--plugin-dir", type=Path)
    parser.add_argument("--exclude", action="append", default=[], metavar="ID",
                        help="with post: finding ID to leave out of the published review")
    args = parser.parse_args(argv)
    try:
        runner = Runner(args.manifest)
        if args.command == "inspect":
            print(json.dumps({"jobs": [str(path) for path in runner.jobs()],
                              **runner.progress_snapshot()}, indent=2))
            return 0
        if args.command == "cancel":
            runner.stop()
            print(json.dumps({"cancellation_requested": True, "terminal_confirmed": False}))
            return 0
        records.require(args.command == "post" or not args.exclude, "--exclude applies only to post")
        if args.command == "post":
            return post_command(runner, args)
        runtime = runner.runtime
        records.require(runtime.state is not None, "Runner needs existing lifecycle logging; use the direct protocol")
        finalized = runtime.state["closed"] is not None
        if not finalized and (runtime.unavailable() or not all(config.get("runner_enabled", False) for config in (
                runtime.config, runtime.plan["request"]["review_options"]["configuration"]))):
            print(json.dumps({"enabled": False, "reason": "Runner unavailable or disabled; retain direct native dispatch."}))
            return 0
        records.require(review_report.enabled(runtime), "Canonical output is disabled; use direct dispatch")
        records.require(finalized or (runtime.config["report_assembly_enabled"] and
                                      records.assembly_enabled(runtime.plan["request"])),
                        "Report assembly is disabled; use direct dispatch before launching workers")
        runner.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with os.fdopen(review_run.regular_fd(runner.directory / "controller.lock", os.O_CREAT | os.O_RDWR), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            configuration = None if finalized else runner.configuration(
                args.host, args.allow_tool, args.concurrency, args.plugin_dir)
            print(review_report.startup(runtime), end="", flush=True)
            result = runner.output() if finalized else runner.execute(configuration)
        print(result.get("text", json.dumps(result, indent=2)), end="\n")
        return 0 if result["outcome"] == "complete" else 1
    except (OSError, ValueError, TypeError, KeyError, storage.LedgerError, subprocess.SubprocessError) as error:
        print(f"review-runner: {error}; preserve workers and evidence, then resume this manifest or use "
              "DISPATCH.md's native reconciliation. No discovery restart.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
