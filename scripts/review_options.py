#!/usr/bin/env python3
"""Normalize review skill arguments without launching agents or writing configuration."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks/scripts"))
import plugin_config


ROLES = ("lead", "reviewer", "validator")
SKILLS = ("review-code", "review-validate-fix-loop")
DEPTHS = ("full", "core", "solo")
# Effort applied to every role of a reduced-depth review when no flag sets one.
# `full` keeps the host/model default.
DEPTH_DEFAULT_EFFORT = {"full": None, "core": "medium", "solo": "medium"}
REVIEW_FIELDS = ("model_selection", "fallback", "strategy", "checks", "run_details", "depth", "effort", "model") + tuple(
    f"{role}_{setting}" for role in ROLES for setting in ("model", "effort")
)
# Posting is a review-code caller action, not a review choice: these fields are
# never forwarded to review phases or saved for loop resume like REVIEW_FIELDS.
POSTING_FIELDS = ("post_comments", "post_sensitive")
SENSITIVE_POLICIES = ("none", "private", "all")
POSTING_FEATURE = "review-post-comments"
NON_CATEGORY_FEATURES = ("review-auto-model-selection", POSTING_FEATURE, "review-known-issues",
                        "review-report-json-recovery", "review-records", "review-incremental-adjudication",
                        "review-pr-feedback",
                        "review-targeted-checks", "review-timing", "review-report-assembly",
                        "review-research-cache", "review-run-log", "review-worker-isolation",
                        "review-scoped-comment-operations",
                        "review-work-progress", "review-partial-consolidation", "review-claim-sources",
                        "review-setup", "review-dispatch", "review-comparison", "review-assessment-decisions",
                        "review-triage-ledger",
                        "review-handback-import",
                        "review-source-batches", "review-canonical-output", "review-runner", "review-source-languages",
                        "review-live-progress", "review-coverage-recovery", "review-native-report-correction",
                        "review-claude-auto-permissions", "review-contaminated-category-recovery",
                        "review-pr-source", "review-native-continuation", "review-publication-recovery")


class PostingConflict(ValueError):
    """Posting arguments that conflict after flags and choices are merged."""


def record_once(parser, namespace, dest, option_string):
    specified = set(getattr(namespace, "specified", ()))
    if dest in specified:
        parser.error(f"{option_string} may only be supplied once")
    specified.add(dest)
    namespace.specified = sorted(specified)


class Once(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        record_once(parser, namespace, self.dest, option_string)
        setattr(namespace, self.dest, values)


class OnceFlag(argparse.Action):
    def __init__(self, option_strings, dest, **kwargs):
        super().__init__(option_strings, dest, nargs=0, default=False, **kwargs)

    def __call__(self, parser, namespace, values, option_string=None):
        record_once(parser, namespace, self.dest, option_string)
        setattr(namespace, self.dest, True)


def nonempty(value):
    if not value.strip() or value != value.strip() or any(ord(c) < 32 for c in value):
        raise argparse.ArgumentTypeError("expected a nonempty value without surrounding whitespace or controls")
    return value


def positive(value):
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a positive integer") from None
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def parser_for(skill):
    parser = argparse.ArgumentParser(
        prog=f"review_options.py {skill}", allow_abbrev=False,
        description="Skill options. Defaults run without a setup prompt. Model names are host-specific.",
        epilog="This helper does not select models, grant permission, launch agents, or modify settings.",
    )
    parser.add_argument("target", nargs="*", help="scope; omitted means active PR or branch/local changes")
    parser.add_argument("--model-selection", choices=("auto", "configured"), default="auto",
                        action=Once, help="policy for unspecified roles (default: auto, subject to host authority)")
    parser.add_argument("--fallback", choices=("configured", "fail"), action=Once,
                        help="launch fallback (default: fail for explicit overrides, configured otherwise)")
    parser.add_argument("--strategy", choices=("auto", "sweep-first", "specialists"), default="auto",
                        action=Once, help="review order; auto uses isolated specialists, sweep-first changes order only")
    parser.add_argument("--checks", choices=("source", "targeted"), default="source", action=Once,
                        help="source-only by default; targeted opts into claim-directed isolated checks, "
                             "never automatic installs or routine suites")
    # The fix loop accepts a review only at full depth, so reduced depths are review-code only.
    parser.add_argument("--depth", choices=DEPTHS if skill == "review-code" else ("full",), default="full", action=Once,
                        help="full (default): every category. core: correctness, integration, security and "
                             "test-coverage only. solo: one combined reviewer. core and solo skip "
                             "project-specific categories and default to medium effort")
    parser.add_argument("--effort", type=nonempty, action=Once, metavar="LEVEL",
                        help="effort for every role; role-specific effort flags override it. Omitted: the host/model "
                             "default for full, medium for core and solo. Validate against the native host/model")
    parser.add_argument("--model", type=nonempty, action=Once, metavar="MODEL",
                        help="model for every role; role-specific model flags override it. Omitted roles use the "
                             "selection policy. Validate against the native host")
    parser.add_argument("--run-details", action=OnceFlag,
                        help="show per-agent timings, timeline and recorded waits after the compact runtime summary")
    for role in ROLES:
        parser.add_argument(f"--{role}-model", type=nonempty, action=Once, metavar="MODEL",
                            help=f"explicit {role} model; omitted roles use the selection policy")
        parser.add_argument(f"--{role}-effort", type=nonempty, action=Once, metavar="LEVEL",
                            help=f"explicit {role} effort; validate against the native host/model")
    if skill == "review-code":
        parser.add_argument("--post-comments", action=OnceFlag,
                            help="publish reportable findings as one COMMENT review on the reviewed PR")
        parser.add_argument("--post-sensitive", choices=SENSITIVE_POLICIES, default="private", action=Once,
                            help="sensitive findings: none, private (default: on public repositories, only those "
                                 "this pull request introduces), or all")
    if skill == "review-validate-fix-loop":
        parser.add_argument("--max-loops", type=positive, default=3, action=Once,
                            help="outer review limit (default: 3)")
        parser.add_argument("--max-fix-cycles", type=positive, default=3, action=Once,
                            help="correction limit per outer loop (default: 3)")
        parser.add_argument("--resume", type=nonempty, action=Once, metavar="LEDGER",
                            help="resume saved scope and limits, preserving unspecified review choices")
    return parser


def parse_options(skill, argv):
    parser = parser_for(skill)
    args = parser.parse_intermixed_args(argv)
    specified = getattr(args, "specified", [])
    if getattr(args, "resume", None) and (
        args.target or {"max_loops", "max_fix_cycles"}.intersection(specified)
    ):
        parser.error("--resume reuses the saved target and limits; omit target and limit arguments")
    options = {
        "skill": skill, "target": args.target,
        "specified": specified, "resume": getattr(args, "resume", None),
        "max_loops": None if getattr(args, "resume", None) else getattr(args, "max_loops", None),
        "max_fix_cycles": None if getattr(args, "resume", None) else getattr(args, "max_fix_cycles", None),
        "option_sources": {name: "invocation" if name in specified else "default"
                           for name in REVIEW_FIELDS + posting_fields(skill)},
    }
    options.update({name: getattr(args, name) for name in posting_fields(skill)})
    return apply_values(options, {name: getattr(args, name) for name in REVIEW_FIELDS})


def posting_fields(skill):
    return POSTING_FIELDS if skill == "review-code" else ()


def validate_posting_choice(name, value):
    if name == "post_comments" and type(value) is not bool:
        raise ValueError("expected true or false for post_comments")
    if name == "post_sensitive" and value not in SENSITIVE_POLICIES:
        raise ValueError(f"expected one of {', '.join(SENSITIVE_POLICIES)} for post_sensitive")


def role_effort(values, depth, role):
    """Resolve a role's effort and where it came from: role flag, --effort, depth default or the host default."""
    explicit = values.get(f"{role}_effort")
    if explicit:
        return explicit, "role"
    if values.get("effort"):
        return values["effort"], "effort"
    default = DEPTH_DEFAULT_EFFORT[depth]
    return default, "depth-default" if default else None


