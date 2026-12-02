import copy

import review_assignments as records


def enabled(request):
    value = request["review_options"]["configuration"].get("coverage_recovery_enabled", False)
    records.require(type(value) is bool, "coverage_recovery_enabled must be boolean")
    return value and records.partial_consolidation_enabled(request)


def gaps(report):
    values = report.get("coverage_gaps", [])
    records.require(isinstance(values, list), "Coverage gaps must be a list")
    identifiers = []
    for row in values:
        records.require(isinstance(row, dict) and set(row) == {"id", "description", "files"},
                        "A coverage gap needs id, description and files")
        identifiers.append(records.text(row["id"], "Gap identity"))
        records.text(row["description"], "Missing bounded source work")
        records.require(bool(records.strings(row["files"], "Gap source files")),
                        "Actionable coverage gaps need actual source paths")
    records.strings(identifiers, "Coverage gap identities")
    records.require(not values or report["coverage"] == "incomplete",
                    "Complete assessed coverage cannot retain open gaps")
    return values


def descriptor(plan, attempt, report):
    import review_progress

    if plan.get("coverage_contract", 0) != 1 or attempt["packet"].get("coverage_recovery"):
        return None
    checked = records.check_report(plan, attempt)
    if not review_progress.checked_assessment(report, attempt, require_coverage=False):
        return None
    targets = gaps(report)
    if not targets or not checked["structurally_complete"]:
        return None
    return {"attempt": attempt["id"], "packet_identity": attempt["packet"]["identity"],
            "result_identity": records.digest(attempt["result"]),
            "assessment_identity": records.digest(report), "gaps": copy.deepcopy(targets)}


def validate(value):
    records.require(isinstance(value, dict) and set(value) ==
                    {"attempt", "packet_identity", "result_identity", "assessment_identity", "gaps"},
                    "Recovery must bind the original attempt, packet, result, assessment and named gaps")
    for field in ("attempt", "packet_identity", "result_identity", "assessment_identity"):
        records.text(value[field], "Coverage recovery " + field)
    records.require(bool(gaps({"coverage": "incomplete", "coverage_gaps": value["gaps"]})),
                    "Recovery needs bounded missing source work")


def packet(plan, attempt, report, assignment, filename):
    value = descriptor(plan, attempt, report)
    records.require(value is not None, "No bounded coverage recovery is available; retain the explicit gap")
    return records.derive_packet(plan, attempt["packet"]["review_type"], assignment, filename, [],
                                 recovery=value)


def check_attempt(attempt, indexed):
    value = attempt["packet"]["coverage_recovery"]
    validate(value)
    parent = indexed.get(value["attempt"])
    records.require(parent is not None and not parent["packet"].get("coverage_recovery"),
                    "Recovery must follow an original attempt; recovery cannot recurse")
    records.require(parent["result_error"] is None and parent["normalized_result"] is not None and
                    parent["normalized_result"]["outcome"] == "complete" and
                    parent["normalized_result"]["coverage"]["isolation"] != "contaminated",
                    "Recovery cannot replace incomplete or invalid original discovery")
    records.require(parent["packet"]["review_type"] == attempt["packet"]["review_type"] and
                    parent["packet"]["identity"] == value["packet_identity"] and
                    records.digest(parent["result"]) == value["result_identity"] and
                    parent["round"] == attempt["round"],
                    "Recovery changed its original category, packet, result or round")
    records.require(not any(row["id"] != attempt["id"] and
                            row["packet"].get("coverage_recovery", {}).get("attempt") == value["attempt"]
                            for row in indexed.values()),
                    "Only one bounded coverage supplement is allowed per original attempt")


def resolved(indexed, reports, errors):
    assessed = {row["attempt"]: row for row in reports}
    resolutions = []
    for key, attempt in indexed.items():
        recovery = attempt["packet"].get("coverage_recovery")
        if not recovery:
            continue
        parent = assessed.get(recovery["attempt"])
        if parent is None or records.digest(parent) != recovery["assessment_identity"] or (
                parent.get("coverage_gaps") != recovery["gaps"]):
            errors.append(f"{key}: coverage recovery does not match the retained original assessment")
            continue
        report = assessed.get(key)
        if report is None or report["coverage"] != "complete" or attempt["result_error"]:
            continue
        if attempt["observation"].get("terminal_status", "completed") != "completed":
            continue
        result = attempt["normalized_result"]
        if result is None or result["outcome"] != "complete":
            continue
        if result["coverage"]["isolation"] == "contaminated":
            continue
        resolutions.append({"attempt": recovery["attempt"], "recovery": key,
                            "assessment_identity": records.digest(report)})
    return resolutions
