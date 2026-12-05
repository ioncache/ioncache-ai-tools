"""Run-scoped worker overrides and configured model restrictions."""

from pathlib import Path
import re

import development_manifest as plan
import development_models as models
import plugin_config


FEATURE = "autonomous-development-model-policy"


def enabled(settings):
    return FEATURE in settings.catalog and FEATURE not in settings.disabled


def configuration(execution):
    if "model_requests" not in execution:
        return
    approval = execution["model_requests"]
    plan.fields(approval, "store roles")
    plan.text(approval["store"])
    plan.require(Path(approval["store"]).is_absolute(), "Model requests require the absolute intended run store")
    roles = approval["roles"]
    plan.require(isinstance(roles, dict) and roles.keys() <= set(models.ROLES) - {"development-control"},
                 "Model requests must name active worker roles")
    for request in roles.values():
        plan.fields(request, "model effort instruction")
        models.native_value(request["model"])
        models.native_value(request["effort"])
        plan.text(request["instruction"])
        plan.require(request["model"] is not None or request["effort"] is not None,
                     "Configured defaults need no model request")
        for name in ("model", "effort"):
            value = request[name]
            plan.require(value is None or value.casefold() in request["instruction"].casefold(),
                         f"Retain the user-typed {name} in its original instruction, not a generated menu label")


def matches(model, names):
    return model is not None and any(re.search(
        r"(?<![a-z0-9])" + re.escape(name.casefold()) + r"(?![a-z0-9])", model.casefold())
        for name in names)


def restrictions(settings):
    return (settings.development_models if settings.development_models is not None else
            plugin_config.model_restrictions({}, complete=True))


def validate(execution, settings, *, store=None, launch=None):
    models.configuration(execution)
    if launch is not None:
        models.configuration({"provider": execution["provider"], "models": launch})
    normalized = models.review_choices(execution)
    review_choices = {role: normalized["roles"][name] for role, name in models.REVIEW_ROLES.items()}
    models.configuration({"provider": execution["provider"], "models": review_choices})
    if not enabled(settings):
        return
    policy = restrictions(settings)
    requests = execution.get("model_requests", {})
    maps = (execution.get("models", {}), review_choices, launch or {}, requests.get("roles", {}))
    for choices in maps:
        for role, choice in choices.items():
            model = choice.get("model")
            plan.require(not matches(model, policy.get("disallowed", [])),
                         f"Model {model!r} is disallowed for {role}. Remove that override and use "
                         "the configured subagent default; no worker was reserved by this check.")
            plan.require(not matches(model, policy.get("advisory_only", [])),
                         f"Model {model!r} is advisory-only, not a development worker. Omit the override. "
                         "A separate advisory consultation needs a specific user-authorized purpose.")
    if requests and store is not None:
        plan.require(Path(requests["store"]).resolve() == Path(store).resolve(),
                     "Model requests belong to another run. Use configured defaults by removing the "
                     "old requests and overrides from the new proposal; never transfer an approval.")
    for choices in maps[:3]:
        for role, choice in choices.items():
            request = requests.get("roles", {}).get(role, {})
            for name in ("model", "effort"):
                value = choice.get(name)
                plan.require(value is None or value == request.get(name),
                             f"An explicit {role} {name} requires a matching user-typed request for this run. "
                             "Remove unrequested model/effort values and prepare with configured defaults.")


def selection(execution, role, launch=None, *, configured=False, options=None):
    choice = dict(execution.get("models", {}).get(role) or (launch or {}).get(role) or
                  {"model": None, "effort": None, "fallback": "configured"})
    options = options if options is not None else models.review_choices(execution)
    override = options["roles"].get(models.REVIEW_ROLES.get(role), {})
    if override.get("model") is not None:
        choice.update(model=override["model"], effort=override.get("effort"))
    elif override.get("effort") is not None:
        choice["effort"] = override["effort"]
    if configured:
        choice.update(model=None, effort=None)
    return {key: choice[key] for key in ("model", "effort") if choice[key] is not None}


def role_summary(state):
    execution = state["manifest"]["configuration"]["execution"]
    active = state.get("active") or {}
    options = models.review_choices(execution)
    selected = {role: selection(execution, role, active.get("launch_models"),
                               configured=role in active.get("configured_model_fallbacks", []), options=options)
                for role in models.ROLES if role != "development-control"}
    for record in state.get("handoffs", {}).values():
        if record["assignment"] == active.get("id"):
            for job in record["spec"]["jobs"]:
                selected[job["role"]] = job["options"]
    observations, unavailable = models.observations(state, None, all_prs=True)
    return {role: {"selected_model": choice.get("model"), "selected_effort": choice.get("effort"),
                   "observed_models": sorted({item["actual_model"] for item in observations
                                              if item["role"] == role and item["actual_model"]}),
                   "observation_error": unavailable,
                   "resolution": "explicit request" if choice.get("model") else
                   "host configured subagent default (selected name not supplied)"}
            for role, choice in selected.items()}