def role_model(values, role):
    """Resolve a role's model and where it came from: role flag, --model or the selection policy."""
    if values.get(f"{role}_model"):
        return values[f"{role}_model"], "role"
    if values.get("model"):
        return values["model"], "model"
    return None, None


def apply_values(options, values):
    depth = values.get("depth") or "full"
    result = {**options, **{name: values[name] for name in
                          ("model_selection", "fallback", "strategy", "checks", "run_details")},
              "depth": depth, "effort": values.get("effort"), "model": values.get("model")}
    result["effective_strategy"] = "specialists" if values["strategy"] == "auto" else values["strategy"]
    result["roles"], result["effort_sources"], result["model_sources"] = {}, {}, {}
    for role in ROLES:
        model, model_source = role_model(values, role)
        effort, effort_source = role_effort(values, depth, role)
        # A depth default is not a user's explicit choice: it must not turn a rejected launch into a failure.
        explicit = bool(model) or effort_source in ("role", "effort")
        # Role records keep their {model, effort, fallback} shape; other consumers validate it exactly.
        result["roles"][role] = {
            "model": model, "effort": effort,
            "fallback": values["fallback"] or ("fail" if explicit else "configured"),
        }
        result["effort_sources"][role] = effort_source
        result["model_sources"][role] = model_source
    return result


