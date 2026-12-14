"""Prepare and publish unchanged review payloads after an independent disclosure judgment."""

import json
from pathlib import Path
import subprocess

import review_assembly
import review_assignments as records
import review_comments as comments
import review_setup


def recovery_enabled(runtime):
    return all(config.get("publication_recovery_enabled", False) for config in (
        runtime.config, runtime.plan["request"]["review_options"]["configuration"]))


def posting_facts(runtime, url):
    root = Path(runtime.plan["request"]["root"])
    source = runtime.setup["scope"].get("pr")
    return comments.context(url, root, source=source) if source else comments.context(url, root)


def context(runtime, directory):
    if not runtime.plan["request"]["review_options"].get("stage_posting"):
        return None
    path = directory / "posting-context.json"
    if path.exists():
        return review_setup.read(path)
    target = runtime.setup["scope"].get("pr", {}).get("url", runtime.plan["request"]["target"])
    for attempt in range(2 if recovery_enabled(runtime) else 1):
        try:
            if comments.parse_pr_url(target):
                url = target
            else:
                query = target.split(":", 1)[1] if target.startswith(("pr:", "branch:")) else target
                response = comments.command(["gh", "pr", "view", query, "--json", "url"],
                                            cwd=Path(runtime.setup["project"]))
                url = json.loads(response)["url"]
            value = posting_facts(runtime, url)
            if not value["eligible"]:
                value = {"skip": "; ".join(row["message"] for row in value["reasons"])}
            break
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
            value = {"skip": f"Posting eligibility unavailable: {error}"}
            review_setup.retain(directory / f"posting-context-failure-{attempt}.json", value)
    review_setup.retain(path, value)
    return value


def requested(runtime):
    return bool(runtime.plan["request"]["review_options"].get("effective_post_comments"))


def later_hint(runtime):
    runner = Path(__file__).with_name("review_runner.py").resolve()
    return ("Posting was not requested. To publish this review's comments later, optionally leaving out "
            f'findings with repeated --exclude ID, run: python3 -B "{runner}" post "{runtime.manifest_path}"')


def prepare(runtime, directory, final, facts, exclude=()):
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
        comments.private_markers(root, directory), exclude)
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
        for attempt in range(2 if recovery_enabled(runtime) else 1):
            attempt_path = directory / f"publication-attempt-{attempt}.json"
            if attempt_path.exists():
                receipt = review_setup.read(attempt_path)
            else:
                review_setup.verify_sources(runtime.setup)
                try:
                    current = posting_facts(runtime, facts["url"])
                    receipt = comments.post(current, bundle, approval["input_identity"])
                except (comments.ApiError, subprocess.TimeoutExpired) as error:
                    receipt = {"outcome": "failed", "status": getattr(error, "status", None), "reason": str(error)}
                review_setup.retain(attempt_path, receipt)
            status = receipt.get("status")
            if receipt["outcome"] != "failed" or not (
                    status is None or status in (429, 500, 502, 503, 504)):
                break
    receipt["finding_outcomes"] = {key: bundle[key] for key in
                                   ("withheld", "already_raised", "outside_diff", "not_posted")}
    review_setup.retain(receipt_path, receipt)
    return receipt
