"""Exercise template discovery and scoped edits without GitHub mutations."""

import copy
import json

import pytest

import pr_description as descriptions
import review_ledger as ledger
from review_setup_self_check import source


URL = "https://github.com/example/project/pull/3"
BODY = ("# Overview\n\nOriginal overview.\n\n"
        "## Checklist\n\n- [ ] Preserve this task\n\n"
        "## Known issues not fixed here\n\nExisting issue.\n\n"
        "## Audit\n\n<!-- ioncache-audit:start -->\nAudit link\n<!-- ioncache-audit:end -->\n")


def snapshot(body=BODY, title="Original title", revisions=()):
    nodes = [{"id": f"edit-{number}", "editedAt": f"timestamp-{number}", "deletedAt": None}
             for number in reversed(revisions)]
    return {"id": "PR-native-id", "number": 3, "title": title, "body": body, "url": URL,
            "lastEditedAt": nodes[0]["editedAt"] if nodes else None, "viewerCanUpdate": True,
            "userContentEdits": {"totalCount": len(nodes), "nodes": nodes}}


def test_template_discovery_requires_selection_and_ignores_untracked_templates(source, monkeypatch, capsys):
    monkeypatch.chdir(source)
    assert descriptions.main(["scaffold"]) == 0
    fallback = json.loads(capsys.readouterr().out)
    assert fallback["template"] is None and fallback["body"] == descriptions.FALLBACK
    names = ("docs/pull_request_template.md", ".github/PULL_REQUEST_TEMPLATE/maintenance.md")
    for name in names:
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("# Changed scope (optional)\n")
    (source / "pull_request_template.md").write_text("# Untracked\n")
    ledger.git(source, ["add", "--", *names])
    ledger.git(source, ["commit", "-m", "fixture templates"])
    assert descriptions.main(["scaffold"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["selection_required"] and result["candidates"] == sorted(names)
    assert descriptions.main(["scaffold", "--ref", result["commit"], "--template", names[0]]) == 0
    selected = json.loads(capsys.readouterr().out)
    assert selected["template"] == names[0] and selected["body"] == "# Changed scope\n"


@pytest.mark.parametrize("block", [
    "- [ ] Confirm deployment (optional)",
    " > Quoted deployment note (optional)",
    "    python deploy.py (optional)",
    " \tpython deploy.py (optional)",
])
def test_thematic_break_after_nonparagraph_does_not_create_a_template_section(block):
    template = f"## Details\n\n{block}\n---\n\nOther section\n------------\n"
    result = descriptions.scaffold(template, {}, {})
    assert result["body"] == template
    assert result["sections"] == [{"id": "1", "heading": "Details"}, {"id": "2", "heading": "Other section"}]
    filled = descriptions.scaffold(template, {"2": "Actual section text."}, {})
    assert filled["body"] == template + "\nActual section text.\n\n"


def test_scaffold_preserves_checklist_and_fenced_examples():
    template = ("# Overview (optional)\n<!-- Author instruction -->\n\n"
                "~~~markdown\n# Not a section\n- [ ] Template example\n~~~\n\n"
                "Checklist\n---------\n- [ ] Keep the exact task text\n")
    result = descriptions.scaffold(template, {"1": "Proposed description."},
                                   {"Keep the exact task text": "Confirmed in fixture"})
    assert [row["id"] for row in result["sections"]] == ["1", "2"]
    assert "Author instruction" not in result["body"]
    assert "~~~markdown\n# Not a section\n- [ ] Template example\n~~~" in result["body"]
    assert "Checklist\n---------\n- [x] Keep the exact task text" in result["body"]
    assert result["body"].startswith("# Overview\n\nProposed description.")
    with pytest.raises(ValueError, match="existing task"):
        descriptions.scaffold(template, {}, {"Template example": "Fenced text is not a task"})


@pytest.mark.parametrize("indent", ["", "    ", "\t"])
def test_multiline_setext_heading_is_one_section_and_prevents_cross_section_edits(indent):
    heading = f"Launch plan\n{indent}and rollback\n---\n"
    result = descriptions.scaffold(heading, {"1": "Deploy carefully."}, {})
    assert result["sections"] == [{"id": "1", "heading": "Launch plan and rollback"}]
    assert result["body"] == heading + "\nDeploy carefully.\n\n"
    initial = "## Overview\n\nExact sentence.\n"
    live = "## Overview\n\n" + heading + "\nExact sentence.\n"
    with pytest.raises(ValueError, match="region moved to a different section"):
        descriptions.edit_body(initial, live, [{"before": "Exact sentence.", "after": "Replacement."}])
    stable = heading + "\nExact sentence.\n"
    assert descriptions.edit_body(stable, stable + "\n## Notes\n", [
        {"before": "Exact sentence.", "after": "Replacement."},
    ]) == heading + "\nReplacement.\n\n## Notes\n"


def test_preview_and_apply_preserve_unrelated_edits_and_reconcile_lost_response(monkeypatch):
    initial = snapshot(revisions=(1,))
    changed_elsewhere = BODY + "\n## Reviewer notes\n\nHuman wording.\n"
    live = snapshot(changed_elsewhere, title="Human title change", revisions=(1, 2))
    edits = [{"before": "Original overview.", "after": "Revised overview."}]
    expected = changed_elsewhere.replace("Original overview.", "Revised overview.")
    monkeypatch.setattr(descriptions, "observe", lambda url: live)
    preview = descriptions.apply(URL, initial, edits, None)
    assert preview["patch"] == {"body": expected} and not preview["applied"]
    calls = []

    def lost_response(url, patch):
        calls.append((url, patch))
        raise OSError("fixture loses successful response")

    monkeypatch.setattr(descriptions, "mutation", lost_response)
    results = iter([live, snapshot(expected, title=live["title"], revisions=(1, 2, 3))])
    monkeypatch.setattr(descriptions, "observe", lambda url: next(results))
    result = descriptions.apply(URL, initial, edits, None, execute=True)
    assert result["applied"] and result["reconciled"]
    assert calls == [(URL, {"body": expected})]


@pytest.mark.parametrize("definition", [
    '[docs]: https://example.com\n',
    '[docs]: <https://example.com> "Title"\r\n',
    '[docs]:\n  https://example.com\n  "Title"\n',
    '[first]: /docs(a)\n[second\n label]: /release "Multi\nline title"\n',
])
def test_reference_definition_does_not_hide_managed_heading(definition):
    managed = "Known Issues Not Fixed Here\n---\n\nExisting issue.\n"
    body = "## Overview\n\nOriginal overview.\n\n" + definition + managed
    with pytest.raises(ValueError, match="managed"):
        descriptions.edit_body(body, body, [{"before": "Existing issue.", "after": "Replacement."}])
    assert descriptions.edit_body(body, body, [{"before": "Original overview.", "after": "Updated."}]) == (
        body.replace("Original overview.", "Updated."))


@pytest.mark.parametrize("prefix", ["[Draft]", "[docs]: not a definition", "[docs]: /docs)", "[ ]: /docs"])
def test_reference_like_prose_remains_part_of_the_heading(prefix):
    heading = f"{prefix}\nKnown Issues Not Fixed Here\n---\n"
    result = descriptions.scaffold(heading, {"1": "New prose."}, {})
    assert result["sections"] == [{"id": "1", "heading": f"{prefix} Known Issues Not Fixed Here"}]
    assert result["body"] == heading + "\nNew prose.\n\n"


@pytest.mark.parametrize("newline,indent", [("\n", "    "), ("\r\n", "\t")])
def test_scaffold_removes_optional_only_continuation_without_breaking_heading(newline, indent):
    heading = newline.join(("[docs]: /docs", "Launch plan", indent + "(optional)", "---", ""))
    later = newline.join(("", "## Checklist (optional)", "- [ ] Verify launch", ""))
    result = descriptions.scaffold(heading + later, {"1": "Deploy carefully.", "2": "Confirm readiness."},
                                   {"Verify launch": "Confirmed in fixture"})
    assert result["body"] == newline.join(("[docs]: /docs", "Launch plan", "---", "", "Deploy carefully.",
                                           "", "## Checklist", "", "Confirm readiness.", "", "- [x] Verify launch", ""))
    assert descriptions.scaffold(result["body"], {}, {})["sections"] == [
        {"id": "1", "heading": "Launch plan"}, {"id": "2", "heading": "Checklist"}]


@pytest.mark.parametrize("heading", ["(optional)\n---\n", "# (optional) ##\n"])
def test_optional_marker_as_entire_heading_is_retained(heading):
    assert descriptions.scaffold(heading, {"1": "New prose."}, {})["body"] == heading + "\nNew prose.\n\n"


def test_conflicts_and_managed_sections_do_not_write(monkeypatch):
    monkeypatch.setattr(descriptions, "mutation", lambda *args: pytest.fail("Unexpected mutation"))
    initial = snapshot(revisions=(1,))
    cases = [
        (snapshot(BODY.replace("Original overview.", "Human overview."), revisions=(1, 2)),
         "Original overview.", None, "region changed"),
        (snapshot(BODY.replace("Original overview.", "Human overview.") +
                  "\n## Reviewer notes\n\nOriginal overview.\n", revisions=(1, 2)),
         "Original overview.", None, "region moved to a different section"),
        (snapshot(title="Human title", revisions=(1,)), "Original overview.", "New title", "title changed"),
        (initial, "Existing issue.", None, "managed"),
        (initial, "Audit link", None, "managed"),
        (initial, "Preserve this task", None, "checklist"),
    ]
    for current, region, title, error in cases:
        monkeypatch.setattr(descriptions, "observe", lambda url: current)
        with pytest.raises(ValueError, match=error):
            descriptions.apply(URL, initial, [{"before": region, "after": "Replacement"}], title, execute=True)
    unavailable = copy.deepcopy(initial)
    unavailable["userContentEdits"]["nodes"] = []
    monkeypatch.setattr(descriptions, "observe", lambda url: unavailable)
    with pytest.raises(ValueError, match="history is incomplete"):
        descriptions.apply(URL, initial, [], "New title", execute=True)


def test_readback_mismatch_reports_uncertainty_without_retry(monkeypatch):
    initial = snapshot()
    calls = []
    monkeypatch.setattr(descriptions, "observe", lambda url: initial)
    monkeypatch.setattr(descriptions, "mutation", lambda url, value: calls.append(value))
    with pytest.raises(ValueError, match="Read-back differs"):
        descriptions.apply(URL, initial, [], "New title", execute=True)
    assert calls == [{"title": "New title"}]
