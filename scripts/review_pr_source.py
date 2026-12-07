"""Materialize pinned PR objects without checking out or modifying a caller's worktree."""

import io
import json
import os
from pathlib import Path
import re
import tempfile

import review_comments as comments
import review_ledger as storage
import review_records


def is_pr(target):
    return comments.parse_pr_url(target) is not None or re.fullmatch(r"pr:[1-9][0-9]*", target) is not None


def resolve(project, target, repository=None, head=None):
    parsed_target = comments.parse_pr_url(target)
    if parsed_target:
        comments.require(repository is None or repository == parsed_target[0],
                         "Repository does not match the explicit PR URL")
        repository = parsed_target[0]
    query = str(parsed_target[1]) if parsed_target else target.removeprefix("pr:")
    args = ["gh", "pr", "view", query,
            "--json", "url,headRefOid,baseRefOid,baseRefName"]
    if repository:
        comments.require(re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", repository),
                         "Repository must be OWNER/REPO")
        args += ["--repo", repository]
    value = json.loads(comments.command(args, cwd=project))
    parsed = comments.parse_pr_url(value["url"])
    comments.require(parsed is not None, "PR source requires a github.com pull request URL")
    comments.require((repository is None or parsed[0] == repository) and parsed[1] == int(query),
                     "Resolved PR does not match the requested destination")
    for key in ("headRefOid", "baseRefOid"):
        comments.require(re.fullmatch(r"[0-9a-f]{40,64}", value[key]), "PR metadata needs full commit identities")
    comments.require(head is None or head == value["headRefOid"],
                     "Requested PR head changed; retain the original run rather than adopting a newer head")
    return {"url": value["url"], "repository": parsed[0], "number": parsed[1],
            "head": value["headRefOid"], "base": value["baseRefOid"]}


def git(root, *args, data=None):
    return comments.command(["git", *args], cwd=root, data=data)


def fetch_objects(root, facts):
    remote = "https://github.com/" + facts["repository"] + ".git"
    args = ("fetch", "--quiet", "--no-tags", "--no-write-fetch-head", remote)
    try:
        git(root, *args, facts["base"], facts["head"])
    except comments.ApiError:
        git(root, *args, facts["base"], f"refs/pull/{facts['number']}/head")
    for oid in (facts["base"], facts["head"]):
        comments.require(comments.commit_available(root, oid),
                         "Pinned PR commit is unavailable; never adopt a moving PR head")


def write_blobs(root, head, staging):
    entries = []
    for row in git(root, "ls-tree", "-rz", head).split(b"\0"):
        if not row:
            continue
        metadata, name = row.split(b"\t", 1)
        mode, kind, oid = metadata.split()
        comments.require(kind == b"blob" and mode in (b"100644", b"100755", b"120000"),
                         "PR source contains a submodule or unsupported entry; retain explicit incomplete coverage")
        relative = Path(os.fsdecode(name))
        parent = root if relative.parent == Path(".") else storage.safe_path(root, relative.parent)
        comments.require(relative.name not in ("", ".", "..", ".git") and not relative.is_absolute(),
                         "Unsafe PR source path")
        path = parent / relative.name
        comments.require(not path.is_symlink() or mode == b"120000", "PR source path became a symlink")
        entries.append((path, mode, oid))
    content = io.BytesIO(git(root, "cat-file", "--batch",
                            data=b"".join(oid + b"\n" for _, _, oid in entries)))
    for path, mode, oid in entries:
        fields = content.readline().split()
        comments.require(len(fields) == 3 and fields[:2] == [oid, b"blob"],
                         "Unexpected Git blob response; preserve the pinned source")
        body = content.read(int(fields[2]))
        comments.require(len(body) == int(fields[2]) and content.read(1) == b"\n",
                         "Truncated Git blob response")
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if mode == b"120000":
            if path.is_symlink():
                comments.require(os.fsencode(os.readlink(path)) == body, "Existing PR source link changed")
            else:
                comments.require(not path.exists(), "PR source path already exists")
                path.symlink_to(os.fsdecode(body))
        else:
            if path.exists():
                comments.require(path.read_bytes() == body, "Existing PR source differs from its pinned blob")
            else:
                temporary = staging / "blob"
                temporary.write_bytes(body)
                temporary.chmod(0o755 if mode == b"100755" else 0o644)
                with temporary.open("rb") as stream:
                    os.fsync(stream.fileno())
                os.replace(temporary, path)
                storage.sync_directory(path.parent)
            path.chmod(0o755 if mode == b"100755" else 0o644)


def materialize(project, facts):
    identity = storage.digest(storage.encode(facts))
    directory = storage.external_directory(storage.state_directory() / "reviews/sources" / identity, project)
    review_records.private_directory(directory)
    root, receipt = directory / "source", directory / "source.json"
    with review_records.locked(directory):
        if receipt.exists():
            saved = json.loads(review_records.private_file(receipt))
            comments.require(saved["pr"] == facts and
                             storage.fingerprint(None, root)["snapshot"] == saved["snapshot"],
                             "Pinned PR source changed; restore the original source, never adopt different code")
            return root
        root.mkdir(mode=0o700, exist_ok=True)
        comments.require(not root.is_symlink() and not (root / ".git").is_symlink(), "Unsafe PR source directory")
        git(root, "init", "--quiet", "--template=")
        for name, value in (("core.hooksPath", "/dev/null"), ("core.autocrlf", "false"),
                            ("core.excludesFile", "/dev/null"), ("core.attributesFile", "/dev/null")):
            git(root, "config", "--local", name, value)
        fetch_objects(root, facts)
        git(root, "update-ref", "--no-deref", "HEAD", facts["head"])
        git(root, "read-tree", facts["head"])
        with tempfile.TemporaryDirectory(prefix=".blobs-", dir=directory) as staging:
            write_blobs(root, facts["head"], Path(staging))
        snapshot = storage.fingerprint(None, root)["snapshot"]
        storage.atomic_write(receipt, storage.encode({"pr": facts, "snapshot": snapshot}))
    return root


def prepare(project, target, *, repository=None, head=None):
    facts = resolve(project, target, repository, head)
    root = materialize(project, facts)
    facts["merge_base"] = git(root, "merge-base", facts["base"], facts["head"]).decode().strip()
    return root, facts


def caller_filters(project, facts, files):
    expected = storage.digest(("github.com/" + facts["repository"]).encode())
    if not files or review_records.repository(project, effective=False)["key"] != expected:
        return files
    root = Path(os.fsdecode(storage.git(project, ["rev-parse", "--show-toplevel"])).strip()).resolve()
    paths = [Path(os.path.abspath(project / value)) for value in files]
    comments.require(all(path.is_relative_to(root) and ".git" not in path.relative_to(root).parts
                         for path in paths), "Explicit scope must stay inside the caller's repository")
    return [str(path.relative_to(root)) for path in paths]


def caller_base(project, base):
    if base is None or re.fullmatch(r"[0-9a-f]{40,64}", base):
        return base
    return storage.git(project, ["rev-parse", "--verify", "--end-of-options", base + "^{commit}"]).decode().strip()


def ensure_base(root, project, base):
    if comments.commit_available(root, base):
        return
    caller = storage.git(project, ["rev-parse", "--show-toplevel"]).decode().strip()
    git(root, "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", caller, base)
    comments.require(comments.commit_available(root, base), "Explicit comparison commit is unavailable")
