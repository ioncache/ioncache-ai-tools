"""Versioned draft-first scheduling, distinct from review acceptance."""

import development_manifest as plan


VERSION = 2
REPORTING_ROLES = ("draft-status", "audit-incomplete")
PUBLISHING_ROLES = ("draft", "publish", "ready", "draft-status")
EXTERNAL_ROLES = ("commit", *PUBLISHING_ROLES, "refresh", "evidence",
                  "audit-initial", "audit-final", "audit-incomplete")


def enabled(state):
    return state.get("lifecycle", 1) == VERSION


def tasks(manifest, pr):
    records = plan.indexed(manifest["tasks"])
    return [records[key] for key in plan.dependency_order(records) if records[key]["pr"] == pr]


def steps(manifest, pr):
    result = [("prepare", None)]
    for task in tasks(manifest, pr):
        result.extend((role, task["id"]) for role in ("implement", "commit"))
    result.append(("draft", None))
    if manifest["permissions"].get("publish_audit", False):
        result.append(("audit-initial", None))
    result.extend((role, None) for role in ("review", "commit", "publish", "verify"))
    if manifest["permissions"]["screenshots"]:
        result.append(("evidence", None))
    if manifest["permissions"].get("publish_audit", False):
        result.append(("audit-final", None))
    result.append(("ready", None))
    return result


def reporting_steps(state):
    return ["draft-status"] + (["audit-incomplete"]
                               if state["manifest"]["permissions"].get("publish_audit", False) else [])


def dependency_heads(state, pr):
    records = plan.indexed(state["manifest"]["prs"])
    return {key: state["prs"][key].get("published", {}).get("commit")
            for key in records[pr]["dependencies"]}


def needs_refresh(state, pr):
    return dependency_heads(state, pr) != state["prs"][pr].get("dependency_heads", {})


def target_for(state, pr):
    progress = state["prs"][pr]
    if progress.get("incomplete"):
        reporting = reporting_steps(state)
        position = progress.get("reporting_position", 0)
        if progress.get("published") and position < len(reporting):
            return 1, (pr, reporting[position], None)
        return None
    sequence = steps(state["manifest"], pr)
    if progress["waiting"] or progress["position"] == len(sequence):
        return None
    if any(head is None for head in dependency_heads(state, pr).values()):
        return None
    role, task = sequence[progress["position"]]
    stage = int(progress["position"] > sequence.index(("draft", None)))
    if role == "review" and needs_refresh(state, pr):
        role = "refresh"
    return stage, (pr, role, task)


def target(state):
    if not state["preflight"]:
        return None, "preflight", None
    candidates = [target_for(state, key)
                  for key in plan.dependency_order(plan.indexed(state["manifest"]["prs"]))]
    available = [item for item in candidates if item is not None]
    return min(available, key=lambda item: item[0])[1] if available else None


def incomplete(state, pr, role, reason):
    progress = state["prs"][pr]
    progress["incomplete"] = {"role": role, "reason": reason}
    progress.setdefault("reporting_position", 0)
    progress["waiting"] = False


def retryable_failure(state, assignment):
    from development_replan import consumed

    limits = state["manifest"]["limits"]
    return (assignment["role"] not in REPORTING_ROLES and
            state["attempts"][assignment["key"]] < limits["attempts"] and
            consumed(state) + reporting_allowance(state) < limits["assignments"])


def reporting_allowance(state, prospective=None):
    count = 0
    for key, progress in state["prs"].items():
        if not progress.get("published") and key != prospective:
            continue
        if progress["position"] == len(steps(state["manifest"], key)):
            continue
        count += len(reporting_steps(state)) - progress.get("reporting_position", 0)
    return count


def outcome(state):
    if any(progress.get("incomplete") for progress in state["prs"].values()):
        return "incomplete"
    if any(progress["position"] < len(steps(state["manifest"], key))
           for key, progress in state["prs"].items()):
        return "waiting"
    return "completed"


def requires_review(state, assignment):
    if assignment["role"] == "commit":
        return assignment["task"] is None
    return assignment["role"] in ("publish", "verify", "ready", "evidence", "audit-final")


def verification_requirements(state, assignment):
    if assignment.get("controlled_finish"):
        if assignment["role"] != "fixer":
            return {}
    elif not enabled(state) or assignment["role"] not in ("implement", "review", "refresh", "verify"):
        return {}
    owned = tasks(state["manifest"], assignment["pr"])
    if assignment["role"] == "implement" and assignment["task"] != owned[-1]["id"]:
        owned = [task for task in owned if task["id"] == assignment["task"]]
        return {f"task:{task['id']}": task["checks"] for task in owned}
    pr = plan.indexed(state["manifest"]["prs"])[assignment["pr"]]
    return {**{f"task:{task['id']}": task["checks"] for task in owned},
            f"pr:{pr['id']}": pr["checks"]}
