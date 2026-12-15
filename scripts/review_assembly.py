#!/usr/bin/env python3
"""Assemble existing assessments using explicit, identity-bound judge decisions."""

import argparse
import copy
import json
from pathlib import Path
import sys

import review_assignments as records
import review_findings
import review_progress
import review_reporting


CHANGE_FIELDS = set("""key validation disposition severity reachability confidence priority
report_action reason evidence material title summary next_step basis priority_level introduced
done_when locations sensitive public anchor suggestion prior_thread effort fix_steps uncertainty
material_reason reason_code""".split())
JUDGMENT_FIELDS = {"validation", "disposition", "severity", "priority_level", "report_action", "material",
                   "reason_code"}


def reference(value):
    records.require(isinstance(value, dict) and set(value) == {"attempt", "key"},
                    "Record reference needs exactly attempt and key")
    return tuple(records.text(value[name], name) for name in ("attempt", "key"))


def supplemental_records(plan, handoff, reports, supplemental):
    records.require(isinstance(supplemental, list), "Supplemental validations must be a list")
    workers = {item["worker"] for item in handoff["attempts"] + reports if item["worker"] is not None}
    declared = {item["worker"] for item in handoff["other_workers"] if item["role"] == "validator"}
    for item in supplemental:
        records.require(isinstance(item, dict) and set(item) == {"attempt", "assessment"},
                        "Supplemental validation needs its original attempt and assessment")
        attempt, assessment = item["attempt"], item["assessment"]
        records.require(isinstance(attempt, dict) and isinstance(assessment, dict),
                        "Supplemental attempt and assessment must be objects")
        records.require(records.check_report(plan, attempt)["structurally_complete"],
                        "Supplemental category validation is incomplete")
        worker = attempt["worker"]
        records.require(worker is None or worker in declared and worker not in workers,
                        "Supplemental finding needs a separately observed category validator")
        records.require(assessment.get("worker") == worker and assessment.get("attempt") == attempt["id"],
                        "Supplemental assessment must belong to its category validator")
        records.require(review_progress.checked_assessment(assessment, attempt),
                        "Supplemental finding still needs independent validation")
        if worker is not None:
            workers.add(worker)
    return supplemental


def prepare(plan, handoff, reports, *, posting=None, supplemental=None):
    records.verify_plan(plan)
    records.require(records.assembly_enabled(plan["request"]),
                    "Report assembly is not enabled for this frozen phase; use its original merge contract")
    partial = records.partial_consolidation_enabled(plan["request"])
    coverage = None
    if partial:
        status = review_progress.progress(plan, handoff, {"reports": reports, "merge": None})
        records.require(status["merge_ready"], "Collect settled independent report assessments before assembly")
        originals = {item["id"]: item["result"] for item in handoff["attempts"]}
        coverage = {
            "complete": status["coverage_complete"],
            "incomplete_attempts": status["incomplete_attempts"],
            "gaps": [{"attempt": item["attempt"], "evidence": copy.deepcopy([
                *item["evidence"], *originals[item["attempt"]].get("limitations", []),
                *status.get("coverage_shortfalls", {}).get(item["attempt"], [])])}
                     for item in sorted(reports, key=lambda item: item["attempt"])
                     if item["attempt"] in status["incomplete_attempts"]],
            **({"resolutions": status["coverage_resolutions"]} if "coverage_resolutions" in status else {}),
        }
    supplemental = supplemental_records(plan, handoff, reports, [] if supplemental is None else supplemental)
    attempts = {item["id"]: item for item in handoff["attempts"]}
    selected = list(reports)
    for item in supplemental:
        attempt = item["attempt"]
        records.require(attempt["id"] not in attempts, "Supplemental attempt identity is already in use")
        attempts[attempt["id"]] = attempt
        selected.append(item["assessment"])
    rows, seen, workers = [], set(), set()
    for report in selected:
        attempt = attempts.get(report.get("attempt"))
        records.require(attempt is not None, "Assessment references an unknown attempt")
        records.require(review_progress.checked_assessment(report, attempt, require_coverage=not partial),
                        "Report assessment is unfinished")
        for worker in (report["worker"], attempt["worker"]):
            if worker is not None:
                workers.add(worker)
        for assessment in report["assessments"]:
            ref = {"attempt": attempt["id"], "key": assessment["key"]}
            key = reference(ref)
            records.require(key not in seen, "Duplicate assessment reference")
            seen.add(key)
            rows.append({"ref": ref, "assessment": copy.deepcopy(assessment)})
    rows.sort(key=lambda row: reference(row["ref"]))
    records.require(posting is None or isinstance(posting, dict), "Posting context must be an object or null")
    return records.seal({
        "schema": 1, "plan_identity": plan["identity"], "snapshot": plan["request"]["snapshot"],
        "phase_id": plan["phase_id"], "root": plan["request"]["root"], "base": plan["request"]["base"],
        "report_identities": sorted(records.digest(item) for item in reports),
        "supplemental_identities": sorted(records.digest(item) for item in supplemental),
        "workers": sorted(workers), "records": rows, "posting": copy.deepcopy(posting),
        **({"coverage": coverage} if coverage is not None else {}),
    })


