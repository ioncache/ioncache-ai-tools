"""Read-only human projections of retained development state, never acceptance."""

from pathlib import Path

import development_manifest as plan
import development_lifecycle as lifecycle
import development_model_policy as worker_models
import development_replan as replanning
import review_reporting


ROLE_NAMES = {
    "preflight": "Check prerequisites", "prepare": "Prepare worktree",
    "implement": "Implement", "commit": "Commit verified changes",
    "draft": "Publish draft", "audit-initial": "Publish initial audit",
    "review": "Independent review and required corrections",
    "publish": "Publish accepted corrections", "verify": "Verify published head",
    "evidence": "Capture UI evidence", "audit-final": "Publish final audit",
    "ready": "Mark ready", "refresh": "Refresh prerequisite changes",
    "draft-status": "Report incomplete draft", "audit-incomplete": "Publish incomplete audit",
    "review-owner": "Review owner", "reviewer": "Category reviewers",
    "adjudicator": "Independent adjudicators", "validator": "Independent validators",
    "fixer": "Fixer",
}

FINISH_NAMES = {"adjudicator": "Adjudicate retained findings", "fixer": "Fix confirmed findings once",
                "commit": "Commit locally without re-review"}


def role_name(role):
    return ROLE_NAMES.get(role, "Unrecognized stage")


def category_name(category):
    from development_progress import known_category

    if not known_category(category):
        return "Unrecognized category"
    return "JSDoc" if category == "jsdoc" else category.replace("-", " ").capitalize()


def batch_for(state, assignment):
    return state.get("handoffs", {}).get(assignment.get("handoff"), {}) if assignment else {}


def review_roles(state, assignment, progress):
    batch = batch_for(state, assignment)
    if batch.get("status") in ("collected", "reconciled"):
        pending = assignment.get("pending_requests", [])
        if not pending:
            return ["review-owner"]
        if pending[0]["role"] == "fixer":
            return ["fixer"]
        roles = []
        for item in pending:
            if item["role"] == "fixer":
                break
            roles.append(item["role"])
        return sorted(set(roles))
    jobs = batch.get("spec", {}).get("jobs", [])
    if jobs:
        return sorted({item["role"] for item in jobs})
    latest = max(progress, key=lambda item: item["dispatch"], default=None)
    return [latest["role"]] if latest else []


def stage(state, progress):
    from development_run import current_target

    active = state["active"]
    target = ((active["pr"], active["role"], active["task"]) if active else
              current_target(state) if state["outcome"] == "running" else None)
    if target is None:
        return None
    pr, role, task = target
    result = {"pr": pr, "role": role, "task": task}
    if role == "review" and active:
        result["roles"] = review_roles(state, active, progress)
        owners = [item for item in progress if item["role"] == "review-owner"]
        for key in ("loop", "cycle"):
            observed = [item for item in owners if key in item]
            if observed:
                result[key] = max(observed, key=lambda item: (
                    item.get("updated_at", 0), item["dispatch"]))[key]
    return result


def problems(state, observed):
    batch = batch_for(state, state["active"])
    error = batch.get("last_error", {})
    unresolved = (batch.get("status") not in ("collected", "reconciled") and
                  (bool(batch.get("rejected")) or
                   bool(error and str(error["job"]) not in batch.get("submitted", {}))))
    native = batch.get("native_observation", {}).get("status")
    return {
        "progress_unavailable": bool(observed["progress_error"]),
        "report_rejected": bool(unresolved),
        "native_stopped": native if native in ("failed", "cancelled", "interrupted", "blocked") and
        batch.get("status") not in ("collected", "reconciled") else None,
    }


def semantic_key(state, observed):
    return (observed["condition"], stage(state, observed["review_progress"]), problems(state, observed))


def step_name(manifest, step):
    role, task = step
    name = role_name(role)
    if task is not None:
        name += ": " + plan.indexed(manifest["tasks"])[task]["goal"]
    return name


