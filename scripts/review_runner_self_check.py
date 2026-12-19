"""Exercise the real controller with offline native outcomes, never a real model."""

import io
import json
from pathlib import Path
import shutil
import sys
import time

import pytest

import review_assignments
import review_assembly
import review_compare
import review_dispatch
import review_dispatch_self_check
import review_options
import review_process
import review_publication
import review_report
import review_run
import review_runner
import review_setup
import review_work
from review_dispatch_self_check import Fixture, decision, legacy_review, review
from review_setup_self_check import source


@pytest.fixture
def native(monkeypatch):
    profile = {"host": "claude", "executable": "/offline/claude", "version": "fixture",
               "allow_tools": []}
    monkeypatch.setattr(review_process, "profile", lambda host, allow=(): profile)
    return profile


@pytest.mark.parametrize("configured", [None, "sonnet"])
@pytest.mark.parametrize("existing", [False, True])
def test_legacy_model_configuration_is_pinned_across_launches_and_resume(
        source, native, monkeypatch, configured, existing):
    review = Fixture(source)
    runner = review_runner.Runner(review.path)
    runner.directory.mkdir()
    legacy = review_assignments.seal({
        "schema": 1, "plan": runner.runtime.plan["identity"], "profile": native, "concurrency": None})
    review_setup.save(runner.config_path, legacy)
    original = runner.config_path.read_bytes()
    if configured is None:
        monkeypatch.delenv("CLAUDE_CODE_SUBAGENT_MODEL", raising=False)
    else:
        monkeypatch.setenv("CLAUDE_CODE_SUBAGENT_MODEL", configured)
    first_action, second_action = review.manifest["launches"]
    first = legacy if existing else runner.configuration()
    first_job = review_process.prepare(runner.job_directory(first_action["assignment"]), first_action,
                                       runner.runtime, first["profile"])
    first_bytes = (runner.job_directory(first_action["assignment"]) / "job.json").read_bytes()
    pinned = runner.configuration()
    monkeypatch.setenv("CLAUDE_CODE_SUBAGENT_MODEL", "changed-after-first-launch")
    resumed = review_runner.Runner(review.path)
    second = resumed.configuration()
    second_job = review_process.prepare(resumed.job_directory(second_action["assignment"]), second_action,
                                        resumed.runtime, second["profile"])
    assert first_job["model_resolution"]["model"] == (None if existing else configured)
    assert second_job["model_resolution"]["model"] == configured
    assert second == pinned
    assert review_report.execution_selection(resumed.runtime)["roles"]["reviewer"]["model"] == configured
    assert runner.config_path.read_bytes() == original
    assert (runner.job_directory(first_action["assignment"]) / "job.json").read_bytes() == first_bytes
    resumed.launch(first_action, second)
    assert (runner.job_directory(first_action["assignment"]) / "job.json").read_bytes() == first_bytes
    execution, processes, sources = review_compare.execution(resumed.runtime.state)
    assert execution["profile"]["subagent_model"] == configured
    assert len(processes) == 2
    assert any(item["path"] == str(runner.directory / "model-defaults.json") for item in sources)
    assert resumed.configuration() == second


def install_launch(monkeypatch, review, *, failure=None, approve=True, claims=False, model="fixture-model",
                   coverage_gap=False, partial=False, prior_thread=None):
    launches = []

    def launch(runner, directory, action, configuration):
        launches.append(action["assignment"])
        review.jobs[action["assignment"]] = action
        job = review_process.prepare(directory, action, runner.runtime, configuration["profile"])
        if action["role"] == "category-reviewer":
            candidate = None if not claims else {
                "key": action["assignment"] + "-claim" if action["assignment"].startswith("coverage-") else
                       action["category"] + "-claim", "origin": "specialist", "title": "Reject invalid values",
                "summary": "Invalid values pass through.", "locations": ["app.txt:1"], "basis": "inferred",
                "introduced": True, "sensitive": False, "next_step": "Reject invalid values.",
                "done_when": "Exercise invalid inputs.", "effort": "quick", "public": None}
            value = review.report(action["assignment"], candidate=candidate,
                                  partial=partial and action["assignment"] == "security-initial")
            if value["outcome"] == "partial":
                value["limitations"] = ["Native helper denied; source inspection retained"]
        elif action["role"] == "report-adjudicator":
            packet = review_setup.read(action["packet"])
            attempt_id = packet["assessment_binding"]["attempt"]
            valid = action["category"] == "security"
            judgments = [] if not claims else [decision({
                "key": attempt_id + "-claim" if attempt_id.startswith("coverage-") else action["category"] + "-claim",
                "validation": "valid" if valid else "invalid",
                "severity": "High" if valid else "Low", "material": valid,
                "disposition": "open" if valid else "refuted",
                "priority_level": "P1" if valid else None, "report_action": "Act" if valid else "None",
                "basis": "inferred", "introduced": True, "sensitive": False})]
            value = {"coverage": "complete", "evidence": ["Offline assessment"], "decisions": judgments}
            if coverage_gap and attempt_id == "security-initial":
                value.update(coverage="incomplete", coverage_gaps=review_dispatch_self_check.GAPS)
        elif action["role"] == "publication-inspector":
            packet = review_setup.read(action["packet"])
            bundle = review_setup.read(packet["inputs"][0])
            value = {"schema": 1, "input_identity": bundle["identity"], "approved": approve,
                     "evidence": ["Offline disclosure inspection"]}
        else:
            packet = review_setup.read(action["packet"])
            merge = review_setup.read(packet["inputs"][0])
            value = {"schema": 1, "input_identity": merge["identity"], "worker": None,
                     "outcome": "complete", "summary": "Offline reconciliation", "evidence": ["Fixture"],
                     "decisions": [{"record": row["ref"], "reason": "Judgment stands"} for row in merge["records"]]}
            if prior_thread:
                assert merge["posting"]["prior_threads"][0]["id"] == prior_thread
            if merge["posting"] is not None:
                for row, choice in zip(merge["records"], value["decisions"]):
                    if row["assessment"]["report_action"] == "Act":
                        choice["changes"] = {
                            "prior_thread": prior_thread, "fix_steps": "Reject invalid values.",
                            "anchor": {"path": "app.txt", "line": 1, "side": "RIGHT"}, "suggestion": None}
        review_setup.save(Path(action["result_file"]), value)
        review_setup.retain(directory / "receipt.json", {
            "job": job["identity"], "worker": job["session"] if job.get("resume") else
            "observed-" + action["assignment"], "model": model,
            "status": "failed" if failure else "completed", "failure_kind": "runtime" if failure else None,
            "work_started": None, "exit_code": 1 if failure else 0,
            "started": review_run.now(), "finished": review_run.now(), "error": failure})

    monkeypatch.setattr(review_runner.Runner, "launch_in", launch)
    return launches


@pytest.fixture
def pending_report(source, native, monkeypatch, capsys):
    review = Fixture(source)
    launches = install_launch(monkeypatch, review)
    write = review_setup.storage.atomic_write
    directory = review.private / "runner"

    def interrupt(path, content):
        if Path(path) == directory / "report.md":
            raise OSError("Interrupted canonical report delivery")
        return write(path, content)

    with monkeypatch.context() as patch:
        patch.setattr(review_setup.storage, "atomic_write", interrupt)
        assert review_runner.main(["run", review.path, "--host", "claude"]) == 2
        assert "Interrupted canonical report delivery" in capsys.readouterr().err
    assert review_run.load(review.manifest["run_log"])["closed"]["outcome"] == "complete"
    assert (directory / "report.json").is_file()
    assert not (directory / "report.md").exists()
    assert not (directory / "final-report.json").exists()
    assert len(launches) == 5
    return review, launches


