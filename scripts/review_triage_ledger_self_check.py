"""Exercise durable triage rounds without launching reviewers."""

from pathlib import Path

import pytest

import review_triage_ledger as triage
from review_setup_self_check import source


@pytest.fixture
def workflow(source, tmp_path):
    evidence = tmp_path / "evidence.txt"
    evidence.write_text("initial supporting evidence")
    initial = triage.initialize(source, 3, {"target": "app.txt", "base": "HEAD", "exclusions": ["private folder/"]},
                                "review-triage-loop app.txt --max-rounds 3", [str(evidence)])
    path = Path(initial["ledger"])

    def apply(kind, **values):
        current = triage.operate(source, path)
        return triage.operate(source, path, current["revision"], {"type": kind, **values})

    return source, evidence, path, apply


def assessment(**changes):
    return {"issue": "fixture-issue", "summary": "A fixture issue", "location": "app.txt",
            "trigger": "on a fixture request", "consequence": "The fixture fails",
            "evidence": ["Source contract and caller agree"], "validity": "supported", "kind": "substantive defect",
            "reachability": "demonstrated", "risk": "Medium", "confidence": "High", "priority": "P1",
            "action": "Act", "known": True, "next_action": "Correct the caller",
            "material_update": False, "reason": "Tested with source evidence", **changes}


def responded(apply, number, candidates):
    state = apply("reserve")
    assert state["round"]["number"] == number
    apply("register", round=number, worker=f"observed-{number}")
    return apply("response", round=number, response="Exact response with retained whitespace\n\n", candidates=candidates)


def test_duplicate_rounds_are_quiet_and_second_quiet_round_wins_at_cap(workflow):
    root, _, path, apply = workflow
    for number in range(1, 4):
        response = responded(apply, number, ["candidate"])
        assignment = response["round"]["assignment"]
        base = triage.ledger.git(root, ["rev-parse", "HEAD"]).decode().strip()
        assert f"pinned comparison base {base}" in assignment
        assert 'explicit exclusions: ["private folder/"]' in assignment
        assert response["round"]["response"].endswith("\n\n")
        if number == 1:
            with pytest.raises(ValueError, match="Assess every"):
                apply("finish", round=number)
        else:
            assert "F001: A fixture issue" in response["round"]["assignment"]
        apply("assess", round=number, candidate=0, assessment=assessment())
        result = apply("finish", round=number)
        assert result["round"]["new"] == (["F001"] if number == 1 else [])
        assert result["round"]["total"] == 1 and result["round"]["streak"] == number - 1
        with pytest.raises(ValueError, match="report pending"):
            apply("reserve")
        final = apply("delivered", round=number)
    assert final["outcome"] == "quiet stop"
    assert "Known issues not fixed here" in final["report"]
    assert len(triage.replay(triage.read(path))["findings"]["fixture-issue"]["history"]) == 3
    with pytest.raises(ValueError, match="lower"):
        apply("cap", cap=2, invocation="--max-rounds 2")
    assert triage.operate(root, path)["outcome"] == "quiet stop"


def test_lost_response_and_failed_round_do_not_refund_capacity(workflow, monkeypatch):
    root, _, path, apply = workflow
    old_write = triage.write
    event = {"type": "reserve"}
    with monkeypatch.context() as patch:
        def lost_response(target, saved):
            old_write(target, saved)
            raise OSError("lost response")

        patch.setattr(triage, "write", lost_response)
        with pytest.raises(OSError, match="lost response"):
            triage.operate(root, path, 0, event)
    retained = triage.operate(root, path, 0, event)
    assert retained["revision"] == retained["round"]["number"] == 1
    with pytest.raises(ValueError, match="reserved"):
        apply("reserve")
    failed = apply("fail", round=1, reason="Launch cannot be recovered", response=None)
    assert failed["round"]["status"] == "incomplete" and failed["outcome"] == "report pending"
    apply("delivered", round=1)
    with pytest.raises(ValueError, match="blocked"):
        apply("reserve")
    apply("resume", invocation="--resume " + str(path))
    assert apply("reserve")["round"]["number"] == 2


def test_support_drift_requires_refresh_and_target_drift_blocks_new_discovery(workflow):
    root, evidence, path, apply = workflow
    responded(apply, 1, ["candidate"])
    apply("assess", round=1, candidate=0, assessment=assessment())
    apply("finish", round=1)
    apply("delivered", round=1)
    evidence.write_text("corrected supporting evidence")
    assert triage.operate(root, path)["support_changed"]
    with pytest.raises(ValueError, match="Supporting files changed"):
        apply("reserve")
    invalidated = apply("invalidate", paths=[str(evidence)], reason="Earlier caller evidence changed")
    assert invalidated["outcome"] == "revalidation needed"
    apply("reassess", assessment=assessment(action="None", known=False, material_update=True))
    assert "A fixture issue" not in triage.operate(root, path)["report"]
    (root / "app.txt").write_text("new target")
    assert triage.operate(root, path)["target_changed"]
    with pytest.raises(ValueError, match="Review target changed"):
        apply("reserve")


def test_material_update_does_not_inflate_unique_total(workflow):
    _, _, _, apply = workflow
    responded(apply, 1, ["candidate"])
    apply("assess", round=1, candidate=0, assessment=assessment())
    first = apply("finish", round=1)
    assert "Action: Act; validity: supported." in first["report"]
    apply("delivered", round=1)
    responded(apply, 2, ["new evidence on old issue"])
    apply("assess", round=2, candidate=0, assessment=assessment(
        action="Investigate", validity="unverified", material_update=True,
        reason="Caller evidence contradicts previous result"))
    current = apply("finish", round=2)
    assert current["round"]["new"] == []
    assert current["round"]["material"] == ["F001"]
    assert current["round"]["total"] == 1 and current["round"]["streak"] == 0
    assert "Action: Investigate; validity: unverified." in current["report"]
    assert "Action: Act; validity: supported." not in current["report"]


def test_report_explains_why_a_material_update_withdrew_a_finding(workflow):
    _, _, _, apply = workflow
    responded(apply, 1, ["candidate"])
    apply("assess", round=1, candidate=0, assessment=assessment())
    apply("finish", round=1)
    apply("delivered", round=1)
    responded(apply, 2, ["evidence refuting the candidate"])
    apply("assess", round=2, candidate=0, assessment=assessment(
        action="None", known=False, material_update=True, reason="The active caller cannot reach it"))
    current = apply("finish", round=2)
    assert current["round"]["material"] == ["F001"] and current["round"]["total"] == 1
    assert "F001 withdrawn (round 2): The active caller cannot reach it" in current["report"]


def test_init_opt_out_does_not_create_ledger(source, tmp_path, monkeypatch, capsys):
    storage = tmp_path / "private-storage"
    monkeypatch.chdir(source)
    monkeypatch.setattr(triage.plugin_config, "synchronize", lambda *args, **kwargs: {triage.FEATURE})
    assert triage.main(["init", "--storage", str(storage)]) == 0
    assert '"enabled": false' in capsys.readouterr().out
    assert not storage.exists()
