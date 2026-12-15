"""Project recorded findings into a report when no merge produced a consolidated one.

A review that recorded findings must always report them. When the merge cannot run or its output
cannot be used, this projects the retained category reports and report assessments directly,
labelled unmerged. It never judges, deduplicates or drops a finding, and a failed projection
reports its own failure and the retained records instead of reporting no findings.
"""

import review_assignments as records
import review_assembly
import review_setup

SEVERITY = {"High": 0, "Medium": 1, "Low": 2}


def lines(value):
    if isinstance(value, str):
        return [value] if value.strip() else []
    return [item for item in value if isinstance(item, str) and item.strip()] if isinstance(value, list) else []


def place(value):
    try:
        return review_assembly.location(value)
    except (ValueError, KeyError, TypeError):
        return str(value)


def entry(category, attempt, candidate, assessment, *, active=True, kind=None):
    row = {**candidate, **(assessment or {})}
    return {
        "category": category, "attempt": attempt, "key": str(candidate.get("key")),
        "active": active, "kind": kind,
        "title": str(row.get("title") or row.get("summary") or candidate.get("key")),
        "summary": str(row.get("summary") or row.get("title") or "Not recorded"),
        "severity": row.get("severity") if row.get("severity") in SEVERITY else "Not recorded",
        "confidence": row.get("confidence") if isinstance(row.get("confidence"), str) else "Not recorded",
        "locations": [place(item) for item in row.get("locations") or []],
        "evidence": lines(row.get("evidence")),
        "next_step": row.get("next_step") if isinstance(row.get("next_step"), str) else None,
        "assessment": row["validation"] if assessment and row.get("validation") in (
            "valid", "invalid", "uncertain") else "not assessed",
        "dismissed": bool(assessment) and (row.get("validation") == "invalid" or row.get("material") is False or
                                           bool(row.get("duplicate_of"))),
    }


def collect(handoff, adjudication):
    reports = {}
    for report in adjudication.get("reports", []):
        if isinstance(report, dict) and isinstance(report.get("attempt"), str):
            reports[report["attempt"]] = {row.get("key"): row for row in report.get("assessments", [])
                                          if isinstance(row, dict)}
    categories = {key: category for category, keys in handoff["active"].items() for key in keys}
    rows = []
    for attempt in handoff["attempts"]:
        result = attempt.get("result") if isinstance(attempt, dict) else None
        if not isinstance(result, dict):
            continue
        key, packet = attempt.get("id"), attempt.get("packet") or {}
        active = key in categories
        category = categories.get(key) or packet.get("review_type") or result.get("review_type") or "unknown"
        recovery = packet.get("coverage_recovery")
        kind = (recovery.get("kind") or "supplement") if isinstance(recovery, dict) else None
        assessed = reports.get(key, {})
        for candidate in result.get("candidates") or []:
            if isinstance(candidate, dict):
                rows.append(entry(category, key, candidate, assessed.get(candidate.get("key")),
                                  active=active, kind=kind))
    return rows


def project(handback):
    """Return the unmerged findings for a handback without an assembled merge, or the reason none could be read."""
    reasons = []
    if isinstance(handback, dict):
        progress = handback.get("progress")
        reasons = [str(item) for item in (progress.get("errors", []) if isinstance(progress, dict) else [])]
        reasons += [str(item.get("error")) for item in handback.get("actions", [])
                    if isinstance(item, dict) and item.get("error")]
    try:
        handoff, adjudication = (review_setup.read(handback[name]) for name in ("handoff", "adjudication"))
        findings = collect(handoff, adjudication)
    except Exception as error:  # A failed projection must report itself, never report no findings.
        retained = [str(handback[name]) for name in ("handoff", "adjudication")
                    if isinstance(handback, dict) and isinstance(handback.get(name), str)]
        return {"findings": [], "reasons": reasons, "retained": retained,
                "unavailable": f"{type(error).__name__}: {error}"}
    return {"findings": findings, "reasons": reasons, "retained": [], "unavailable": None}


def render(value):
    shown = [row for row in value["findings"] if not row["dismissed"]]
    shown.sort(key=lambda row: (SEVERITY.get(row["severity"], 3), row["category"], row["key"]))
    dismissed = len(value["findings"]) - len(shown)
    out = []
    if value["unavailable"]:
        out += ["Recorded findings could not be projected into this report "
                f"({value['unavailable']}). They are retained, unmerged and unjudged, in: "
                + ", ".join(value["retained"] or ["the run's retained records"]) + ".", ""]
    elif not shown:
        out.append("No consolidated findings are available, and no unmerged candidate findings were "
                   "recorded. Retained work is incomplete, not a clean review.")
        if dismissed:
            out.append(f"Candidates assessed as invalid, duplicate or not material: {dismissed}.")
    else:
        out += ["No consolidated findings are available because the final merge did not complete. The findings "
                "below were recorded by the category reviewers and are shown unmerged: they are not "
                "deduplicated or prioritized across categories. Retained work is incomplete, not a clean review.", ""]
    if value["reasons"]:
        out += ["Why the merge did not complete:"] + ["- " + item for item in value["reasons"]] + [""]
    announced = False
    for row in sorted(shown, key=lambda row: not row["active"]):
        if not row["active"] and not announced:
            announced = True
            out += ["Candidates from attempts that are not counted as accepted coverage (a rejected, failed "
                    "or superseded attempt). They were recorded but not accepted into the review's coverage.", ""]
        out += [f"### [{row['category']}] {row['title']}", "",
                f"- Key: {row['attempt']}:{row['key']}"
                + ("" if row["active"] else f" ({row['kind'] or 'attempt'}, not counted as accepted coverage)"),
                f"- Assessment: {row['assessment']}; severity {row['severity']}; confidence {row['confidence']}",
                "- Locations: " + (", ".join(row["locations"]) or "not recorded"),
                f"- Problem: {row['summary']}"]
        if row["evidence"]:
            out.append("- Evidence: " + "; ".join(row["evidence"]))
        if row["next_step"]:
            out.append(f"- Fix: {row['next_step']}")
        out.append("")
    if shown and dismissed:
        out.append(f"Candidates assessed as invalid, duplicate or not material: {dismissed}.")
    return "\n".join(out).rstrip()