def review_values(options):
    """Explicit choices only, so saving and resuming never turns a depth default into an explicit effort."""
    roles, sources = options["roles"], options.get("effort_sources", {})
    model_sources = options.get("model_sources", {})
    return {
        **{name: options[name] for name in ("model_selection", "fallback", "strategy")},
        "checks": options.get("checks", "source"),
        "run_details": options.get("run_details", False),
        "depth": options.get("depth", "full"),
        "effort": options.get("effort"),
        "model": options.get("model"),
        # Options saved before --model existed only ever held explicit role models.
        **{f"{role}_model": roles[role]["model"] if model_sources.get(
            role, "role" if roles[role]["model"] else None) == "role" else None
           for role in ROLES},
        # Options saved before effort sources existed only ever held explicit role efforts.
        **{f"{role}_effort": roles[role]["effort"] if sources.get(
            role, "role" if roles[role]["effort"] else None) == "role" else None
           for role in ROLES},
    }


def option_arguments(values):
    argv = []
    for name, value in values.items():
        if name not in REVIEW_FIELDS:
            raise ValueError(f"unknown review option in context: {name}")
        if name == "run_details":
            if type(value) is not bool:
                raise ValueError("expected a boolean for run_details")
            if value:
                argv.append("--run-details")
            continue
        if value is None and name not in ("model_selection", "strategy", "depth"):
            continue
        if not isinstance(value, str):
            raise ValueError(f"expected a string for {name}")
        argv.append(f"--{name.replace('_', '-')}={value}")
    return argv


def validate_values(skill, values):
    return review_values(parse_options(skill, option_arguments(values)))


def merge_context(options, context):
    if not isinstance(context, dict) or set(context) - {"saved", "choices"}:
        raise ValueError("context must contain only saved options and/or resolved user choices")
    if options["resume"] and "saved" not in context:
        raise ValueError("resume needs --context with saved review options, or saved: null for an older run")
    values, sources = review_values(options), dict(options["option_sources"])
    posting = {name: options[name] for name in posting_fields(options["skill"])}
    saved = context.get("saved")
    if saved is not None:
        if not options["resume"] or not isinstance(saved, dict) or saved.get("skill") != options["skill"]:
            raise ValueError("saved review options require a matching resumed skill")
        try:
            values = validate_values(options["skill"], review_values(saved))
            saved_sources = saved.get("option_sources", {})
            sources = {name: saved_sources.get(name, "saved request; authority unverified") for name in REVIEW_FIELDS}
            if any(not isinstance(source, str) or not source.strip() for source in sources.values()):
                raise ValueError("saved option sources must be nonempty strings")
        except (KeyError, TypeError, AttributeError):
            raise ValueError("saved review options are incomplete or malformed") from None
    choices = context.get("choices", {})
    if not isinstance(choices, dict):
        raise ValueError("choices must map review option names to value/source objects")
    for name, choice in choices.items():
        if not isinstance(choice, dict) or set(choice) != {"value", "source"}:
            raise ValueError(f"choice {name} needs value and source")
        if not isinstance(choice["source"], str):
            raise ValueError(f"choice {name} source must be a nonempty string")
        nonempty(choice["source"])
        if name in posting_fields(options["skill"]):
            validate_posting_choice(name, choice["value"])
            posting[name] = choice["value"]
        else:
            validate_values(options["skill"], {name: choice["value"]})
            values[name] = choice["value"]
        sources[name] = choice["source"]
    for name in set(options["specified"]).intersection(REVIEW_FIELDS):
        values[name], sources[name] = review_values(options)[name], "invocation"
    for name in set(options["specified"]).intersection(posting):
        posting[name], sources[name] = options[name], "invocation"
    if posting and not posting["post_comments"] and sources["post_sensitive"] != "default":
        raise PostingConflict("--post-sensitive needs --post-comments or an explicit post_comments choice")
    limitations = ["Prior review options unavailable; using defaults and current explicit choices."] if (
        options["resume"] and saved is None
    ) else []
    return apply_values({**options, **posting, "option_sources": sources,
                         "option_limitations": limitations}, values)


