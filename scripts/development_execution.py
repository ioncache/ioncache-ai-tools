"""Host-specific dispatch contracts, without reservation or acceptance authority."""

import json
from pathlib import Path

import development_manifest as plan
import review_assignments as assignments


CLAUDE = "claude-workflows"
COPILOT = "copilot-workflows"
COPILOT_WORKFLOW = "ioncache-ai-tools-autonomous-development-run"


def provider(spec):
    return spec.get("execution", {}).get("provider", CLAUDE)


def require_enabled(manifest, settings):
    selected = plan.execution(manifest)["provider"]
    plan.require_provider(manifest, selected)
    if selected == COPILOT:
        key = "autonomous-development-copilot"
        plan.require(key in settings.catalog and key not in settings.disabled,
                     "Copilot development dispatch is disabled. Inspect native activity and use "
                     "status, finish, collect or reconciliation for existing work; other providers "
                     "and retained evidence are unchanged.")
    return selected


def capabilities(value):
    plan.require(isinstance(value, dict) and value.get("provider") == COPILOT and
                 value.get("protocol") == 1 and isinstance(value.get("models"), list),
                 "Copilot preparation requires current native workflow capability evidence; "
                 f"invoke {COPILOT_WORKFLOW} instead of reserving work without the host.")
    for name in ("session", "run"):
        native_id(value.get(name))
    catalog = {}
    for item in value["models"]:
        plan.require(isinstance(item, dict) and isinstance(item.get("id"), str),
                     "Native model catalog is malformed")
        catalog[item["id"]] = item
    plan.require(bool(catalog), "The native Copilot model catalog is unavailable; no work was reserved")
    return catalog


def native_id(value):
    plan.require(isinstance(value, str) and 0 < len(value) <= 256 and
                 value == value.strip() and all(ord(char) >= 32 and ord(char) != 127 for char in value),
                 "A bounded, observed native session/run identity is required")
    return value


def validate_choices(choices, catalog):
    for choice in choices.values():
        model, effort = choice.get("model"), choice.get("effort")
        if model is None:
            plan.require(effort is None, "A Copilot effort override needs an explicit model so its "
                         "support can be checked before reservation; select a model or omit the override")
            continue
        selected = catalog.get(model)
        plan.require(selected is not None and selected.get("policy", {}).get("state") != "disabled",
                     f"Copilot model {model!r} is not available in this session; no alias was probed "
                     "and no worker was launched")
        plan.require(effort is None or effort in selected.get("supportedReasoningEfforts", []),
                     f"Copilot model {model!r} does not advertise effort {effort!r}; "
                     "correct the selection before dispatch")


def native_options(options, selected):
    if selected == CLAUDE:
        return dict(options)
    plan.require(selected == COPILOT, "Execution provider has no native option mapping")
    return {("reasoningEffort" if name == "effort" else name): value
            for name, value in options.items()}


def launch_jobs(spec):
    return [{**{name: job[name] for name in ("role", "options", "result_file")},
             "prompt": worker_prompt(spec, job, index),
             "native_options": native_options(job["options"], provider(spec)),
             "identity": plan.digest(plan.encode(job))}
            for index, job in enumerate(spec["jobs"], 1)]


def candidate_instructions(job):
    if job["role"] == "reviewer":
        return ("Use the purpose-specific reviewer fields below, not a development summary/evidence/data report. "
                "The frozen packet defines the review identity; the development assignment ID is not the "
                "reviewer's assignment ID.\n")
    if job["role"] in ("adjudicator", "validator", "fixer") and not job.get("controlled_finish"):
        return "Submit the complete purpose-specific leaf report, not a development report wrapper.\n"
    if job["role"] == "review-owner":
        return ("For dispatch, submit outcome dispatch, result_file empty, and the frozen requests. "
                "For completion, submit outcome, empty requests, and report containing the development "
                "candidate (outcome, summary, evidence, data; optional worker and model_report). "
                "The helper supplies the final report path and identities. "
                "Check and submit before exiting: enabled review prechecking runs acceptance checks while "
                "you can still correct the report or return permitted dispatch requests. "
                "A different task/PR assignment needs its own review, not relabeled prior evidence.\n")
    return ("The helper supplies development assignment and artifact identities. Candidate fields: "
            "outcome, summary, evidence, data; optional worker and model_report. "
            "Use the Development report contract below for allowed outcomes and role-specific data.\n")


