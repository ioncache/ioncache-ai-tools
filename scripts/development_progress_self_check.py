"""Exercise quiet monitoring and human summaries without workers or network access."""

import copy
import fcntl
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import development_manifest as manifest
import development_progress as monitoring
import development_run as development
import development_summary as human
import plugin_config
from self_check_support import run_main


@pytest.fixture
def state(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    store = tmp_path / "run"
    store.mkdir()
    approved = {
        "objective": "Deliver clearer progress",
        "configuration": {"execution": {"provider": "claude-workflows", "environment": "local"}},
        "permissions": {"screenshots": False, "publish_audit": True},
        "limits": {"assignments": 30, "attempts": 2, "review_loops": 3,
                   "fix_cycles": 2, "review_dispatches": 40},
        "prs": [{"id": "pr-private", "goal": "Explain progress", "dependencies": []},
                {"id": "pr-later", "goal": "Improve recovery", "dependencies": ["pr-private"]}],
        "tasks": [{"id": "task-private", "pr": "pr-private", "goal": "Summarize durable work",
                   "dependencies": []},
                  {"id": "task-later", "pr": "pr-later", "goal": "Keep recovery bounded",
                   "dependencies": ["task-private"]}],
    }
    active = {"id": "assignment-private", "pr": "pr-private", "task": None,
              "role": "review", "attempt": 1, "handoff": "batch-private",
              "review_dispatch": {"calls": 7, "reservations": {}, "reports": []}}
    state = {"schema": 1, "lifecycle": 2, "id": "run-private", "store": str(store),
             "root": str(root), "manifest": approved, "approval": manifest.digest(manifest.encode(approved)),
             "revision": 100, "outcome": "running", "preflight": True, "active": active,
             "updated_at": 100, "history": [{"id": "preflight-private", "pr": None, "task": None,
                                           "role": "preflight"}, active],
             "prs": {"pr-private": {"position": 5, "waiting": False, "url": None, "accepted": None},
                     "pr-later": {"position": 0, "waiting": False, "url": None, "accepted": None}},
             "handoffs": {}}
    batch(state, "reviewer")
    return state


def batch(state, role, *, name="batch-private", submitted=False):
    state["active"]["handoff"] = name
    job = {"role": role, "options": {}, "prompt": "PRIVATE-PROMPT",
           "packet": {"review_type": "code-complexity"}}
    state["handoffs"][name] = {
        "id": name, "assignment": state["active"]["id"], "status": "claimed",
        "spec": {"jobs": [job]}, "started": {}, "submitted": {"1": {}} if submitted else {}, "failures": {},
    }
    state["revision"] += 1


def persist(state):
    store = Path(state["store"])
    (store / "MANIFEST.json").write_bytes(manifest.encode(state["manifest"]))
    (store / "RUN.json").write_bytes(manifest.encode(state))
    return store


def files(root):
    return {str(path): (path.read_bytes(), path.stat().st_mtime_ns)
            for path in root.rglob("*") if path.is_file()}


def observe(monkeypatch, states, *, quiet=True, stale_after=3):
    clock = [100]
    pending = iter(states)
    latest = [states[0]]
    events = []

    def load(_):
        latest[0] = next(pending, latest[0])
        return latest[0]

    monkeypatch.setattr(monitoring.time, "time", lambda: clock[0])
    monkeypatch.setattr(monitoring.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(monitoring.time, "sleep", lambda interval: clock.__setitem__(0, clock[0] + interval))
    monkeypatch.setattr(monitoring, "emit", events.append)
    args = SimpleNamespace(quiet=quiet, interval=1, stale_after=stale_after)
    code = monitoring.watch(Path(states[0]["store"]), load, args)
    return code, events, clock[0]


def test_quiet_suppresses_batch_job_and_revision_updates_without_false_stalls(state, monkeypatch):
    states = [copy.deepcopy(state)]
    for number in range(6):
        batch(state, "reviewer", name=f"batch-private-{number}", submitted=number % 2 == 0)
        state["handoffs"][state["active"]["handoff"]]["started"] = {"1": {}}
        states.append(copy.deepcopy(state))
    original = copy.deepcopy(states)
    code, events, clock = observe(monkeypatch, states)
    assert code == 3
    assert [item["event"] for item in events] == ["state", "stalled"]
    assert clock == 109
    assert states == original
    assert "does not prove the worker stopped" in events[-1]["notice"]
    text = json.dumps(events)
    for private in ("batch-private", "assignment-private", "PRIVATE-PROMPT", '"revision"', '"started_jobs"'):
        assert private not in text


def test_quiet_reports_logical_review_stages_and_counters(state, monkeypatch):
    states = [copy.deepcopy(state)]
    for role in ("adjudicator", "fixer", "reviewer", "review-owner"):
        batch(state, role)
        states.append(copy.deepcopy(state))
    monkeypatch.setattr(monitoring, "records", lambda current, _: (
        [{"dispatch": 1, "role": "review-owner", "event": "checkpoint", "category": None,
          "loop": 2 if current["revision"] >= states[-1]["revision"] else 1, "cycle": 1}], None))
    code, events, _ = observe(monkeypatch, states)
    assert code == 3
    assert [item["in_progress"]["review_roles"] for item in events[:-1]] == [
        ["Category reviewers"], ["Independent adjudicators"], ["Fixer"],
        ["Category reviewers"], ["Review owner"]]
    assert events[-2]["in_progress"]["loop"] == 2


def test_same_review_role_new_cycle_emits_but_report_event_does_not(state, monkeypatch):
    states = [copy.deepcopy(state) for _ in range(3)]
    for number, current in enumerate(states):
        current["revision"] += number
    monkeypatch.setattr(monitoring, "records", lambda current, _: (
        [{"dispatch": 1, "role": "review-owner", "event": "checkpoint", "category": None,
          "loop": 1, "cycle": int(current["revision"] == states[-1]["revision"])}], None))
    _, events, _ = observe(monkeypatch, states)
    assert [item["in_progress"]["cycle"] for item in events[:-1]] == [0, 1]


def test_collected_review_batches_keep_the_pending_logical_stage(state):
    state["handoffs"]["batch-private"]["status"] = "collected"
    state["active"]["pending_requests"] = [{"role": "reviewer"}, {"role": "reviewer"}, {"role": "fixer"}]
    assert human.stage(state, [])["roles"] == ["reviewer"]
    state["active"]["pending_requests"] = [{"role": "fixer"}, {"role": "reviewer"}]
    assert human.stage(state, [])["roles"] == ["fixer"]
    state["active"]["pending_requests"] = []
    assert human.stage(state, [])["roles"] == ["review-owner"]


def test_quiet_reports_new_task_and_pr_even_for_the_same_role(state, monkeypatch):
    states = []
    for pr, task in (("pr-private", "task-private"), ("pr-private", None), ("pr-later", "task-later")):
        state["active"].update(pr=pr, task=task, role="implement")
        state["revision"] += 1
        states.append(copy.deepcopy(state))
    _, events, _ = observe(monkeypatch, states)
    assert [(item["in_progress"]["pr"], item["in_progress"]["task"]) for item in events[:-1]] == [
        ("Explain progress", "Summarize durable work"), ("Explain progress", None),
        ("Improve recovery", "Keep recovery bounded")]


@pytest.mark.parametrize(("outcome", "extra", "condition", "code"), [
    ("completed", {}, "complete", 0), ("blocked", {}, "blocked", 1),
    ("blocked", {"stop_kind": "interrupted"}, "interrupted", 1),
    ("failed", {"reason": "Assignment allowance exhausted: PRIVATE-DIAGNOSTIC"}, "exhausted", 1),
    ("waiting", {}, "waiting", 1), ("incomplete", {}, "incomplete", 1),
])
def test_quiet_emits_stopped_conditions_without_private_diagnostics(
        state, monkeypatch, outcome, extra, condition, code):
    final = copy.deepcopy(state)
    final.update({"outcome": outcome, "reason": "PRIVATE-DIAGNOSTIC", **extra})
    result, events, _ = observe(monkeypatch, [state, final])
    assert result == code
    assert len(events) == 2
    assert events[-1]["condition"] == condition
    assert "PRIVATE-DIAGNOSTIC" not in json.dumps(events)


def test_quiet_report_errors_are_visible_without_raw_messages(state, monkeypatch):
    failed = copy.deepcopy(state)
    failed["handoffs"]["batch-private"]["last_error"] = {"job": 1, "error": "PRIVATE-DIAGNOSTIC"}
    failed["handoffs"]["batch-private"]["failures"] = {"1": 1}
    _, events, _ = observe(monkeypatch, [state, failed])
    assert len(events) == 3
    assert events[1]["diagnostics"]["report_rejected"] is True
    assert "PRIVATE-DIAGNOSTIC" not in json.dumps(events)


def test_unreadable_progress_and_state_are_not_completion(state, monkeypatch):
    folder = Path(state["store"]) / "progress" / state["active"]["id"]
    folder.mkdir(parents=True)
    (folder / "000001.json").write_text('{"PRIVATE-DIAGNOSTIC":')
    code, events, _ = observe(monkeypatch, [state])
    assert code == 2
    assert events[0]["diagnostics"]["progress_unavailable"] is True
    assert "PRIVATE-DIAGNOSTIC" not in json.dumps(events)
    events.clear()
    monkeypatch.setattr(monitoring, "emit", events.append)
    assert monitoring.watch(Path(state["store"]), lambda _: {}, SimpleNamespace(quiet=True)) == 2
    assert events == [{"event": "unavailable", "store": state["store"],
                       "reason": "Durable run state or monitoring configuration unavailable; "
                       "no completion can be inferred"}]


def test_quiet_opt_out_keeps_detailed_monitoring_and_summary_available(state, monkeypatch, tmp_path):
    config = plugin_config.paths(state["root"])["copilot"][1]
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({"features": {
        monitoring.QUIET_FEATURE: False, "autonomous-development": False,
        "autonomous-development-progress": False, "skill:autonomous-development": False}}))
    assert plugin_config.defaults()[monitoring.QUIET_FEATURE] is True
    before = files(tmp_path)
    changed = copy.deepcopy(state)
    changed["revision"] += 1
    code, events, _ = observe(monkeypatch, [state, changed])
    assert code == 3
    assert [item["event"] for item in events] == ["state", "state", "stalled"]
    assert events[1]["revision"] == changed["revision"]
    assert "Done\n" in monitoring.summary(state)
    assert files(tmp_path) == before


def test_execution_and_progress_opt_out_do_not_disable_quiet_monitoring(state, monkeypatch):
    config = Path(state["root"]) / ".claude/ioncache-ai-tools.local.json"
    config.parent.mkdir()
    config.write_text(json.dumps({"features": {
        "autonomous-development": False, "autonomous-development-progress": False}}))
    _, events, _ = observe(monkeypatch, [state])
    assert "revision" not in events[0]
    assert events[0]["in_progress"]["review_roles"] == ["Category reviewers"]


def test_summary_reports_goals_steps_and_reported_not_accepted_categories(state):
    state["handoffs"]["batch-private"]["submitted"] = {"1": {}}
    state["prs"]["pr-private"]["finding_inventory"] = [
        {"key": "fixed-private", "validation": "valid", "disposition": "fixed", "title": "PRIVATE-TITLE"},
        {"key": "open-private", "validation": "valid", "disposition": "open", "reason": "PRIVATE-REASON"},
        {"key": "pending-private", "validation": "pending", "disposition": "open"},
    ]
    value = json.loads(monitoring.summary(state, as_json=True))
    assert value["done"][0]["steps"] == [
        "Prepare worktree", "Implement: Summarize durable work",
        "Commit verified changes: Summarize durable work", "Publish draft", "Publish initial audit"]
    assert value["in_progress"]["reported_categories"] == ["Code complexity"]
    assert value["in_progress"]["review_acceptance"] == "Current review not accepted"
    assert value["still_to_do"][0]["steps"] == [
        "Independent review and required corrections", "Commit verified changes",
        "Publish accepted corrections", "Verify published head", "Publish final audit", "Mark ready"]
    assert value["findings"][0]["retained"] == {"unresolved": 1, "pending": 1, "fixed": 1, "counted_only": 0}
    assert value["findings"][1]["retained"] is None
    assert value["budget"]["assignments"] == {"consumed": 2, "limit": 30}
    assert value["budget"]["review_calls"] == {
        "observed": 7, "unobserved_reviews": 0, "limit_per_review": 40, "current": 7}
    text = monitoring.summary(state)
    for title in ("Done\n", "In progress\n", "Still to do\n", "Budget\n"):
        assert title in text
    for private in ("pr-private", "task-private", "assignment-private", "batch-private",
                    "PRIVATE-TITLE", "PRIVATE-REASON", "PRIVATE-PROMPT"):
        assert private not in text


def test_summary_keeps_unknown_findings_and_review_calls_unknown(state):
    del state["active"]["review_dispatch"]
    progress = state["prs"]["pr-private"]
    progress["finding_inventory"] = []
    progress["finding_reporting_error"] = "PRIVATE-GAP"
    value = json.loads(monitoring.summary(state, as_json=True))
    assert value["findings"][0]["retained"] is None
    assert value["budget"]["review_calls"]["unobserved_reviews"] == 1
    assert value["budget"]["review_calls"]["current"] is None
    text = monitoring.summary(state)
    assert "unknown (no reliable retained inventory)" in text
    assert "total is incomplete" in text
    assert "PRIVATE-GAP" not in text
    del progress["finding_reporting_error"]
    assert json.loads(monitoring.summary(state, as_json=True))["findings"][0]["retained"]["unresolved"] == 0


def test_summary_does_not_accept_a_new_review_from_an_earlier_acceptance(state):
    progress = state["prs"]["pr-private"]
    progress.update(accepted={"head": "old-head"}, review={"snapshot": "old-snapshot"})
    value = json.loads(monitoring.summary(state, as_json=True))
    assert value["findings"][0]["acceptance"] == "Earlier review accepted; current review not accepted"
    state["active"] = None
    progress["position"] += 1
    value = json.loads(monitoring.summary(state, as_json=True))
    assert value["findings"][0]["acceptance"] == "Review accepted in retained state"


@pytest.mark.parametrize("version", [1, 2])
def test_summary_preserves_versioned_step_order(state, version):
    state["lifecycle"] = version
    state["active"] = None
    state["prs"]["pr-private"]["position"] = 0
    value = json.loads(monitoring.summary(state, as_json=True))
    pending = value["still_to_do"][0]["steps"]
    implement = pending.index("Implement: Summarize durable work")
    commit = pending.index("Commit verified changes: Summarize durable work")
    draft = pending.index("Publish draft")
    if version == 1:
        review = pending.index("Independent review and required corrections: Summarize durable work")
        assert implement < review < commit < draft
        assert "Publish accepted corrections" not in pending
    else:
        review = pending.index("Independent review and required corrections")
        assert implement < commit < draft < review
        assert pending.index("Publish accepted corrections") < pending.index("Verify published head")


def test_summary_incomplete_reporting_does_not_claim_unfinished_work_is_done(state):
    state["active"] = None
    state["outcome"] = "incomplete"
    state["prs"]["pr-private"].update(
        incomplete={"role": "review", "reason": "PRIVATE-DIAGNOSTIC"}, reporting_position=1)
    value = json.loads(monitoring.summary(state, as_json=True))
    assert value["still_to_do"][0]["incomplete"] is True
    assert value["still_to_do"][0]["steps"][0] == "Publish incomplete audit"
    assert value["still_to_do"][0]["steps"][1].startswith("Unfinished planned work (not scheduled)")
    assert "PRIVATE-DIAGNOSTIC" not in monitoring.summary(state)


def test_summary_cli_is_lock_free_read_only_and_reachable_with_broken_settings(state, tmp_path, monkeypatch):
    store = persist(state)
    config = Path(state["root"]) / ".claude/ioncache-ai-tools.local.json"
    config.parent.mkdir()
    config.write_text("{broken")
    monkeypatch.setattr(development, "feature_settings", lambda *_: pytest.fail("Settings must not be written"))
    with (store / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        before = files(tmp_path)
        result = run_main(development, ["summary", store])
        assert result.returncode == 0, result.stderr
        assert "Done\n" in result.stdout
        structured = run_main(development, ["summary", store, "--json"])
        assert structured.returncode == 0, structured.stderr
        assert json.loads(structured.stdout)["objective"] == "Deliver clearer progress"
        assert files(tmp_path) == before


def record(state, assignment, dispatch, role, event, started, updated, category=None):
    folder = Path(state["store"]) / "progress" / assignment
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{dispatch:06d}.json").write_bytes(manifest.encode({
        "assignment": assignment, "dispatch": dispatch, "role": role, "category": category,
        "event": event, "started_at": started, "updated_at": updated}))


