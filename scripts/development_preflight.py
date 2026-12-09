#!/usr/bin/env python3
"""Collect mechanical evidence for the existing development preflight role."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4

import development_audit as audit
import development_manifest as plan
import development_operations as operations
import development_stacks as stacks
import review_ledger as ledger


FEATURE = "autonomous-development-preflight-evidence"
ERRORS = (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired)


class Probes:
    def __init__(self):
        self.records = []

    def command(self, root, argv):
        entry = {"argv": argv, "cwd": str(root), "observed_at": datetime.now(timezone.utc).isoformat()}
        try:
            stdout = audit.command(argv, cwd=root)
            entry.update(outcome="observed", stdout_sha256=plan.digest(stdout))
            return stdout
        except ERRORS as error:
            entry.update(outcome="unavailable", reason=str(error)[:2000])
            raise
        finally:
            self.records.append(entry)

    def git(self, root, *argv):
        return self.command(root, ["git", *argv]).decode("utf-8").strip()

    def github(self, root, endpoint, *, stack=False):
        version = ["-H", "X-GitHub-Api-Version: 2026-03-10"] if stack else []
        return json.loads(self.command(root, ["gh", "api", "--hostname", "github.com", *version, endpoint]))


def capability(status, evidence):
    return {"status": status, "evidence": evidence}


def remote_evidence(probes, root, repository, repo):
    remote, approved = repository["remote"], repository["url"]
    for options in ((), ("--push",)):
        urls = probes.git(root, "remote", "get-url", "--all", *options, remote).splitlines()
        plan.require(urls and all(url == approved for url in urls),
                     "Git remote destinations do not match the approved repository URL")
    head = probes.git(root, "ls-remote", "--symref", "--", remote, "HEAD")
    ref, _ = symbolic_head(probes, root, head, "repository")
    plan.require(ref == f"refs/heads/{repository['default_branch']}", "Remote default branch changed")
    account = probes.github(root, "user")
    observed = probes.github(root, f"repos/{repo}")
    plan.require(isinstance(account["login"], str) and account["login"]
                 and observed["full_name"].casefold() == repo.casefold()
                 and observed["default_branch"] == repository["default_branch"],
                 "Authenticated GitHub identity or repository differs from the approved target")
    return "Git advertised the approved repository HEAD and authenticated gh read the same repository. " \
           "Commit, push and PR write permissions remain unexercised."


def symbolic_head(probes, root, value, target):
    match = re.fullmatch(r"ref: (refs/heads/[^\t\r\n]+)\tHEAD\n([a-f0-9]{40}|[a-f0-9]{64})\tHEAD", value)
    plan.require(match is not None, f"Initialized {target} default branch could not be established")
    probes.git(root, "check-ref-format", match[1])
    return match[1], match[2]


def wiki_evidence(probes, root, repository, store):
    url = repository["url"].removesuffix(".git") + ".wiki.git"
    with tempfile.TemporaryDirectory(prefix="preflight-wiki-", dir=store) as scratch:
        wiki = Path(scratch)
        probes.git(wiki, "init", "--bare", "-q")
        audit.configure_wiki_credentials(wiki)
        head = probes.git(wiki, "ls-remote", "--symref", "--", url, "HEAD")
        ref, sha = symbolic_head(probes, wiki, head, "wiki")
        probes.git(wiki, "fetch", "--no-tags", "--", url, ref)
        plan.require(probes.git(wiki, "rev-parse", "FETCH_HEAD") == sha, "Wiki head changed during inspection")
        index = f"{audit.INDEX_PAGE}.md"
        exists = probes.git(wiki, "ls-tree", "--name-only", sha, "--", index) == index
        if exists:
            blob = f"{sha}:{index}"
            size = int(probes.git(wiki, "cat-file", "-s", blob))
            plan.require(size <= 1024 * 1024, "Wiki index is too large for the bounded preflight reader")
            text = probes.git(wiki, "show", blob)
            plan.require(audit.INDEX_HEADER in text.splitlines() and audit.INDEX_SEPARATOR in text.splitlines(),
                         "Existing wiki index does not have the expected audit table")
        probes.git(wiki, "push", "--dry-run", "--porcelain", "--no-mirror", "--no-follow-tags", "--", url, f"{sha}:{ref}")
    try:
        sign = probes.git(root, "config", "--bool", "--get", "commit.gpgsign")
        signing = f"local commit.gpgsign is {sign}; server-side signing is not exercised"
    except ERRORS:
        signing = "local signing configuration is unobserved; inspect signing before audit publication"
    return (f"Read initialized wiki branch {ref} at {sha}; audit index {'read' if exists else 'not present'}. "
            f"Git credentials completed a dry-run push to the wiki; {signing}. "
            "PR body editing remains deferred to audit-initial.")


def command_inventory(probes, root, manifest):
    records = []
    for kind, items in (("task", manifest["tasks"]), ("pr", manifest["prs"])):
        for item in items:
            for check in item["checks"]:
                row = {"scope": f"{kind}:{item['id']}", "name": check["name"],
                       "command": check["command"], "cwd": check["cwd"]}
                try:
                    probes.command(root, ["/bin/sh", "-n", "-c", check["command"]])
                    words = shlex.split(check["command"])
                    executable = words[0] if words else ""
                    simple = re.fullmatch(r"[A-Za-z0-9_.+-]+", executable) is not None
                    found = shutil.which(executable) if simple else None
                    row.update(syntax="observed", executable_path=found,
                               execution="deferred to the approved check in its owned worktree")
                except ERRORS as error:
                    row.update(syntax="unavailable", reason=str(error)[:2000])
                records.append(row)
    return records


def stack_evidence(probes, root, manifest, repo, settings):
    prs = plan.indexed(manifest["prs"])
    if not any(plan.stack_chain(prs, key) for key in prs):
        return None
    if not operations.enabled(settings, stacks.FEATURE):
        return capability("deferred", "Native linking is disabled; preserve the planned ordinary branch chain.")
    try:
        value = probes.github(root, f"repos/{repo}/stacks?per_page=1", stack=True)
        plan.require(isinstance(value, list), "Native stack probe returned an unrecognized response")
        return capability("available", "Native stack listing succeeded; publishers still check live membership.")
    except ERRORS as error:
        return capability("missing", f"Native stack probe unavailable: {str(error)[:1500]}. "
                          "Preserve the ordinary dependent branch chain; distinguish unsupported from denied access.")


def artifact_evidence(manifest, store):
    try:
        plan.artifacts(manifest["artifacts"], store / "inputs")
        return capability("verified", "Read each pinned artifact and matched its approved digest.")
    except ERRORS as error:
        return capability("missing", f"Cannot verify pinned inputs: {str(error)[:1500]}. "
                          "Restore their exact approved bytes and retry within the attempt limit.")


def observe(state, assignment, settings, probes):
    import development_run as run

    root, store = Path(state["root"]), Path(state["store"])
    manifest = state["manifest"]
    data = {
        "fresh_workers": capability("deferred", "The native handoff start receipt establishes a fresh worker."),
        "independent_review": capability("deferred", "The assigned review and acceptance establish independence."),
        "result_delivery": capability("deferred", "The owning handoff validates the submitted report."),
        "cancellation": capability("deferred", "The owning launcher observes available native cancellation controls."),
    }
    data["artifact_access"] = artifact_evidence(manifest, store)
    repo = None
    try:
        repo = audit.repository(manifest["repository"]["url"])
        data["native_permissions"] = capability("available", remote_evidence(probes, root, manifest["repository"], repo))
    except ERRORS as error:
        data["native_permissions"] = capability("missing", f"{str(error)[:1500]}. Repair approved Git/gh access "
                                                "or use the existing manual preflight with observed evidence.")
    if run.audit_enabled(state, settings):
        try:
            plan.require(data["native_permissions"]["status"] == "available",
                         "The approved repository access was not established")
            data["audit_publication"] = capability("verified", wiki_evidence(probes, root, manifest["repository"], store))
        except ERRORS as error:
            data["audit_publication"] = capability("missing", f"{str(error)[:1500]}. Restore initialized wiki "
                                                   "access and retry the same dry-run; do not publish a probe.")
    inventory = command_inventory(probes, root, manifest)
    stack = stack_evidence(probes, root, manifest, repo, settings) if repo and data["native_permissions"]["status"] == "available" else None
    return {"schema": 1, "run": state["id"], "approval": state["approval"], "assignment": assignment["id"],
            "repository": repo, "data": data, "configured_checks": inventory, "native_stack": stack,
            "probes": probes.records}


def preflight_context(folder, assignment_id):
    import development_executor as executor
    import development_run as run

    state = run.load(folder)
    settings = run.feature(Path(state["root"]))
    pinned = (folder / "EXECUTOR.json").exists()
    if pinned:
        executor.require_current(folder)
    assignment = state["active"]
    plan.require(operations.enabled(settings, FEATURE), "Preflight helper disabled; use manual preflight")
    plan.require(state["outcome"] == "running" and assignment and assignment["role"] == "preflight"
                 and assignment["id"] == assignment_id, "No matching active preflight assignment")
    binding = (state["id"], state["root"], state["approval"], assignment, pinned,
               run.audit_enabled(state, settings), operations.enabled(settings, stacks.FEATURE))
    return state, assignment, settings, binding


def main():
    import development_run as run

    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("store", type=Path)
    parser.add_argument("--assignment", required=True)
    args = parser.parse_args()
    try:
        folder = args.store.resolve()
        with run.locked(folder):
            state, assignment, settings, binding = preflight_context(folder, args.assignment)
        receipt = observe(state, assignment, settings, Probes())
        with run.locked(folder):
            latest, _, _, current_binding = preflight_context(folder, args.assignment)
            plan.require(current_binding == binding, "Preflight assignment or settings changed during observation")
            receipt["data"]["artifact_access"] = artifact_evidence(latest["manifest"], folder)
            directory = ledger.safe_path(folder, f"operations/{assignment['id']}")
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            path = directory / f"preflight-{uuid4().hex}.json"
            ledger.atomic_write(path, plan.encode(receipt))
        incomplete = any(item["status"] == "missing" for item in receipt["data"].values())
        print(json.dumps({**receipt, "receipt": str(path),
                          "suggested_outcome": "blocked" if incomplete else "complete"}, indent=2))
        return 0
    except ERRORS as error:
        print(f"development-preflight: {error}. Use the existing manual preflight; do not invent evidence.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
