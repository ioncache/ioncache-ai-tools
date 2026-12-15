import copy

import review_assignments as records


def enabled(request):
    value = request["review_options"]["configuration"].get("coverage_recovery_enabled", False)
    records.require(type(value) is bool, "coverage_recovery_enabled must be boolean")
    return value and records.partial_consolidation_enabled(request)


def replacement_enabled(request):
    value = request["review_options"]["configuration"].get("contaminated_category_recovery_enabled", False)
    records.require(type(value) is bool, "contaminated_category_recovery_enabled must be boolean")
    return value and enabled(request)


def is_replacement(value):
    return isinstance(value, dict) and value.get("kind") == "category-replacement"

def is_continuation(value):
    return isinstance(value, dict) and value.get("kind") == "same-reviewer"


def parent_completion(packet, result):
    value = result["coverage"].get("parent_completion", {})
    records.require(isinstance(value, dict) and value.keys() <= {
        "claim_sources", "boundary_traces", "boundary_coverage"}, "Invalid parent completion evidence")
    records.require(not value or is_continuation(packet.get("coverage_recovery")),
                    "Parent completion evidence belongs only to a same-reviewer continuation")
    records.claim_source_rows(value.get("claim_sources", []))
    records.boundary_trace_rows(value.get("boundary_traces", []))
    if "boundary_coverage" in value:
        records.text(value["boundary_coverage"], "Parent boundary coverage")
    return value


def completed_original(original, continuation):
    combined = copy.deepcopy(original["normalized_result"])
    coverage = combined["coverage"]
    result = continuation["normalized_result"]
    evidence = parent_completion(continuation["packet"], result)
    reads = {row["path"]: row for row in coverage.get("read_log", [])}
    reads.update({row["path"]: row for row in result["coverage"].get("read_log", [])})
    coverage["read_log"] = list(reads.values())
    claims = {row["key"]: row for row in coverage.get("claim_sources", [])}
    keys = {row["key"] for row in [*combined["candidates"], *coverage.get("rejected_hypotheses", [])]}
    for row in evidence.get("claim_sources", []):
        records.require(row["key"] in keys, "Parent completion names an unknown original claim")
        claims[row["key"]] = row
    coverage["claim_sources"] = list(claims.values())
    if "boundary_traces" in evidence:
        coverage["boundary_traces"] = [*coverage.get("boundary_traces", []), *evidence["boundary_traces"]]
    if "boundary_coverage" in evidence:
        coverage["boundary_coverage"] = evidence["boundary_coverage"]
    return combined


def confirmation(report, attempt):
    value = report.get("contamination_confirmed")
    records.require(isinstance(value, dict) and set(value) == {"sources", "evidence"} and
                    bool(records.strings(value["sources"], "Contamination sources")) and
                    bool(records.strings(value["evidence"], "Confirmed contamination evidence")),
                    "Replacement requires the adjudicator's source-grounded contamination confirmation")
    coverage = attempt["result"]["coverage"]
    records.require(report["coverage"] == "incomplete" and coverage["isolation"] == "contaminated" and
                    bool(coverage.get("context_conflicts")),
                    "Ambient instructions alone do not establish contamination")


def replacement_packet(plan, attempt, report, assignment, filename):
    import review_progress

    records.verify_plan(plan)
    records.checked_attempt(plan, attempt)
    records.require(attempt["packet"].get("contaminated_category_recovery_enabled") is True and
                    not attempt["packet"].get("coverage_recovery"),
                    "Targeted replacement is unavailable for this original frozen packet")
    records.checked_result(attempt, require_coverage=False)
    confirmation(report, attempt)
    records.require(review_progress.checked_assessment(report, attempt, require_coverage=False),
                    "Settle the original candidates before replacing contaminated coverage")
    records.require(attempt["round"] < plan["replacement_rounds"],
                    "Category replacement allowance exhausted; retain incomplete coverage")
    value = {"kind": "category-replacement", "attempt": attempt["id"],
             "packet_identity": attempt["packet"]["identity"],
             "result_identity": records.digest(attempt["result"]),
             "assessment_identity": records.digest(report), "gaps": []}
    return records.derive_packet(plan, attempt["packet"]["review_type"], assignment, filename,
                                 recovery=value)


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


def descriptor(plan, attempt, report, *, same_reviewer=False):
    import review_progress

    if plan.get("coverage_contract", 0) != 1 or attempt["packet"].get("coverage_recovery"):
        return None
    checked = records.check_report(plan, attempt)
    if not review_progress.checked_assessment(report, attempt, require_coverage=False):
        return None
    targets = gaps(report)
    if not targets or checked["normalized_result"]["coverage"]["isolation"] == "contaminated":
        return None
    if (same_reviewer and attempt["worker"] is None) or (not same_reviewer and not checked["structurally_complete"]):
        return None
    return {**({"kind": "same-reviewer"} if same_reviewer else {}),
            "attempt": attempt["id"], "packet_identity": attempt["packet"]["identity"],
            "result_identity": records.digest(attempt["result"]),
            "assessment_identity": records.digest(report), "gaps": copy.deepcopy(targets)}