def earlier_review(state):
    """Add a finished review assignment ahead of the active one, as a multi-review run has."""
    earlier = {"id": "assignment-earlier", "pr": "pr-private", "task": None, "role": "review", "attempt": 1}
    state["history"].insert(-1, earlier)
    return earlier["id"]


def stalled_jobs(monkeypatch, state):
    code, events, clock = observe(monkeypatch, [state], quiet=False)
    assert code == 3
    return events[-1], clock


def test_stalled_notice_compares_outstanding_jobs_with_the_longest_completed_job_of_their_role(
        state, monkeypatch, tmp_path):
    earlier = earlier_review(state)
    record(state, earlier, 1, "reviewer", "reported", 10, 70, "correctness")
    record(state, earlier, 2, "reviewer", "reported", 10, 40, "security")
    record(state, earlier, 3, "validator", "reported", 10, 20)
    record(state, "assignment-private", 1, "reviewer", "reported", 20, 35, "design-coherence")
    record(state, "assignment-private", 2, "reviewer", "started", 50, 50, "correctness")
    record(state, "assignment-private", 3, "validator", "checkpoint", 60, 60)
    before = files(tmp_path)
    event, clock = stalled_jobs(monkeypatch, state)
    assert files(tmp_path) == before
    assert event["outstanding_jobs"] == [
        {"dispatch": 2, "role": "reviewer", "category": "correctness", "elapsed_seconds": clock - 50,
         "longest_completed_seconds": 60, "slow_for_role": clock - 50 > 60},
        {"dispatch": 3, "role": "validator", "category": None, "elapsed_seconds": clock - 60,
         "longest_completed_seconds": 10, "slow_for_role": True},
    ]
    assert "does not prove the worker stopped" in event["notice"]
    assert monitoring.snapshot(state)["outcome"] == "running"


