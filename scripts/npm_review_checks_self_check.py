"""Exercise the paired npm check lifecycle without starting Docker or npm."""

import copy
import shlex

import pytest

import npm_review_checks as checks
import npm_review_inventory as npm
import review_ledger as ledger
from npm_review_inventory_self_check import snapshots
from review_setup_self_check import source


def plan():
    base = {"image": "example/runtime@sha256:" + "a" * 64, "toolchain": "Node 22"}
    head = {"image": "example/runtime@sha256:" + "b" * 64, "toolchain": "Node 24"}
    return {"authorization": "Offline approved fixture", "context": "default", "checks": [
        {"name": "unit", "argv": ["node", "test.js"], "cwd": "", "timeout": 20, "required": True,
         "environments": {"comparison_base": base, "target_tip": base, "head": head}}]}


def test_plan_deduplicates_identical_roles_but_keeps_distinct_tip_and_toolchain(snapshots):
    _, pins = snapshots
    assert len(checks.check_plan(plan(), pins)) == 3
    shared = checks.check_plan(plan(), {**pins, "target_tip": pins["comparison_base"]})
    assert len(shared) == 2
    base = next(row for row in shared.values() if "comparison_base" in row["roles"])
    assert base["roles"] == ["comparison_base", "target_tip"]
    assert base["requests"] == [{"name": "unit", "role": role, "required": True} for role in base["roles"]]
    command = checks.container_command(["docker", "--context", "default"], base["operation"], "fixture")
    assert command[-2:] == ["node", "test.js"]
    assert "--pull=never" in command and command[command.index("--network") + 1] == "none"
    assert "--read-only" in command and "--mount" not in command


def test_preview_failure_and_interrupted_execution_never_silently_repeat(snapshots, monkeypatch):
    root, pins = snapshots
    folder, _ = npm.initialize(root, pins)
    operations = []
    def run(root, operation, name):
        operations.append((operation["snapshot"], name))
        if operation["snapshot"] == pins["comparison_base"]:
            return {"status": "failed", "exit": 1, "log": "Base-only failure"}
        if operation["snapshot"] == pins["target_tip"]:
            raise OSError("target engine unavailable")
        return {"status": "passed", "exit": 0, "log": "Head check"}

    monkeypatch.setattr(checks, "run_container", run)
    _, preview = checks.receipts(root, folder, plan(), pins, execute=False)
    assert not operations and {row["status"] for row in preview.values()} == {"pending"}
    _, executed = checks.receipts(root, folder, plan(), pins, execute=True)
    assert {row["status"] for row in executed.values()} == {"failed", "unavailable", "passed"}
    _, repeated = checks.receipts(root, folder, plan(), pins, execute=True)
    assert repeated == executed and len(operations) == 3
    verified = []
    monkeypatch.setattr(checks, "verify_not_running", lambda operation, name: verified.append(name))
    _, retried = checks.receipts(root, folder, plan(), pins, execute=True, retry=True)
    assert len(verified) == 1 and len(operations) == 4
    unavailable = next(row for row in retried.values() if row["status"] == "unavailable")
    assert unavailable["container"] != verified[0]


@pytest.mark.parametrize(("cwd", "expected"), [("missing", "unavailable"), ("", "failed")])
def test_runner_distinguishes_missing_workdir_from_a_failed_check(source, tmp_path, monkeypatch, cwd, expected):
    root = tmp_path / "work"
    root.mkdir()
    operation = next(iter(checks.check_plan(plan(), dict.fromkeys(checks.ROLES, "HEAD")).values()))["operation"]
    operation = {**operation, "cwd": cwd, "argv": ["/bin/sh", "-c", "exit 1"]}
    monkeypatch.setattr(checks, "docker_context", lambda _: (["not-docker"], {}))
    monkeypatch.setattr(checks, "image_identity", lambda *_: "fixture")
    capture = checks.capture

    def run_wrapper(command, env, archive, timeout):
        offset = command.index("-c")
        shell = (command[offset + 1].replace("/work/.home", shlex.quote(str(root / ".home")))
                 .replace("-C /work", f"-C {shlex.quote(str(root))}")
                 .replace('"/work/$1"', f'{shlex.quote(str(root))}/"$1"'))
        return capture(["/bin/sh", "-c", shell, *command[offset + 2:]], env, archive, timeout)

    monkeypatch.setattr(checks, "capture", run_wrapper)
    assert checks.run_container(source, operation, "fixture")["status"] == expected


