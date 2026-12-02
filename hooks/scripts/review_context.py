"""Bind a native worker to its frozen, explicitly marked review assignment."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

from question_history import history_tail

MARKER = "IONCACHE_REVIEW_ASSIGNMENT="
ROLES = {"category-reviewer", "report-adjudicator", "finding-validator", "merge-adjudicator", "publication-inspector"}


def identity(value):
    content = {key: item for key, item in value.items() if key != "identity"}
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True).encode()).hexdigest()


def native_identity(data, harness=None):
    harness = harness or data.get("_ioncache_harness", "claude")
    session = data.get("sessionId") or data.get("session_id")
    agent = data.get("agentId") or data.get("agent_id")
    if not session:
        return None
    if not agent:
        if data.get("parentAgentId") or data.get("parent_agent_id"):
            return None
        agent = "root"
    if not all(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]+", value)
               for value in (session, agent)):
        raise ValueError("invalid native review identity")
    if harness == "copilot" and not data.get("sessionId"):
        session = session.removeprefix("copilot-")
    return harness, session, agent


def registry_path(native):
    root = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    key = hashlib.sha256(json.dumps(native).encode()).hexdigest()
    return root / "ioncache-ai-tools" / "review-workers" / f"{key}.json"


def descriptor(prompt):
    if not isinstance(prompt, str) or not prompt.startswith(MARKER):
        return None
    value = json.loads(prompt.split("\n", 1)[0][len(MARKER):])
    if (not isinstance(value, dict) or set(value) != {"packet", "role"}
            or value["role"] not in ROLES):
        raise ValueError("invalid review launch descriptor")
    return value


def packet_context(binding):
    path = Path(binding["packet"])
    if not path.is_absolute():
        raise ValueError("review packet path must be absolute")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > 4 * 1024 * 1024:
            raise ValueError("unsafe or oversized review packet")
        packet = json.load(stream)
    if packet.get("identity") != identity(packet):
        raise ValueError("review packet identity changed")
    if packet.get("role", "category-reviewer") != binding["role"]:
        raise ValueError("review role differs from its frozen packet")
    research = packet.get("research")
    if not isinstance(research, dict):
        raise ValueError("review packet has no run research binding")
    root = Path(packet["root"]).resolve()
    directory = Path(research["directory"])
    result = Path(packet["result_file"]).resolve()
    if (not directory.is_absolute() or directory.resolve().is_relative_to(root)
            or root.is_relative_to(directory.resolve())
            or result.is_relative_to(root) or research["root"] != packet["root"]
            or research["snapshot"] != packet["snapshot"]):
        raise ValueError("invalid private review research boundary")
    return {**research, "directory": str(directory.resolve()), "role": binding["role"],
            "packet_identity": packet["identity"], "result_file": str(result)}


def copilot_assignment(events, native):
    if native[2] == "root":
        for event in events:
            if event.get("type") == "user.message" and not event.get("agentId"):
                value = descriptor(event.get("data", {}).get("content"))
                if value is not None:
                    return value
        return None
    start = next((event for event in reversed(events)
                  if event.get("type") == "subagent.started" and event.get("agentId") == native[2]), None)
    if start is None:
        return None
    call = start["data"]["toolCallId"]
    for event in reversed(events):
        if event.get("type") != "assistant.message":
            continue
        for request in event.get("data", {}).get("toolRequests", []):
            if request.get("toolCallId") == call and request.get("name") == "task":
                return descriptor(request.get("arguments", {}).get("prompt"))
    return None


def transcript_assignment(events, native):
    for event in events:
        if native[0] == "claude":
            expected = None if native[2] == "root" else native[2]
            if event.get("agentId") != expected or event.get("type") != "user":
                continue
            message = event.get("message", {})
            content = message.get("content")
            if isinstance(content, list):
                content = "\n".join(item.get("text", "") for item in content if item.get("type") == "text")
        else:
            payload = event.get("payload", {})
            if event.get("type") != "response_item" or payload.get("role") != "user":
                continue
            content = payload.get("content")
            content = "\n".join(item.get("text", "") for item in content or []
                                if item.get("type") == "input_text")
        value = descriptor(content)
        if value is not None:
            return value
    return None


def discover(data, native):
    path = data.get("agent_transcript_path") or data.get("transcriptPath") or data.get("transcript_path")
    if native[0] == "copilot" and not path:
        path = Path(os.environ.get("COPILOT_HOME") or Path.home() / ".copilot") / \
            "session-state" / native[1] / "events.jsonl"
    if not path:
        return None
    lines, _ = history_tail(path)
    events = [json.loads(line) for line in lines if line.strip()]
    if native[0] == "copilot":
        return copilot_assignment(events, native)
    return transcript_assignment(events, native)


def retain(path, binding):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor_fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(descriptor_fd, "w") as stream:
            json.dump(binding, stream)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def resolve(data, harness=None):
    native = native_identity(data, harness)
    if native is None:
        return None
    path = registry_path(native)
    try:
        lines, _ = history_tail(path, 16 * 1024)
        binding = json.loads("\n".join(lines))
        if binding["native"] != list(native):
            raise ValueError("review binding belongs to another worker")
    except FileNotFoundError:
        launch = discover(data, native)
        if launch is None:
            return None
        context = packet_context(launch)
        binding = {**launch, "native": list(native), "identity": context["packet_identity"]}
        retain(path, binding)
        return context
    context = packet_context(binding)
    if context["packet_identity"] != binding["identity"]:
        raise ValueError("bound review packet was replaced")
    return context


def main():
    from plugin_config import enabled
    try:
        data = json.load(sys.stdin)
        if not (enabled("review-worker-isolation", data) or enabled("review-research-cache", data)):
            return
        resolve(data)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"systemMessage": f"review-context unavailable: {error}; "
                          "retain native restrictions and continue permitted work."}))


if __name__ == "__main__":
    main()