def decisions_for(manifest, judgment):
    records.verify_identity(manifest)
    records.require(isinstance(judgment, dict) and set(judgment) ==
                    {"schema", "input_identity", "worker", "outcome", "summary", "evidence", "decisions"},
                    "Judge output needs schema, input_identity, worker, outcome, summary, evidence and decisions")
    records.require(type(judgment["schema"]) is int and judgment["schema"] == 1 and
                    judgment["input_identity"] == manifest["identity"],
                    "Judge decisions target different inputs; retain evidence and reassess the changed records")
    worker = judgment["worker"]
    records.require(worker is None or isinstance(worker, str) and worker.strip() and
                    worker not in manifest["workers"], "Final judge must have a separate observed context")
    records.require(judgment["outcome"] in ("complete", "incomplete"), "Invalid judgment outcome")
    records.text(judgment["summary"], "Judgment summary")
    records.require(bool(records.strings(judgment["evidence"], "Judgment evidence")), "Missing judgment evidence")
    records.require(isinstance(judgment["decisions"], list), "Decisions must be a list")
    source = {reference(row["ref"]): row["assessment"] for row in manifest["records"]}
    decisions = {}
    for item in judgment["decisions"]:
        records.require(isinstance(item, dict) and {"record", "reason"} <= item.keys() <=
                        {"record", "reason", "changes", "duplicate_of", "related"},
                        "Decision needs record and reason, with only explicit changes or relationships")
        key = reference(item["record"])
        records.require(key in source and key not in decisions, "Unknown or repeated decision record")
        records.text(item["reason"], "Decision reason")
        changes = item.get("changes", {})
        records.require(isinstance(changes, dict) and changes.keys() <= CHANGE_FIELDS,
                        "Changes may alter assessment fields, not provenance or identities")
        if JUDGMENT_FIELDS & changes.keys():
            records.text(changes.get("reason"), "Changed judgment reason")
            records.require("reason_code" not in source[key] or "reason_code" in changes,
                            "Changed judgment needs an explicitly reconsidered reason_code")
        records.require(not changes or source[key].get("public") is None or "public" in changes,
                        "Changed assessment needs renewed public presentation or explicit public: null")
        decisions[key] = item
    records.require(decisions.keys() == source.keys(), "Judge must account for every assessed candidate")
    return source, decisions