def test_git_archive_rejects_omitted_files_instead_of_equating_snapshots(source):
    sha = ledger.git(source, ["rev-parse", "HEAD"]).decode().strip()
    assert (b"app.txt" in checks.snapshot_archive(source, sha))
    (source / ".gitattributes").write_text("app.txt export-ignore\n")
    ledger.git(source, ["add", "--", ".gitattributes"])
    ledger.git(source, ["commit", "-m", "omit fixture file in exported archives"])
    sha = ledger.git(source, ["rev-parse", "HEAD"]).decode().strip()
    with pytest.raises(ValueError, match="archive omitted tracked files"):
        checks.snapshot_archive(source, sha)


def test_report_precedence_keeps_findings_alongside_required_gaps(snapshots):
    root, refs = snapshots
    folder, data = npm.initialize(root, refs)
    state = npm.operate(root, folder, refs)
    state["inventory_gaps"] = []
    state["pending_packages"] = []
    result = {"execution": {"names": ["unit"], "roles": ["head"], "required": True},
              "status": "failed", "reason": None}
    judgments = {"packages": {key: {"verdict": "no impact", "usage": "app.txt:1",
                                     "changes": "Fixture change", "evidence": "Pinned source"}
                                for key in data["packages"]},
                 "checks": {}, "findings": ["Verified project failure from pinned source."],
                 "unverified": ["Hypothetical input only."], "notes": []}
    results = {"check": result}
    broken = copy.deepcopy(judgments)
    broken["packages"][next(iter(data["packages"]))]["verdict"] = "breaks"
    incomplete = checks.report(state, results, broken)
    assert incomplete.startswith("**incomplete**: Required check unit: failed on head")
    assert "Verified project failure" in incomplete
    broken["checks"] = {"check": {"classification": "introduced", "evidence": "Paired check attribution"}}
    report = checks.report(state, results, broken)
    assert report.splitlines()[0] == "**breaks**"
    assert "| failed | introduced |  | Paired check attribution |" in report
    preexisting = {**judgments, "checks": {"check": {"classification": "preexisting",
                                                     "evidence": "Paired check attribution"}}}
    report = checks.report(state, results, preexisting)
    assert report.splitlines()[0] == "**no breakage found**"
    assert "| failed | preexisting |  | Paired check attribution |" in report
    skipped = {**result, "status": "skipped", "reason": "Toolchain unavailable | offline"}
    untested = {**judgments, "checks": {"check": {"classification": "inconclusive", "evidence": "No paired run"}}}
    report = checks.report(state, {"check": skipped}, untested)
    assert report.startswith("**incomplete**: Required check unit: skipped on head")
    assert r"| skipped | inconclusive | Toolchain unavailable \| offline | No paired run |" in report
    for status in ("skipped", "pending", "unavailable", "passed"):
        receipt = {**(skipped if status in ("skipped", "unavailable") else result), "status": status}
        report = checks.report(state, {"check": receipt}, preexisting)
        assert report.startswith("**incomplete**: Check unit: preexisting attribution needs a failed receipt")
        reason = r"Toolchain unavailable \| offline" if receipt["reason"] else ""
        assert f"| {status} |  | {reason} |  |" in report
        assert "Paired check attribution" not in report
    wrong = {**judgments, "checks": {"base": broken["checks"]["check"]}}
    for roles in (["comparison_base"], ["comparison_base", "head"]):
        base = {**result, "execution": {**result["execution"], "roles": roles}}
        report = checks.report(state, {"base": base, "check": {**result, "status": "passed"}}, wrong)
        assert report.startswith("**incomplete**: Check unit: introduced attribution needs a failed head-only receipt")
    assert checks.report(state, {"check": {**result, "status": "passed"}}, judgments).splitlines()[0] == "**no breakage found**"
    manual = {**judgments, "required_gaps": ["Cannot run the required install check for the consumer"]}
    report = checks.report(state, {"check": {**result, "status": "passed"}}, manual)
    assert report.startswith("**incomplete**: Cannot run the required install check")
    assert "Overall evidence: incomplete" in report
