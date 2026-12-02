"""Keep explicitly assigned review workers on their file-only handoff."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
from review_context import resolve

EVENT = "PreToolUse"
TOOLS = {
    "SendMessage", "send_message", "send_input", "write_agent", "read_agent", "list_agents",
    "send_session_message", "list_sessions", "create_session", "close_session",
    "Agent", "Task", "TaskStop", "task", "spawn_agent", "resume_agent", "close_agent", "stop_agent",
    "run_dynamic_workflow", "session_store_sql",
}


def matches(data):
    name = data.get("tool_name", "").rsplit(".", 1)[-1]
    if name in TOOLS:
        return True
    if name == "parallel":
        return any(item.get("recipient_name", "").rsplit(".", 1)[-1] in TOOLS
                   for item in data.get("tool_input", {}).get("tool_uses", [])
                   if isinstance(item, dict))
    return False


def check(data):
    if resolve(data) is None:
        return None
    return {
        "action": "deny",
        "message": "Review workers cannot message, inspect or control other agents. "
                   "Continue the assigned review, write its exact private result file, "
                   "and finish normally. Use the source-evidence cache for research; "
                   "the review coordinator collects the file after native completion.",
    }
