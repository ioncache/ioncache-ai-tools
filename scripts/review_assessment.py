"""Expand explicit report judgments without asking a model to copy candidate data."""

import copy

import review_assignments as records


JUDGMENTS = frozenset(("validation", "severity", "priority_level", "report_action", "material",
                       "disposition", "confidence", "reachability", "priority", "reason",
                       "reason_code", "evidence", "basis", "introduced", "sensitive"))
REASONS = ("supported", "premise-refuted", "unreachable", "pre-existing", "out-of-scope",
           "not-material", "insufficient-evidence", "duplicate", "other")
CORRECTIONS = frozenset(("title", "summary", "locations", "next_step", "done_when", "public",
                         "uncertainty", "extra_evidence", "material_reason"))


def expand(attempt, draft):
    from review_assembly import checked_fields

    records.require("assessments" not in draft and isinstance(draft.get("decisions"), list),
                    "This packet requires decisions, not copied assessments")
    candidates = {row["key"]: row for row in attempt["result"]["candidates"]}
    decisions = {}
    for row in draft["decisions"]:
        records.require(isinstance(row, dict) and {"key", "judgment"} <= row.keys() <=
                        {"key", "judgment", "changes"}, "Decision needs key, judgment and optional changes")
        key = records.text(row["key"], "Original candidate key")
        records.require(key in candidates and key not in decisions, "Unknown or repeated candidate decision")
        judgment, changes = row["judgment"], row.get("changes", {})
        records.require(isinstance(judgment, dict) and judgment.keys() == JUDGMENTS,
                        "Supply every explicit judgment field; omitted judgments are not inherited")
        records.require(judgment["reason_code"] in REASONS, "Use a documented reason code and retain prose")
        records.require(isinstance(changes, dict) and changes.keys() <= CORRECTIONS,
                        "Corrections may alter presentation, not identities, provenance or judgments")
        assessment = {**copy.deepcopy(candidates[key]), **copy.deepcopy(changes), **copy.deepcopy(judgment)}
        checked_fields(assessment, complete=False, posting=None)
        if judgment["material"] or judgment["report_action"] != "None":
            records.require(candidates[key].get("public") is None or "public" in changes,
                            "Independently confirm public presentation or explicitly clear it")
        decisions[key] = assessment
    records.require(decisions.keys() == candidates.keys(), "Assessment omits or adds candidate keys")
    return {**copy.deepcopy(draft), "assessments": [decisions[key] for key in sorted(decisions)]}
