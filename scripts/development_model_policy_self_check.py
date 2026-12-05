"""Offline model-policy recovery through the generated host handoffs."""

import copy
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import development_handoff as handoffs
import development_models as models
import development_run as run
import development_run_self_check as fixtures
import plugin_config
from self_check_support import run_main


class DevelopmentModelPolicyTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.DevelopmentRunTests(methodName="runTest")
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()

    def test_ordinary_prepare_inherits_host_defaults_without_a_model_question(self):
        f = self.fixture
        f.init()
        result = run_main(handoffs, ["prepare", str(f.store)], env=f.env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        batch = json.loads(result.stdout)
        job = run.load(f.store)["handoffs"][batch["batch"]]["spec"]["jobs"][0]
        self.assertEqual(job["options"], {})
        self.assertEqual(f.cli("status", f.store)["role_models"]["preflight"]["selected_model"], None)

    def test_copilot_native_arguments_omit_both_overrides_by_default(self):
        f = self.fixture
        f.plan["configuration"]["execution"]["provider"] = "copilot-workflows"
        f.init()
        batch = f.copilot_handoff("prepare")
        job = json.loads(Path(batch["script"]).read_bytes())["jobs"][0]
        self.assertEqual(job["native_options"], {})
        f.copilot_handoff("claim", "--batch", batch["batch"])
        self.assertEqual(f.cli("status", f.store)["consumed_assignments"], 1)

    def exercise_policy_change_after_prepare(self, provider, restriction):
        f = self.fixture
        f.plan["configuration"]["execution"]["provider"] = provider
        choice = {"model": "fixture-native", "effort": None, "fallback": "fail"}
        f.request_models({"preflight": choice})
        f.plan["configuration"]["execution"]["models"] = {"preflight": choice}
        f.init()
        helper = f.copilot_handoff if provider == "copilot-workflows" else f.handoff
        batch = helper("prepare")
        before = (f.store / "RUN.json").read_bytes()
        consumed = f.cli("status", f.store)["consumed_assignments"]
        with patch.dict(os.environ, f.env, clear=True):
            path = plugin_config.paths(f.root)["claude"][0]
        original = path.read_bytes()
        settings = json.loads(original)
        policy = settings.setdefault("development_models", {})
        policy[restriction] = [*policy.get(restriction, []), "fixture-native"]
        path.write_bytes(run.plan.encode(settings))
        rejected = helper("claim", "--batch", batch["batch"], ok=False)
        self.assertIn("disallowed" if restriction == "disallowed" else "advisory-only", rejected["error"])
        self.assertEqual((f.store / "RUN.json").read_bytes(), before)
        self.assertEqual(f.cli("status", f.store)["consumed_assignments"], consumed)
        self.assertEqual(run.load(f.store)["handoffs"][batch["batch"]]["status"], "prepared")
        path.write_bytes(original)
        helper("claim", "--batch", batch["batch"])
        saved = run.load(f.store)
        self.assertEqual(saved["handoffs"][batch["batch"]]["status"], "claimed")
        self.assertEqual(f.cli("status", f.store)["consumed_assignments"], 1)
        self.assertEqual(saved["handoffs"][batch["batch"]]["spec"]["jobs"][0]["options"],
                         {"model": "fixture-native"})

    def test_claude_claim_rechecks_disallowed_models_after_preparation(self):
        self.exercise_policy_change_after_prepare("claude-workflows", "disallowed")

    def test_copilot_claim_rechecks_advisory_only_models_after_preparation(self):
        self.exercise_policy_change_after_prepare("copilot-workflows", "advisory_only")

    def test_user_model_request_does_not_authorize_effort_and_cannot_move_to_another_run(self):
        f = self.fixture
        choice = {"model": "native-requested", "effort": None, "fallback": "fail"}
        f.request_models({"preflight": choice})
        f.plan["configuration"]["execution"]["models"] = {"preflight": choice}
        f.init()
        values = {role: {"model": None, "effort": None, "fallback": "configured"} for role in models.ROLES}
        values["preflight"] = {**choice, "effort": "high"}
        path = f.folder / "models.json"
        path.write_bytes(run.plan.encode(values))
        before = (f.store / "RUN.json").read_bytes()
        self.assertIn("user-typed", f.handoff("prepare", "--models-file", path, ok=False)["error"])
        successor = f.folder / "replacement"
        self.assertIn("another run", f.cli("validate", f.path, "--store", successor, ok=False))
        identity = f.cli("validate", f.path)["identity"]
        self.assertIn("another run", f.cli(
            "init", f.path, "--approved", identity, "--root", f.root, "--store", successor, ok=False))
        self.assertFalse(successor.exists())
        self.assertEqual((f.store / "RUN.json").read_bytes(), before)
        batch = f.handoff("prepare")
        self.assertEqual(f.claim_handoff(batch)[0]["options"], {"model": "native-requested"})
        summary = run.monitoring.summary(run.load(f.store))
        self.assertIn("native-requested; native effort (no override)", summary)

    def test_native_effort_validation_survives_review_overrides_and_policy_opt_out(self):
        f = self.fixture
        execution = f.plan["configuration"]["execution"]
        execution["review_options"] = {"reviewer_effort": "unsupported"}
        f.request_models({"reviewer": {"model": None, "effort": "unsupported"}})
        path = plugin_config.paths(f.root)["claude"][1]
        path.parent.mkdir(parents=True)
        path.write_bytes(run.plan.encode({"features": {"autonomous-development-model-policy": False}}))
        f.path.write_bytes(run.plan.encode(f.plan))
        self.assertIn("Effort must be", f.cli("validate", f.path, "--root", f.root, ok=False))
        execution["review_options"]["reviewer_effort"] = "high"
        f.request_models({"reviewer": {"model": None, "effort": "high"}})
        f.init()
        self.assertEqual(f.handoff("prepare")["action"], "launch")

    def test_disallowed_models_file_preserves_allowances_and_a_corrected_default_continues(self):
        f = self.fixture
        f.init()
        before = (f.store / "RUN.json").read_bytes()
        values = {role: {"model": None, "effort": None, "fallback": "configured"} for role in models.ROLES}
        path = f.folder / "models.json"
        for name in ("fable", "FABLE", "claude-fable-5-2", "provider/fable-5.2"):
            with self.subTest(model=name):
                values["preflight"]["model"] = name
                path.write_bytes(run.plan.encode(values))
                self.assertIn("disallowed", f.handoff("prepare", "--models-file", path, ok=False)["error"])
                self.assertEqual((f.store / "RUN.json").read_bytes(), before)
                self.assertFalse((f.store / "EXECUTOR.json").exists())
        values["preflight"]["model"] = "fablet"
        path.write_bytes(run.plan.encode(values))
        self.assertIn("user-typed", f.handoff("prepare", "--models-file", path, ok=False)["error"])
        self.assertEqual(f.handoff("prepare")["action"], "launch")

    def test_each_host_can_restrict_workers_without_disabling_unrelated_guards(self):
        f = self.fixture
        choice = {"model": "provider/advisor-2", "effort": None, "fallback": "fail"}
        f.request_models({"preflight": choice})
        f.plan["configuration"]["execution"]["models"] = {"preflight": choice}
        f.path.write_bytes(run.plan.encode(f.plan))
        for host, (_, path) in plugin_config.paths(f.root).items():
            with self.subTest(host=host):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(run.plan.encode({"development_models": {"advisory_only": ["advisor"]}}))
                error = f.cli("validate", f.path, "--root", f.root, ok=False)
                self.assertIn("advisory-only", error)
                settings = plugin_config.feature_settings({"cwd": str(f.root)})
                self.assertNotIn("no_broad_process_kill", settings.disabled)
                path.unlink()
        f.init()
        batch = f.handoff("prepare")
        self.assertEqual(f.claim_handoff(batch)[0]["options"], {"model": "provider/advisor-2"})

    def test_policy_opt_out_is_independent_and_never_enables_automatic_selection(self):
        f = self.fixture
        path = plugin_config.paths(f.root)["claude"][1]
        path.parent.mkdir(parents=True)
        path.write_bytes(run.plan.encode({"features": {"autonomous-development-model-policy": False}}))
        f.init()
        self.assertFalse(f.cli("status", f.store)["model_selection"]["enabled"])
        batch = f.handoff("prepare")
        self.assertEqual(f.claim_handoff(batch)[0]["options"], {})
        settings = plugin_config.feature_settings({"cwd": str(f.root)})
        self.assertNotIn("no_broad_process_kill", settings.disabled)
        execution = {"provider": "claude-workflows", "models": {
            "preflight": {"model": "fable", "effort": None, "fallback": "fail"}}}
        run.worker_models.validate(execution, settings)

    def test_unapproved_launch_map_is_rejected_before_reservation_and_default_recovers(self):
        f = self.fixture
        f.init()
        original = (f.store / "RUN.json").read_bytes()
        values = {role: {"model": None, "effort": None, "fallback": "configured"} for role in models.ROLES}
        values["preflight"].update(model="unrequested-model", effort="high")
        path = f.folder / "models.json"
        path.write_bytes(run.plan.encode(values))
        error = f.handoff("prepare", "--models-file", path, ok=False)
        self.assertIn("user-typed", error["error"])
        self.assertEqual((f.store / "RUN.json").read_bytes(), original)
        values["preflight"].update(model=None, effort=None)
        path.write_bytes(run.plan.encode(values))
        batch = f.handoff("prepare", "--models-file", path)
        self.assertEqual(f.claim_handoff(batch)[0]["options"], {})
        self.assertEqual(f.cli("status", f.store)["consumed_assignments"], 1)

    def test_disallowed_family_is_rejected_by_validate_including_review_options(self):
        f = self.fixture
        for location in ("models", "review_options"):
            with self.subTest(location=location):
                value = copy.deepcopy(f.plan)
                execution = value["configuration"]["execution"]
                if location == "models":
                    execution["models"] = {"implement": {"model": "claude-fable-5-2",
                                                          "effort": None, "fallback": "fail"}}
                else:
                    execution["review_options"] = {"reviewer_model": "FABLE"}
                f.path.write_bytes(run.plan.encode(value))
                self.assertIn("disallowed", f.cli("validate", f.path, ok=False))
        self.assertFalse(f.store.exists())
        f.init()
        self.assertEqual(f.handoff("prepare")["action"], "launch")


if __name__ == "__main__":
    unittest.main()
