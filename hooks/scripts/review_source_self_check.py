"""Startup evidence is emitted by the selected adapter, not inferred from argv."""

import json
from pathlib import Path

import pytest

import copilot_adapter
import review_source


@pytest.fixture
def source_job(tmp_path, monkeypatch):
    root = tmp_path / "plugin"
    adapter = root / "hooks/scripts/copilot_adapter.py"
    manifest = root / ".github/plugin/plugin.json"
    adapter.parent.mkdir(parents=True)
    manifest.parent.mkdir(parents=True)
    adapter.write_text("fixture adapter\n")
    manifest.write_text('{"name":"ioncache-ai-tools"}')
    skill = root / "skills/review-code/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("# Review code\n")
    private = tmp_path / "private"
    private.mkdir()
    job = {"identity": "fixture-job", "session": "native-session", "private": str(private),
           "root": str(tmp_path / "source"), "profile": {"plugin_source": review_source.describe(root)}}
    path = private / "job.json"
    path.write_text(json.dumps(job))
    monkeypatch.setenv(review_source.JOB_ENV, str(path))
    monkeypatch.setattr(copilot_adapter, "__file__", str(adapter))
    monkeypatch.setattr(copilot_adapter, "enabled", lambda *args: True)
    monkeypatch.setattr(copilot_adapter, "run_shared_hooks", lambda *args: [{
        "hookSpecificOutput": {"additionalContext": "Existing guidance remains available"}}])
    return job, private, adapter


def test_native_adapter_emits_identity_bound_source_receipt_and_detects_drift(source_job):
    job, private, adapter = source_job
    data = {"sessionId": job["session"], "cwd": job["root"]}
    assert copilot_adapter.run_hook("sessionStart", data)["additionalContext"]
    assert review_source.observation(job, private)["status"] == "verified"
    before = (private / "source-receipt.json").read_bytes()
    copilot_adapter.run_hook("sessionStart", data)
    assert (private / "source-receipt.json").read_bytes() == before
    adapter.write_text("changed source\n")
    assert review_source.observation(job, private)["status"] == "mismatch"


@pytest.mark.parametrize("reason", ["disabled", "wrong-session", "symlink", "malformed"])
def test_source_evidence_failure_never_blocks_native_guidance(source_job, monkeypatch, tmp_path, reason):
    job, private, adapter = source_job
    if reason == "disabled":
        monkeypatch.setattr(copilot_adapter, "enabled", lambda *args: False)
    if reason == "symlink":
        (private / "source-receipt.json").symlink_to(tmp_path / "must-not-write.json")
    if reason == "malformed":
        (private / "job.json").write_text("invalid")
    data = {"sessionId": "other" if reason == "wrong-session" else job["session"], "cwd": job["root"]}
    assert copilot_adapter.run_hook("sessionStart", data)["additionalContext"]
    assert review_source.observation(job, private)["status"] == "unverified"
    assert not (tmp_path / "must-not-write.json").exists()
    if reason == "wrong-session":
        assert not (private / "source-receipt.json").exists()


def test_interrupted_receipt_publication_can_retry_without_partial_final_evidence(source_job, monkeypatch):
    job, private, adapter = source_job
    data = {"sessionId": job["session"], "cwd": job["root"]}
    original = review_source.json.dump

    def interrupted(value, stream, **kwargs):
        stream.write("{")
        raise OSError("interrupted publication")

    with monkeypatch.context() as patch:
        patch.setattr(review_source.json, "dump", interrupted)
        assert copilot_adapter.run_hook("sessionStart", data)["additionalContext"]
    assert not (private / "source-receipt.json").exists()
    assert review_source.json.dump is original
    copilot_adapter.run_hook("sessionStart", data)
    assert review_source.observation(job, private)["status"] == "verified"


def test_concurrent_matching_source_receipt_is_not_replaced(source_job, monkeypatch, capsys):
    job, private, adapter = source_job
    data = {"sessionId": job["session"], "cwd": job["root"]}
    original = review_source.os.link
    published = []

    def racing_publication(source, destination):
        original(source, destination)
        published.append(destination)
        original(source, destination)

    monkeypatch.setattr(review_source.os, "link", racing_publication)
    copilot_adapter.run_hook("sessionStart", data)
    assert "review-source:" not in capsys.readouterr().err
    assert review_source.observation(job, private)["status"] == "verified"
    assert published == [private / "source-receipt.json"]


def test_source_receipt_cannot_be_adopted_by_another_job(source_job):
    job, private, adapter = source_job
    copilot_adapter.run_hook("sessionStart", {"sessionId": job["session"], "cwd": job["root"]})
    assert review_source.observation(job, private)["status"] == "verified"
    assert review_source.observation({**job, "identity": "other-job"}, private)["status"] == "unverified"


@pytest.mark.parametrize("loaded", ["expected", "cached", "absent", "missing-source"])
def test_native_skill_load_evidence_is_used_when_no_startup_hook_runs(source_job, loaded):
    job, private, adapter = source_job
    expected = job["profile"]["plugin_source"]["root"]
    if loaded == "missing-source":
        (Path(expected) / "skills/review-code/SKILL.md").unlink()
        job["profile"]["plugin_source"] = review_source.describe(expected)
    skills = ([] if loaded == "absent" else [{
        "commandName": "ioncache-ai-tools:review-code", "source": "plugin",
        "path": (expected if loaded in ("expected", "missing-source") else "/other/cache") +
                "/skills/review-code/SKILL.md"}])
    events = [{"type": "session.start", "data": {"sessionId": job["session"]}},
              {"type": "session.skills_loaded", "data": {"skills": skills}}]
    (private / "stdout.jsonl").write_text("".join(json.dumps(event) + "\n" for event in events))
    result = review_source.observation(job, private)
    assert result["status"] == {"expected": "verified", "cached": "mismatch", "absent": "unverified",
                               "missing-source": "unverified"}[loaded]
    if loaded == "expected":
        assert "does not attest hook execution" in result["method"]
