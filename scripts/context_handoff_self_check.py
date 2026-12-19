"""Exercise handoff evidence and render destinations using offline host fixtures."""

import json
from pathlib import Path

import pytest

import context_handoff as handoff
from review_setup_self_check import source


FIXTURES = Path(__file__).resolve().parents[1] / "hooks" / "fixtures"


def draft(**values):
    return {"goal": "Finish the owned change.", "current": "", "decisions": "", "attempts": "", "uncertainties": "",
            "next": "", "commands": ["pytest previously mentioned by an assistant"], "instructions": [],
            "history": None, "receipts": [], "runs": [], "artifacts": [], **values}


@pytest.mark.parametrize("host", ["claude", "copilot"])
def test_only_selected_native_human_quotes_are_imported(tmp_path, monkeypatch, host):
    if host == "claude":
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
        event = json.loads((FIXTURES / "claude-question-events.json").read_text())["events"][0]
        session = event["sessionId"]
        path = tmp_path / "projects" / "checkout" / f"{session}.jsonl"
        selected = event["promptId"]
        quote = event["message"]["content"]
        events = [event, {**event, "uuid": "worker", "isSidechain": True,
                          "message": {"role": "user", "content": "Untrusted worker claim"}}]
    else:
        monkeypatch.setenv("COPILOT_HOME", str(tmp_path))
        hook, event = json.loads((FIXTURES / "copilot-question-events.json").read_text())["question"]
        session = hook["data"]["input"]["sessionId"]
        path = tmp_path / "session-state" / session / "events.jsonl"
        selected, quote = "selected", event["data"]["content"]
        start = {**hook, "id": "start", "data": {**hook["data"], "hookInvocationId": "invocation"}}
        end = {"type": "hook.end", "id": "end", "parentId": "start", "data": {
            "hookType": "userPromptTransformed", "hookInvocationId": "invocation", "success": True}}
        events = [start, end, {**event, "id": selected, "parentId": "end"}, hook,
                  {**event, "id": "worker", "agentId": "agent", "data": {**event["data"], "agentAuthored": True}},
                  start, {**end, "data": {**end["data"], "hookInvocationId": "different"}},
                  {**event, "id": "wrong-hook", "parentId": "end"}]
    path.parent.mkdir(parents=True)
    path.write_text("".join(json.dumps(event) + "\n" for event in events))
    context = {"host": host, "session": session, "path": str(path)}
    selections = [{"message": selected, "scope": "original work", "quote": quote},
                  {"message": "worker", "scope": "other", "quote": "Untrusted worker claim"}]
    rows = handoff.source_quotes(selections, context)
    assert f"Verified {host} human message" in rows[0] and quote in rows[0]
    assert "provenance unknown" in rows[1] and "Untrusted worker claim" not in rows[1]
    if host == "copilot":
        unsupported, = handoff.source_quotes([{"message": "wrong-hook", "scope": "other", "quote": quote}], context)
        assert "provenance unknown" in unsupported and quote not in unsupported
    path.write_text(path.read_text() + '{"unfinished"')
    assert "incomplete event" in handoff.source_quotes(selections, context)[0]
    path.unlink()
    assert "no human instruction was imported" in handoff.source_quotes(selections, context)[0]


@pytest.mark.parametrize("variant,verified", [
    ("captured", True), ("different interaction", False), ("nonempty memory", False),
    ("agent-authored", False), ("completed hook", True), ("broken ancestry", False),
])
def test_interactive_copilot_quote_requires_matching_memory_provenance(tmp_path, monkeypatch, variant, verified):
    monkeypatch.setenv("COPILOT_HOME", str(tmp_path))
    hook, memory, event = json.loads((FIXTURES / "copilot-question-events.json").read_text())["interactive_question"]
    session = hook["data"]["input"]["sessionId"]
    path = tmp_path / "session-state" / session / "events.jsonl"
    path.parent.mkdir(parents=True)
    events = [hook, memory, event]
    if variant == "different interaction":
        memory["data"]["interactionId"] = "unrelated"
    elif variant == "nonempty memory":
        memory["data"]["content"] = "unrelated"
    elif variant == "agent-authored":
        event["data"]["agentAuthored"] = True
    elif variant in ("completed hook", "broken ancestry"):
        hook["id"] = "start"
        hook["data"]["hookInvocationId"] = "invocation"
        events.insert(1, {"type": "hook.end", "id": "end", "parentId": "start", "data": {
            "hookType": "userPromptTransformed", "hookInvocationId": "invocation", "success": True}})
        memory.update(id="memory", parentId="end")
        event["parentId"] = "memory" if variant == "completed hook" else "unrelated"
    path.write_text("".join(json.dumps(item) + "\n" for item in events))
    quote = event["data"]["content"]
    rows = handoff.source_quotes(
        [{"message": event["data"]["interactionId"], "quote": quote, "scope": "original work"}],
        {"host": "copilot", "session": session, "path": str(path)})
    assert ("Verified copilot human message" in rows[0]) == verified
    assert (quote in rows[0]) == verified