def checked_fields(item, *, complete, posting):
    if "reason_code" in item:
        from review_assessment import REASONS

        records.require(item["reason_code"] in REASONS, "Invalid structured reason code")
    for field, choices in (
        ("validation", ("valid", "invalid", "uncertain", "pending")),
        ("severity", ("High", "Medium", "Low")),
        ("report_action", ("Act", "Decide", "Investigate", "None")),
    ):
        records.require(item.get(field) in choices, f"Missing or invalid {field}; obtain the judge's correction")
    records.require(type(item.get("material")) is bool, "Materiality must be judged explicitly")
    records.require(not complete or item["validation"] != "pending", "Pending findings cannot complete assembly")
    records.require(item["validation"] not in ("invalid", "pending") or item["report_action"] == "None",
                    "Invalid or pending findings cannot request action")
    records.require(item["material"] or item["report_action"] == "None",
                    "Immaterial findings cannot request action")
    for field in ("reason", "confidence", "disposition", "reachability", "priority"):
        records.text(item.get(field), field)
    records.require(bool(records.strings(item.get("evidence"), "Assessment evidence")), "Missing assessment evidence")
    material = item["validation"] in ("valid", "uncertain") and item["material"]
    reportable = item["report_action"] != "None" and not item.get("duplicate_of")
    if not (material or reportable):
        return
    records.require(item.get("priority_level") in ("P1", "P2", "P3"), "Missing or invalid priority_level")
    for field in ("title", "summary"):
        records.text(item.get(field), field)
    records.require(item.get("basis") in ("observed", "inferred") and
                    type(item.get("introduced")) is bool and type(item.get("sensitive")) is bool,
                    "Missing basis, introduction or disclosure judgment")
    records.require(isinstance(item.get("locations"), list), "Missing finding locations")
    for value in item["locations"]:
        location(value)
    for field in ("next_step", "done_when"):
        records.require(field in item, f"Missing {field}; retain null when the judge cannot establish it")
        records.require(item[field] is None or isinstance(item[field], str), f"{field} must be text or null")
    if reportable:
        records.text(item["next_step"], "Next step")
    if posting is not None and reportable:
        records.require("\n" not in item["title"], "Posting title must be one line; obtain the judge's correction")
        for field in ("anchor", "suggestion", "prior_thread", "effort"):
            records.require(field in item, f"Missing posting field {field}; obtain it from the final judge")
        records.require(item["effort"] in ("quick", "moderate", "heavy"), "Invalid posting effort")
        if item["report_action"] in ("Act", "Decide"):
            records.text(item.get("fix_steps"), "Posting fix steps")


def assemble(manifest, judgment):
    source, decisions = decisions_for(manifest, judgment)
    incomplete_coverage = manifest.get("coverage", {}).get("complete") is False
    result = {key: {**copy.deepcopy(value), **copy.deepcopy(decisions[key].get("changes", {}))}
              for key, value in source.items()}
    canonical, keys = {}, set()
    for ref, item in result.items():
        target = decisions[ref].get("duplicate_of")
        target = reference(target) if target is not None else ref
        records.require(target in result and (target == ref or
                        decisions[target].get("duplicate_of") is None),
                        "Duplicate target must be an existing canonical record, not a chain or cycle")
        records.require(target != ref or decisions[ref].get("duplicate_of") is None,
                        "A record cannot duplicate itself")
        canonical[ref] = target
        item.pop("duplicate_of", None)
        if target == ref:
            key = records.text(item.get("key"), "Canonical issue key")
            records.require(key not in keys, "Canonical keys collide; the judge must distinguish the issues")
            keys.add(key)
    for ref, item in result.items():
        target = canonical[ref]
        item["sources"] = [{"attempt": ref[0], "key": ref[1]}]
        if target != ref:
            records.require(result[target].get("validation") in ("valid", "uncertain") and
                            result[target].get("material") is True,
                            "Duplicates need a retained material canonical finding")
            item.update(key="duplicate-" + records.digest(list(ref)), duplicate_of=result[target]["key"],
                        report_action="None", reason=decisions[ref]["reason"])
            records.require(item["key"] not in keys, "Duplicate record key collision")
            keys.add(item["key"])
        else:
            item["sources"] = [{"attempt": other[0], "key": other[1]}
                               for other in sorted(result) if canonical[other] == ref]
        related = decisions[ref].get("related")
        records.require(related is not None or not item.get("related_keys"),
                        "Select existing relationships explicitly using record references")
        records.require(related is None or isinstance(related, list), "Related records must be a list")
        references = [reference(value) for value in related or []]
        records.require(all(value in canonical for value in references), "Unknown related record")
        targets = [canonical[value] for value in references]
        records.require(target not in targets and len(targets) == len(set(targets)),
                        "Relationships must identify distinct other canonical findings")
        records.require(all(result[value].get("validation") in ("valid", "uncertain") and
                            result[value].get("material") is True for value in targets),
                        "Relationships must name retained material findings")
        item["related_keys"] = [result[value]["key"] for value in targets]
        checked_fields(item, complete=judgment["outcome"] == "complete",
                       posting=None if incomplete_coverage or judgment["outcome"] != "complete"
                       else manifest["posting"])
    assessments = [result[key] for key in sorted(result)]
    outcome = "incomplete" if incomplete_coverage else judgment["outcome"]
    return {"outcome": outcome, "assessments": assessments,
            "merge": {"worker": judgment["worker"], "snapshot": manifest["snapshot"],
                      "plan_identity": manifest["plan_identity"],
                      "report_identities": manifest["report_identities"],
                      "evidence": copy.deepcopy(judgment["evidence"]), "outcome": outcome,
                      "assembly": {"judgment": copy.deepcopy(judgment), "assessments": copy.deepcopy(assessments),
                                   **({"coverage": copy.deepcopy(manifest["coverage"])}
                                      if "coverage" in manifest else {}),
                                   "posting": copy.deepcopy(manifest["posting"])}}}