def validate(value):
    fields = {"attempt", "packet_identity", "result_identity", "assessment_identity", "gaps"}
    records.require(isinstance(value, dict) and set(value) ==
                    fields | ({"kind"} if is_replacement(value) or is_continuation(value) else set()),
                    "Recovery must bind the original attempt, packet, result, assessment and named gaps")
    for field in ("attempt", "packet_identity", "result_identity", "assessment_identity"):
        records.text(value[field], "Coverage recovery " + field)
    if is_replacement(value):
        records.require(value["gaps"] == [], "A contaminated category requires full scope, not named gaps")
    else:
        records.require(bool(gaps({"coverage": "incomplete", "coverage_gaps": value["gaps"]})),
                        "Recovery needs bounded missing source work")


def packet(plan, attempt, report, assignment, filename, *, same_reviewer=False):
    value = descriptor(plan, attempt, report, same_reviewer=same_reviewer)
    records.require(value is not None, "No bounded coverage recovery is available; retain the explicit gap")
    return records.derive_packet(plan, attempt["packet"]["review_type"], assignment, filename, [],
                                 recovery=value)


def check_attempt(attempt, indexed):
    value = attempt["packet"]["coverage_recovery"]
    validate(value)
    parent = indexed.get(value["attempt"])
    records.require(parent is not None and not parent["packet"].get("coverage_recovery"),
                    "Recovery must follow an original attempt; recovery cannot recurse")
    replacement = is_replacement(value)
    records.require(parent["result_error"] is None and parent["normalized_result"] is not None,
                    "Recovery cannot replace invalid original discovery")
    if replacement:
        records.require(parent["normalized_result"]["coverage"]["isolation"] == "contaminated" and
                        parent["packet"].get("contaminated_category_recovery_enabled") is True,
                        "Targeted replacement requires the original contaminated category")
        records.require(not any(is_replacement(row["packet"].get("coverage_recovery", {})) and
                                row["packet"]["review_type"] == attempt["packet"]["review_type"]
                                for row in indexed.values()),
                        "Only one contaminated-category replacement is allowed per category and phase")
    else:
        records.require((parent["normalized_result"]["outcome"] == "complete" or is_continuation(value)) and
                        parent["normalized_result"]["coverage"]["isolation"] != "contaminated",
                        "Recovery cannot replace incomplete or invalid original discovery")
        if is_continuation(value):
            unobserved_failure = (attempt["worker"] is None and attempt["result"] is None and
                                  attempt["observation"].get("terminal_status") in ("failed", "cancelled"))
            records.require(unobserved_failure or
                            attempt["worker"] is not None and attempt["worker"] == parent["worker"],
                            "Coverage continuation must use the original reviewer session")
    records.require(parent["packet"]["review_type"] == attempt["packet"]["review_type"] and
                    parent["packet"]["identity"] == value["packet_identity"] and
                    records.digest(parent["result"]) == value["result_identity"] and
                    parent["round"] + int(replacement) == attempt["round"],
                    "Recovery changed its original category, packet, result or round")
    records.require(not any(row["id"] != attempt["id"] and
                            row["packet"].get("coverage_recovery", {}).get("attempt") == value["attempt"]
                            for row in indexed.values()),
                    "Only one bounded recovery is allowed per original attempt")


def resolved(indexed, reports, errors, shortfalls):
    import review_progress

    assessed = {row["attempt"]: row for row in reports}
    resolutions = []
    for key, attempt in indexed.items():
        recovery = attempt["packet"].get("coverage_recovery")
        if not recovery:
            continue
        parent = assessed.get(recovery["attempt"])
        replacement = is_replacement(recovery)
        if parent is None or records.digest(parent) != recovery["assessment_identity"] or (
                not replacement and parent.get("coverage_gaps") != recovery["gaps"]):
            errors.append(f"{key}: coverage recovery does not match the retained original assessment")
            continue
        if replacement:
            try:
                confirmation(parent, indexed[recovery["attempt"]])
            except (KeyError, TypeError, ValueError) as error:
                errors.append(f"{key}: {error}")
                continue
        report = assessed.get(key)
        if report is None or report["coverage"] != "complete" or attempt["result_error"]:
            continue
        if not review_progress.checked_assessment(report, attempt):
            continue
        if attempt["observation"].get("terminal_status", "completed") != "completed":
            continue
        result = attempt["normalized_result"]
        if result is None or result["outcome"] != "complete":
            continue
        if result["coverage"]["isolation"] == "contaminated":
            continue
        if is_continuation(recovery):
            original = indexed[recovery["attempt"]]
            try:
                combined = completed_original(original, attempt)
                records.checked_reads(original["packet"], combined, complete=True)
            except (KeyError, TypeError, ValueError) as error:
                # Insufficient completion evidence is a coverage gap, not a record defect: leave the original
                # incomplete so its settled findings still merge with the gap visible.
                shortfalls.setdefault(recovery["attempt"], []).append(
                    f"Continuation {key} did not complete original coverage: {error}")
                continue
        resolutions.append({"attempt": recovery["attempt"], "recovery": key,
                            **({"kind": "category-replacement"} if replacement else {}),
                            "assessment_identity": records.digest(report)})
    return resolutions


def replaced_attempts(indexed):
    return {row["packet"]["coverage_recovery"]["attempt"] for row in indexed.values()
            if is_replacement(row["packet"].get("coverage_recovery", {}))}