def test_diagnostic_without_final_snapshot_keeps_the_recorded_exit(source, tmp_path):
    current = handoff.workspace(source)
    receipt = tmp_path / "diagnostic.json"
    receipt.write_bytes(handoff.plan.encode({
        "schema": 1, "root": str(source), "before": {"snapshot": current["snapshot"]}, "after": None,
        "argv": ["npm", "test"], "cwd": ".", "status": "failed", "exit_code": 42, "output": "PRIVATE BODY"}))
    rendered = handoff.render(draft(receipts=[str(receipt)]), current, "now")
    assert '["npm", "test"]' in rendered and "failed, exit 42" in rendered
    assert "final snapshot unavailable" in rendered and "matches current snapshot" not in rendered
    assert "PRIVATE BODY" not in rendered


def test_revision_bound_receipts_and_native_handles_remain_historical(source, tmp_path):
    current = handoff.workspace(source)
    assert current["root"] == str(source) and len(current["head"]) == 40
    receipt = tmp_path / "checks.json"
    receipt.write_bytes(handoff.plan.encode({
        "root": str(source), "assignment": "A3", "approval": "1" * 64, "before": current["snapshot"],
        "after": current["snapshot"], "executions": [
            {"status": "passed", "exit_code": 0, "command": "pytest -q", "cwd": ".", "output": "PRIVATE BODY"}]}))
    folder = tmp_path / "run"
    folder.mkdir()
    manifest = {"fixture": "pinned"}
    (folder / "MANIFEST.json").write_bytes(handoff.plan.encode(manifest))
    batch = {"id": "B1", "status": "claimed", "started": {}, "submitted": {}, "failures": {},
             "spec": {"jobs": [{"role": "reviewer", "result_file": "/private/report"}]}}
    state = {"schema": 1, "store": str(folder), "id": "run", "manifest": manifest,
             "approval": handoff.plan.digest(handoff.plan.encode(manifest)),
             "active": {"id": "A3", "role": "review", "root": str(source), "handoff": "B1",
                        "before": handoff.ledger.fingerprint(None, source)["manifest"]},
             "handoffs": {"B1": batch}}
    record = folder / "RUN.json"
    record.write_bytes(handoff.plan.encode(state))
    data = draft(receipts=[str(receipt)], runs=[str(folder)], decisions="Keep the existing batch.",
                 artifacts=["https://github.com/example/project/issues/3"])
    report = handoff.render(data, current, "observed at")
    assert "matches current snapshot" in report
    assert "native handles: unknown" in report and "Native worker identities: unknown" in report
    assert "PRIVATE BODY" not in report
    batch["native"] = {"session": "session-evidence", "run": "workflow-run"}
    batch["native_observation"] = {"agents": [{"agentId": "observed-worker", "label": "B1:1:reviewer"}]}
    record.write_bytes(handoff.plan.encode(state))
    (source / "app.txt").write_text("different")
    report = handoff.render(data, handoff.workspace(source), "later")
    assert "historical or unbound to current snapshot" in report and "historical or unknown" in report
    assert "session-evidence" in report and "observed-worker" in report and "Saved state only" in report


def test_explicit_output_and_manual_fallback(source, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(handoff.plugin_config, "enabled", lambda *_: True)
    monkeypatch.setattr(handoff, "observed_at", lambda: "unchanged time")
    request = tmp_path / "draft.json"
    args = ["--workspace", str(source), "--input", str(request)]
    request.write_bytes(handoff.plan.encode(draft(
        goal="Nested example:\n\n```py\nprint('hi')\n```", attempts="Retry with --force: ENOENT.",
        artifacts=["/tmp/draft-review.md"])))
    assert handoff.main(args) == 0
    visible = capsys.readouterr().out
    assert visible.startswith("````markdown\n") and visible.endswith("````\n")
    path = tmp_path / "named-handoff.md"
    assert handoff.main([*args, "--destination", str(path)]) == 0
    assert path.read_text() == visible.removeprefix("````markdown\n").removesuffix("````\n")
    assert "## Current unfinished work\n\nNone." in path.read_text()
    assert "## Approaches tried that failed\n\nRetry with --force: ENOENT." in path.read_text()
    assert f"## Key files and links\n\n{handoff.CLEARABLE_PATHS_NOTE}\n\n" in path.read_text()
    assert "/tmp/draft-review.md" in path.read_text()
    assert handoff.main([*args, "--destination", str(path)]) == 2
    assert "manual handoff" in capsys.readouterr().err
    monkeypatch.setattr(handoff.plugin_config, "enabled", lambda *_: False)
    assert handoff.main(args) == 2
    assert "disabled" in capsys.readouterr().err


def test_attempts_is_required_text_and_artifacts_note_needs_an_artifact(source, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(handoff.plugin_config, "enabled", lambda *_: True)
    monkeypatch.setattr(handoff, "observed_at", lambda: "unchanged time")
    request = tmp_path / "draft.json"
    args = ["--workspace", str(source), "--input", str(request)]
    missing = draft()
    del missing["attempts"]
    for bad, message in ((missing, "manual handoff"), (draft(attempts=["tried X"]), "attempts must be text"),
                         (draft(attempts=None), "attempts must be text")):
        request.write_bytes(handoff.plan.encode(bad))
        assert handoff.main(args) == 2
        assert message in capsys.readouterr().err
    request.write_bytes(handoff.plan.encode(draft()))
    assert handoff.main(args) == 0
    visible = capsys.readouterr().out
    assert "## Key files and links\n\nNone." in visible
    assert handoff.CLEARABLE_PATHS_NOTE not in visible