def worker_prompt(spec, job, number):
    helper = str(Path(spec["pluginRoot"]) / "scripts/development_handoff.py")
    boundary = [spec["store"], "--batch", spec["batch"], "--job", str(number)]
    candidate = job["result_file"] + ".candidate.json"
    commands = {
        "Start": ["python3", helper, "start", *boundary],
        "Finish": ["python3", helper, "finish", *boundary],
        "Submit": ["python3", helper, "submit", *boundary, "--candidate", candidate],
        "Check": ["python3", helper, "check-report", *boundary, "--report", job["result_file"]],
        "Candidate check": ["python3", helper, "check-report", *boundary, "--candidate", candidate],
    }
    model = ["python3", str(Path(spec["pluginRoot"]) / "scripts/development_run.py"),
             "model-report", spec["store"], "--invocation", spec["batch"],
             "--call", str(number), "--assignment", spec["assignment"], "--role", job["role"]]
    for key in ("model", "effort"):
        if job["options"].get(key):
            model.extend(["--selected-" + key, job["options"][key]])
    descriptor = (assignments.launch_descriptor(job["result_file"] + ".packet.json", "category-reviewer")
                  if job["role"] == "reviewer" else "")
    return (
        descriptor + "Before any assigned work, run this argv with separately quoted arguments:\n"
        f"Start arguments: {json.dumps(commands['Start'])}\n"
        "Use the start receipt's PRIVATE SCRATCH instructions when present; its exact path owns this attempt.\n"
        "If start reports a restart, follow its instruction: reconcile the earlier attempt's effects, "
        "never repeat them. If start fails, do not repeat work or effects. Inspect the existing report "
        "and return the limitation.\nRecord requested and observed model identity with this argv:\n"
        f"Model report arguments: {json.dumps(model)}\n"
        "Use --source unavailable unless native context exposes actual identity; never infer it from selection.\n"
        f"Assigned result file: {json.dumps(job['result_file'])}\n"
        "Write your complete report there and finish required reads. Before finish, precheck that result file:\n"
        f"Check arguments: {json.dumps(commands['Check'])}\n"
        "Then validate it using:\n"
        f"Finish arguments: {json.dumps(commands['Finish'])}\n"
        f"Write the candidate to {json.dumps(candidate)}, inside the private run store, then run:\n"
        f"Submit arguments: {json.dumps(commands['Submit'])}\n"
        + candidate_instructions(job) +
        "Before submission, check the candidate without spending corrections:\n"
        f"Candidate check arguments: {json.dumps(commands['Candidate check'])}\n"
        "Reviewers must close their caller/read worklist before claiming complete. Missing whole-file or boundary\n"
        "reads are unfinished work: perform those reads in this assignment, update the evidence and precheck again.\n"
        "If a required source is unavailable, preserve the omission and report partial; never fabricate read records.\n"
        "After submission the receipt is immutable; new substantive reads cannot replace its collected report.\n"
        "If validation fails, use its exact errors to correct only the report from existing evidence, within "
        "the reported correction allowance. Never rerun implementation, commits or publication to repair JSON.\n"
        "Do not fabricate observations to satisfy validation. Preserve earlier evidence and failed candidates.\n"
        "If corrections are exhausted, leave the candidate and return the error. After confirming native shutdown, "
        "the launcher can precheck it and use the one recover-report submission; never relaunch work to fix JSON.\n"
        "Return only an advisory notification after the helper validates the file. Native success is not acceptance.\n"
        + job["prompt"])
