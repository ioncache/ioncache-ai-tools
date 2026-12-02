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
import review_coverage
import review_setup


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


@pytest.mark.parametrize("prepared", [False, True])
@pytest.mark.parametrize("layout", ["direct-root", "direct-nested", "dispatch"])
def test_supplement_reads_only_frozen_private_source_inputs_and_requires_acknowledgment(
        source, tmp_path, prepared, layout):
    (source / "app.txt").unlink()
    outside = tmp_path / "outside.txt"
    outside.write_text("Not reviewed target content\n")
    (source / "pointer").symlink_to(outside)
    review = Fixture(source)
    parent = review.plan["packets"]["security"]
    files = parent["scope_files"]
    gaps = [{"id": "retained-source", "description": "Trace the retained deleted and symlink source.",
             "files": files}]
    result = review.finish_assessment(review.finish_review("security-initial"), coverage="incomplete", gaps=gaps)
    job = next(row for row in result["actions"] if row.get("role") == "category-reviewer")
    if layout == "dispatch":
        packet = review_setup.read(job["packet"])
    else:
        attempt = next(row for row in review_setup.read(result["handoff"])["attempts"]
                       if row["id"] == "security-initial")
        assessment = review_setup.read(result["adjudication"])["reports"][0]
        directory = review.private if layout == "direct-root" else review.private / "nested"
        directory.mkdir(exist_ok=True)
        packet = review_coverage.packet(
            review.plan, attempt, assessment, "security-coverage", str(directory / "coverage.json"))
    assert packet["scope_files"] == []
    forbidden = review.private / "other-worker.json"
    forbidden.write_text("Private report must not be delivered")
    page = review.private / "other.progress.json.sources" / "page.json"
    page.parent.mkdir()
    page.write_text("Private prepared source page")
    alias = tmp_path / "private-alias"
    alias.symlink_to(forbidden)
    excluded = [str(forbidden), str(page), str(alias), review.jobs["security-initial"]["result_file"]]
    caller = tmp_path / "external-caller.py"
    caller.write_text("External caller source\n")
    request = {"files": [*files, str(caller), *excluded]}
    if prepared:
        result = work.prepare_reads(packet, request)
        batches = [json.loads(Path(row["path"]).read_text()) for row in result["batches"]]
    else:
        batches = [work.read_batch(packet, request)]
    rows = [row for batch in batches for row in batch["files"]]
    assert {row["path"] for row in rows} == {*files, str(caller)}
    assert {row.get("text", "".join(row.get("text_fragments", []))) for row in rows} == {
        "before\n", str(outside), "External caller source\n"}
    problems = [item for batch in batches for item in batch["unavailable"]]
    assert len(problems) == len(excluded) and all("private reports" in item["error"] for item in problems)
    report = draft(packet)
    report["coverage"]["resolved_gaps"] = ["retained-source"]
    with pytest.raises(ValueError, match="whole-file"):
        work.write_report(packet, report)
    complete = work.write_report(packet, {
        **report, "source_acknowledgements": [row["receipt"] for row in rows]})
    assert review_assignments.check_result(packet, complete)["structurally_complete"]
    assert outside.read_text() == "Not reviewed target content\n"
    changed = review_assignments.seal({key: value for key, value in packet.items() if key != "identity"} | {
        "coverage_recovery": {**packet["coverage_recovery"], "gaps": [
            {"id": "private", "description": "An assessor cannot authorize a private draft.",
             "files": [str(forbidden)]}]}})
    assert work.batch_entry(parent, files[0])[0] == files[0]
    with pytest.raises(ValueError, match="private reports"):
        work.batch_entry(changed, str(forbidden))