def verify_receipt(plan, handoff, reports, merge):
    receipt = merge.get("assembly")
    records.require(isinstance(receipt, dict), "Missing code assembly; run review_assembly.py assemble")
    extra = receipt.get("supplemental", [])
    manifest = prepare(plan, handoff, reports, posting=receipt.get("posting"), supplemental=extra)
    expected = assemble(manifest, receipt["judgment"])["merge"]
    if extra:
        expected["assembly"]["supplemental"] = copy.deepcopy(extra)
    records.require(merge == expected, "Assembled report changed; rebuild from retained inputs and decisions")


def consolidate(plan, handoff, state, judgment, *, posting=None, supplemental=None):
    status = review_progress.progress(plan, handoff, {**state, "merge": None})
    records.require(status["merge_ready"], "Collect complete independent assessments before final judgment")
    extra = [] if supplemental is None else supplemental
    manifest = prepare(plan, handoff, state["reports"], posting=posting, supplemental=extra)
    value = assemble(manifest, judgment)
    value.update(phase_id=plan["phase_id"], attempts=copy.deepcopy(handoff["attempts"]) +
                 [copy.deepcopy(item["attempt"]) for item in extra],
                 post_sensitive=plan["request"]["review_options"].get("post_sensitive", "private"))
    if extra:
        value["merge"]["assembly"]["supplemental"] = extra
    value["adjudication"] = {**copy.deepcopy(state), "merge": copy.deepcopy(value["merge"])}
    value["request"] = copy.deepcopy(plan["request"])
    value["ids"] = review_findings.assign(value["attempts"], [
        item for item in value["assessments"] if item["validation"] != "pending"])["ids"]
    return value


def checked_handback(value):
    records.require(isinstance(value, dict), "Handback must be an object")
    merge = value.get("merge", {})
    records.require(isinstance(merge, dict) and isinstance(merge.get("assembly"), dict) and
                    isinstance(value.get("assessments"), list) and
                    value.get("assessments") == merge["assembly"].get("assessments") and
                    value.get("outcome") == merge.get("outcome"),
                    "Handback differs from its assembled records; rebuild, do not rewrite the report")
    return value


