"""Exercise source-batch delivery, acknowledgment and final coverage offline."""

import copy
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

import review_assignments
import review_options
import review_work as work
from review_setup_self_check import source
from review_dispatch_self_check import Fixture


@pytest.fixture
def packet(source):
    review = Fixture(source)
    return review.plan["packets"]["correctness"]


def receipts(batch):
    return [row["receipt"] for row in batch["files"]]


def draft(packet):
    return {
        "assignment": packet["assignment"], "review_type": packet["review_type"], "worker": None,
        "packet_identity": packet["identity"], "instruction_set": packet["instruction_set"]["identity"],
        "snapshot": packet["snapshot"], "origin": "specialist", "selection": {"actual": "unknown"},
        "outcome": "complete", "limitations": [], "candidates": [],
        "coverage": {"files": packet["scope_files"], "isolation": "uncontaminated"},
    }


def test_multiple_files_and_checkpoint_update_share_one_call_without_automatic_credit(packet):
    root = Path(packet["root"])
    (root / "caller.py").write_text("first caller line\nsecond caller line\n")
    batch = work.read_batch(packet, {"files": ["app.txt", "caller.py"],
                                     "update": {"callers": ["caller.py"], "notes": ["Trace this caller."]}})
    assert len(batch["files"]) == 2
    assert batch["next"] is None
    assert work.status(packet)["pending"] == {"app.txt": [[1, 1]], "caller.py": [[1, 2]]}
    assert batch["files"][1]["text"] == (root / "caller.py").read_text()
    assert len(work.batch_encode(batch)) <= work.DEFAULT_BATCH_BYTES
    with pytest.raises(ValueError, match="whole-file"):
        work.write_report(packet, draft(packet))
    result = work.write_report(packet, {**draft(packet), "source_acknowledgements": receipts(batch)})
    assert result["outcome"] == "complete"
    assert result["coverage"]["caller_files"] == ["caller.py"]
    assert result["coverage"]["source_batch_metrics"]["receipts_acknowledged"] == 2
    assert result["coverage"]["source_batch_metrics"]["calls"] == 1
    assert "source_acknowledgements" not in result


def test_bounded_ranges_cover_unicode_and_empty_files_without_truncating_lines(packet):
    root = Path(packet["root"])
    content = "".join(f"line {index}: " + "\u00e9" * 8 + "\n" for index in range(90))
    (root / "large.py").write_text(content)
    (root / "empty.py").write_text("")
    seen, start, ack = [], 1, []
    for _ in range(30):
        batch = work.read_batch(packet, {"files": [{"path": "large.py", "start": start}],
                                        "acknowledgements": ack}, max_bytes=1500)
        assert len(work.batch_encode(batch)) <= 1500
        assert not batch["unavailable"]
        row = batch["files"][0]
        seen.append(row["text"])
        ack = receipts(batch)
        if batch["next"] is None:
            break
        assert row["end"] + 1 == batch["next"]["start"]
        start = batch["next"]["start"]
    else:
        pytest.fail("Source pagination did not terminate")
    assert "".join(seen) == content
    empty = work.read_batch(packet, {"files": ["empty.py"], "acknowledgements": ack})
    assert empty["files"][0]["start"] == empty["files"][0]["end"] == 0
    assert empty["files"][0]["text"] == ""
    work.acknowledge(packet, receipts(empty))
    assert "large.py" not in work.status(packet)["pending"]
    assert "empty.py" not in work.status(packet)["pending"]


def test_changed_source_and_unknown_receipts_do_not_create_coverage(packet):
    batch = work.read_batch(packet, {"files": ["app.txt"]})
    progress = Path(packet["progress_file"])
    before = progress.read_bytes()
    target = Path(packet["root"]) / "app.txt"
    original = target.read_bytes()
    target.write_bytes(b"changed source\n")
    with pytest.raises(ValueError, match="changed"):
        work.acknowledge(packet, receipts(batch))
    assert progress.read_bytes() == before
    target.write_bytes(original)
    with pytest.raises(ValueError, match="Unknown receipt"):
        work.acknowledge(packet, ["not-a-receipt"])
    assert progress.read_bytes() == before
    work.acknowledge(packet, receipts(batch))
    work.acknowledge(packet, receipts(batch))
    assert work.status(packet)["source_batch_metrics"]["receipts_acknowledged"] == 1