def test_missing_frozen_private_boundary_preserves_native_source_read_recovery(packet):
    legacy = {key: value for key, value in packet.items() if key not in ("identity", "research")}
    legacy = review_assignments.seal(legacy)
    batch = work.read_batch(legacy, {"files": ["app.txt"]})
    assert not batch["files"] and not work.status(legacy).get("unacknowledged")
    assert "native source reads and checkpoint" in batch["unavailable"][0]["error"]
    content = (Path(legacy["root"]) / "app.txt").read_text()
    work.checkpoint(legacy, {"reads": [{
        "path": "app.txt", "start": 1, "end": len(content.splitlines()),
        "evidence": "Read the entire current source directly after batch unavailability"}]})
    assert work.write_report(legacy, draft(legacy))["outcome"] == "complete"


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


@pytest.mark.parametrize("budget,line_count", [(1500, 90), (12000, 900)])
def test_prepared_pages_reduce_serial_handoffs_without_skipping_source_or_crediting_preparation(
        packet, budget, line_count):
    root = Path(packet["root"])
    content = "".join(f"line {index}: " + "\u00e9" * 8 + "\n" for index in range(line_count))
    (root / "large.py").write_text(content)
    (root / "empty.py").write_text("")
    files = ["app.txt", "large.py", "empty.py"]
    returned, acknowledgements, calls, page_count = [], [], 0, 0
    while files:
        prepared = work.prepare_reads(packet, {"files": files, "acknowledgements": acknowledgements},
                                      max_bytes=budget)
        calls += 1
        assert not prepared["coverage_credited"]
        pages = [json.loads(Path(row["path"]).read_text()) for row in prepared["batches"]]
        assert all(Path(row["path"]).stat().st_size == row["bytes"] <= budget for row in prepared["batches"])
        assert all(len(line) <= 1800 for row in prepared["batches"]
                   for line in Path(row["path"]).read_bytes().splitlines())
        returned.extend(row for page in pages for row in page["files"])
        page_count += len(pages)
        acknowledgements = [key for page in pages for key in receipts(page)]
        if calls == 1:
            assert work.status(packet)["pending"]["app.txt"] == [[1, 1]]
            with pytest.raises(ValueError, match="whole-file"):
                work.write_report(packet, draft(packet))
        if prepared["next"] is None:
            break
        cursor = prepared["next"]
        files = files[cursor["index"]:]
        if cursor["start"] is not None:
            files[0] = ({"path": files[0]} if isinstance(files[0], str) else files[0]) | {
                "start": cursor["start"]}
        assert calls < 20
    assert "".join("".join(row["text_fragments"]) for row in returned if row["path"] == "large.py") == content
    assert any(row["path"] == "empty.py" and row["start"] == row["end"] == 0 for row in returned)
    assert calls == (page_count + 3) // 4 and page_count > 4
    result = work.write_report(packet, {**draft(packet), "source_acknowledgements": acknowledgements})
    assert result["outcome"] == "complete"
    assert len(result["coverage"]["read_log"]) == 3


def test_prepared_pages_replay_without_automatic_credit_and_reject_corruption(packet, monkeypatch):
    request = {"files": ["app.txt"]}
    first = work.prepare_reads(packet, request)
    assert work.prepare_reads(packet, request) == first
    assert work.status(packet)["pending"]
    page = Path(first["batches"][0]["path"])
    original = page.read_bytes()
    page.write_text("{}")
    with pytest.raises(ValueError, match="page changed"):
        work.prepare_reads(packet, request)
    content = (Path(packet["root"]) / "app.txt").read_text()
    work.checkpoint(packet, {"reads": [{
        "path": "app.txt", "start": 1, "end": len(content.splitlines()),
        "evidence": "Actual native read with batching enabled and the retained page corrupt"}]})
    assert work.write_report(packet, draft(packet))["outcome"] == "complete"
    assert page.read_text() == "{}"
    changed = review_assignments.seal({key: value for key, value in packet.items()
                                      if key != "identity"} | {"source_batches_enabled": False})
    assert not work.prepare_reads(changed, request)["enabled"]
    assert page.read_text() == "{}"
    defaults = review_options.plugin_config.defaults
    monkeypatch.setattr(review_options.plugin_config, "defaults",
                        lambda: {**defaults(), "review-source-batches": False})
    assert not work.prepare_reads(packet, request)["enabled"]
    with monkeypatch.context() as patch:
        patch.setattr(review_options.plugin_config, "defaults", defaults)
        with pytest.raises(ValueError, match="page changed"):
            work.prepare_reads(packet, request)