def test_stalled_notice_without_history_for_the_role_falls_back_to_the_threshold(state, monkeypatch):
    record(state, "assignment-private", 1, "reviewer", "reported", 20, 35, "correctness")
    record(state, "assignment-private", 2, "fixer", "started", 50, 50)
    event, clock = stalled_jobs(monkeypatch, state)
    assert event["outstanding_jobs"] == [
        {"dispatch": 2, "role": "fixer", "category": None, "elapsed_seconds": clock - 50,
         "longest_completed_seconds": None, "slow_for_role": None}]


def test_stalled_notice_lists_nothing_when_every_job_is_reported_or_progress_is_absent(state, monkeypatch):
    assert stalled_jobs(monkeypatch, copy.deepcopy(state))[0]["outstanding_jobs"] == []
    record(state, "assignment-private", 1, "reviewer", "reported", 20, 35, "correctness")
    assert stalled_jobs(monkeypatch, state)[0]["outstanding_jobs"] == []


@pytest.mark.parametrize("quiet", [False, True])
def test_stalled_notice_survives_unreadable_or_clock_skewed_history(state, monkeypatch, quiet):
    earlier = earlier_review(state)
    record(state, earlier, 1, "reviewer", "reported", 90, 10, "correctness")
    (Path(state["store"]) / "progress" / earlier / "000002.json").write_text("not json")
    record(state, "assignment-private", 1, "reviewer", "started", 50, 50, "correctness")
    code, events, clock = observe(monkeypatch, [state], quiet=quiet)
    assert code == 3
    assert events[-1]["outstanding_jobs"] == [
        {"dispatch": 1, "role": "reviewer", "category": "correctness", "elapsed_seconds": clock - 50,
         "longest_completed_seconds": None, "slow_for_role": None}]