def test_source_change_during_acknowledgment_leaves_checkpoint_uncredited(packet, monkeypatch):
    batch = work.read_batch(packet, {"files": ["app.txt"]})
    before = Path(packet["progress_file"]).read_bytes()
    original = work.source

    def changing_source(*args):
        observed = original(*args)
        (Path(packet["root"]) / "app.txt").write_text("different content\n")
        return observed

    monkeypatch.setattr(work, "source", changing_source)
    with pytest.raises(ValueError, match="changed"):
        work.acknowledge(packet, receipts(batch))
    assert Path(packet["progress_file"]).read_bytes() == before


def test_unacknowledged_output_survives_interruption_without_implying_delivery(packet, monkeypatch):
    original_write = work.write_json

    def interrupted(*args, **kwargs):
        original_write(*args, **kwargs)
        raise OSError("interrupted before stdout delivery")

    with monkeypatch.context() as patch:
        patch.setattr(work, "write_json", interrupted)
        with pytest.raises(OSError, match="stdout"):
            work.read_batch(packet, {"files": ["app.txt"]})
    assert work.status(packet)["pending"] == {"app.txt": [[1, 1]]}
    reread = work.read_batch(packet, {"files": ["app.txt"]})
    assert reread["files"][0]["text"] == (Path(packet["root"]) / "app.txt").read_text()
    work.acknowledge(packet, receipts(reread))
    assert not work.status(packet)["pending"]


def test_bad_files_do_not_block_other_sources_or_expose_private_evidence(packet):
    root = Path(packet["root"])
    (root / "binary").write_bytes(b"\xff")
    (root / "long").write_text("a" * 2000)
    private = Path(packet["result_file"]).parent / "other-worker.json"
    private.write_text("private other-worker draft")
    (root / "private-link").symlink_to(private)
    batch = work.read_batch(packet, {"files": [
        "missing", "binary", "long", str(private), "private-link", "app.txt"]}, max_bytes=2000)
    assert [row["path"] for row in batch["files"]] == ["app.txt"]
    assert len(batch["unavailable"]) == 5
    assert "private other-worker draft" not in work.batch_encode(batch).decode()
    assert work.status(packet)["pending"] == {"app.txt": [[1, 1]]}


def test_disabled_and_legacy_packets_keep_direct_read_recovery(packet, monkeypatch):
    legacy = review_assignments.seal({key: value for key, value in packet.items()
                                     if key not in ("identity", "source_batches_enabled")})
    assert not work.read_batch(legacy, {"files": ["app.txt"]})["enabled"]
    original = review_options.plugin_config.defaults
    monkeypatch.setattr(review_options.plugin_config, "defaults",
                        lambda: {**original(), "review-source-batches": False})
    assert not work.read_batch(packet, {"files": ["app.txt"]})["enabled"]
    assert not Path(packet["progress_file"]).exists()
    work.checkpoint(packet, {"reads": [
        {"path": "app.txt", "start": 1, "end": 1, "evidence": "Actual native read fixture"}]})
    assert work.write_report(packet, draft(packet))["outcome"] == "complete"


def test_batch_contract_is_frozen_and_opt_out_preserves_other_coverage(source):
    review = Fixture(source)
    resumed = review_assignments.prepare(review.plan["request"], review.plan)
    assert resumed["packets"] == review.plan["packets"]
    request = copy.deepcopy(review.plan["request"])
    request["review_options"]["configuration"]["source_batches_enabled"] = False
    with pytest.raises(ValueError, match="source-batch contract"):
        review_assignments.prepare(request, review.plan)
    disabled = review_assignments.prepare(request)["packets"]["correctness"]
    assert not work.read_batch(disabled, {"files": ["app.txt"]})["enabled"]
    assert disabled["progress_file"]
    assert disabled["claim_sources_required"]
    request["review_options"]["configuration"].update(
        source_batches_enabled=True, work_progress_enabled=False)
    disabled = review_assignments.prepare(request)["packets"]["correctness"]
    assert not work.read_batch(disabled, {"files": ["app.txt"]})["enabled"]
    assert disabled["progress_file"] is None


