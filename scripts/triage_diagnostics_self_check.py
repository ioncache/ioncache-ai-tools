"""Exercise triage captures and comparison without executing project tools."""

from base64 import b64decode
import json
import sys

import pytest

from review_setup_self_check import source
import triage_diagnostics as triage


def test_retained_capture_counts_occurrences_without_inferring_a_cause(source, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(triage.plugin_config, "enabled", lambda *_: True)
    text = source / "app.txt"
    before = tmp_path / "before.json"
    after = tmp_path / "after.json"
    command = [sys.executable, "-c",
               "from pathlib import Path; import os, sys; p=Path('app.txt').read_bytes(); "
               "os.write(2,p); sys.exit(bool(p))"]
    text.write_bytes(b"a.ts(2,1): error TS1234: shared message\n"
                     b"a.ts(2,1): error TS1234: shared message\n"
                     b"b.c:5:2: error: old message\n  multiline detail \xff\n")

    def capture(path):
        assert triage.main(["capture", "--root", str(source), "--receipt", str(path), "--", *command]) == 0
        assert json.loads(capsys.readouterr().out)["receipt"] == str(path)
        return triage.read_record(str(path))

    initial = capture(before)
    assert b64decode(initial["output"]) == text.read_bytes()
    assert initial["exit_code"] == 1 and initial["before"] == initial["after"]
    assert initial["unparsed_nonblank_lines"] == 1
    repeated = initial["diagnostics"][0]["signature"]
    assert initial["diagnostics"][1]["signature"] == repeated
    text.write_bytes(b"a.ts(5,1): error TS1234: shared message\nb.c:5:2: warning: new message [-Wconversion]\n")
    current = capture(after)
    assert current["diagnostics"][1]["code"] == "-Wconversion"
    group_file = tmp_path / "groups.json"
    group_file.write_text(json.dumps({"model-assigned cause": [repeated]}))
    assert triage.main(["compare", str(before), str(after), "--groups", str(group_file)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["supplied_base"]["status"] == "unknown"
    assert result["groups"]["model-assigned cause"] == {
        "persistent": 1, "location_changes": 1, "disappeared": 1, "new": 0}
    assert sum(row["disappeared"] for row in result["comparison"]["rows"]) == 2
    assert sum(row["new"] for row in result["comparison"]["rows"]) == 1
    base_file = tmp_path / "base.json"
    compare_args = ["compare", str(before), str(after), "--groups", str(group_file), "--base", str(base_file)]
    for contents in (None, "{", '{"schema": 1}'):
        if contents is not None:
            base_file.write_text(contents)
        assert triage.main(compare_args) == 0
        without_base = json.loads(capsys.readouterr().out)
        baseline = without_base.pop("supplied_base")
        assert baseline["status"] == "unknown" and not baseline["rows"]
        assert baseline["limitations"][0].startswith("Cannot use supplied base:")
        assert without_base == {key: value for key, value in result.items() if key != "supplied_base"}
    assert triage.main(["compare", str(before), str(base_file)]) == 2
    assert not capsys.readouterr().out
    mixed = triage.compare(initial, initial, None, {})
    assert mixed["comparison"]["status"] == "partial" and not mixed["no_observed_progress"]
    assert mixed["comparison"]["limitations"] == [
        "prior: 1 unparsed nonblank line(s); inspect raw output", "current: 1 unparsed nonblank line(s); inspect raw output"]
    assert triage.compare(current, current, None, {})["no_observed_progress"]
    text.write_bytes(b"")
    final = capture(tmp_path / "final.json")
    recovered = triage.compare(current, final, initial, {})
    assert recovered["current_status"] == "passed"
    assert sum(row["disappeared"] for row in recovered["comparison"]["rows"]) == 2
    assert sum(row["disappeared"] for row in recovered["supplied_base"]["rows"]) == 3


def test_partial_runs_keep_failure_and_source_evidence(source, monkeypatch):
    monkeypatch.setattr(triage.commands, "OUTPUT_BYTES", 64)
    command = [sys.executable, "-c",
               "from pathlib import Path; import os, sys; Path('app.txt').write_text('drift'); "
               "os.write(2, b'unsupported\\n' + b'x' * 200); sys.exit(4)"]
    observed = triage.capture(source, ".", command, 5)
    assert observed["output_truncated"] and len(b64decode(observed["output"])) == 64
    assert observed["exit_code"] == 4 and observed["before"] != observed["after"]
    result = triage.compare(observed, observed, None, {})
    assert result["comparison"]["status"] == "partial" and not result["no_observed_progress"]
    assert result["current_limits"] == ["current: source drift or unavailable final snapshot",
                                        "current: truncated output",
                                        "current: 1 unparsed nonblank line(s); inspect raw output",
                                        "current: nonzero exit without supported diagnostics"]
    missing = triage.capture(source, ".", [str(source / "missing-command")], 5)
    assert missing["status"] == "unavailable" and missing["exit_code"] is None and missing["launch_error"]
    with pytest.raises(ValueError, match="different Git roots, working directories or argv"):
        triage.compare(observed, missing, None, {})


def test_baseline_can_come_from_a_sibling_worktree_without_discarding_current_comparison(source, tmp_path):
    sibling = tmp_path / "baseline"
    triage.ledger.git(source, ["worktree", "add", "--detach", str(sibling), "HEAD"])
    command = [sys.executable, "-c", "import os; print(f'{os.getcwd()}/app.c:1: error: fixture')"]
    base = triage.capture(sibling, ".", command, 5)
    current = triage.capture(source, ".", command, 5)
    known = triage.compare(current, current, base, {})
    row, = known["supplied_base"]["rows"]
    assert known["supplied_base"]["status"] == "observed"
    assert row["persistent"] == 1 and row["location_changes"] == 0
    unknown = triage.compare(current, current, {**base, "repository": "/different/.git"}, {})
    assert unknown["supplied_base"]["status"] == "unknown"
    assert unknown["comparison"] == known["comparison"]


def test_opt_out_leaves_existing_evidence_and_does_not_run_command(source, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(triage.plugin_config, "enabled", lambda *_: False)
    monkeypatch.setattr(triage, "capture", lambda *_: pytest.fail("capture was disabled"))
    receipt = tmp_path / "new.json"
    assert triage.main(["capture", "--root", str(source), "--receipt", str(receipt), "--", "not-run"]) == 2
    assert not receipt.exists()
    assert "manual triage" in capsys.readouterr().err


def test_subdirectory_input_cannot_write_a_receipt_inside_its_worktree(source, monkeypatch, capsys):
    directory = source / "nested"
    directory.mkdir()
    monkeypatch.setattr(triage.plugin_config, "enabled", lambda *_: True)
    monkeypatch.setattr(triage, "capture", lambda *_: pytest.fail("invalid root"))
    receipt = source / "unexpected.json"
    assert triage.main(["capture", "--root", str(directory), "--receipt", str(receipt), "--", "not-run"]) == 2
    assert not receipt.exists() and "actual Git worktree root" in capsys.readouterr().err
