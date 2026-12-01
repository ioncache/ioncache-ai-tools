"""Exercise review isolation through native-shaped hooks without launching models."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import copilot_adapter
import codex_adapter
import review_context
import rule_engine
from self_check_support import inprocess_hooks, run_main


class ReviewContextTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.project = self.home / "project"
        self.project.mkdir()
        self.private = self.home / "private"
        self.private.mkdir()
        env = patch.dict(os.environ, {
            "HOME": str(self.home), "XDG_CACHE_HOME": str(self.home / "cache"),
            "COPILOT_HOME": str(self.home / "copilot"), "CODEX_HOME": str(self.home / "codex"),
        })
        env.start()
        self.addCleanup(env.stop)
        packet = {"root": str(self.project), "snapshot": "snapshot", "result_file": str(self.private / "result.json"),
                  "research": {"directory": str(self.private / "research"), "root": str(self.project),
                               "snapshot": "snapshot", "run_id": "run"}}
        packet["identity"] = review_context.identity(packet)
        self.packet = self.private / "packet.json"
        self.packet.write_text(json.dumps(packet))
        self.prompt = review_context.MARKER + json.dumps(
            {"packet": str(self.packet), "role": "category-reviewer"}) + "\nReview only this packet."
        self.history = self.private / "events.jsonl"
        self.events = [
            {"type": "assistant.message", "data": {"toolRequests": [
                {"toolCallId": "launch", "name": "task", "arguments": {"prompt": self.prompt}}]}},
            {"type": "subagent.started", "agentId": "reviewer", "data": {"toolCallId": "launch"}},
        ]
        self.write_history()
        self.payload = {"sessionId": "session", "agentId": "reviewer", "parentAgentId": "session",
                        "cwd": str(self.project), "transcriptPath": str(self.history)}

    def write_history(self):
        self.history.write_text("".join(json.dumps(event) + "\n" for event in self.events))

    def tool(self, name, args=None, **overrides):
        with inprocess_hooks():
            return copilot_adapter.run_hook("preToolUse", {
                **self.payload, "toolName": name, "toolArgs": args or {}, **overrides})

    def test_native_child_cannot_message_but_can_finish_its_report(self):
        with inprocess_hooks():
            copilot_adapter.run_hook("subagentStart", self.payload)
        denied = self.tool("write_agent", {"scope": "siblings", "message": "candidate"})
        self.assertEqual(denied["permissionDecision"], "deny")
        self.assertIn("private result file", denied["permissionDecisionReason"])
        output = self.tool("create", {"path": str(self.private / "result.json"), "file_text": "{}"})
        self.assertIsNone(output)
        self.assertIsNone(self.tool("view", {"path": str(self.project)}))
        self.assertEqual(self.tool("send_session_message")["permissionDecision"], "deny")
        self.assertEqual(self.tool("multi_tool_use.parallel", {"tool_uses": [
            {"recipient_name": "functions.write_agent", "parameters": {"message": "candidate"}}]
        })["permissionDecision"], "deny")
        self.assertIsNone(self.tool("write_agent", agentId=None, parentAgentId=None))
        self.assertIsNone(self.tool("write_agent", agentId="unrelated"))

    def test_binding_survives_history_eviction_but_not_replaced_packet(self):
        context = review_context.resolve(self.payload, "copilot")
        self.assertEqual(context["role"], "category-reviewer")
        self.history.write_text("")
        self.assertEqual(review_context.resolve(self.payload, "copilot"), context)
        changed = json.loads(self.packet.read_text())
        changed["snapshot"] = "other"
        self.packet.write_text(json.dumps(changed))
        with self.assertRaisesRegex(ValueError, "identity changed"):
            review_context.resolve(self.payload, "copilot")

    def test_explicit_native_root_assignment_is_isolated_without_restricting_unmarked_roots(self):
        events = {
            "copilot": {"type": "user.message", "data": {"content": self.prompt}},
            "claude": {"type": "user", "message": {"content": self.prompt}},
            "codex": {"type": "response_item", "payload": {
                "role": "user", "content": [{"type": "input_text", "text": self.prompt}]}},
        }
        for harness, event in events.items():
            with self.subTest(harness=harness):
                self.history.write_text(json.dumps(event) + "\n")
                payload = {"session_id": "native-" + harness, "transcript_path": str(self.history)}
                self.assertEqual(review_context.resolve(payload, harness)["role"], "category-reviewer")
                self.history.write_text("{}\n")
                self.assertIsNone(review_context.resolve({**payload, "session_id": "ordinary"}, harness))
        self.events = [events["copilot"]]
        self.write_history()
        denied = self.tool("write_agent", agentId=None, parentAgentId=None)
        self.assertEqual(denied["permissionDecision"], "deny")
        self.assertIsNone(self.tool("create", {"path": str(self.private / "result.json"),
                                             "file_text": "{}"}, agentId=None, parentAgentId=None))

    def test_unmarked_launch_and_root_never_inherit_child_restriction(self):
        self.events[0]["data"]["toolRequests"][0]["arguments"]["prompt"] = "Ordinary implementation work"
        self.write_history()
        self.assertIsNone(review_context.resolve(self.payload, "copilot"))
        self.assertIsNone(review_context.resolve({**self.payload, "agentId": None}, "copilot"))
        self.assertIsNone(self.tool("write_agent"))

    def test_native_adapter_capture_reuses_source_without_worker_messages(self):
        settings = self.project / ".github" / "copilot" / "ioncache-ai-tools.local.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"features": {"docs-cache": False}}))
        second = json.loads(self.packet.read_text())
        second["result_file"] = str(self.private / "second-result.json")
        second["identity"] = review_context.identity(second)
        second_path = self.private / "second-packet.json"
        second_path.write_text(json.dumps(second))
        prompt = self.prompt.replace(str(self.packet), str(second_path))
        self.events.extend([
            {"type": "assistant.message", "data": {"toolRequests": [
                {"toolCallId": "second-launch", "name": "task", "arguments": {"prompt": prompt}}]}},
            {"type": "subagent.started", "agentId": "second", "data": {"toolCallId": "second-launch"}},
        ])
        self.write_history()
        args = {"url": "https://docs.example.invalid/reference", "max_length": 5000}
        self.assertIsNone(self.tool("web_fetch", args, toolCallId="fetch-1"))
        waiting = self.tool("web_fetch", args, agentId="second", toolCallId="fetch-2")
        self.assertIn("already in flight", waiting["permissionDecisionReason"])
        with inprocess_hooks():
            copilot_adapter.run_hook("postToolUse", {
                **self.payload, "toolName": "web_fetch", "toolArgs": args, "toolCallId": "fetch-1",
                "toolResult": {"resultType": "success", "textResultForLlm": "The default is false."},
            })
        hit = self.tool("web_fetch", args, agentId="second", toolCallId="fetch-3")
        self.assertIn("The default is false.", hit["permissionDecisionReason"])
        self.assertEqual(len(list((self.private / "research").glob("*.source.json"))), 1)
        self.assertEqual(self.tool("write_agent", agentId="second")["permissionDecision"], "deny")
        self.assertIsNone(self.tool("create", {"path": str(self.private / "second-result.json"),
                                              "file_text": "{}"}, agentId="second"))

    def test_opt_out_and_unavailable_context_leave_other_guards_intact(self):
        target = self.project / ".github" / "copilot" / "ioncache-ai-tools.local.json"
        target.parent.mkdir(parents=True)
        target.write_text(json.dumps({"features": {"review-worker-isolation": False}}))
        self.assertIsNone(self.tool("write_agent"))
        denied = self.tool("bash", {"command": "killall python"})
        self.assertEqual(denied["permissionDecision"], "deny")
        target.write_text(json.dumps({"features": {}}))
        self.history.write_text("broken\n")
        self.assertNotEqual((self.tool("write_agent") or {}).get("permissionDecision"), "deny")
        self.assertIsNone(self.tool("view", {"path": str(self.project)}))

    def test_same_role_policy_reaches_claude_and_codex_adapters(self):
        for harness in ("claude", "codex"):
            with self.subTest(harness=harness):
                payload = {"session_id": "session", "agent_id": "reviewer", "cwd": str(self.project),
                           "_ioncache_harness": harness, "tool_name": "SendMessage" if harness == "claude"
                           else "send_input", "tool_input": {"message": "candidate"}}
                binding = {"packet": str(self.packet), "role": "category-reviewer",
                           "native": [harness, "session", "reviewer"],
                           "identity": json.loads(self.packet.read_text())["identity"]}
                review_context.retain(review_context.registry_path(tuple(binding["native"])), binding)
                with inprocess_hooks():
                    if harness == "codex":
                        output = codex_adapter.run_hook("PreToolUse", payload)
                    else:
                        result = run_main(rule_engine, ["PreToolUse"], input=json.dumps(payload))
                        self.assertEqual(result.returncode, 0, result.stderr)
                        output = json.loads(result.stdout)
                decision = output["hookSpecificOutput"]
                self.assertEqual(decision["permissionDecision"], "deny")
                self.assertIn("finish normally", decision["permissionDecisionReason"])
                self.assertIsNone(review_context.resolve({**payload, "agent_id": None}, harness))


if __name__ == "__main__":
    unittest.main()