def test_runner_finishes_and_resumes_without_another_control_model_or_launch(source, native, monkeypatch, capsys):
    review = Fixture(source, ["--run-details"])
    launches = install_launch(monkeypatch, review)
    assert review_runner.main(["run", review.path, "--host", "claude", "--concurrency", "2"]) == 0
    first = capsys.readouterr().out
    assert len(launches) == 5 and len(set(launches)) == 5
    assert "## Runtime" in first and "### Agents" in first and "handback:" in first
    assert first.count("| fixture-model | completed |") == 5
    delivery = review_setup.read(review.private / "runner/final-report.json")
    report_path = review.private / "runner" / delivery["filename"]
    report_value = review_setup.read(report_path.with_suffix(".json"))
    assert report_path.read_text() == review_report.render(report_value)
    assert report_value["artifacts"]["canonical_report"] == str(report_path)
    assert review_report.main(["report", review.path]) == 0
    assert capsys.readouterr().out == report_path.read_text()
    assert review_report.main(["report", review.path, "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == report_value
    assert review_run.load(review.manifest["run_log"])["closed"]["outcome"] == "complete"
    comparison_path = review.private / "runner/comparison.json"
    comparison = review_setup.read(comparison_path)
    original_comparison = comparison_path.read_bytes()
    assert comparison["measurements"]["lifecycle"]["complete"]
    assert len(comparison["measurements"]["native_processes"]) == 5
    assert all(row["model"] == "fixture-model" for row in comparison["context"]["observed_execution"]["workers"])
    assert comparison["context"]["observed_execution"]["complete"] is False
    assert str(comparison_path) in first
    assert review_runner.main(["run", review.path]) == 0
    assert capsys.readouterr().out == first
    assert len(launches) == 5
    assert comparison_path.read_bytes() == original_comparison
    defaults = review_options.plugin_config.defaults
    monkeypatch.setattr(review_options.plugin_config, "defaults", lambda: {**defaults(), "review-timing": False})
    assert review_runner.main(["run", review.path]) == 0
    assert capsys.readouterr().out == first
    assert review_report.main(["report", review.path]) == 0
    assert capsys.readouterr().out == report_path.read_text()
    document_path = report_path.with_suffix(".json")
    changed = review_setup.read(document_path)
    changed["limitations"].append("Changed after finalization")
    review_setup.save(document_path, review_assignments.seal({
        key: value for key, value in changed.items() if key != "identity"}))
    assert review_report.main(["report", review.path, "--format", "json"]) == 2
    assert "canonical document changed" in capsys.readouterr().err
    review_setup.save(document_path, report_value)
    runner = review_runner.Runner(review.path)
    saved = review_setup.read(runner.directory / "final-report.json")
    (runner.directory / saved["filename"]).write_text("replacement report\n")
    assert review_runner.main(["run", review.path]) == 2
    assert "canonical report changed" in capsys.readouterr().err
    assert review_report.main(["report", review.path]) == 2
    assert "canonical report changed" in capsys.readouterr().err
    assert len(launches) == 5


@pytest.mark.parametrize("error", [ValueError("Malformed comparison settings"), OSError("Unreadable settings")])
def test_comparison_settings_failure_cannot_prevent_finalization_or_delivery(
        source, native, monkeypatch, capsys, error):
    review = Fixture(source)
    launches = install_launch(monkeypatch, review)

    def unavailable(project):
        raise error

    monkeypatch.setattr(review_compare, "enabled", unavailable)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 0
    text = capsys.readouterr().out
    assert "Automatic comparison capture unavailable" in text
    assert str(error) in text
    assert review_run.load(review.manifest["run_log"])["closed"]["outcome"] == "complete"
    assert (review.private / "runner/report.md").read_text() in text
    status = review_setup.read(review.private / "runner/comparison-status.json")
    assert status["status"] == "unavailable"
    assert len(launches) == 5


def test_receipt_arriving_after_collection_scan_is_collected_before_finalization(
        source, native, monkeypatch, capsys):
    review = Fixture(source)
    launches = install_launch(monkeypatch, review)
    exists = Path.exists
    hidden = {}

    def delayed(path):
        if path.name == "receipt.json" and exists(path) and hidden.get(path, 0) < 2:
            hidden[path] = hidden.get(path, 0) + 1
            return False
        return exists(path)

    monkeypatch.setattr(Path, "exists", delayed)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 0
    capsys.readouterr()
    assert len(launches) == len(hidden) == 5
    state = review_run.load(review.manifest["run_log"])
    assert state["closed"]["outcome"] == "complete"
    assert all(row["terminal"] is not None for row in state["assignments"].values())


def test_reconstructed_registration_does_not_claim_near_zero_execution_time(
        source, native, monkeypatch, capsys):
    review = Fixture(source)
    install_launch(monkeypatch, review)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 0
    capsys.readouterr()
    document = review_run.timing_document(review_run.load(review.manifest["run_log"]))
    assert document["agents"]
    assert all(row["started"] is None for row in document["agents"])
    snapshot = review_runner.Runner(review.path).progress_snapshot()
    assert snapshot["workers"] and all(row["since"] is None for row in snapshot["workers"])
    assert "ran " not in review_runner.progress_message(snapshot)


def test_runner_progress_tracks_native_work_without_changing_canonical_output(
        source, native, monkeypatch, capsys):
    review = Fixture(source)
    install_launch(monkeypatch, review)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 0
    output = capsys.readouterr()
    assert "running       reviewer: security" in output.err and "starting" in output.err
    assert "review (started " in output.err and "elapsed" in output.err
    assert "adjudicators  [##########] 2/2" in output.err
    assert "review: " not in output.out
    report = (review.private / "runner/report.md").read_text()
    assert "review: " not in report and report in output.out
    assert review_runner.main(["inspect", review.path]) == 0
    snapshot = json.loads(capsys.readouterr().out)
    assert len(snapshot["workers"]) == 5
    assert all(row["status"] == "completed" for row in snapshot["workers"])
    assert snapshot["closed"]["outcome"] == "complete"
    assert "not proof" in snapshot["evidence_limit"]


def test_runner_heartbeats_and_reports_failure_without_claiming_coverage(
        source, native, monkeypatch, capsys):
    review = Fixture(source)
    runner = review_runner.Runner(review.path)
    clock = [0]
    monkeypatch.setattr(review_runner.time, "monotonic", lambda: clock[0])
    runner.emit_progress()
    assert "queued        2" in capsys.readouterr().err
    clock[0] = 29
    runner.emit_progress()
    assert not capsys.readouterr().err
    clock[0] = 30
    runner.emit_progress()
    assert "queued        2" in capsys.readouterr().err
    review.register("security-initial")
    runner.emit_progress()
    assert "running       reviewer: security" in capsys.readouterr().err
    review.terminal("security-initial", status="failed", failure="runtime", started=True)
    runner.emit_progress()
    assert "failed        reviewer: security" in capsys.readouterr().err
    snapshot = runner.progress_snapshot()
    assert snapshot["closed"] is None
    assert next(row for row in snapshot["workers"] if row["category"] == "security")["result"] == "failed"


@pytest.mark.parametrize("failure", ["write", "flush", "closed", "absent", "snapshot"])
def test_advisory_progress_failure_cannot_interrupt_collection_or_canonical_delivery(
        source, native, monkeypatch, capsys, failure):
    class BrokenStream(io.StringIO):
        def write(self, text):
            if failure == "write":
                raise BrokenPipeError("Progress receiver closed")
            return super().write(text)

        def flush(self):
            if failure == "flush":
                raise BrokenPipeError("Progress receiver closed during flush")
            return super().flush()

    review = Fixture(source)
    launches = install_launch(monkeypatch, review)
    stream = BrokenStream()
    if failure == "closed":
        stream.close()
    with monkeypatch.context() as patch:
        patch.setattr(review_runner.sys, "stderr", None if failure == "absent" else stream)
        if failure == "snapshot":
            def unavailable(*args, **kwargs):
                raise OSError("Progress snapshot unavailable")
            patch.setattr(review_runner.Runner, "progress_snapshot", unavailable)
        assert review_runner.main(["run", review.path, "--host", "claude"]) == 0
    output = capsys.readouterr().out
    assert "[review " not in output and "Progress unavailable" not in output
    assert review_run.load(review.manifest["run_log"])["closed"]["outcome"] == "complete"
    assert (review.private / "runner/report.md").read_text() in output
    if failure == "snapshot":
        assert "Progress unavailable" in stream.getvalue()
    assert review_runner.main(["run", review.path]) == 0
    assert capsys.readouterr().out == output
    assert len(launches) == 5


def test_runner_live_progress_opt_out_preserves_review_and_inspection(source, native, monkeypatch, capsys):
    defaults = review_options.plugin_config.defaults
    monkeypatch.setattr(review_options.plugin_config, "defaults",
                        lambda: {**defaults(), "review-live-progress": False})
    review = Fixture(source)
    install_launch(monkeypatch, review)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 0
    output = capsys.readouterr()
    assert not output.err
    assert "# Review report" in output.out
    assert review_runner.main(["inspect", review.path]) == 0
    assert len(json.loads(capsys.readouterr().out)["workers"]) == 5


def test_native_runner_recovers_coverage_preserves_new_findings_and_resumes_without_relaunch(
        source, native, monkeypatch, capsys):
    review = Fixture(source)
    launches = install_launch(monkeypatch, review, coverage_gap=True, claims=True)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 0
    initial = capsys.readouterr().out
    state = review_run.load(review.manifest["run_log"])
    assert state["closed"]["outcome"] == "complete"
    assert len(launches) == len(set(launches)) == 7
    handback = review_setup.read(state["verification"]["data"]["assembly_file"])
    assert len(handback["assessments"]) == 3
    assert len(handback["ids"]) == 2 and all(value.startswith("SEC") for value in handback["ids"].values())
    assert handback["merge"]["assembly"]["coverage"]["resolutions"][0]["attempt"] == "security-initial"
    assert review_runner.main(["run", review.path]) == 0
    assert capsys.readouterr().out == initial and len(launches) == 7

@pytest.mark.parametrize(("delivered", "recovery", "closed"), [
    (False, True, False), (True, True, False), (True, False, False), (True, True, True)])
def test_publication_recovers_uncertain_delivery_after_inspection_without_duplicate_post(
        source, native, monkeypatch, capsys, delivered, recovery, closed):
    from review_comments_self_check import FakeGitHub, PR_URL

    defaults = review_options.plugin_config.defaults
    monkeypatch.setattr(review_options.plugin_config, "defaults",
                        lambda: {**defaults(), "review-publication-recovery": recovery})
    review = Fixture(source, ["--post-comments"])
    commit = review_publication.comments.git(source, "rev-parse", "HEAD").strip()
    facts = {"eligible": True, "reasons": [], "head": commit, "base": commit, "reviewed_commit": commit,
             "merge_base": commit, "url": PR_URL, "visibility": "PRIVATE",
             "repository": "acme/widgets", "number": 7, "viewer": "reviewer", "prior_threads": []}
    monkeypatch.setattr(review_publication, "context", lambda *args: facts)
    monkeypatch.setattr(review_publication.comments, "context", lambda *args: facts)
    fake = FakeGitHub()
    create = fake.create_review
    calls = []

    def uncertain(payload):
        calls.append(payload)
        if len(calls) == 1:
            if delivered:
                create(payload)
            if closed:
                facts.update(eligible=False, reasons=[{"code": "state", "message": "PR closed"}])
            raise review_publication.comments.ApiError("Connection closed before response", None)
        return create(payload)

    fake.create_review = uncertain
    monkeypatch.setattr(review_publication.comments, "api", fake)
    launches = install_launch(monkeypatch, review)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == int(not recovery)
    capsys.readouterr()
    receipt = review_setup.read(review.private / "runner/publication-receipt.json")
    assert receipt["outcome"] == ("posted" if recovery else "failed")
    assert len(fake.state["reviews"]) == 1
    assert len(calls) == (1 if delivered else 2)
    assert len([name for name in launches if name.startswith("publication-inspection")]) == 1
    assert review_runner.main(["run", review.path]) == int(not recovery)
    capsys.readouterr()
    assert len(fake.state["reviews"]) == 1


def pinned_pr(source, tmp_path, monkeypatch, argv, entry="regular", threads=None):
    """Prepare a pinned private-PR review whose GitHub calls and remote clone are offline fakes."""
    from review_comments_self_check import FakeGitHub, PR_URL

    comments = review_publication.comments
    remote = tmp_path / "remote"
    shutil.copytree(source, remote)
    base = comments.git(remote, "rev-parse", "HEAD").strip()
    if entry != "regular":
        (remote / "app.txt").unlink()
        if entry == "symlink":
            (remote / "app.txt").symlink_to("missing-target")
    comments.git(remote, "add", "app.txt")
    comments.git(remote, "commit", "-qm", "Private PR fixture")
    head = comments.git(remote, "rev-parse", "HEAD").strip()
    original = comments.command
    commands = []

    def command(argv, **kwargs):
        commands.append(argv)
        if argv[:3] == ["gh", "pr", "view"]:
            assert argv[-2:] == ["--repo", "acme/widgets"]
            return json.dumps({"url": PR_URL, "baseRefOid": base, "headRefOid": head}).encode()
        return original([str(remote) if arg == "https://github.com/acme/widgets.git" else arg
                         for arg in argv], **kwargs)

    monkeypatch.setattr(comments, "command", command)
    fake = FakeGitHub(base=base, head=head, **({} if threads is None else {"threads": threads}))
    monkeypatch.setattr(comments, "api", fake)
    started = review_setup.start(source, None, PR_URL, argv)
    manifest = review_setup.finish(started["setup_file"], review_dispatch_self_check.decisions_for(started))
    return Fixture(source, manifest=manifest), fake, head, commands, started


@pytest.mark.parametrize("entry", ["regular", "deleted", "symlink"])
def test_pinned_pr_posts_with_inspection_and_thread_dedup_without_changing_caller(
        source, tmp_path, native, monkeypatch, capsys, entry):
    from review_comments_self_check import PR_URL, RUN, thread

    comments = review_publication.comments
    before = review_setup.storage.fingerprint(None, source)
    threads = [[thread("existing", f"Already reported\n<!-- review-code:v1 run={RUN} finding=SEC1 -->")]]
    fixture, fake, head, commands, started = pinned_pr(
        source, tmp_path, monkeypatch, ["--post-comments"], entry, threads)
    launches = install_launch(monkeypatch, fixture, claims=True, prior_thread="existing")
    assert comments.main(["context", "--pr-url", PR_URL, "--setup", started["setup_file"]]) == 0
    assert json.loads(capsys.readouterr().out)["reviewed_commit"] == head
    assert review_runner.main(["run", fixture.path, "--host", "claude"]) == 0
    capsys.readouterr()
    bundle = review_setup.read(fixture.private / "runner/publication-bundle.json")
    assert bundle["already_raised"] and not bundle["payload"]["comments"]
    assert "Files (1): app.txt" in bundle["payload"]["body"]
    assert "Check policy: source" in bundle["payload"]["body"]
    assert "Coverage: complete within this scope only." in bundle["payload"]["body"]
    assert fake.state["posted"][0]["commit_id"] == head
    assert len(fake.state["reviews"]) == 1
    assert len([name for name in launches if name.startswith("publication-inspection")]) == 1
    assert review_setup.storage.fingerprint(None, source) == before
    assert not any(set(argv) & {"checkout", "switch", "worktree"} for argv in commands)


def finished_without_posting(source, tmp_path, native, monkeypatch, capsys):
    fixture, fake, head, commands, _ = pinned_pr(source, tmp_path, monkeypatch, [])
    launches = install_launch(monkeypatch, fixture, claims=True)
    assert review_runner.main(["run", fixture.path, "--host", "claude"]) == 0
    text = capsys.readouterr().out
    return fixture, fake, head, launches, text


def inspections(launches):
    return [name for name in launches if name.startswith("publication-inspection")]


def test_review_without_the_flag_stages_comments_and_posts_later_once(
        source, tmp_path, native, monkeypatch, capsys):
    fixture, fake, head, launches, text = finished_without_posting(
        source, tmp_path, native, monkeypatch, capsys)
    runner = fixture.private / "runner"
    assert not fake.state["posted"] and not inspections(launches)
    assert "review_runner.py" in text and " post " in text
    assert review_setup.read(runner / "posting-context.json")["reviewed_commit"] == head
    assert review_run.load(fixture.manifest["run_log"])["closed"]["outcome"] == "complete"
    sealed = (runner / "final-report.json").read_bytes()
    assert review_runner.main(["post", fixture.path]) == 0
    posted = json.loads(capsys.readouterr().out)
    assert posted["outcome"] == "posted" and len(fake.state["reviews"]) == 1
    assert fake.state["posted"][0]["commit_id"] == head
    assert any("SEC1" in comment["body"] for comment in fake.state["posted"][0]["comments"])
    assert len(inspections(launches)) == 1
    assert (runner / "final-report.json").read_bytes() == sealed
    assert review_runner.main(["post", fixture.path]) == 0
    assert json.loads(capsys.readouterr().out)["already"] is True
    assert len(fake.state["reviews"]) == 1 and len(inspections(launches)) == 1


def test_later_post_leaves_out_named_findings_and_reinspects_the_new_payload(
        source, tmp_path, native, monkeypatch, capsys):
    fixture, fake, head, launches, _ = finished_without_posting(source, tmp_path, native, monkeypatch, capsys)
    runner = fixture.private / "runner"
    assert review_runner.main(["post", fixture.path, "--exclude", "NOPE1"]) == 1
    assert "Unknown finding ID to exclude: NOPE1" in json.loads(capsys.readouterr().out)["reason"]
    assert not fake.state["posted"] and not inspections(launches)
    assert review_runner.main(["post", fixture.path, "--exclude", "SEC1"]) == 0
    assert json.loads(capsys.readouterr().out)["outcome"] == "posted"
    bundle = next(runner.glob("post-*/publication-bundle.json"))
    assert review_setup.read(bundle)["not_posted"] == ["SEC1"]
    sent = fake.state["posted"][0]
    assert not sent["comments"] and "not posted and appear only in the local" in sent["body"]
    assert len(inspections(launches)) == 1 and len(fake.state["reviews"]) == 1


def test_later_post_refuses_a_moved_commit_then_recovers_without_new_review(
        source, tmp_path, native, monkeypatch, capsys):
    fixture, fake, head, launches, _ = finished_without_posting(source, tmp_path, native, monkeypatch, capsys)
    current = review_publication.posting_facts
    monkeypatch.setattr(review_publication, "posting_facts",
                        lambda *args, **kwargs: {**current(*args, **kwargs), "reviewed_commit": "0" * 40})
    assert review_runner.main(["post", fixture.path]) == 1
    skipped = json.loads(capsys.readouterr().out)
    assert skipped["outcome"] == "skipped" and not fake.state["posted"]
    monkeypatch.setattr(review_publication, "posting_facts", current)
    assert review_runner.main(["post", fixture.path]) == 0
    assert json.loads(capsys.readouterr().out)["outcome"] == "posted"
    assert len(fake.state["reviews"]) == 1 and len(inspections(launches)) == 2


def test_disabled_posting_feature_stages_nothing_for_a_pull_request(
        source, tmp_path, native, monkeypatch, capsys):
    defaults = review_options.plugin_config.defaults
    monkeypatch.setattr(review_options.plugin_config, "defaults",
                        lambda: {**defaults(), "review-post-comments": False})
    fixture, fake, head, commands, _ = pinned_pr(source, tmp_path, monkeypatch, [])
    launches = install_launch(monkeypatch, fixture, claims=True)
    assert review_runner.main(["run", fixture.path, "--host", "claude"]) == 0
    capsys.readouterr()
    assert not (fixture.private / "runner/posting-context.json").exists()
    assert review_runner.main(["post", fixture.path]) == 1
    assert "review-post-comments" in json.loads(capsys.readouterr().out)["reason"]
    assert not inspections(launches) and not fake.state["posted"]


def test_later_post_honours_a_posting_opt_out_set_after_the_review(
        source, tmp_path, native, monkeypatch, capsys):
    fixture, fake, head, launches, _ = finished_without_posting(source, tmp_path, native, monkeypatch, capsys)
    defaults = review_options.plugin_config.defaults
    monkeypatch.setattr(review_options.plugin_config, "defaults",
                        lambda: {**defaults(), "review-post-comments": False})
    assert review_runner.main(["post", fixture.path]) == 1
    assert "review-post-comments" in json.loads(capsys.readouterr().out)["reason"]
    assert not inspections(launches) and not fake.state["posted"]
    monkeypatch.setattr(review_options.plugin_config, "defaults", defaults)
    assert review_runner.main(["post", fixture.path]) == 0
    assert len(fake.state["reviews"]) == 1


def test_cancel_marks_an_active_deferred_attempt_and_its_inspector(
        source, tmp_path, native, monkeypatch, capsys):
    fixture, fake, head, launches, _ = finished_without_posting(source, tmp_path, native, monkeypatch, capsys)
    runner = review_runner.Runner(fixture.path)
    attempt = runner.attempt_directory([])
    inspector = attempt / "inspector"
    inspector.mkdir(parents=True)
    review_setup.retain(inspector / "job.json", {"assignment": "inspection"})
    runner.stop()
    assert (attempt / "cancel.json").exists()
    assert review_process.paths(inspector)["cancel"].exists()


def test_cancel_during_inspection_blocks_publication_and_a_retry_posts(
        source, tmp_path, native, monkeypatch, capsys):
    fixture, fake, head, launches, _ = finished_without_posting(source, tmp_path, native, monkeypatch, capsys)
    inspect = review_runner.Runner.inspect_publication

    def cancelled(runner, *args):
        inspect(runner, *args)
        runner.stop()

    with monkeypatch.context() as patch:
        patch.setattr(review_runner.Runner, "inspect_publication", cancelled)
        assert review_runner.main(["post", fixture.path]) == 1
    assert "cancelled" in json.loads(capsys.readouterr().out)["reason"].lower()
    assert not fake.state["posted"]
    assert review_runner.main(["post", fixture.path]) == 0
    assert len(fake.state["reviews"]) == 1 and len(inspections(launches)) == 2


def test_later_post_names_a_moved_head_but_keeps_the_reviewed_commit(
        source, tmp_path, native, monkeypatch, capsys):
    fixture, fake, head, launches, _ = finished_without_posting(source, tmp_path, native, monkeypatch, capsys)
    moved = "c" * 40
    fake.state["head"] = moved
    assert review_runner.main(["post", fixture.path]) == 0
    assert json.loads(capsys.readouterr().out)["outcome"] == "posted"
    sent = fake.state["posted"][0]
    assert sent["commit_id"] == head
    assert f"The pull request head has since moved to `{moved}`" in sent["body"]


def test_later_post_without_a_staged_pull_request_reports_why_and_posts_nothing(
        source, native, monkeypatch, capsys):
    review = Fixture(source)
    launches = install_launch(monkeypatch, review)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 0
    capsys.readouterr()
    assert not (review.private / "runner/posting-context.json").exists()
    assert review_runner.main(["post", review.path]) == 1
    assert "did not stage posting" in json.loads(capsys.readouterr().out)["reason"]
    assert not inspections(launches)


def test_partial_publication_run_keeps_posting_context_during_native_collection(
        source, native, monkeypatch, capsys):
    fixture = Fixture(source, ["--post-comments"])
    commit = review_publication.comments.git(source, "rev-parse", "HEAD").strip()
    facts = {"eligible": True, "base": commit, "head": commit, "reviewed_commit": commit,
             "merge_base": commit, "prior_threads": [], "visibility": "PUBLIC",
             "repository": "fixture/repo", "number": 1, "url": "https://github.com/fixture/repo/pull/1"}
    monkeypatch.setattr(review_publication, "context", lambda *args: facts)
    launches = install_launch(monkeypatch, fixture, partial=True)
    assert review_runner.main(["run", fixture.path, "--host", "claude"]) == 1
    text = capsys.readouterr().out
    state = review_run.load(fixture.manifest["run_log"])
    assert "Frozen posting context changed" not in text
    assert state["verification"]["data"]["assembly_file"]
    assert state["closed"]["outcome"] == "incomplete"
    assert any(name.startswith("merge-adjudicator") for name in launches)
    assert not any(name.startswith("publication-inspection") for name in launches)


@pytest.mark.parametrize("uncertain_launch", [False, True])
@pytest.mark.parametrize("feature", ["review-coverage-recovery", "review-native-continuation"])
def test_reserved_supplement_opt_out_abandons_only_proven_unlaunched_runner_job(
        source, native, monkeypatch, capsys, uncertain_launch, feature):
    review = Fixture(source)
    launches = install_launch(monkeypatch, review, coverage_gap=True, claims=True)
    operate = review_dispatch.operate
    supplements = []

    def interrupt(*args, **kwargs):
        result = operate(*args, **kwargs)
        recovery = next((row for row in result.get("actions", [])
                         if row.get("role") == "category-reviewer"), None)
        if recovery is not None:
            supplements.append(recovery)
            if uncertain_launch:
                runner = review_runner.Runner(review.path)
                directory = runner.job_directory(recovery["assignment"])
                job = review_process.prepare(directory, recovery, runner.runtime, native)
                review_setup.retain(directory / "launch.json", {"job": job["identity"], "supervisor": 1234})
            raise SystemExit("interrupted after reservation, before registration")
        return result

    with monkeypatch.context() as patch:
        patch.setattr(review_dispatch, "operate", interrupt)
        with pytest.raises(SystemExit, match="after reservation"):
            review_runner.main(["run", review.path, "--host", "claude"])
    capsys.readouterr()
    assert len(supplements) == 1
    key = supplements[0]["assignment"]
    before = review_run.load(review.manifest["run_log"])
    assert before["assignments"][key]["status"] == "reserved"
    originals = {row["result_file"]: Path(row["result_file"]).read_bytes()
                 for row in before["assignments"].values() if row["result"] is not None}
    defaults = review_options.plugin_config.defaults
    monkeypatch.setattr(review_options.plugin_config, "defaults",
                        lambda: {**defaults(), feature: False})
    assert review_runner.main(["run", review.path]) == 1
    capsys.readouterr()
    state = review_run.load(review.manifest["run_log"])
    assert key not in launches
    if uncertain_launch:
        assert state["assignments"][key]["status"] == "reserved" and state["closed"] is None
    else:
        assert state["assignments"][key]["status"] == "not-launched"
        assert state["closed"]["outcome"] == "incomplete"
        handback = review_setup.read(state["verification"]["files"]["assembly_file"]["path"])
        assert handback["ids"]["security-claim"] == "SEC1"
        assert handback["merge"]["assembly"]["coverage"]["gaps"]
    assert all(Path(path).read_bytes() == content for path, content in originals.items())


@pytest.mark.parametrize("status", ["failed", "cancelled"])
@pytest.mark.parametrize("retained_report", [False, True])
def test_unobserved_continuation_failure_closes_without_inventing_identity(
        source, native, monkeypatch, capsys, status, retained_report):
    review = Fixture(source)
    launches = install_launch(monkeypatch, review, coverage_gap=True, claims=True)
    retain = review_setup.retain

    def no_session(path, value):
        if Path(path).name == "receipt.json" and value.get("worker", "").startswith("observed-security"):
            job = review_setup.read(Path(path).with_name("job.json"))
            if job.get("continue_from"):
                value = {**value, "worker": None, "status": status, "exit_code": 1,
                         "failure_kind": "runtime" if status == "failed" else None}
                if not retained_report:
                    Path(job["result_file"]).unlink()
        return retain(path, value)

    monkeypatch.setattr(review_setup, "retain", no_session)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 1
    capsys.readouterr()
    state = review_run.load(review.manifest["run_log"])
    continuation = next(row for row in state["assignments"].values() if row.get("coverage_recovery"))
    assert continuation["worker"] is None
    assert continuation["status"] == status and continuation["terminal"] is not None
    assert Path(continuation["result_file"]).exists() is retained_report
    assert continuation["result"]["finalized"] is False
    assert state["closed"]["outcome"] == "incomplete"
    handback = review_setup.read(state["verification"]["data"]["assembly_file"])
    assert handback["ids"] == {"security-claim": "SEC1"}
    before = list(launches)
    assert review_runner.main(["run", review.path]) == 1
    capsys.readouterr()
    assert launches == before


@pytest.mark.parametrize("retained_progress", [False, True])
def test_rejected_supplement_preserves_settled_findings_in_canonical_handback(
        source, native, monkeypatch, capsys, retained_progress):
    review = Fixture(source)
    launches = install_launch(monkeypatch, review, coverage_gap=True, claims=True)
    save = review_setup.save
    rejected = []

    def missing_evidence(path, value):
        if isinstance(value, dict) and value.get("assignment", "").startswith("coverage-") and isinstance(
                value.get("coverage"), dict):
            value["coverage"]["read_log"] = []
            rejected.append(value)
            if retained_progress:
                packet = review_setup.read(review.jobs[value["assignment"]]["packet"])
                progress = review_work.checkpoint(packet, {"notes": ["Missing required source work"]})
                assert progress["pending"] and Path(packet["progress_file"]).exists()
        return save(path, value)

    monkeypatch.setattr(review_setup, "save", missing_evidence)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 1
    text = capsys.readouterr().out
    assert "SEC1" in text
    state = review_run.load(review.manifest["run_log"])
    assert state["closed"]["outcome"] == "incomplete" and len(launches) == 6
    handback = review_setup.read(state["verification"]["files"]["assembly_file"]["path"])
    assert handback["ids"]["security-claim"] == "SEC1"
    assert next(row for row in handback["attempts"] if row["id"].startswith("coverage-"))["result"] == rejected[0]
    assert handback["merge"]["assembly"]["coverage"]["gaps"]
    assert review_runner.main(["run", review.path]) == 1
    assert len(launches) == 6


@pytest.mark.parametrize("cutoff", ["report.md", "final-report.json"])
def test_interrupted_report_save_preserves_the_document_without_relaunch(
        source, native, monkeypatch, capsys, cutoff):
    review = Fixture(source, ["--run-details"])
    launches = install_launch(monkeypatch, review)
    write = review_setup.storage.atomic_write

    def interrupt(path, content):
        if Path(path).name == cutoff:
            raise OSError("Interrupted canonical report delivery")
        return write(path, content)

    with monkeypatch.context() as patch:
        patch.setattr(review_setup.storage, "atomic_write", interrupt)
        assert review_runner.main(["run", review.path, "--host", "claude"]) == 2
        assert "Interrupted canonical report delivery" in capsys.readouterr().err
    directory = review.private / "runner"
    original = (directory / "report.json").read_bytes()
    value = json.loads(original)
    expected = review_report.render(value)
    lifecycle = Path(review.manifest["run_log"]).read_bytes()
    assert len(launches) == 5
    assert not (directory / "final-report.json").exists()
    if cutoff == "final-report.json":
        changed = json.loads(original)
        changed["timing"]["finalization"]["identity"] = "different-run-head"
        review_setup.save(directory / "report.json", review_assignments.seal({
            key: item for key, item in changed.items() if key != "identity"}))
        assert review_runner.main(["run", review.path]) == 2
        assert "different finalized evidence" in capsys.readouterr().err
        write(directory / "report.json", original)
    defaults = review_options.plugin_config.defaults
    monkeypatch.setattr(review_options.plugin_config, "defaults",
                        lambda: {**defaults(), "review-timing": False, "review-known-issues": False,
                                 "review-runner": False})
    reading = review_report.main(["report", review.path])
    read_output = capsys.readouterr()
    assert review_runner.main(["run", review.path]) == 0
    resumed = capsys.readouterr().out
    assert reading == 2 and "resume" in read_output.err.lower()
    assert not read_output.out
    assert expected in resumed
    assert (directory / "report.json").read_bytes() == original
    assert (directory / "report.md").read_text() == expected
    assert review_report.main(["report", review.path]) == 0
    assert capsys.readouterr().out == expected
    assert len(launches) == 5
    assert Path(review.manifest["run_log"]).read_bytes() == lifecycle


@pytest.mark.parametrize("feature", [
    "review-dispatch", "review-run-log", "review-report-assembly", "review-canonical-output",
])
def test_finalized_report_recovery_respects_independent_opt_outs(
        pending_report, monkeypatch, capsys, feature):
    review, launches = pending_report
    directory = review.private / "runner"
    original = (directory / "report.json").read_bytes()
    expected = review_report.render(json.loads(original))
    lifecycle = Path(review.manifest["run_log"]).read_bytes()
    defaults = review_options.plugin_config.defaults
    with monkeypatch.context() as patch:
        patch.setattr(review_options.plugin_config, "defaults", lambda: {**defaults(), feature: False})
        result = review_runner.main(["run", review.path])
        output = capsys.readouterr()
        if feature == "review-canonical-output":
            assert result == 2 and "Canonical output is disabled" in output.err
            assert not output.out
            assert not (directory / "report.md").exists()
            assert not (directory / "final-report.json").exists()
        else:
            assert result == 0 and expected in output.out
            assert (directory / "report.md").read_text() == expected
            assert (directory / "final-report.json").is_file()
        assert (directory / "report.json").read_bytes() == original
        assert Path(review.manifest["run_log"]).read_bytes() == lifecycle
        assert len(launches) == 5
    assert review_runner.main(["run", review.path]) == 0
    assert expected in capsys.readouterr().out
    assert review_report.main(["report", review.path]) == 0
    assert capsys.readouterr().out == expected
    assert (directory / "report.json").read_bytes() == original
    assert (directory / "report.md").read_text() == expected
    assert Path(review.manifest["run_log"]).read_bytes() == lifecycle
    assert len(launches) == 5


@pytest.mark.parametrize("field,error", [
    ("handback", "different finalized evidence"),
    ("posting", "different finalized evidence"),
    ("canonical_report", "canonical report destination changed"),
])
def test_pending_report_rejects_mismatched_contents_before_delivery(
        pending_report, capsys, field, error):
    review, launches = pending_report
    directory = review.private / "runner"
    original = (directory / "report.json").read_bytes()
    expected = review_report.render(json.loads(original))
    lifecycle = Path(review.manifest["run_log"]).read_bytes()
    changed = json.loads(original)
    replacement = "Unsupported pending report content"
    if field == "handback":
        changed["handback"]["merge"]["assembly"]["judgment"]["summary"] = replacement
    elif field == "posting":
        changed["posting"]["source"] = replacement
    else:
        replacement = str(directory / "other-report.md")
        changed["artifacts"]["canonical_report"] = replacement
    changed = review_assignments.seal({key: value for key, value in changed.items() if key != "identity"})
    assert replacement in review_report.render(changed)
    review_setup.save(directory / "report.json", changed)
    mismatched = (directory / "report.json").read_bytes()
    assert review_runner.main(["run", review.path]) == 2
    output = capsys.readouterr()
    assert error in output.err and "# Review report" not in output.out
    assert not (directory / "report.md").exists()
    assert not (directory / "final-report.json").exists()
    assert (directory / "report.json").read_bytes() == mismatched
    assert Path(review.manifest["run_log"]).read_bytes() == lifecycle
    assert len(launches) == 5
    review_setup.storage.atomic_write(directory / "report.json", original)
    assert review_runner.main(["run", review.path]) == 0
    assert expected in capsys.readouterr().out
    assert review_report.main(["report", review.path]) == 0
    assert capsys.readouterr().out == expected
    assert (directory / "report.json").read_bytes() == original
    assert (directory / "report.md").read_text() == expected
    assert Path(review.manifest["run_log"]).read_bytes() == lifecycle
    assert len(launches) == 5


def test_report_reader_waits_for_runner_owned_delivery_before_document_persistence(
        source, native, monkeypatch, capsys):
    review = Fixture(source)
    launches = install_launch(monkeypatch, review)
    write = review_setup.storage.atomic_write

    def interrupt(path, content):
        if Path(path).name == "report.json":
            raise OSError("Interrupted before canonical document persistence")
        return write(path, content)

    with monkeypatch.context() as patch:
        patch.setattr(review_setup.storage, "atomic_write", interrupt)
        assert review_runner.main(["run", review.path, "--host", "claude"]) == 2
        assert "before canonical document persistence" in capsys.readouterr().err
    assert not (review.private / "runner/report.json").exists()
    assert review_report.main(["report", review.path]) == 2
    assert "resume" in capsys.readouterr().err.lower()
    assert review_runner.main(["run", review.path]) == 0
    capsys.readouterr()
    assert review_report.main(["report", review.path]) == 0
    assert capsys.readouterr().out == (review.private / "runner/report.md").read_text()
    assert len(launches) == 5


@pytest.mark.parametrize("model", ["native-observed-model", None])
def test_runtime_models_use_observations_not_requested_choices(source, native, monkeypatch, capsys, model):
    original = review_dispatch_self_check.decisions_for

    def selected(result):
        value = original(result)
        value["selection"]["roles"] = {
            role: {key: choice[key] for key in ("model", "effort")}
            for role, choice in result["review_options"]["roles"].items()}
        return value

    monkeypatch.setattr(review_dispatch_self_check, "decisions_for", selected)
    review = Fixture(source, ["--run-details", "--model-selection", "configured",
                             "--reviewer-model", "requested-only", "--lead-model", "requested-only"])
    install_launch(monkeypatch, review, model=model)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 0
    output = capsys.readouterr().out
    assert output.count(f"| {model or 'unknown'} | completed |") == 5
    assert "| requested-only | completed |" not in output
    timing = review_run.timing_document(review_run.load(review.manifest["run_log"]))
    for row in timing["agents"]:
        assert row["started"] is None
        assert row["finished"]["kind"] == "observation"
        if model is None:
            assert row["model"] is None
        else:
            assert row["model"]["name"] == model
            assert row["model"]["source"].endswith("/stdout.jsonl")


@pytest.mark.parametrize("disabled", [True, False])
def test_comparison_opt_out_or_failure_never_changes_completed_review(
        source, native, monkeypatch, capsys, disabled):
    review = Fixture(source)
    launches = install_launch(monkeypatch, review)
    if disabled:
        monkeypatch.setattr(review_compare, "enabled", lambda project: False)
    else:
        def unavailable(args):
            raise OSError("Offline capture storage failure")
        monkeypatch.setattr(review_compare, "capture", unavailable)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 0
    text = capsys.readouterr().out
    assert len(launches) == 5
    assert not (review.private / "runner/comparison.json").exists()
    assert ("Automatic comparison capture unavailable" in text) is not disabled
    assert review_run.load(review.manifest["run_log"])["closed"]["outcome"] == "complete"


def test_failure_finishes_incomplete_and_preserves_original_reports(source, native, monkeypatch, capsys):
    review = Fixture(source)
    launches = install_launch(monkeypatch, review, failure="Native process failed")
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 1
    assert "Outcome: systemic" in capsys.readouterr().out
    assert len(launches) == 2
    assert all(Path(row["result_file"]).exists() for row in review.manifest["launches"])


@pytest.mark.parametrize("partial_enabled", [True, False])
def test_partial_category_keeps_settled_findings_without_claiming_complete_coverage(
        source, native, monkeypatch, capsys, partial_enabled):
    defaults = review_options.plugin_config.defaults
    monkeypatch.setattr(review_options.plugin_config, "defaults", lambda: {
        **defaults(), "review-partial-consolidation": partial_enabled})
    review = Fixture(source)
    launches = install_launch(monkeypatch, review, partial=True, claims=True)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 1
    output = capsys.readouterr().out
    assert "Outcome: incomplete" in output
    report = review_setup.read(review.private / "runner/report.json")
    assert len(launches) == (5 if partial_enabled else 4)
    handback = report["handback"]
    if partial_enabled:
        assert handback["assessments"], report
        assert "Invalid values pass through." in output
        assert handback["outcome"] == "incomplete"
        assert handback["merge"]["outcome"] == "incomplete"
        assert "Native helper denied; source inspection retained" in output
        assert not review_setup.read(report["artifacts"]["checks"])["structurally_complete"]
        with pytest.raises(ValueError, match="Incomplete"):
            review_assembly.post_input(handback, {})
    else:
        assert "No consolidated findings" in output
        assert "shown unmerged" in output and "Invalid values pass through." in output
    original = review_setup.read(review.jobs["security-initial"]["result_file"])
    assert original["outcome"] == "partial"
    assert original["limitations"] == ["Native helper denied; source inspection retained"]


@pytest.mark.process
@pytest.mark.parametrize("partial", [False, True])
@pytest.mark.parametrize("fixture_name", ["review", "legacy_review"])
@pytest.mark.parametrize("permission_mode", ["auto", "default"])
def test_real_controller_processes_repair_malformed_assessments_and_merge_without_models(
        request, native, tmp_path, capsys, partial, fixture_name, permission_mode):
    review = request.getfixturevalue(fixture_name)
    legacy = review.plan["assessment_contract"] == 0
    frozen_plan = Path(review.manifest["plan"]).read_bytes()
    executable = tmp_path / "claude"
    fixture = Path(review_process.__file__).parent / "fixtures/claude_review_stream.py"
    executable.write_text("#!" + sys.executable + "\n" + fixture.read_text())
    executable.chmod(0o700)
    native["executable"] = str(executable)
    reports = {
        row["assignment"]: review.report(
            row["assignment"], candidate={"key": row["assignment"], "origin": "specialist"},
            partial=partial and row["assignment"] == "security-initial")
        for row in review.manifest["launches"]
    }
    executable.with_suffix(".json").write_text(json.dumps({
        "reports": reports, "judgment": decision({"key": "fixture"})["judgment"],
        "permission_mode": permission_mode,
        "legacy_bindings": {
            key: {"attempt": key, "packet_identity": value["packet_identity"],
                  "result_identity": review_assignments.digest(value)}
            for key, value in reports.items()}}))
    expected = "incomplete" if partial else "complete"
    assert review_runner.main(["run", review.path, "--host", "claude", "--concurrency", "2"]) == int(partial)
    assert f"Outcome: {expected}" in capsys.readouterr().out
    private = review.private / "runner"
    report = review_setup.read(private / "report.json")
    assert report["outcome"] == expected
    assert len(report["handback"]["assessments"]) == 2
    assert report["handback"]["merge"]["outcome"] == expected
    jobs = sorted(private.glob("job-*"))
    assert len(jobs) == 5
    originals = {}
    for directory in jobs:
        job = review_setup.read(directory / "job.json")
        receipt = review_setup.read(directory / "receipt.json")
        assert receipt["worker"] == job["session"]
        assert receipt["status"] == "completed" and receipt["shutdown_confirmed"]
        assert job["permission_mode"] == "auto"
        assert receipt["permission_mode"] == permission_mode
        assert receipt["permission_denials"] == []
        assert f"Edit(/{job['directory']}/**)" in review_process.command(job)
        assert not Path(job["result_file"]).resolve().is_relative_to(directory.resolve())
        submissions = [review_setup.read(path) for path in sorted(directory.glob("submission-*.json"))]
        statuses = [row["status"] for row in submissions]
        if job["role"] == "category-reviewer":
            assert statuses == (["partial", "partial"] if partial and
                                job["assignment"] == "security-initial" else ["valid"])
        elif legacy and job["role"] == "report-adjudicator":
            assert not statuses
            assert "report_correction" not in job
            assert "--input-format" not in review_process.command(job)
            original = Path(job["result_file"])
            assert review_setup.read(original)["worker"] is None
            originals[original] = original.read_bytes()
        else:
            assert statuses == ["invalid", "valid"]
            error = ("Missing assessed coverage" if job["role"] == "report-adjudicator"
                     else "Decision needs record and reason")
            assert error in submissions[0]["error"]
            originals[Path(submissions[0]["original"])] = Path(submissions[0]["original"]).read_bytes()
        assert not review_process.active(directory)
    assert len(originals) == 3
    assert review_runner.main(["run", review.path]) == int(partial)
    capsys.readouterr()
    assert sorted(private.glob("job-*")) == jobs
    assert all(path.read_bytes() == content for path, content in originals.items())
    assert Path(review.manifest["plan"]).read_bytes() == frozen_plan


def test_initial_report_rejection_keeps_run_open_and_resumes_without_rediscovery(
        source, native, monkeypatch, capsys):
    review = Fixture(source)
    launches = install_launch(monkeypatch, review)
    save = review_setup.save

    def invalid_identity(path, value):
        if isinstance(value, dict) and value.get("assignment") == "correctness-initial" and value.get(
                "origin") == "specialist":
            value = {**value, "run_id": "wrong-phase-id"}
        return save(path, value)

    with monkeypatch.context() as patch:
        patch.setattr(review_setup, "save", invalid_identity)
        assert review_runner.main(["run", review.path, "--host", "claude"]) == 1
    output = capsys.readouterr().out
    assert "recover-report" in output and "identity mismatch" in output
    state = review_run.load(review.manifest["run_log"])
    assert state["closed"] is None
    assert state["assignments"]["correctness-initial"]["result"] is None
    assert state["assignments"]["security-initial"]["result"]["outcome"] == "complete"
    assert not (review.private / "runner/final-report.json").exists()
    before = list(launches)
    review.write("correctness-initial", review.report("correctness-initial"))
    assert review_runner.main(["run", review.path]) == 0
    assert review_run.load(review.manifest["run_log"])["closed"]["outcome"] == "complete"
    assert len(launches) == 5 and all(launches.count(key) == 1 for key in before)


def test_cancel_before_dispatch_abandons_only_never_started_work(source, native, monkeypatch, capsys):
    review = Fixture(source)
    launches = install_launch(monkeypatch, review)
    assert review_runner.main(["cancel", review.path]) == 0
    assert '"terminal_confirmed": false' in capsys.readouterr().out
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 1
    assert not launches
    assert "Outcome: incomplete" in capsys.readouterr().out
    assert all(row["status"] == "not-launched"
               for row in review_run.load(review.manifest["run_log"])["assignments"].values())


@pytest.mark.parametrize("evidence", ["legacy-claim", "launch"])
def test_uncertain_launch_is_not_replayed_or_falsely_finalized(source, native, monkeypatch, evidence):
    review = Fixture(source)
    runner = review_runner.Runner(review.path)
    runner.directory.mkdir()
    configuration = runner.configuration("claude")
    action = review.manifest["launches"][0]
    directory = runner.job_directory(action["assignment"])
    job = review_process.prepare(directory, action, runner.runtime, native)
    review_setup.retain(directory / ("claim.json" if evidence == "legacy-claim" else "launch.json"),
                        {"job": job["identity"], "supervisor": 1234})
    launches = install_launch(monkeypatch, review)
    result = runner.execute(configuration)
    assert result["outcome"] == "unavailable"
    assert not launches and review_run.load(review.manifest["run_log"])["closed"] is None


def test_opt_out_does_not_launch_and_leaves_existing_native_protocol_available(source, native, monkeypatch, capsys):
    review = Fixture(source)
    original = review_options.plugin_config.defaults
    monkeypatch.setattr(review_options.plugin_config, "defaults",
                        lambda: {**original(), "review-runner": False})
    launches = install_launch(monkeypatch, review)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 0
    assert '"enabled": false' in capsys.readouterr().out
    assert not launches
    assert review_options.read_configuration("review-code", source)["dispatch_enabled"]


@pytest.mark.parametrize("host", review_process.HOSTS)
def test_native_commands_keep_prompt_as_one_argument_without_bypassing_permissions(native, host):
    job = {"profile": {**native, "host": host}, "selection": {"model": None, "effort": None},
           "session": "fresh-session", "root": "/source", "private": "/private/review space",
           "prompt": "Do not execute $(touch bad)"}
    args = review_process.command(job)
    assert job["prompt"] in args
    assert not {"--yolo", "--allow-all-tools", "--dangerously-skip-permissions",
                "--dangerously-bypass-approvals-and-sandbox"}.intersection(args)
    if host == "codex":
        assert args[args.index("--cd") + 1] == job["private"]
        assert "--add-dir" not in args and args[args.index("--sandbox") + 1] == "workspace-write"
    if host == "claude":
        assert "Edit(//source/**)" in args[args.index("--disallowedTools") + 1]
        assert "Edit(//private/review space/**)" in args


def test_missing_terminal_event_is_not_native_success(tmp_path):
    path = tmp_path / "events.jsonl"
    path.write_text(json.dumps({"type": "system", "subtype": "init", "session_id": "observed"}))
    assert review_process.observations(path, "claude") == {
        "worker": "observed", "model": None, "finished": False}


@pytest.mark.parametrize("approve", [True, False])
def test_publication_requires_separate_identity_bound_judgment_and_never_repeats(
        source, native, monkeypatch, capsys, approve):
    review = Fixture(source, ["--post-comments"])
    commit = review_publication.comments.git(source, "rev-parse", "HEAD").strip()
    facts = {"eligible": True, "base": commit, "head": commit, "reviewed_commit": commit,
             "merge_base": commit, "prior_threads": [], "visibility": "PUBLIC",
             "repository": "fixture/repo", "number": 1, "url": "https://github.com/fixture/repo/pull/1"}
    monkeypatch.setattr(review_publication, "context", lambda *args: facts)
    monkeypatch.setattr(review_publication.comments, "context", lambda *args: facts)
    posted = []

    def post(current, bundle, approved):
        assert current == facts
        assert approved == review_publication.comments.bundle_identity(bundle)
        posted.append(approved)
        return {"outcome": "posted", "url": facts["url"] + "#pullrequestreview-1"}

    monkeypatch.setattr(review_publication.comments, "post", post)
    launches = install_launch(monkeypatch, review, approve=approve)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == int(not approve)
    capsys.readouterr()
    state = review_run.load(review.manifest["run_log"])
    assert len(launches) == 6 and len(posted) == int(approve)
    assert state["posting"]["data"]["outcome"] == ("complete" if approve else "skipped")
    assert review_runner.main(["run", review.path]) == int(not approve)
    assert len(launches) == 6 and len(posted) == int(approve)


@pytest.mark.parametrize("published", [False, True])
def test_cancel_after_publication_interruption_preserves_retained_outcome(
        source, native, monkeypatch, capsys, published):
    review = Fixture(source, ["--post-comments"])
    commit = review_publication.comments.git(source, "rev-parse", "HEAD").strip()
    facts = {"eligible": True, "base": commit, "head": commit, "reviewed_commit": commit,
             "merge_base": commit, "prior_threads": [], "visibility": "PUBLIC",
             "repository": "fixture/repo", "number": 1, "url": "https://github.com/fixture/repo/pull/1"}
    monkeypatch.setattr(review_publication, "context", lambda *args: facts)
    monkeypatch.setattr(review_publication.comments, "context", lambda *args: facts)
    posted = []

    def post(*args):
        posted.append(args)
        return {"outcome": "posted", "url": facts["url"] + "#pullrequestreview-1"}

    monkeypatch.setattr(review_publication.comments, "post", post)
    launches = install_launch(monkeypatch, review)
    retain = review_setup.retain

    def interrupt(path, value):
        retain(path, value)
        if Path(path).name == "posting-outcome.json":
            raise SystemExit("interrupted after retaining posting")

    with monkeypatch.context() as patch:
        if published:
            patch.setattr(review_setup, "retain", interrupt)
        else:
            def before_publication(*args):
                raise SystemExit("interrupted before publication")
            patch.setattr(review_publication, "publish", before_publication)
        with pytest.raises(SystemExit, match="interrupted"):
            review_runner.main(["run", review.path, "--host", "claude"])
    capsys.readouterr()
    receipt = review.private / "runner/posting-outcome.json"
    original = receipt.read_bytes() if receipt.exists() else None
    assert len(posted) == int(published)
    assert review_runner.main(["cancel", review.path]) == 0
    assert review_runner.main(["run", review.path]) == int(not published)
    state = review_run.load(review.manifest["run_log"])
    assert state["closed"]["outcome"] == ("complete" if published else "incomplete")
    assert state["posting"]["data"]["outcome"] == ("complete" if published else "skipped")
    assert len(posted) == int(published) and len(launches) == 6
    if original is not None:
        assert receipt.read_bytes() == original


@pytest.mark.parametrize("order,delivery", [
    ("forward", "normal"), ("reverse", "normal"), ("reverse", "duplicate"), ("forward", "late"),
])
def test_arrival_and_duplicate_delivery_preserve_classifications_and_report_shape(
        source, native, monkeypatch, capsys, order, delivery):
    review = Fixture(source, ["--run-details"])
    launches = install_launch(monkeypatch, review, claims=True)
    jobs = review_runner.Runner.jobs
    collect = review_runner.Runner.collect
    finish = review_runner.Runner.finish
    late = []
    monkeypatch.setattr(review_runner.Runner, "jobs",
                        lambda self: sorted(jobs(self), reverse=order == "reverse"))

    def replay(runner, path):
        result = collect(runner, path)
        key = review_setup.read(path / "job.json")["assignment"]
        data = review_run.load(runner.runtime.log)["assignments"][key]["terminal"]["data"]
        event = {"id": "runner-terminal-" + key, "type": "terminal", "data": data}
        if delivery == "duplicate":
            before = Path(runner.runtime.log).read_bytes()
            review_dispatch.operate(review.path, event)
            assert Path(runner.runtime.log).read_bytes() == before
        elif delivery == "late":
            late.append(event)
        return result

    def close(runner, result, **kwargs):
        for event in reversed(late):
            before = Path(runner.runtime.log).read_bytes()
            review_dispatch.operate(review.path, event)
            assert Path(runner.runtime.log).read_bytes() == before
        return finish(runner, result, **kwargs)

    monkeypatch.setattr(review_runner.Runner, "collect", replay)
    monkeypatch.setattr(review_runner.Runner, "finish", close)
    assert review_runner.main(["run", review.path, "--host", "claude"]) == 0
    text = capsys.readouterr().out
    assert [line for line in text.splitlines() if line.startswith("## ")] == [
        "## Scope", "## Findings", "## Known issues not fixed here",
        "## Execution and limitations", "## Publication", "## Runtime", "## Artifacts"]
    state = review_run.load(review.manifest["run_log"])
    handback = review_setup.read(state["verification"]["data"]["assembly_file"])
    assert handback["ids"] == {"security-claim": "SEC1"}
    assert sorted((row["key"], row["validation"], row["severity"], row["report_action"])
                  for row in handback["assessments"]) == [
                      ("correctness-claim", "invalid", "Low", "None"),
                      ("security-claim", "valid", "High", "Act")]
    assert len(launches) == len(set(launches)) == 5


def test_progress_text_lists_each_running_worker_with_its_time_and_the_run_totals(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    try:
        check_progress_text()
    finally:
        monkeypatch.undo()
        time.tzset()


def check_progress_text():
    worker = lambda role, category, status, since=None, result=None, ended=None: {
        "assignment": category, "role": role, "category": category, "status": status,
        "coverage_for": None, "since": since, "ended": ended, "result": result}
    snapshot = {
        "started_at": "2026-12-14T13:38:00+00:00", "observed_at": "2026-12-14T14:51:12+00:00",
        "elapsed_seconds": 4392, "closed": None,
        "workers": [worker("category-reviewer", "security", "completed", result="complete"),
                    worker("category-reviewer", "design", "failed", "2026-12-14T13:40:00+00:00",
                           ended="2026-12-14T13:43:02+00:00"),
                    worker("category-reviewer", "perf", "cancelled", "2026-12-14T13:40:00+00:00"),
                    worker("report-adjudicator", "unit-tests", "registered", "2026-12-14T14:49:02+00:00"),
                    worker("report-adjudicator", "privacy", "registered", "2026-12-14T14:50:27+00:00"),
                    worker("report-adjudicator", "comments", "launching"),
                    worker("report-adjudicator", "docs", "reserved")]}
    assert review_runner.progress_message(snapshot, "platform (pr:1)") == "\n".join([
        "review: platform (pr:1) (started 13:38, elapsed 1h 13m 12s)",
        "",
        "  reviewers     [###-------] 1/3",
        "  adjudicators  [----------] 0/4",
        "  queued        1",
        "  running       adjudicator: unit-tests  2m 10s",
        "                adjudicator: privacy     0m 45s",
        "                adjudicator: comments    starting",
        "  failed        reviewer:    design  ran 3m 02s",
        "                reviewer:    perf"])
    snapshot["closed"] = {"outcome": "complete"}
    assert review_runner.progress_message(snapshot).endswith("\n  ended         complete")
    assert set(review_runner.ROLE_NAMES) == set(review_run.ROLES)
    others = [worker("finding-validator", "claims", "registered", "2026-12-14T14:51:12+00:00"),
              worker("merge-adjudicator", "merge", "registered", "2026-12-14T14:51:12+00:00"),
              worker("publication-inspector", "posting", "registered", "2026-12-14T14:51:12+00:00"),
              worker("coordinator", "run", "registered", "2026-12-14T14:51:12+00:00")]
    lines = review_runner.progress_message({**snapshot, "closed": None, "workers": others}).splitlines()
    assert lines[-4:] == [
        "  running       validator:         claims   0m 00s",
        "                merge adjudicator: merge    0m 00s",
        "                inspector:         posting  0m 00s",
        "                coordinator:       run      0m 00s"]
