#!/usr/bin/env python3
"""Render the complete local review from frozen inputs and finalized evidence."""

import argparse
import json
from pathlib import Path
import sys

import review_assembly
import review_assignments as records
import review_dispatch
import review_inputs
import review_ledger as storage
import review_run
import review_setup
import review_timing


def enabled(runtime):
    return all(config.get("canonical_output_enabled", False) for config in (
        runtime.config, runtime.plan["request"]["review_options"]["configuration"]))


def startup(runtime):
    request = runtime.plan["request"]
    options = request["review_options"]
    rows = [
        ("Target", request["target"]),
        ("Base", request["base"]),
        ("Snapshot", request["snapshot"]),
        ("Files", len(request["files"])),
        ("Required categories", len(runtime.plan["required"])),
        ("Checks", options.get("effective_checks", options.get("checks", "unavailable"))),
        ("Run details", "enabled" if options.get("run_details") else "disabled"),
    ]
    definition = review_inputs.reference(runtime.private, runtime.plan)
    if definition is not None:
        rows.append(("Input definition", definition["identity"]))
    lines = ["# Review started", "", "| Field | Value |", "| --- | --- |"]
    for label, value in rows:
        cell = " ".join(str(value).splitlines()).replace("\\", "\\\\").replace("|", "\\|")
        lines.append(f"| {label} | {cell} |")
    return "\n".join([
        *lines, "", "**Selection**", "",
        runtime.manifest["selection"]["disclosure"],
        "", "**Manifest**", "", str(runtime.manifest_path),
    ]) + "\n"


def retained(runtime):
    directory = storage.safe_path(runtime.private, "runner")
    receipt = directory / "final-report.json"
    if not receipt.exists():
        return None
    saved = review_setup.read(receipt)
    records.verify_identity(saved)
    evidence = review_run.finalized_evidence(runtime.log, plan_identity=runtime.plan["identity"])
    records.require(saved["head"] == evidence["head"] and saved["outcome"] == evidence["outcome"],
                    "Retained report belongs to different finalized evidence")
    path = storage.safe_path(directory, saved["filename"])
    content = path.read_bytes()
    records.require(storage.digest(content) == saved["sha256"], "Retained canonical report changed")
    value = review_setup.read(path.with_suffix(".json"))
    records.verify_identity(value)
    records.require(value["run"] == runtime.state["run"] and value["request"] == runtime.plan["request"] and
                    value["outcome"] == evidence["outcome"] and
                    ("document_identity" not in saved or saved["document_identity"] == value["identity"]),
                    "Retained canonical document changed or belongs to different finalized evidence")
    return {"outcome": saved["outcome"], "report": str(path), "text": content.decode(), "document": value}


def document(runtime):
    saved = retained(runtime)
    if saved is not None:
        return saved["document"]
    state = runtime.state
    records.require(state is not None, "No run log; retain findings and use the direct reporting protocol")
    evidence = review_run.finalized_evidence(runtime.log, plan_identity=runtime.plan["identity"])
    handback_path = evidence["assembly"]["path"]
    handback = review_setup.read(handback_path)
    options = runtime.plan["request"]["review_options"]
    definition = review_inputs.reference(runtime.private, runtime.plan)
    timing = review_timing.project(review_run.timing_document(state), finalization_verified=True)
    timing["enabled"] = bool(runtime.config["timing_enabled"] and
                             options["configuration"].get("timing_enabled", True))
    return records.seal({
        "schema": 1, "run": state["run"], "outcome": evidence["outcome"],
        "request": runtime.plan["request"], "selection": runtime.manifest["selection"],
        "input_definition": definition,
        "required_categories": runtime.plan["required"],
        "deferred_categories": runtime.manifest["deferred_categories"],
        "limitations": list(dict.fromkeys([*runtime.manifest["limitations"], *state["limitations"]])),
        "handback": handback, "timing": timing,
        "posting": state["posting"]["data"],
        "known_issues": bool(runtime.config["known_issues_enabled"] and
                             options["configuration"].get("known_issues_enabled", True)),
        "artifacts": {"manifest": str(runtime.manifest_path), "plan": runtime.manifest["plan"],
                      "handback": handback_path, "checks": evidence["checks"]["path"],
                      "timing": runtime.log, **({"input_bundle": definition["path"]} if definition else {})},
    })


def render(value):
    records.verify_identity(value)
    request, options = value["request"], value["request"]["review_options"]
    lines = ["# Review report", "", "## Scope", "",
             f"Target: {request['target']}", f"Base: {request['base']}",
             f"Snapshot: {request['snapshot']}", f"Outcome: {value['outcome']}",
             f"Objective: {request['objective']}",
             "Files: " + (", ".join(request["files"]) or "none"),
             "Required categories: " + (", ".join(value["required_categories"]) or "none"),
             "Deferred categories: " + (", ".join(value["deferred_categories"]) or "none")]
    if value.get("input_definition"):
        lines.append("Input definition: " + value["input_definition"]["identity"])
    lines += ["", "## Findings", ""]
    handback = value["handback"]
    if isinstance(handback.get("merge"), dict) and "assembly" in handback["merge"]:
        lines.append(review_assembly.render(
            handback, minimum=options.get("min_severity", "Low"), known=value["known_issues"],
            outcome=value["outcome"]))
    else:
        records.require(value["outcome"] != "complete", "Complete review lacks an assembled handback")
        lines.append("No consolidated findings are available. Retained work is incomplete, not a clean review.")
    lines += ["", "## Execution and limitations", "",
              "Selection: " + value["selection"]["disclosure"],
              f"Checks: {options.get('effective_checks', options.get('checks', 'unavailable'))}"]
    for role, selection in sorted(value["selection"]["roles"].items()):
        lines.append(f"{role}: requested model {selection['model'] or 'configured default'}; "
                     f"requested effort {selection['effort'] or 'configured default'}.")
    lines.append("Requested settings are not observed execution identities.")
    lines.extend("- " + item for item in [*request["constraints"], *value["limitations"]])
    lines += ["", "## Publication", "", "Status: " + value["posting"]["outcome"],
              value["posting"]["source"], "", "## Runtime", "",
              review_timing.render(value["timing"], details=options.get("run_details", False)),
              "", "## Artifacts", ""]
    lines.extend(f"{name}: {path}" for name, path in sorted(value["artifacts"].items()))
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("command", choices=("startup", "report"))
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    args = parser.parse_args(argv)
    try:
        runtime = review_dispatch.Dispatch(args.manifest)
        if not enabled(runtime):
            print(json.dumps({"enabled": False, "reason": "Canonical output disabled; use the direct report protocol."}))
            return 0
        if args.command == "startup":
            print(startup(runtime), end="")
        else:
            saved = retained(runtime)
            value = saved["document"] if saved is not None else document(runtime)
            text = saved["text"] if saved is not None else render(value)
            print(json.dumps(value, indent=2) if args.format == "json" else text,
                  end="\n" if args.format == "json" else "")
        return 0
    except (OSError, ValueError, TypeError, KeyError, storage.LedgerError) as error:
        print(f"review-report: {error}; preserve findings and recover retained evidence, not discovery",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