@pytest.mark.parametrize("quiet", [False, True])
@pytest.mark.parametrize("legacy", [False, True])
def test_reconnected_monitor_uses_persisted_age_or_observer_age(state, monkeypatch, quiet, legacy):
    if legacy:
        state.pop("updated_at")
    else:
        state["updated_at"] = 90
    code, events, clock = observe(monkeypatch, [state], quiet=quiet)
    assert code == 3
    assert clock == (103 if legacy else 100)
    assert [item["event"] for item in events] == ["state", "stalled"]


@pytest.mark.process(helpers=False)
def test_native_cli_summary_and_quiet_watch_on_isolated_retained_state(state, tmp_path):
    state["outcome"] = "completed"
    state["active"] = None
    for key in state["prs"]:
        state["prs"][key]["position"] = len(development.sequence(state, key))
    store = persist(state)
    before = files(tmp_path)
    summary = run_main(development, ["summary", store, "--json"], process=True)
    assert summary.returncode == 0, summary.stderr
    assert json.loads(summary.stdout)["condition"] == "complete"
    watcher = run_main(development, ["watch", store, "--quiet"], process=True)
    assert watcher.returncode == 0, watcher.stderr
    event = json.loads(watcher.stdout)
    assert event["event"] == "state"
    assert event["condition"] == "complete"
    assert "revision" not in event
    assert files(tmp_path) == before