def location(value):
    if not isinstance(value, dict):
        return records.text(value, "Finding location")
    fields = {}
    for name, aliases in (("path", ("path", "file")), ("start", ("start_line", "start", "line")),
                          ("end", ("end_line", "end"))):
        supplied = [value[key] for key in aliases if value.get(key) is not None]
        records.require(not supplied or all(item == supplied[0] for item in supplied),
                        f"Conflicting finding location {name}; correct the original record")
        if name != "path":
            records.require(all(type(item) is int and item > 0 for item in supplied),
                            "Finding location lines must be positive integers")
        fields[name] = supplied[0] if supplied else None
    path = records.text(fields["path"], "Finding location path")
    start, end = fields["start"], fields["end"]
    records.require(end is None or start is not None and end >= start,
                    "Finding location range needs an ordered start and end")
    return path + (f":{start}" if start is not None else "") + (
        f"-{end}" if end is not None and end != start else "")


def render(handback, *, minimum="Low", known=True, outcome=None):
    checked_handback(handback)
    records.require(outcome in (None, "complete", "incomplete", "systemic") and
                    (outcome != "complete" or handback["outcome"] == "complete"),
                    "Display outcome cannot upgrade incomplete assembly")
    resolved = [item for item in handback["assessments"] if item["validation"] != "pending"]
    numbered = review_findings.assign(handback["attempts"], resolved)
    severity = {"High": 0, "Medium": 1, "Low": 2}
    all_findings = [item for item in numbered["findings"] if item["report_action"] != "None"]
    findings = [item for item in all_findings if severity[item["severity"]] <= severity[minimum]]
    lines = [f"Review outcome: {outcome or handback['outcome']}", "",
             handback["merge"]["assembly"]["judgment"]["summary"], ""]
    for gap in handback["merge"]["assembly"].get("coverage", {}).get("gaps", []):
        lines += [f"Incomplete coverage ({gap['attempt']}): " + "; ".join(gap["evidence"]), ""]
    lines += [
             "| ID | Location | Issue | Severity | Priority | Action | Confidence |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for item in findings:
        cells = [item["id"], location(item["locations"][0]) if item["locations"] else "",
                 item["title"], item["severity"], item["priority_level"], item["report_action"], item["confidence"]]
        lines.append("| " + " | ".join(str(cell).replace("|", "\\|").replace("\n", " ") for cell in cells) + " |")
    for item in findings:
        lines += ["", f"### {item['id']}: {item['title']}", "",
                  f"- Problem: {item['summary']}",
                  "- Locations: " + ", ".join(location(value) for value in item["locations"]),
                  f"- Fix: {item['next_step']}", f"- Done when: {item['done_when'] or 'no check identified'}",
                  "- Scope: " + ("introduced by this change" if item["introduced"] else "pre-existing"),
                  f"- Basis: {item['basis']}" + (" (uncertain)" if item["validation"] == "uncertain" else ""),
                  "- Evidence: " + "; ".join(item["evidence"])]
        if item["related"]:
            lines.append("- Same fix as " + ", ".join(item["related"]))
    inventory = review_reporting.project([
        {**item, "locations": [location(value) for value in item.get("locations", [])]}
        for item in handback["assessments"]
    ])
    displayed = {item["key"] for item in findings}
    inventory["known_issues"] = [item for item in inventory["known_issues"] if item["key"] not in displayed]
    lines += ["", review_reporting.render(inventory, show=known, empty_message=(
        "No additional assessed unresolved material findings beyond those listed above."
        if displayed else None)), "",
              f"Reportable: {len(all_findings)}; below display threshold: {len(all_findings) - len(findings)}.",
              "Severity: " + ", ".join(f"{name} {sum(item['severity'] == name for item in all_findings)}"
                                       for name in severity) + ".",
              "Action: " + ", ".join(f"{name} {sum(item['report_action'] == name for item in all_findings)}"
                                     for name in ("Act", "Decide", "Investigate")) + ".",
              f"Snapshot: {handback['merge']['snapshot']}."]
    return "\n".join(lines)


def post_input(handback, context):
    import review_comments

    checked_handback(handback)
    records.require(handback["outcome"] == "complete", "Incomplete assembly cannot be posted")
    records.require(isinstance(context, dict), "Posting context must be an object")
    posting = handback["merge"]["assembly"]["posting"]
    records.require(posting is not None and all(posting.get(key) == context.get(key)
                    for key in ("base", "reviewed_commit", "merge_base", "prior_threads")),
                    "Posting context differs from the judged context")
    values = review_findings.assign(handback["attempts"], handback["assessments"])["findings"]
    findings = []
    for item in values:
        if item["report_action"] == "None":
            continue
        fields = ("id", "category", "severity", "basis", "title", "effort", "introduced", "summary",
                  "next_step", "done_when", "sensitive", "related", "anchor", "suggestion", "prior_thread")
        finding = {key: copy.deepcopy(item[key]) for key in fields}
        finding.update(action=item["report_action"], priority=item["priority_level"],
                       locations=[location(value) for value in item["locations"]])
        if "fix_steps" in item:
            finding["fix_steps"] = item["fix_steps"]
        findings.append(finding)
    request = handback.get("request", {})
    scope = ({"scope": {
        "files": [request.get("source_paths", {}).get(path, path) for path in request["files"]],
        "categories": sorted({attempt["packet"]["review_type"] for attempt in handback["attempts"]}),
        "checks": request.get("review_options", {}).get("effective_checks", "unspecified"),
    }} if "files" in request else {})
    return review_comments.validate_input({
        "run": handback["phase_id"], "reviewed_commit": posting["reviewed_commit"],
        "policy": handback["post_sensitive"], "coverage": {"complete": True, "incomplete_categories": []},
        "findings": findings, **scope,
    })


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare", "assemble"):
        command = commands.add_parser(name)
        for field in ("plan", "handoff", "adjudication"):
            command.add_argument(field, type=Path)
        command.add_argument("--posting", type=Path)
        command.add_argument("--validated", type=Path)
        if name == "assemble":
            command.add_argument("judgment", type=Path)
    report = commands.add_parser("report")
    report.add_argument("handback", type=Path)
    report.add_argument("--min-severity", choices=("High", "Medium", "Low"), default="Low")
    post = commands.add_parser("post-input")
    post.add_argument("handback", type=Path)
    post.add_argument("context", type=Path)
    adjudication = commands.add_parser("adjudication", help="Extract the generated state for final checking")
    adjudication.add_argument("handback", type=Path)
    args = parser.parse_args(argv)
    try:
        handoff = records.read_json(args.handoff if args.command in ("prepare", "assemble") else args.handback)
        if args.command == "report":
            import review_options

            known = review_options.read_configuration("review-code")["known_issues_enabled"]
            print(render(handoff, minimum=args.min_severity, known=known))
            return 0
        if args.command == "adjudication":
            checked_handback(handoff)
            value = handoff["adjudication"]
            records.require(value["merge"] == handoff["merge"], "Adjudication differs from assembled receipt")
        elif args.command == "post-input":
            value = post_input(handoff, records.read_json(args.context))
        else:
            plan, state = records.read_json(args.plan), records.read_json(args.adjudication)
            status = review_progress.progress(plan, handoff, {**state, "merge": None})
            records.require(status["merge_ready"], "Collect complete independent assessments before final judgment")
            extra = records.read_json(args.validated) if args.validated else []
            posting = records.read_json(args.posting) if args.posting else None
            if posting is not None:
                posting = {key: posting[key] for key in ("base", "reviewed_commit", "merge_base", "prior_threads")}
            if args.command == "assemble":
                value = consolidate(plan, handoff, state, records.read_json(args.judgment),
                                    posting=posting, supplemental=extra)
            else:
                value = prepare(plan, handoff, state["reports"], posting=posting, supplemental=extra)
        print(json.dumps(value, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"review-assembly: {error}. Retain originals; correct only affected decisions or missing "
              "fields, then rerun assembly. Other authorized work remains available.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