def test_stale_draft_does_not_restore_excluded_callers(packet):
    report = draft(packet)
    report["coverage"]["caller_files"] = ["typo.py"]
    work.checkpoint(packet, {"callers": ["typo.py"], "caller_exclusions": [
        {"path": "typo.py", "reason": "Not a supporting caller; the import names app.txt"}]})
    batch = work.read_batch(packet, {"files": ["app.txt"]})
    report["source_acknowledgements"] = receipts(batch)
    result = work.write_report(packet, report)
    assert result["outcome"] == "complete"
    assert result["coverage"]["caller_files"] == []
    assert result["coverage"]["caller_exclusions"][0]["path"] == "typo.py"


def test_prepared_page_errors_identify_their_original_request_offset(packet):
    root = Path(packet["root"])
    (root / "long.py").write_text("a moderately sized source line\n" * 150)
    prepared = work.prepare_reads(packet, {"files": ["app.txt", "long.py", "missing.py"]},
                                  max_bytes=1500, max_batches=8)
    errors = []
    for descriptor in prepared["batches"]:
        page = json.loads(Path(descriptor["path"]).read_text())
        errors.extend(descriptor["input_offset"] + row["index"] for row in page["unavailable"])
    assert errors == [2]


def test_checkpoint_publication_syncs_the_parent_directory(packet, monkeypatch):
    import stat
    synced = []
    original = work.os.fsync

    def observed(fd):
        synced.append(stat.S_ISDIR(os.fstat(fd).st_mode))
        original(fd)

    monkeypatch.setattr(work.os, "fsync", observed)
    work.checkpoint(packet, {"notes": ["Durable continuation"]})
    assert synced == [False, True]
    assert work.status(packet)["notes"] == ["Durable continuation"]


def test_native_read_hash_is_not_inferred_from_later_checkpoint(packet):
    old = work.source(packet, "app.txt")
    (Path(packet["root"]) / "app.txt").write_text("different bytes\n")
    receipt = {"path": "app.txt", "start": 1, "end": 1, "evidence": "Earlier native read"}
    with pytest.raises(ValueError, match="changed since"):
        work.checkpoint(packet, {"reads": [{**receipt, "source": old}]})
    assert not Path(packet["progress_file"]).exists()
    work.checkpoint(packet, {"reads": [receipt]})
    evidence = work.status(packet)["read_log"][0]["evidence"]
    assert "checkpoint-time" in evidence and "read-time source unverified" in evidence


def test_acknowledgment_rejects_mixed_versions_before_committing_any_reads(packet, monkeypatch):
    first = work.read_batch(packet, {"files": ["app.txt"]})
    old = work.source(packet, "app.txt")
    (Path(packet["root"]) / "app.txt").write_text("new bytes\n")
    second = work.read_batch(packet, {"files": ["app.txt"]})
    current = work.source(packet, "app.txt")
    before = Path(packet["progress_file"]).read_bytes()
    versions = iter([old, current, current, current, current])
    monkeypatch.setattr(work, "source", lambda *args: next(versions))
    with pytest.raises(ValueError, match="conflicting source versions"):
        work.acknowledge(packet, receipts(first) + receipts(second))
    assert Path(packet["progress_file"]).read_bytes() == before


def test_prepared_pages_cannot_escape_private_output_through_a_directory_link(packet, tmp_path):
    destination = tmp_path / "elsewhere"
    destination.mkdir()
    directory = Path(packet["progress_file"] + ".sources")
    directory.symlink_to(destination, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        work.prepare_reads(packet, {"files": ["app.txt"]})
    assert not list(destination.iterdir())
    assert work.status(packet)["pending"]
    direct = work.read_batch(packet, {"files": ["app.txt"]})
    work.acknowledge(packet, receipts(direct))
    assert work.write_report(packet, draft(packet))["outcome"] == "complete"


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