def pr_steps(state, pr, current):
    from development_run import sequence

    progress = state["prs"][pr]
    stages = sequence(state, pr)
    position = progress["position"]
    done = [step_name(state["manifest"], item) for item in stages[:position]]
    controlled = state.get("finish")
    if controlled and controlled["pr"] == pr:
        names = list(FINISH_NAMES.values())
        position = controlled["position"]
        remaining = position + bool(current and state["active"] and current["pr"] == pr)
        return done + names[:position], names[remaining:]
    remaining = stages[position:]
    if current and current["pr"] == pr and remaining and (
            current["role"], current["task"]) == remaining[0]:
        remaining = remaining[1:]
        if current["role"] == "review":
            remaining = [("review", current["task"]), *remaining]
    todo = [step_name(state["manifest"], item) for item in remaining]
    if progress.get("incomplete"):
        done.extend(role_name(role) for role in lifecycle.reporting_steps(state)[
            :progress.get("reporting_position", 0)])
        todo = [role_name(role) for role in lifecycle.reporting_steps(state)[
            progress.get("reporting_position", 0):]] + [
                "Unfinished planned work (not scheduled): " + item for item in
                [step_name(state["manifest"], item) for item in stages[position:]]]
    return done, todo


def finding_counts(progress):
    inventory = progress.get("finding_inventory")
    if not isinstance(inventory, list) or progress.get("finding_reporting_error"):
        return None
    try:
        report = review_reporting.project(inventory)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    return {"unresolved": len(report["known_issues"]), "fixed": report["fixed"],
            "pending": report["pending"], "counted_only": report["counted_only"]}


def acceptance(progress, current):
    accepted = progress.get("accepted") is not None and bool(progress.get("review"))
    if current and current["role"] == "review":
        return ("Earlier review accepted; current review not accepted" if accepted else
                "Current review not accepted")
    return "Review accepted in retained state" if accepted else "No accepted review recorded"


def review_observations(state, assignment, progress):
    reported = {item["category"] for item in progress
                if item["role"] == "reviewer" and item["event"] == "reported" and item.get("category")}
    for batch in state.get("handoffs", {}).values():
        if batch["assignment"] != assignment["id"]:
            continue
        for number, job in enumerate(batch["spec"]["jobs"], 1):
            category = job.get("packet", {}).get("review_type")
            if job["role"] == "reviewer" and category and str(number) in batch["submitted"]:
                reported.add(category)
    return sorted(category_name(item) for item in reported)


def budget(state):
    history = {item["id"]: item for item in state["history"]}
    if state["active"]:
        history[state["active"]["id"]] = state["active"]
    reviews = [item for item in history.values() if item["role"] == "review"]
    calls = [item.get("review_dispatch", {}).get("calls") for item in reviews]
    carry = state.get("continuation")
    while carry:
        calls.extend(carry["review_dispatches"].values())
        carry = carry.get("previous_continuation")
    observed = [count for count in calls if type(count) is int and count >= 0]
    limits = state["manifest"]["limits"]
    active = state["active"]
    return {
        "assignments": {"consumed": replanning.consumed(state),
                        "limit": limits["assignments"]},
        "review_calls": {"observed": sum(observed), "unobserved_reviews": len(calls) - len(observed),
                         "limit_per_review": limits["review_dispatches"],
                         "current": active.get("review_dispatch", {}).get("calls")
                         if active and active["role"] == "review" else None},
        "review_loops": limits["review_loops"], "fix_cycles": limits["fix_cycles"],
    }


def project(state, observed):
    current = stage(state, observed["review_progress"])
    manifest = state["manifest"]
    prs = plan.indexed(manifest["prs"])
    done, todo, findings = [], [], []
    for key in plan.dependency_order(prs):
        completed, remaining = pr_steps(state, key, current)
        done.append({"pr": prs[key]["goal"], "steps": completed})
        todo.append({"pr": prs[key]["goal"], "steps": remaining,
                     "waiting": state["prs"][key]["waiting"],
                     "incomplete": bool(state["prs"][key].get("incomplete"))})
        findings.append({"pr": prs[key]["goal"], "retained": finding_counts(state["prs"][key]),
                         "acceptance": acceptance(state["prs"][key],
                                                  current if current and current["pr"] == key else None)})
    active = state["active"]
    in_progress = None
    if current:
        in_progress = {
            "pr": prs[current["pr"]]["goal"] if current["pr"] else None,
            "task": plan.indexed(manifest["tasks"])[current["task"]]["goal"] if current["task"] else None,
            "stage": role_name(current["role"]), "reserved": active is not None,
            "review_roles": [role_name(role) for role in current.get("roles", [])],
            **{key: current[key] for key in ("loop", "cycle") if key in current},
        }
        if current["role"] == "review" and active:
            in_progress["reported_categories"] = review_observations(
                state, active, observed["review_progress"])
            in_progress["review_acceptance"] = "Current review not accepted"
        if state.get("finish", {}).get("pr") == current["pr"] and current["role"] in FINISH_NAMES:
            in_progress["stage"] = FINISH_NAMES[current["role"]]
    diagnostics = {"run": str(Path(state["store"]) / "RUN.json"), **problems(state, observed)}
    return {"objective": manifest["objective"], "condition": observed["condition"],
            "preflight_complete": bool(state["preflight"]), "done": done,
            "in_progress": in_progress, "still_to_do": todo, "findings": findings,
            "budget": budget(state), "diagnostics": diagnostics,
            "role_models": worker_models.role_summary(state)}