def read_configuration(skill, project=None):
    project = str(Path(project or Path.cwd()).resolve())
    catalog = plugin_config.defaults()
    disabled = plugin_config.synchronize(project, catalog=catalog, persist=False, strict=True)
    return {
        "project": project,
        "skill_enabled": f"skill:{skill}" in catalog and f"skill:{skill}" not in disabled,
        "auto_selection_enabled": (
            "review-auto-model-selection" in catalog and "review-auto-model-selection" not in disabled
        ),
        "post_comments_enabled": POSTING_FEATURE in catalog and POSTING_FEATURE not in disabled,
        "known_issues_enabled": "review-known-issues" in catalog and "review-known-issues" not in disabled,
        "records_enabled": "review-records" in catalog and "review-records" not in disabled,
        "incremental_adjudication_enabled": "review-incremental-adjudication" in catalog and
        "review-incremental-adjudication" not in disabled,
        "targeted_checks_enabled": "review-targeted-checks" in catalog and "review-targeted-checks" not in disabled,
        "timing_enabled": "review-timing" in catalog and "review-timing" not in disabled,
        "report_assembly_enabled": "review-report-assembly" in catalog and "review-report-assembly" not in disabled,
        "partial_consolidation_enabled": "review-partial-consolidation" in catalog and
        "review-partial-consolidation" not in disabled,
        "research_cache_enabled": "review-research-cache" in catalog and "review-research-cache" not in disabled,
        "run_log_enabled": "review-run-log" in catalog and "review-run-log" not in disabled,
        "work_progress_enabled": "review-work-progress" in catalog and "review-work-progress" not in disabled,
        "claim_sources_enabled": "review-claim-sources" in catalog and "review-claim-sources" not in disabled,
        "setup_enabled": "review-setup" in catalog and "review-setup" not in disabled,
        "source_languages_enabled": "review-source-languages" in catalog and "review-source-languages" not in disabled,
        "pr_source_enabled": "review-pr-source" in catalog and "review-pr-source" not in disabled,
        "publication_recovery_enabled": "review-publication-recovery" in catalog and
        "review-publication-recovery" not in disabled,
        "input_reuse_enabled": "review-input-reuse" in catalog and "review-input-reuse" not in disabled,
        "dispatch_enabled": "review-dispatch" in catalog and "review-dispatch" not in disabled,
        "assessment_decisions_enabled": "review-assessment-decisions" in catalog and
        "review-assessment-decisions" not in disabled,
        "source_batches_enabled": "review-source-batches" in catalog and "review-source-batches" not in disabled,
        "canonical_output_enabled": "review-canonical-output" in catalog and "review-canonical-output" not in disabled,
        "runner_enabled": "review-runner" in catalog and "review-runner" not in disabled,
        "claude_auto_permissions_enabled": "review-claude-auto-permissions" in catalog and
        "review-claude-auto-permissions" not in disabled,
        "live_progress_enabled": "review-live-progress" in catalog and "review-live-progress" not in disabled,
        "coverage_recovery_enabled": "review-coverage-recovery" in catalog and
        "review-coverage-recovery" not in disabled,
        "contaminated_category_recovery_enabled": "review-contaminated-category-recovery" in catalog and
        "review-contaminated-category-recovery" not in disabled,
        "native_report_correction_enabled": "review-native-report-correction" in catalog and
        "review-native-report-correction" not in disabled,
        "native_continuation_enabled": "review-native-continuation" in catalog and
        "review-native-continuation" not in disabled,
        "report_json_recovery_enabled": "review-report-json-recovery" in catalog and
        "review-report-json-recovery" not in disabled,
        "worker_isolation_enabled": "review-worker-isolation" in catalog and "review-worker-isolation" not in disabled,
        "review_features": {name: name not in disabled for name in catalog
                            if name.startswith("review-") and name not in NON_CATEGORY_FEATURES},
    }


def configured_options(options, configuration):
    options = {**options, "configuration": configuration}
    options["effective_checks"] = options["checks"] if configuration["targeted_checks_enabled"] else "source"
    options["effective_model_selection"] = (
        options["model_selection"] if configuration["auto_selection_enabled"] else "configured"
    )
    if "post_comments" in options:
        options["effective_post_comments"] = options["post_comments"] and configuration["post_comments_enabled"]
        options["stage_posting"] = options["effective_post_comments"]
        if options["post_comments"] and not configuration["post_comments_enabled"]:
            options["option_limitations"] = options["option_limitations"] + [
                f"Posting was requested but {POSTING_FEATURE} is disabled; the review runs without posting."
            ]
    return options


def main(argv=None):
    control = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    control.add_argument("--context", type=Path, help="private JSON with saved options/resolved user choices")
    control.add_argument("skill", choices=SKILLS)
    control.add_argument("arguments", nargs=argparse.REMAINDER)
    args = control.parse_args(argv)
    options = parse_options(args.skill, args.arguments)
    try:
        context = json.loads(args.context.read_text()) if args.context else {}
        options = merge_context(options, context)
    except PostingConflict as error:
        print(f"review-options: {error}", file=sys.stderr)
        return 2
    except (OSError, ValueError, TypeError, argparse.ArgumentTypeError) as error:
        print(f"review-options: invalid option context: {error}", file=sys.stderr)
        return 2
    try:
        configuration = read_configuration(options["skill"])
    except (OSError, ValueError, TypeError) as error:
        print(f"review-options: configuration unavailable: {error}. "
              "Continue authorized work without this skill; do not infer model override permission.",
              file=sys.stderr)
        return 2
    print(json.dumps(configured_options(options, configuration), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
