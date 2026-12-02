"""Attest the plugin source that actually executes a requested native startup hook."""

import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile


JOB_ENV = "IONCACHE_REVIEW_SOURCE_JOB"


def describe(root):
    root = Path(root).resolve(strict=True)
    files = {}
    for folder in ("scripts", "hooks", "skills", "agents", "config", ".github/plugin",
                   ".claude-plugin", ".codex-plugin"):
        for path in sorted((root / folder).rglob("*")):
            if path.suffix not in (".py", ".js", ".mjs", ".md", ".json", ".sh"):
                continue
            if not path.resolve().is_relative_to(root) or path.is_symlink():
                raise ValueError("Pinned plugin source must not escape through a symlink")
            if path.is_file():
                files[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    if ".github/plugin/plugin.json" not in files or "hooks/scripts/copilot_adapter.py" not in files:
        raise ValueError("Pinned plugin must contain the Copilot manifest and native adapter")
    identity = hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"root": str(root), "identity": identity, "files": files}


def read(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Native source evidence must be a regular file")
        body = stream.read(2 * 1024 * 1024 + 1)
    if len(body) > 2 * 1024 * 1024:
        raise ValueError("Native source evidence exceeds its size bound")
    return json.loads(body)


def capture(data, root):
    value = os.environ.get(JOB_ENV)
    if not value:
        return
    path = Path(value).absolute()
    job = read(path)
    if data["sessionId"] != job["session"]:
        raise ValueError("Native source request belongs to a different session")
    private, project = Path(job["private"]).resolve(), Path(job["root"]).resolve()
    if private.is_relative_to(project) or not path.parent.resolve().is_relative_to(private):
        raise ValueError("Native source receipt must stay in the assigned external private storage")
    receipt = {"schema": 1, "job": job["identity"], "session": data["sessionId"],
               "source": describe(root), "evidence": "Native Copilot sessionStart adapter execution"}
    destination = path.parent / "source-receipt.json"
    if destination.exists():
        if read(destination) != receipt:
            raise ValueError("Conflicting native source startup evidence")
        return
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=".source-receipt.",
                                         delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(receipt, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, destination)
        except FileExistsError:
            if read(destination) != receipt:
                raise ValueError("Conflicting native source startup evidence") from None
        descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def observation(job, directory):
    expected = job["profile"].get("plugin_source")
    if expected is None:
        return {"status": "unverified", "reason": "No explicit native plugin source was pinned"}
    try:
        try:
            value = read(Path(directory) / "source-receipt.json")
        except FileNotFoundError:
            return native_observation(job, directory)
        if value["job"] != job["identity"] or value["session"] != job["session"]:
            raise ValueError("Native startup receipt belongs to a different job/session")
        if value["source"] != expected or describe(expected["root"]) != expected:
            return {"status": "mismatch", "reason": "Loaded plugin source differs from the frozen source"}
        return {"status": "verified", "root": expected["root"], "identity": expected["identity"],
                "evidence": str(Path(directory) / "source-receipt.json")}
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"status": "unverified", "reason": str(error)}


def native_observation(job, directory):
    expected = job["profile"]["plugin_source"]
    if "skills/review-code/SKILL.md" not in expected["files"]:
        raise ValueError("Pinned inventory does not contain the reported review-code skill")
    path = Path(directory) / "stdout.jsonl"
    sessions, loaded = set(), set()
    with path.open("rb") as stream:
        while line := stream.readline(16 * 1024 * 1024 + 1):
            if len(line) > 16 * 1024 * 1024:
                raise ValueError("Native source event exceeds its size bound")
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            data = event.get("data") or {}
            if not isinstance(data, dict):
                raise ValueError("Malformed native source event data")
            if event.get("type") == "session.start":
                sessions.add(data["sessionId"])
            if event.get("type") == "session.skills_loaded":
                for skill in data.get("skills", []):
                    if not isinstance(skill, dict):
                        raise ValueError("Malformed native skill-load evidence")
                    if skill.get("commandName") == "ioncache-ai-tools:review-code" and skill.get("source") == "plugin":
                        loaded.add(skill["path"])
    if sessions != {job["session"]} or not loaded:
        raise ValueError("No matching native session skill-load evidence")
    if loaded != {str(Path(expected["root"]) / "skills/review-code/SKILL.md")} or describe(expected["root"]) != expected:
        return {"status": "mismatch", "reason": "Native loaded skill path or source bytes differ from the pin"}
    return {"status": "verified", "root": expected["root"], "identity": expected["identity"],
            "evidence": str(path),
            "method": "Native session.skills_loaded path with matching pre-launch/post-exit source hashes; "
                      "does not attest hook execution"}
