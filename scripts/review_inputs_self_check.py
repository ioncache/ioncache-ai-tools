"""Comparable inputs retain meaning, not another execution's lifecycle."""

from pathlib import Path

import pytest

import review_assignments
import review_inputs
import review_run
import review_setup
from review_setup_self_check import decisions_for, source, started


def frozen(source, tmp_path):
    result = started(source)
    manifest = review_setup.finish(result["setup_file"], decisions_for(result))
    bundle = tmp_path / "inputs.json"
    review_inputs.freeze(result["setup_file"], bundle)
    return result, manifest, bundle


def test_reuse_keeps_semantics_but_never_copies_workers_or_results(source, tmp_path):
    original, first, bundle = frozen(source, tmp_path)
    review_run.record(first["run_log"], {
        "id": "native-worker", "type": "register", "data": {
            "assignment": "correctness-initial", "worker": "prior-worker", "source": "Offline fixture"}})
    log_before = Path(first["run_log"]).read_bytes()
    second = review_inputs.reuse(bundle)
    before = bundle.read_bytes()
    review_inputs.freeze(second["setup_file"], bundle)
    assert bundle.read_bytes() == before
    assert second["plan_identity"] != first["plan_identity"]
    assert second["records"]["run_id"] != first["records"]["run_id"]
    assert Path(first["run_log"]).read_bytes() == log_before
    assert all(row["worker"] is None for row in review_run.load(second["run_log"])["assignments"].values())
    assert {row["result_file"] for row in second["launches"]}.isdisjoint(
        row["result_file"] for row in first["launches"])
    assert all(not Path(row["result_file"]).exists() for row in second["launches"])


@pytest.mark.parametrize("drift", ["source", "policy", "config", "disabled"])
def test_changed_inputs_reject_reuse_without_touching_original_run(source, tmp_path, monkeypatch, drift):
    original, manifest, bundle = frozen(source, tmp_path)
    before = Path(manifest["run_log"]).read_bytes()
    if drift == "source":
        (source / "app.txt").write_text("different\n")
    elif drift == "policy":
        resource = review_assignments.resource
        monkeypatch.setattr(review_assignments, "resource",
                            lambda *args, **kwargs: {**resource(*args, **kwargs), "content": "different"})
    else:
        configuration = review_setup.review_options.read_configuration
        monkeypatch.setattr(review_setup.review_options, "read_configuration",
                            lambda *args: {**configuration(*args),
                                           "setup_enabled" if drift == "disabled" else "timing_enabled": False})
    with pytest.raises(ValueError, match="changed|disabled"):
        review_inputs.reuse(bundle)
    assert Path(manifest["run_log"]).read_bytes() == before


def test_external_governing_source_drift_is_not_hidden_by_unchanged_git_snapshot(source, tmp_path):
    document = tmp_path / "requirements.txt"
    document.write_text("Preserve the original text.\n")
    result = started(source)
    decisions = decisions_for(result)
    decisions["project_sources"] = [{"category": "correctness", "path": str(document),
                                     "applicability": "All fixture text", "exceptions": []}]
    review_setup.finish(result["setup_file"], decisions)
    bundle = tmp_path / "inputs.json"
    review_inputs.freeze(result["setup_file"], bundle)
    document.write_text("Different requirements.\n")
    with pytest.raises(ValueError, match="governing sources changed"):
        review_inputs.reuse(bundle)


def test_reused_deletions_receive_new_private_material_paths(source, tmp_path):
    (source / "app.txt").unlink()
    original, first, bundle = frozen(source, tmp_path)
    second = review_inputs.reuse(bundle)
    old = review_setup.read(first["plan"])["request"]["files"]
    new = review_setup.read(second["plan"])["request"]["files"]
    assert set(old).isdisjoint(new)
    assert [Path(path).read_bytes() for path in old] == [Path(path).read_bytes() for path in new]


def test_legacy_filter_spellings_reuse_without_rewriting_frozen_inputs(source, tmp_path):
    (source / "extra.txt").write_text("extra\n")
    _, first, bundle = frozen(source, tmp_path)
    value = review_setup.read(bundle)
    value["scope"]["path_filters"] = ["extra.txt", "./app.txt", "app.txt"]
    value = review_assignments.seal({key: item for key, item in value.items() if key != "identity"})
    review_setup.save(bundle, value)
    before = bundle.read_bytes()
    original_log = Path(first["run_log"]).read_bytes()
    reused = review_inputs.reuse(bundle)
    review_inputs.freeze(reused["setup_file"], bundle)
    assert reused["input_bundle"] == value["identity"]
    assert bundle.read_bytes() == before
    assert Path(first["run_log"]).read_bytes() == original_log
    assert review_setup.read(reused["plan"])["request"]["files"] == ["app.txt", "extra.txt"]
    value["scope"]["path_filters"] = ["app.txt"]
    changed = review_assignments.seal({key: item for key, item in value.items() if key != "identity"})
    with pytest.raises(ValueError, match="Frozen source scope changed"):
        review_inputs.verify(changed)
    value["scope"]["path_filters"] = None
    changed = review_assignments.seal({key: item for key, item in value.items() if key != "identity"})
    with pytest.raises(ValueError, match="Frozen path filters need a list"):
        review_inputs.verify(changed)


def test_input_reference_cannot_claim_a_different_definition(source, tmp_path):
    _, first, bundle = frozen(source, tmp_path)
    second = review_inputs.reuse(bundle)
    private = Path(second["records"]["scratch_directory"])
    plan = review_setup.read(second["plan"])
    pointer = review_inputs.reference(private, plan)
    assert pointer["identity"] == review_setup.read(bundle)["identity"]
    wrong = {**pointer, "identity": "different"}
    review_setup.save(private / "input-bundle.json", wrong)
    with pytest.raises(ValueError, match="does not match"):
        review_inputs.reference(private, plan)
    review_setup.save(private / "input-bundle.json", pointer)
    assert review_inputs.reference(private, plan) == pointer


@pytest.mark.parametrize("field,value", [
    ("objective", "A different objective"),
    ("constraints", ["Do not execute checks"]),
    ("exclusions", {"security": "Outside this review"}),
    ("language_inventory", []),
])
def test_input_reference_rejects_another_definition_even_when_its_marker_agrees(
        source, tmp_path, field, value):
    _, manifest, bundle = frozen(source, tmp_path)
    private = Path(manifest["records"]["scratch_directory"])
    plan = review_setup.read(manifest["plan"])
    definition = review_setup.read(bundle)
    definition["decisions"][field] = value
    definition = review_assignments.seal({key: item for key, item in definition.items() if key != "identity"})
    review_setup.save(bundle, definition)
    review_setup.save(private / "input-bundle.json", {"path": str(bundle), "identity": definition["identity"]})
    with pytest.raises(ValueError, match="does not match"):
        review_inputs.reference(private, plan)