def test_nonregular_and_escaping_sources_do_not_block_valid_reads(packet):
    root = Path(packet["root"])
    os.mkfifo(root / "fifo")
    (root / "loop").symlink_to(root / "loop")
    batch = work.read_batch(packet, {"files": ["fifo", "loop", "../outside", "app.txt"]})
    assert len(batch["unavailable"]) == 3
    assert [row["path"] for row in batch["files"]] == ["app.txt"]
    assert batch["next"] is None


def test_batch_can_acknowledge_previous_delivery_with_new_reads_and_claim_updates(packet):
    root = Path(packet["root"])
    (root / "caller.py").write_text("caller\n")
    first = work.read_batch(packet, {"files": ["app.txt"]})
    candidate = {"key": "trace-claim", "summary": "Investigate the actual caller"}
    second = work.read_batch(packet, {
        "files": ["caller.py"], "acknowledgements": receipts(first),
        "update": {"callers": ["caller.py"], "candidates": [candidate], "claim_sources": [
            {"key": "trace-claim", "paths": ["app.txt", "caller.py"], "status": "open",
             "reason": "The caller needs inspection."}]}})
    state = work.status(packet)
    assert state["candidates"] == [candidate]
    assert state["open_claims"] == ["trace-claim"]
    assert state["pending"] == {"caller.py": [[1, 1]]}
    work.read_batch(packet, {"acknowledgements": receipts(second), "update": {
        "rejected_hypotheses": [{"key": "trace-claim", "reason": "The caller preserves the contract."}],
        "claim_sources": [{"key": "trace-claim", "paths": ["app.txt", "caller.py"], "status": "complete",
                          "reason": "Both source files establish the actual boundary."}]}})
    result = work.write_report(packet, draft(packet))
    assert result["coverage"]["rejected_hypotheses"][0]["key"] == "trace-claim"
    assert not result["candidates"]


def test_budget_pause_can_resume_the_exact_next_file(packet):
    root = Path(packet["root"])
    for name in ("first.py", "second.py"):
        (root / name).write_text("x" * 500 + "\n")
    first = work.read_batch(packet, {"files": ["first.py", "second.py"]}, max_bytes=1400)
    assert [row["path"] for row in first["files"]] == ["first.py"]
    assert first["next"] == {"index": 1, "start": 1}
    second = work.read_batch(packet, {"files": ["second.py"], "acknowledgements": receipts(first)}, max_bytes=1400)
    assert [row["path"] for row in second["files"]] == ["second.py"]
    assert second["next"] is None


def test_error_metadata_paginates_without_skipping_ranges_or_stalling(packet, monkeypatch):
    (Path(packet["root"]) / "long").write_text("x" * 2000)
    original = work.batch_entry

    def unavailable(packet, row):
        if row == "unreadable":
            raise OSError("x" * 325)
        if row == "unicode-error":
            raise OSError("\u00e9" * 300)
        return original(packet, row)

    monkeypatch.setattr(work, "batch_entry", unavailable)
    files = ["unreadable", "unreadable", "long", "unicode-error", "app.txt"]
    errors, returned = [], []
    for _ in range(10):
        batch = work.read_batch(packet, {"files": files}, max_bytes=1024)
        assert len(work.batch_encode(batch)) <= 1024
        assert batch["unavailable"] or batch["files"]
        errors.extend(batch["unavailable"])
        returned.extend(batch["files"])
        if batch["next"] is None:
            break
        cursor = batch["next"]
        assert cursor["start"] in (None, 1)
        files = files[cursor["index"]:]
    else:
        pytest.fail("Unavailable source pagination did not terminate")
    assert len(errors) == 4
    assert any(row["detail_truncated"] for row in errors)
    assert [row["path"] for row in returned] == ["app.txt"]


@pytest.mark.process
def test_cli_bounded_output_is_parseable_and_does_not_credit_unseen_reads(packet):
    path = Path(packet["result_file"]).with_suffix(".packet.json")
    path.write_text(json.dumps(packet))
    result = subprocess.run([sys.executable, "-B", str(Path(work.__file__)), "read", str(path),
                             "--input", "-", "--max-bytes", "1200"],
                            input='{"files":["app.txt"]}', capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert len(result.stdout.encode()) <= 1200
    assert json.loads(result.stdout)["files"][0]["receipt"]
    assert work.status(packet)["pending"]
