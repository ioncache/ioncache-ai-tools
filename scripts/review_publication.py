"""Prepare and publish unchanged review payloads after an independent disclosure judgment."""

import json
from pathlib import Path

import review_assembly
import review_assignments as records
import review_comments as comments
import review_setup


def context(runtime, directory):
    if not runtime.plan["request"]["review_options"].get("effective_post_comments"):
        return None
    path = directory / "posting-context.json"
    if path.exists():
        return review_setup.read(path)
    target = runtime.plan["request"]["target"]
    root = Path(runtime.plan["request"]["root"])
    try:
        if comments.parse_pr_url(target):
            url = target
        else:
            if target.startswith(("pr:", "branch:")):
                target = target.split(":", 1)[1]
            response = comments.command(["gh", "pr", "view", target, "--json", "url"], cwd=root)
            url = json.loads(response)["url"]
        value = comments.context(url, root)
        if not value["eligible"]:
            value = {"skip": "; ".join(row["message"] for row in value["reasons"])}
    except (OSError, ValueError, KeyError) as error:
        value = {"skip": f"Posting eligibility unavailable: {error}"}
    review_setup.retain(path, value)
    return value


def prepare(runtime, directory, final, facts):
    if final["outcome"] != "complete" or facts is None or "skip" in facts:
        return {"skip": (facts or {}).get("skip", "Publication not requested or review incomplete.")}
    handback = review_setup.read(final["handback"])
    document = review_assembly.post_input(handback, facts)
    root = Path(runtime.plan["request"]["root"])
    diff = comments.git(root, "diff", "--no-color", "--no-ext-diff", "-M", facts["merge_base"],
                        document["reviewed_commit"])
    bundle = comments.build(
        document, facts, diff,
        lambda path: comments.git(root, "show", f"{document['reviewed_commit']}:{path}").split("\n"),
        comments.private_markers(root, directory))
    bundle_path = directory / "publication-bundle.json"
    review_setup.retain(bundle_path, bundle)
    if "rejections" in bundle:
        return {"skip": "Publication disclosure checks rejected the payload: " + json.dumps(bundle["rejections"])}
    assignment = "publication-inspection-" + runtime.plan["phase_id"]
    result = str(directory / "publication-inspection.json")
    packet = records.assessment_packet(runtime.plan, "publication-inspector", assignment, result,
                                       [str(bundle_path), final["handback"]])
    packet_path = directory / "publication-packet.json"
    review_setup.retain(packet_path, packet)
    return {"bundle": str(bundle_path), "bundle_identity": bundle["identity"], "job": {
        "assignment": assignment, "category": None, "role": "publication-inspector",
        "selection_role": "validator", "packet": str(packet_path), "result_file": result,
        "prompt": records.launch_prompt(str(packet_path), "publication-inspector", compact=True)}}


def judgment(publication):
    value = review_setup.read(publication["job"]["result_file"])
    bundle = review_setup.read(publication["bundle"])
    records.require(isinstance(value, dict) and set(value) == {"schema", "input_identity", "approved", "evidence"}
                    and value["schema"] == 1 and type(value["approved"]) is bool,
                    "Publication judgment needs schema, input_identity, approved and evidence")
    records.require(value["input_identity"] == publication["bundle_identity"] == bundle["identity"] ==
                    comments.bundle_identity(bundle),
                    "Publication judgment targets different payload bytes")
    records.require(bool(records.strings(value["evidence"], "Publication inspection evidence")),
                    "Publication inspection needs evidence")
    return value, bundle


def publish(runtime, directory, publication, facts):
    receipt_path = directory / "publication-receipt.json"
    if receipt_path.exists():
        return review_setup.read(receipt_path)
    approval, bundle = judgment(publication)
    if not approval["approved"]:
        receipt = {"outcome": "skipped", "reason": "; ".join(approval["evidence"])}
    else:
        review_setup.verify_sources(runtime.setup)
        current = comments.context(facts["url"], Path(runtime.plan["request"]["root"]))
        receipt = comments.post(current, bundle, approval["input_identity"])
    receipt["finding_outcomes"] = {key: bundle[key] for key in
                                   ("withheld", "already_raised", "outside_diff", "not_posted")}
    review_setup.retain(receipt_path, receipt)
    return receipt