def render(value):
    lines = ["Done"]
    if value["preflight_complete"]:
        lines.append("- Prerequisites checked")
    lines.extend(f"- {item['pr']}: " + ("; ".join(item["steps"]) or "No completed steps")
                 for item in value["done"])
    lines.extend(["", "In progress", "- Run: " + value["condition"]])
    current = value["in_progress"]
    if current:
        name = ": ".join(item for item in (current["pr"], current["task"], current["stage"]) if item)
        lines.append("- " + name + ("" if current["reserved"] else " (next, not started)"))
        if current["review_roles"]:
            lines.append("- " + ", ".join(current["review_roles"]))
        counters = [f"{key} {current[key]}" for key in ("loop", "cycle") if key in current]
        if counters:
            lines.append("- " + ", ".join(counters))
        if "reported_categories" in current:
            lines.append("- Categories reported: " + (", ".join(current["reported_categories"]) or
                         "none observed") + ". " + current["review_acceptance"] + ".")
    for item in value["findings"]:
        counts = item["retained"]
        text = ("unknown (no reliable retained inventory)" if counts is None else
                ", ".join(f"{counts[key]} {key.replace('_', ' ')}"
                          for key in ("unresolved", "pending", "fixed", "counted_only")) +
                " (retained inventory, not a new review)")
        lines.append(f"- {item['pr']} findings: {text}")
        lines.append(f"- {item['pr']}: {item['acceptance']}")
    if any(value["diagnostics"][key] for key in (
            "progress_unavailable", "report_rejected", "native_stopped")):
        lines.append("- Monitoring or worker error observed; inspect private diagnostics")
    lines.extend(["", "Still to do"])
    lines.extend(f"- {item['pr']}: " + (" -> ".join(item["steps"]) or "No remaining planned stages") +
                 (" (waiting)" if item["waiting"] else "") for item in value["still_to_do"])
    allowance = value["budget"]
    calls = allowance["review_calls"]
    lines.extend(["", "Budget",
                  f"- Assignments: {allowance['assignments']['consumed']}/{allowance['assignments']['limit']} consumed",
                  f"- Review calls: {calls['observed']} observed consumed/reserved; "
                  f"{calls['limit_per_review']} allowed per review"])
    if calls["unobserved_reviews"]:
        lines.append(f"- Review calls unknown for {calls['unobserved_reviews']} review(s); total is incomplete")
    if calls["current"] is not None:
        lines.append(f"- Current review: {calls['current']}/{calls['limit_per_review']} calls consumed/reserved")
    lines.append(f"- Per-review limits: {allowance['review_loops']} loops, "
                 f"{allowance['fix_cycles']} fix cycles per loop")
    lines.append("- Model tokens, cost and native retries are not measured")
    lines.extend(["", "Worker models"])
    grouped = {}
    for role, choice in value["role_models"].items():
        label = choice["selected_model"] or choice["resolution"]
        if choice["selected_effort"] is not None:
            label += "; requested effort: " + choice["selected_effort"]
        else:
            label += "; native effort (no override)"
        if choice["observed_models"]:
            label += "; observed during this run: " + ", ".join(choice["observed_models"])
        else:
            label += "; actual model unknown"
        if choice["observation_error"]:
            label += "; some model records unavailable"
        grouped.setdefault(label, []).append(role_name(role))
    lines.extend("- " + ", ".join(roles) + ": " + label for label, roles in grouped.items())
    return "\n".join(lines)
