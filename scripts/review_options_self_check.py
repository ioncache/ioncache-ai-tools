#!/usr/bin/env python3
"""Exercise review option defaults, recovery, and read-only configuration in isolated homes."""

import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import review_options


HELPER = Path(__file__).with_name("review_options.py")


class ReviewOptionsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.root = self.home / "project"
        self.root.mkdir()
        self.env = {**os.environ, "HOME": str(self.home),
                    "COPILOT_HOME": str(self.home / ".copilot"),
                    "CODEX_HOME": str(self.home / ".codex"),
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    "PYTHONDONTWRITEBYTECODE": "1"}
        for key in list(self.env):
            if key.startswith(("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")):
                self.env.pop(key)

    def run_options(self, *args, cwd=None):
        return subprocess.run([sys.executable, "-B", str(HELPER), *args],
                              cwd=cwd or self.root, env=self.env,
                              capture_output=True, text=True)

    def write_settings(self, relative, features):
        path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"features": features}))
        return path

    def write_context(self, context):
        path = self.home / "review-context.json"
        path.write_text(json.dumps(context))
        return str(path)

    def test_defaults_need_no_prompt_and_write_nothing(self):
        before = sorted(self.home.rglob("*"))
        result = self.run_options("review-code")
        self.assertEqual(result.returncode, 0, result.stderr)
        options = json.loads(result.stdout)
        self.assertEqual(options["target"], [])
        self.assertEqual(options["effective_checks"], "source")
        self.assertEqual(options["effective_model_selection"], "auto")
        self.assertEqual(options["roles"]["lead"],
                         {"model": None, "effort": None, "fallback": "configured"})
        self.assertEqual(sorted(self.home.rglob("*")), before)

    def test_explicit_roles_preserve_other_defaults_and_literal_values(self):
        value = "provider/model;$(not-a-command)"
        options = review_options.parse_options("review-code", [
            "src/a file.py", "--lead-model", value, "src/b.py",
            "--reviewer-effort", "host-level", "--model-selection", "configured",
        ])
        self.assertEqual(options["target"], ["src/a file.py", "src/b.py"])
        self.assertEqual(options["roles"]["lead"],
                         {"model": value, "effort": None, "fallback": "fail"})
        self.assertEqual(options["roles"]["reviewer"]["fallback"], "fail")
        self.assertEqual(options["roles"]["validator"]["fallback"], "configured")
        self.assertEqual(options["specified"], ["lead_model", "model_selection", "reviewer_effort"])

    def test_targeted_checks_and_incremental_adjudication_have_independent_opt_outs(self):
        def options(*args):
            with mock.patch.dict(os.environ, self.env), mock.patch("os.getcwd", return_value=str(self.root)), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(review_options.main(["review-code", *args]), 0)
                return json.loads(output.getvalue())

        defaults = options()
        self.assertEqual(defaults["effective_checks"], "source")
        self.assertTrue(defaults["configuration"]["incremental_adjudication_enabled"])
        self.assertTrue(defaults["configuration"]["report_assembly_enabled"])
        self.assertTrue(defaults["configuration"]["partial_consolidation_enabled"])
        self.assertTrue(defaults["configuration"]["claim_sources_enabled"])
        self.assertTrue(defaults["configuration"]["setup_enabled"])
        self.assertTrue(defaults["configuration"]["native_report_correction_enabled"])
        self.assertTrue(defaults["configuration"]["claude_auto_permissions_enabled"])
        self.assertEqual(options("--checks", "source")["effective_checks"], "source")
        self.assertEqual(options("--checks", "targeted")["effective_checks"], "targeted")
        self.write_settings("project/.github/copilot/ioncache-ai-tools.local.json",
                            {"review-targeted-checks": False})
        opted_out = options("--checks", "targeted")
        self.assertEqual(opted_out["effective_checks"], "source")
        self.assertTrue(opted_out["configuration"]["incremental_adjudication_enabled"])
        self.write_settings("project/.github/copilot/ioncache-ai-tools.local.json",
                            {"review-incremental-adjudication": False})
        aggregate = options()
        self.assertEqual(aggregate["effective_checks"], "source")
        self.assertFalse(aggregate["configuration"]["incremental_adjudication_enabled"])
        self.assertTrue(aggregate["configuration"]["report_assembly_enabled"])
        self.write_settings("project/.github/copilot/ioncache-ai-tools.local.json",
                            {"review-report-assembly": False})
        manual = options()
        self.assertFalse(manual["configuration"]["report_assembly_enabled"])
        self.assertTrue(manual["configuration"]["incremental_adjudication_enabled"])
        self.assertEqual(manual["effective_checks"], "source")
        self.assertTrue(manual["configuration"]["work_progress_enabled"])
        self.write_settings("project/.github/copilot/ioncache-ai-tools.local.json",
                            {"review-work-progress": False})
        progress_off = options()
        self.assertFalse(progress_off["configuration"]["work_progress_enabled"])
        self.assertTrue(progress_off["configuration"]["run_log_enabled"])
        self.assertTrue(progress_off["configuration"]["incremental_adjudication_enabled"])
        self.write_settings("project/.github/copilot/ioncache-ai-tools.local.json",
                            {"review-partial-consolidation": False})
        strict = options()
        self.assertFalse(strict["configuration"]["partial_consolidation_enabled"])
        self.assertTrue(strict["configuration"]["report_assembly_enabled"])
        self.assertTrue(strict["configuration"]["work_progress_enabled"])
        self.write_settings("project/.github/copilot/ioncache-ai-tools.local.json",
                            {"review-claim-sources": False})
        claims_off = options()
        self.assertFalse(claims_off["configuration"]["claim_sources_enabled"])
        self.assertTrue(claims_off["configuration"]["work_progress_enabled"])
        self.assertTrue(claims_off["configuration"]["incremental_adjudication_enabled"])
        self.write_settings("project/.github/copilot/ioncache-ai-tools.local.json",
                            {"review-setup": False})
        setup_off = options()
        self.assertFalse(setup_off["configuration"]["setup_enabled"])
        self.assertTrue(setup_off["configuration"]["skill_enabled"])
        self.assertTrue(setup_off["configuration"]["run_log_enabled"])
        self.write_settings("project/.github/copilot/ioncache-ai-tools.local.json",
                            {"review-native-report-correction": False})
        correction_off = options()
        self.assertFalse(correction_off["configuration"]["native_report_correction_enabled"])
        self.assertTrue(correction_off["configuration"]["claim_sources_enabled"])
        self.assertTrue(correction_off["configuration"]["report_json_recovery_enabled"])
        self.assertTrue(correction_off["configuration"]["runner_enabled"])
        self.write_settings("project/.github/copilot/ioncache-ai-tools.local.json",
                            {"review-claude-auto-permissions": False})
        auto_off = options()
        self.assertFalse(auto_off["configuration"]["claude_auto_permissions_enabled"])
        self.assertTrue(auto_off["configuration"]["native_report_correction_enabled"])
        self.assertTrue(auto_off["configuration"]["runner_enabled"])
        for name in ("review-targeted-checks", "review-incremental-adjudication", "review-report-assembly",
                     "review-work-progress", "review-partial-consolidation", "review-claim-sources",
                     "review-setup", "review-native-report-correction", "review-claude-auto-permissions"):
            self.assertNotIn(name, aggregate["configuration"]["review_features"])

    def test_explicit_fallback_and_strategy(self):
        options = review_options.parse_options("review-code", [
            "--lead-model=chosen", "--lead-effort=high", "--validator-model=other",
            "--fallback=configured", "--strategy=specialists",
        ])
        self.assertEqual(options["roles"]["lead"]["fallback"], "configured")
        self.assertEqual(options["roles"]["validator"]["model"], "other")
        self.assertEqual(options["strategy"], "specialists")
        self.assertIn("fallback", options["specified"])

    def test_check_choices_survive_context_and_resume_without_implicit_execution(self):
        for skill in review_options.SKILLS:
            with self.subTest(skill=skill):
                options = review_options.parse_options(skill, [])
                self.assertEqual(options["checks"], "source")
                chosen = review_options.merge_context(options, {"choices": {
                    "checks": {"value": "targeted", "source": "User requested an isolated probe"}}})
                self.assertEqual(chosen["checks"], "targeted")
                explicit = review_options.parse_options(skill, ["--checks", "source"])
                self.assertEqual(review_options.merge_context(explicit, {"choices": {
                    "checks": {"value": "targeted", "source": "Earlier user preference"}}})["checks"], "source")
        saved = review_options.parse_options("review-validate-fix-loop", ["--checks", "targeted"])
        resumed = review_options.parse_options("review-validate-fix-loop", ["--resume", "saved-ledger"])
        self.assertEqual(review_options.merge_context(resumed, {"saved": saved})["checks"], "targeted")
        del saved["checks"]
        self.assertEqual(review_options.merge_context(resumed, {"saved": saved})["checks"], "source")

    def test_run_details_changes_presentation_and_survives_resume_without_changing_roles(self):
        for skill in review_options.SKILLS:
            default = review_options.parse_options(skill, [])
            detailed = review_options.parse_options(skill, ["--run-details"])
            self.assertFalse(default["run_details"])
            self.assertTrue(detailed["run_details"])
            self.assertEqual(default["roles"], detailed["roles"])
            self.assertEqual(detailed["specified"], ["run_details"])
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                review_options.parse_options(skill, ["--run-details", "--run-details"])
        saved = review_options.parse_options("review-validate-fix-loop", ["--run-details"])
        resumed = review_options.parse_options("review-validate-fix-loop", ["--resume", "saved-ledger"])
        self.assertTrue(review_options.merge_context(resumed, {"saved": saved})["run_details"])
        changed = review_options.merge_context(resumed, {"saved": saved, "choices": {
            "run_details": {"value": False, "source": "User requested the compact report"}}})
        self.assertFalse(changed["run_details"])
        del saved["run_details"]
        self.assertFalse(review_options.merge_context(resumed, {"saved": saved})["run_details"])
        with self.assertRaisesRegex(ValueError, "boolean"):
            review_options.validate_values("review-code", {"run_details": "true"})

    def test_strategy_resolution_is_deterministic_without_losing_requested_values(self):
        for skill in review_options.SKILLS:
            for requested in (None, "auto", "specialists", "sweep-first"):
                with self.subTest(skill=skill, strategy=requested):
                    args = [] if requested is None else ["--strategy", requested]
                    result = self.run_options(skill, *args)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    options = json.loads(result.stdout)
                    self.assertEqual(options["strategy"], requested or "auto")
                    expected = "sweep-first" if requested == "sweep-first" else "specialists"
                    self.assertEqual(options["effective_strategy"], expected)
                    self.assertEqual(options["option_sources"]["strategy"],
                                     "default" if requested is None else "invocation")

    def test_resume_recomputes_strategy_after_context_and_invocation_overrides(self):
        saved = review_options.parse_options("review-validate-fix-loop", [
            "--strategy", "sweep-first", "--lead-model", "chosen",
        ])
        saved["effective_strategy"] = "obsolete-allocation"
        context = self.write_context({"saved": saved, "choices": {
            "strategy": {"value": "auto", "source": "User selected the default strategy"},
        }})
        args = ("--context", context, "review-validate-fix-loop", "--resume", "saved-ledger")
        result = self.run_options(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        options = json.loads(result.stdout)
        self.assertEqual((options["strategy"], options["effective_strategy"]), ("auto", "specialists"))
        self.assertEqual(options["option_sources"]["strategy"], "User selected the default strategy")
        self.assertEqual(options["roles"]["lead"]["model"], "chosen")
        result = self.run_options(*args, "--strategy", "sweep-first")
        self.assertEqual(result.returncode, 0, result.stderr)
        options = json.loads(result.stdout)
        self.assertEqual((options["strategy"], options["effective_strategy"]), ("sweep-first", "sweep-first"))
        self.assertEqual(options["option_sources"]["strategy"], "invocation")
        saved.pop("effective_strategy")
        context = self.write_context({"saved": saved})
        options = json.loads(self.run_options(
            "--context", context, "review-validate-fix-loop", "--resume", "old-ledger",
        ).stdout)
        self.assertEqual(options["effective_strategy"], "sweep-first")

    def test_invalid_arguments_do_not_start_work_and_help_remains_reachable(self):
        cases = [
            ["--non-interactive"], ["--main-model", "chosen"], ["--lead-m", "chosen"],
            ["--lead-model", ""], ["--lead-model", " chosen"], ["--lead-model", "a\nb"],
            ["--lead-model", "one", "--lead-model", "two"],
            ["--strategy", "auto", "--strategy=specialists"], ["--fallback", "silent"],
            ["--model-selection", "guess"], ["--max-loops", "3"], ["--lead-effort"],
        ]
        for args in cases:
            with self.subTest(args=args):
                result = self.run_options("review-code", *args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
        help_result = self.run_options("review-code", "--help")
        self.assertEqual(help_result.returncode, 0)
        self.assertIn("--validator-effort", help_result.stdout)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(self.run_options("review-code", "branch").returncode, 0)
        self.assertEqual(self.run_options("review-code", "--main-model=x").returncode, 2)

    def test_loop_limits_and_resume_identify_only_explicit_overrides(self):
        options = review_options.parse_options("review-validate-fix-loop", [
            "branch", "--max-loops", "4", "--max-fix-cycles", "2",
            "--reviewer-model", "chosen",
        ])
        self.assertEqual((options["max_loops"], options["max_fix_cycles"]), (4, 2))
        resumed = review_options.parse_options("review-validate-fix-loop", [
            "--resume", ".review-loop/run/REVIEW_LEDGER.json", "--lead-effort", "high",
        ])
        self.assertEqual(resumed["specified"], ["lead_effort", "resume"])
        for args in (["--resume", "saved", "branch"], ["--resume", "saved", "--max-loops", "3"],
                     ["--max-loops", "0"], ["--max-fix-cycles", "-1"], ["--max-loops", "many"]):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    review_options.parse_options("review-validate-fix-loop", args)
                self.assertEqual(error.exception.code, 2)

    def test_auto_opt_out_is_independent_at_the_host_project_cwd(self):
        subprocess.run(["git", "init", "-q", str(self.root)], env=self.env, check=True)
        nested = self.root / "src"
        nested.mkdir()
        path = self.write_settings("project/src/.codex/ioncache-ai-tools.local.json",
                                   {"review-auto-model-selection": False})
        original = path.read_bytes()
        result = self.run_options("review-code", "--lead-model", "chosen", cwd=nested)
        self.assertEqual(result.returncode, 0, result.stderr)
        options = json.loads(result.stdout)
        self.assertEqual(options["effective_model_selection"], "configured")
        self.assertEqual(options["effective_strategy"], "specialists")
        self.assertTrue(options["configuration"]["skill_enabled"])
        self.assertEqual(options["roles"]["lead"]["model"], "chosen")
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list(path.parent.glob("*.lock")), [])
        self.assertEqual(options["configuration"]["project"], str(nested.resolve()))

    def test_host_union_and_project_override_match_plugin_settings(self):
        self.write_settings(".copilot/ioncache-ai-tools.local.json",
                            {"review-auto-model-selection": False})
        self.write_settings("project/.github/copilot/ioncache-ai-tools.local.json",
                            {"review-auto-model-selection": True})
        self.assertEqual(json.loads(self.run_options("review-code").stdout)
                         ["effective_model_selection"], "auto")
        self.write_settings(".claude/ioncache-ai-tools.local.json",
                            {"review-auto-model-selection": False, "skill:review-code": False})
        options = json.loads(self.run_options("review-code").stdout)
        self.assertEqual(options["effective_model_selection"], "configured")
        self.assertFalse(options["configuration"]["skill_enabled"])

    def test_review_categories_are_independent_of_writing_skill_opt_outs(self):
        self.write_settings(".copilot/ioncache-ai-tools.local.json", {
            "skill:security": False, "skill:documentation-writing": False,
            "review-comments": False,
        })
        options = json.loads(self.run_options("review-code").stdout)
        features = options["configuration"]["review_features"]
        self.assertTrue(features["review-security"])
        self.assertTrue(features["review-documentation"])
        self.assertFalse(features["review-comments"])
        self.assertNotIn("review-report-json-recovery", features)
        self.assertTrue(options["configuration"]["auto_selection_enabled"])
        self.write_settings("project/.github/copilot/ioncache-ai-tools.local.json",
                            {"review-comments": True})
        self.assertTrue(json.loads(self.run_options("review-code").stdout)
                        ["configuration"]["review_features"]["review-comments"])

    def test_malformed_configuration_is_not_overwritten_and_help_still_works(self):
        path = self.write_settings(".codex/ioncache-ai-tools.local.json", {})
        path.write_text("{bad")
        result = self.run_options("review-code")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("configuration unavailable", result.stderr)
        self.assertEqual(path.read_text(), "{bad")
        self.assertEqual(self.run_options("review-code", "--help").returncode, 0)
        path.write_text('{"features":{}}')
        self.assertEqual(self.run_options("review-code").returncode, 0)

    def test_package_project_overrides_match_hook_resolution(self):
        subprocess.run(["git", "init", "-q", str(self.root)], env=self.env, check=True)
        package = self.root / "packages" / "api"
        self.write_settings(".copilot/ioncache-ai-tools.local.json", {
            "review-auto-model-selection": False, "skill:review-code": False,
        })
        self.write_settings("project/packages/api/.github/copilot/ioncache-ai-tools.local.json", {
            "review-auto-model-selection": True, "skill:review-code": True,
        })
        options = json.loads(self.run_options("review-code", cwd=package).stdout)
        with mock.patch.dict(os.environ, self.env):
            hook = review_options.plugin_config.feature_settings({
                "cwd": str(package), "_ioncache_harness": "copilot",
            })
        self.assertNotIn("review-auto-model-selection", hook.disabled)
        self.assertNotIn("skill:review-code", hook.disabled)
        self.assertTrue(options["configuration"]["skill_enabled"])
        self.assertEqual(options["effective_model_selection"], "auto")

    def test_conversational_choices_use_explicit_fallback_and_flags_take_precedence(self):
        context = self.write_context({"choices": {
            "reviewer_model": {"value": "chosen", "source": "User explicitly selected chosen"},
            "validator_effort": {"value": "high", "source": "User explicitly selected high effort"},
        }})
        result = self.run_options("--context", context, "review-code")
        options = json.loads(result.stdout)
        self.assertEqual(options["roles"]["reviewer"], {
            "model": "chosen", "effort": None, "fallback": "fail",
        })
        self.assertEqual(options["roles"]["validator"]["fallback"], "fail")
        self.assertEqual(options["roles"]["lead"]["fallback"], "configured")
        self.assertIn("User explicitly", options["option_sources"]["reviewer_model"])
        result = self.run_options("--context", context, "review-code",
                                  "--reviewer-model", "override", "--fallback", "configured")
        options = json.loads(result.stdout)
        self.assertEqual(options["roles"]["reviewer"]["model"], "override")
        self.assertEqual(options["roles"]["reviewer"]["fallback"], "configured")
        self.assertEqual(options["option_sources"]["reviewer_model"], "invocation")

    def test_resume_recomputes_fallback_policy_and_configuration(self):
        saved = review_options.parse_options("review-validate-fix-loop", [
            "--reviewer-model", "chosen", "--reviewer-effort", "high", "--fallback", "configured",
        ])
        saved["effective_model_selection"] = "auto"
        saved["configuration"] = {"auto_selection_enabled": True}
        context = self.write_context({"saved": saved})
        args = ("--context", context, "review-validate-fix-loop", "--resume", "saved-ledger")
        result = self.run_options(*args, "--model-selection", "configured", "--fallback", "fail")
        options = json.loads(result.stdout)
        self.assertEqual(options["model_selection"], "configured")
        self.assertEqual(options["effective_model_selection"], "configured")
        self.assertEqual(options["roles"]["reviewer"],
                         {"model": "chosen", "effort": "high", "fallback": "fail"})
        self.assertIsNone(options["max_loops"])
        self.assertIsNone(options["max_fix_cycles"])
        self.write_settings("project/.codex/ioncache-ai-tools.local.json",
                            {"review-auto-model-selection": False})
        options = json.loads(self.run_options(*args).stdout)
        self.assertEqual(options["model_selection"], "auto")
        self.assertEqual(options["effective_model_selection"], "configured")
        self.assertEqual(options["roles"]["reviewer"]["model"], "chosen")

    def test_posting_defaults_off_and_records_invocation_sources(self):
        options = json.loads(self.run_options("review-code").stdout)
        self.assertEqual((options["post_comments"], options["post_sensitive"]), (False, "private"))
        self.assertFalse(options["effective_post_comments"])
        self.assertFalse(options["stage_posting"])
        self.assertEqual(options["option_sources"]["post_comments"], "default")
        result = self.run_options("review-code", "--post-comments", "--post-sensitive", "none")
        self.assertEqual(result.returncode, 0, result.stderr)
        options = json.loads(result.stdout)
        self.assertTrue(options["effective_post_comments"])
        self.assertTrue(options["stage_posting"])
        self.assertEqual(options["post_sensitive"], "none")
        self.assertEqual(options["option_sources"]["post_sensitive"], "invocation")
        self.assertEqual(options["specified"], ["post_comments", "post_sensitive"])
        loop = json.loads(self.run_options("review-validate-fix-loop").stdout)
        for name in ("post_comments", "post_sensitive", "effective_post_comments", "stage_posting"):
            self.assertNotIn(name, loop)
            self.assertNotIn(name, loop["option_sources"])

    def test_posting_argument_errors_start_nothing(self):
        for args in (["--post-comments", "--post-comments"], ["--post-sensitive", "public"],
                     ["--post-sensitive", "all"], ["--post-comments=yes"]):
            with self.subTest(args=args):
                result = self.run_options("review-code", *args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
        result = self.run_options("review-code", "--post-sensitive", "all")
        self.assertIn("--post-sensitive needs --post-comments", result.stderr)
        self.assertIn("--post-sensitive", self.run_options("review-code", "--help").stdout)

    def test_posting_choices_are_typed_and_flags_take_precedence(self):
        context = self.write_context({"choices": {
            "post_comments": {"value": True, "source": "User asked to post the review comments"},
            "post_sensitive": {"value": "all", "source": "User asked to post every finding"},
        }})
        options = json.loads(self.run_options("--context", context, "review-code").stdout)
        self.assertTrue(options["effective_post_comments"])
        self.assertEqual(options["post_sensitive"], "all")
        self.assertIn("User asked", options["option_sources"]["post_comments"])
        options = json.loads(self.run_options("--context", context, "review-code",
                                              "--post-sensitive", "none").stdout)
        self.assertEqual(options["post_sensitive"], "none")
        self.assertEqual(options["option_sources"]["post_sensitive"], "invocation")
        cases = [
            {"post_comments": {"value": "true", "source": "User"}},
            {"post_comments": {"value": 1, "source": "User"}},
            {"post_sensitive": {"value": "public", "source": "User"}},
            {"post_comments": {"value": False, "source": "User declined posting"},
             "post_sensitive": {"value": "all", "source": "User"}},
        ]
        for choices in cases:
            with self.subTest(choices=choices):
                result = self.run_options("--context", self.write_context({"choices": choices}), "review-code")
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")

    def test_review_fix_loop_rejects_posting_flag_and_choice(self):
        self.assertEqual(self.run_options("review-validate-fix-loop", "--post-comments").returncode, 2)
        context = self.write_context({"choices": {
            "post_comments": {"value": True, "source": "User asked to post"},
        }})
        result = self.run_options("--context", context, "review-validate-fix-loop")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown review option", result.stderr)

    def test_posting_opt_out_reports_limitation_without_failing(self):
        options = json.loads(self.run_options("review-code").stdout)
        self.assertNotIn("review-post-comments", options["configuration"]["review_features"])
        self.write_settings(".claude/ioncache-ai-tools.local.json", {"review-post-comments": False})
        result = self.run_options("review-code", "--post-comments")
        self.assertEqual(result.returncode, 0, result.stderr)
        options = json.loads(result.stdout)
        self.assertTrue(options["post_comments"])
        self.assertFalse(options["configuration"]["post_comments_enabled"])
        self.assertFalse(options["effective_post_comments"])
        self.assertIn("review-post-comments is disabled", " ".join(options["option_limitations"]))
        self.assertNotIn("review-post-comments", options["configuration"]["review_features"])

    def test_context_errors_leave_help_and_corrected_invocations_reachable(self):
        self.assertEqual(self.run_options("review-validate-fix-loop", "--resume", "saved").returncode, 2)
        cases = [
            {"choices": {"unknown": {"value": "model", "source": "User"}}},
            {"choices": {"reviewer_model": {"value": 1, "source": "User"}}},
            {"choices": {"reviewer_model": {"value": "model", "source": ""}}},
            {"saved": {"skill": "review-code", "roles": {}}},
            {"unexpected": True},
        ]
        for context in cases:
            with self.subTest(context=context):
                path = self.write_context(context)
                result = self.run_options("--context", path, "review-code")
                self.assertEqual(result.returncode, 2)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(result.stdout, "")
        result = self.run_options("--context", "missing.json", "review-code", "--help")
        self.assertEqual(result.returncode, 0)
        path = self.write_context({"saved": None})
        result = self.run_options("--context", path, "review-validate-fix-loop", "--resume", "old-ledger")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["option_limitations"])

    def role_efforts(self, options):
        return {role: (choice["effort"], options["effort_sources"][role], choice["fallback"])
                for role, choice in options["roles"].items()}

    def test_full_depth_keeps_the_host_default_and_core_defaults_to_medium(self):
        full = review_options.parse_options("review-code", [])
        self.assertEqual((full["depth"], full["effort"]), ("full", None))
        self.assertEqual(set(self.role_efforts(full).values()), {(None, None, "configured")})
        core = review_options.parse_options("review-code", ["--depth", "core"])
        self.assertEqual(core["depth"], "core")
        self.assertEqual(set(self.role_efforts(core).values()), {("medium", "depth-default", "configured")})
        self.assertEqual(core["option_sources"]["depth"], "invocation")
        self.assertEqual(review_options.parse_options("review-code", ["--depth", "full"])["depth"], "full")
        solo = review_options.parse_options("review-code", ["--depth", "solo", "--reviewer-effort", "high"])
        self.assertEqual(self.role_efforts(solo), {
            "lead": ("medium", "depth-default", "configured"), "reviewer": ("high", "role", "fail"),
            "validator": ("medium", "depth-default", "configured")})

    def test_effort_precedence_and_fallback_follow_how_the_value_was_chosen(self):
        explicit = review_options.parse_options("review-code", ["--effort", "max"])
        self.assertEqual(set(self.role_efforts(explicit).values()), {("max", "effort", "fail")})
        override = review_options.parse_options("review-code", [
            "--depth", "core", "--effort", "high", "--reviewer-effort", "low"])
        self.assertEqual(self.role_efforts(override), {
            "lead": ("high", "effort", "fail"), "reviewer": ("low", "role", "fail"),
            "validator": ("high", "effort", "fail")})
        role_only = review_options.parse_options("review-code", ["--depth", "core", "--validator-effort", "high"])
        self.assertEqual(self.role_efforts(role_only), {
            "lead": ("medium", "depth-default", "configured"),
            "reviewer": ("medium", "depth-default", "configured"),
            "validator": ("high", "role", "fail")})
        forced = review_options.parse_options("review-code", ["--depth", "core", "--fallback", "fail"])
        self.assertEqual({row[2] for row in self.role_efforts(forced).values()}, {"fail"})

    def role_models(self, options):
        return {role: (choice["model"], options["model_sources"][role], choice["fallback"])
                for role, choice in options["roles"].items()}

    def test_model_flag_applies_to_every_role_and_role_flags_override_it(self):
        omitted = review_options.parse_options("review-code", [])
        self.assertEqual(set(self.role_models(omitted).values()), {(None, None, "configured")})
        explicit = review_options.parse_options("review-code", ["--model", "all"])
        self.assertEqual(set(self.role_models(explicit).values()), {("all", "model", "fail")})
        self.assertEqual(explicit["option_sources"]["model"], "invocation")
        override = review_options.parse_options("review-code", ["--model", "all", "--reviewer-model", "one"])
        self.assertEqual(self.role_models(override), {
            "lead": ("all", "model", "fail"), "reviewer": ("one", "role", "fail"),
            "validator": ("all", "model", "fail")})
        role_only = review_options.parse_options("review-code", ["--validator-model", "one"])
        self.assertEqual(self.role_models(role_only), {
            "lead": (None, None, "configured"), "reviewer": (None, None, "configured"),
            "validator": ("one", "role", "fail")})
        relaxed = review_options.parse_options("review-code", ["--model", "all", "--fallback", "configured"])
        self.assertEqual({row[2] for row in self.role_models(relaxed).values()}, {"configured"})
        loop = review_options.parse_options("review-validate-fix-loop", ["--model", "all"])
        self.assertEqual(set(self.role_models(loop).values()), {("all", "model", "fail")})

    def test_saved_model_choices_round_trip_and_resume_keeps_the_role_precedence(self):
        options = review_options.parse_options("review-code", ["--model", "all", "--reviewer-model", "one"])
        saved = review_options.review_values(options)
        self.assertEqual((saved["model"], saved["lead_model"], saved["reviewer_model"]), ("all", None, "one"))
        again = review_options.parse_options("review-code", review_options.option_arguments(saved))
        self.assertEqual(self.role_models(again), self.role_models(options))
        loop = review_options.parse_options("review-validate-fix-loop", ["--model", "all", "--lead-model", "one"])
        resumed = review_options.merge_context(
            review_options.parse_options("review-validate-fix-loop", ["--resume", "ledger"]), {"saved": loop})
        self.assertEqual(self.role_models(resumed), self.role_models(loop))
        replaced = review_options.merge_context(
            review_options.parse_options("review-validate-fix-loop", ["--resume", "ledger", "--model", "new"]),
            {"saved": loop})
        self.assertEqual(self.role_models(replaced), {
            "lead": ("one", "role", "fail"), "reviewer": ("new", "model", "fail"),
            "validator": ("new", "model", "fail")})
        older = {key: value for key, value in loop.items() if key not in ("model", "model_sources")}
        older["roles"] = {role: dict(choice, model="legacy" if role == "lead" else None)
                          for role, choice in loop["roles"].items()}
        legacy = review_options.merge_context(
            review_options.parse_options("review-validate-fix-loop", ["--resume", "ledger"]), {"saved": older})
        self.assertEqual(self.role_models(legacy)["lead"], ("legacy", "role", "fail"))
        self.assertEqual(self.role_models(legacy)["reviewer"], (None, None, "configured"))

    def test_saving_options_never_turns_a_depth_default_into_an_explicit_effort(self):
        core = review_options.parse_options("review-code", ["--depth", "core"])
        saved = review_options.review_values(core)
        self.assertEqual((saved["depth"], saved["effort"], saved["reviewer_effort"]), ("core", None, None))
        again = review_options.parse_options("review-code", review_options.option_arguments(saved))
        self.assertEqual(self.role_efforts(again), self.role_efforts(core))
        explicit = review_options.parse_options("review-code", ["--depth", "core", "--effort", "low"])
        self.assertEqual(review_options.review_values(explicit)["effort"], "low")

    def test_loop_resume_keeps_effort_and_accepts_options_saved_before_depth_existed(self):
        saved = review_options.parse_options("review-validate-fix-loop", ["--reviewer-effort", "high"])
        for key in ("depth", "effort"):
            saved.pop(key)
        saved.pop("effort_sources")
        resumed = review_options.merge_context(
            review_options.parse_options("review-validate-fix-loop", ["--resume", "ledger"]), {"saved": saved})
        self.assertEqual(resumed["depth"], "full")
        self.assertEqual(resumed["effort_sources"]["reviewer"], "role")
        self.assertIsNone(resumed["roles"]["lead"]["effort"])
        override = review_options.merge_context(
            review_options.parse_options("review-validate-fix-loop", ["--resume", "ledger", "--effort", "low"]),
            {"saved": saved})
        self.assertEqual(override["roles"]["lead"]["effort"], "low")
        self.assertEqual(override["roles"]["reviewer"]["effort"], "high")

    def test_reduced_depth_is_review_code_only_and_unknown_depths_are_rejected(self):
        for skill, depth in (("review-validate-fix-loop", "core"), ("review-validate-fix-loop", "solo"),
                             ("review-code", "light")):
            with self.subTest(skill=skill, depth=depth), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    review_options.parse_options(skill, ["--depth", depth])
        loop = review_options.parse_options("review-validate-fix-loop", ["--effort", "high"])
        self.assertEqual(loop["roles"]["reviewer"]["effort"], "high")


if __name__ == "__main__":
    unittest.main()
