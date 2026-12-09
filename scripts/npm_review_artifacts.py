#!/usr/bin/env python3
"""Prepare inert npm source copies and release evidence for pinned inventory units."""

import argparse
import base64
import binascii
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import unicodedata
import zlib
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import npm_review_inventory as inventory
from report_json import strict_loads
from review_comments import command
import review_ledger as ledger


FEATURE = "npm-review-artifacts"
REGISTRY = "https://registry.npmjs.org"
ARCHIVE_BYTES = 32 * 1024 * 1024
EXPANDED_BYTES = 128 * 1024 * 1024
MAX_FILES = 20000
REPO = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+\Z")
ALGORITHMS = ("sha512", "sha384", "sha256", "sha1")
require = ledger.require


def registry_url(url, *, archive=False):
    require(isinstance(url, str), "Resolved npm source URL is unavailable")
    parsed = urlsplit(url)
    require(parsed.scheme == "https" and parsed.netloc == "registry.npmjs.org"
            and not parsed.query and not parsed.fragment and parsed.path.startswith("/")
            and (not archive or parsed.path.endswith(".tgz")),
            "Source is not a supported public npm registry URL; use the documented manual evidence path")
    return url


class RegistryRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        registry_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_registry(url, destination, limit):
    request = Request(registry_url(url), headers={"Accept": "application/octet-stream, application/json"})
    deadline = time.monotonic() + 60
    with build_opener(RegistryRedirect()).open(request, timeout=10) as response, open(
            destination, "xb", opener=private_create) as output:
        final = registry_url(response.geturl())
        total = 0
        while True:
            chunk = response.read1(64 * 1024)
            if not chunk:
                break
            total += len(chunk)
            require(total <= limit and time.monotonic() <= deadline, "Artifact or metadata transfer exceeded its limit")
            output.write(chunk)
    return final


def private_create(path, flags):
    return os.open(path, flags, 0o600)


def expected_integrity(value):
    require(isinstance(value, str), "Missing lockfile integrity; do not claim an artifact match")
    valid = {}
    for token in value.split():
        algorithm, _, payload = token.partition("-")
        if algorithm not in ALGORITHMS:
            continue
        try:
            expected = base64.b64decode(payload, validate=True)
        except binascii.Error as error:
            raise ValueError("Invalid lockfile integrity encoding") from error
        require(len(expected) == hashlib.new(algorithm).digest_size, "Invalid lockfile integrity length")
        valid.setdefault(algorithm, set()).add(expected)
    algorithm = next((name for name in ALGORITHMS if name in valid), None)
    require(algorithm is not None, "No supported lockfile integrity algorithm")
    return algorithm, valid[algorithm]


def archive_digest(path, integrity):
    algorithm, choices = expected_integrity(integrity)
    with path.open("rb") as stream:
        observed = hashlib.file_digest(stream, algorithm).digest()
    require(observed in choices, "Artifact bytes do not match pinned lockfile integrity")
    return algorithm + "-" + base64.b64encode(observed).decode()


def members(archive):
    files, nodes, total = {}, {}, 0
    for index, member in enumerate(archive):
        require(index < MAX_FILES, "Archive member count exceeds the inspection limit")
        name = inventory.safe_relative(member.name.rstrip("/") if member.isdir() else member.name)
        require(name == "package" and member.isdir() or name.startswith("package/"),
                "Archive member must stay inside the npm package directory")
        require(member.isfile() or member.isdir(),
                "Archive contains a link or special member; use a reviewed non-executing inspection method")
        require(member.size >= 0 and not getattr(member, "sparse", None), "Unsupported sparse archive member")
        total += member.size
        require(total <= EXPANDED_BYTES, "Expanded archive exceeds the inspection limit")
        parts = name.split("/")
        for i in range(1, len(parts) + 1):
            original = "/".join(parts[:i])
            key = unicodedata.normalize("NFC", original).casefold()
            desired = (original, i < len(parts) or member.isdir())
            require(key not in nodes or nodes[key] == desired, "Archive has conflicting member paths")
            nodes[key] = desired
        if member.isfile():
            require(name not in files, "Archive contains a duplicate file")
            files[name] = member
    require("package/package.json" in files, "Archive has no regular npm package manifest")
    return files


def expanded_archive(path):
    target = path.with_suffix(".tar")
    with gzip.open(path, "rb") as source, open(target, "xb", opener=private_create) as output:
        total = 0
        while chunk := source.read(256 * 1024):
            total += len(chunk)
            require(total <= EXPANDED_BYTES + 32 * 1024 * 1024, "Expanded archive exceeds the inspection limit")
            output.write(chunk)
    return target


def materialize(path, destination, name, version):
    with tarfile.open(path, mode="r:") as archive:
        validated = members(archive)
        manifest = validated["package/package.json"]
        require(manifest.size <= inventory.MAX_BYTES, "Artifact manifest exceeds the inspection limit")
        package = strict_loads(archive.extractfile(manifest).read())
        require(isinstance(package, dict) and package.get("name") == name and package.get("version") == version,
                "Artifact metadata does not match the pinned package name and version")
        checksums = {}
        for relative, member in validated.items():
            target = ledger.safe_path(destination, relative)
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            data = archive.extractfile(member).read()
            require(len(data) == member.size, "Truncated archive member")
            ledger.atomic_write(target, data)
            checksums[relative] = ledger.digest(data)
    return checksums


def expected(unit, side):
    package = unit[side]
    descriptor = package["descriptor"]
    require(not descriptor.get("link") and isinstance(descriptor.get("version"), str),
            "Workspace link or missing version requires source inspection from the pinned project")
    name = package["name"]
    require(inventory.PACKAGE.fullmatch(name), "Unsupported npm package name")
    return {"origin": registry_url(descriptor.get("resolved"), archive=True),
            "integrity": descriptor.get("integrity"), "name": name, "version": descriptor["version"],
            "variants": {key: descriptor[key] for key in ("os", "cpu", "libc", "optional") if key in descriptor}}


def reuse(folder, binding):
    record = inventory.read(ledger.safe_path(folder, "ARTIFACT.json"))
    require(record["binding"] == binding, "Retained artifact belongs to another resolution")
    archive = ledger.safe_path(folder, "artifact.tgz")
    require(archive_digest(archive, binding["expected"]["integrity"]) == record["observed_integrity"],
            "Retained archive integrity differs")
    content = ledger.safe_path(folder, "source")
    actual = {}
    for path in content.rglob("*"):
        mode = path.lstat().st_mode
        require(stat.S_ISDIR(mode) or stat.S_ISREG(mode), "Retained artifact contains an unexpected path type")
        if stat.S_ISREG(mode):
            require(not mode & 0o111, "Retained inspection file must not be executable")
            with path.open("rb") as stream:
                actual[path.relative_to(content).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    require(actual == record["files"], "Retained inspection copies differ; use original verified bytes or recollect")
    return record


def prepare_artifact(parent, inventory_id, identity, unit, side):
    resolution = expected(unit, side)
    expected_integrity(resolution["integrity"])
    binding = {"inventory": inventory_id, "package": identity, "side": side, "expected": resolution}
    folder = ledger.safe_path(parent, ledger.digest(ledger.encode(binding)))
    if folder.exists():
        return {"directory": str(folder), "reused": True, **reuse(folder, binding)}
    with tempfile.TemporaryDirectory(prefix=".artifact-", dir=parent) as temp:
        stage = Path(temp) / "ready"
        stage.mkdir(mode=0o700)
        archive = stage / "artifact.tgz"
        final = fetch_registry(resolution["origin"], archive, ARCHIVE_BYTES)
        require(final == resolution["origin"], "Redirected archive is not the exact pinned registry origin")
        observed = archive_digest(archive, resolution["integrity"])
        expanded = expanded_archive(archive)
        files = materialize(expanded, stage / "source", resolution["name"], resolution["version"])
        expanded.unlink()
        record = {"binding": binding, "observed_integrity": observed, "observed_origin": final, "files": files}
        inventory.write(stage / "ARTIFACT.json", record)
        os.replace(stage, folder)
        ledger.sync_directory(parent)
    return {"directory": str(folder), "reused": False, **record}


def semver(value):
    if inventory.version_kind(value) not in ("pre-1.0", "semver"):
        return None
    match = inventory.SEMVER.fullmatch(value)
    parts = tuple((0, int(part)) if part.isdigit() else (1, part)
                  for part in match[4].split(".")) if match[4] else ()
    return tuple(int(match[i]) for i in (1, 2, 3)), not bool(parts), parts


def registry_versions(package, parent):
    url = REGISTRY + "/" + quote(package, safe="")
    with tempfile.TemporaryDirectory(prefix=".versions-", dir=parent) as temp:
        path = Path(temp) / "versions.json"
        final = fetch_registry(url, path, inventory.MAX_BYTES)
        data = strict_loads(path.read_bytes())
        require(final == url and data.get("name") == package and isinstance(data.get("versions"), dict),
                "Registry version inventory is not bound to this package")
    return url, list(data["versions"])


def release_pages(repo):
    require(REPO.fullmatch(repo), "Release repository must be an explicit GitHub owner/repo")
    endpoint = f"repos/{repo}/releases?per_page=100"
    content = command(["gh", "api", "--hostname", "github.com", "--paginate", "--slurp", endpoint])
    require(len(content) <= inventory.MAX_BYTES, "Paginated release evidence exceeds the inspection limit")
    pages = strict_loads(content)
    require(isinstance(pages, list) and all(isinstance(page, list) for page in pages),
            "GitHub release page response is incomplete")
    return "https://api.github.com/" + endpoint, pages


def releases(parent, unit, release_repo, version_only=False):
    before, after = (unit[side]["descriptor"].get("version") if unit[side] is not None else None
                     for side in ("before", "after"))
    if unit["before"] is None or unit["after"] is None or (before is not None and before == after):
        return {"status": "not-applicable", "before": before, "after": after, "history": [], "gaps": []}
    left, right = unit["before"]["name"], unit["after"]["name"]
    require(left == right and semver(before) is not None and semver(after) is not None
            and semver(before) != semver(after), "No supported semantic release interval; trace the source manually")
    require(release_repo is not None, "Select the evidenced release source or use the upstream's manual release path")
    for side in ("before", "after"):
        registry_url(unit[side]["descriptor"].get("resolved"), archive=True)
    low, high = sorted((semver(before), semver(after)))
    registry, versions = registry_versions(left, parent)
    expected = {version for version in versions if semver(version) is not None and low < semver(version) <= high}
    endpoint, pages = release_pages(release_repo)
    matching = {}
    prefix = "" if version_only else f"{left}@"
    for page in pages:
        for row in page:
            tag = row["tag_name"]
            if not tag.startswith(prefix):
                continue
            version = tag[len(prefix):].removeprefix("v")
            if version in expected and not row["draft"]:
                require(version not in matching, f"Ambiguous release notes for {version}")
                matching[version] = {field: row[field] for field in
                                     ("id", "html_url", "tag_name", "published_at", "prerelease", "body")}
    missing = sorted(expected - matching.keys(), key=semver)
    gaps = [f"No associated release notes for {version}; check upstream history" for version in missing]
    gaps.extend(f"Pinned version {version} is absent from the registry history"
                for version in (before, after) if version not in versions)
    return {"status": "gap" if gaps else "complete", "before": before, "after": after,
            "direction": "upgrade" if semver(before) < semver(after) else "downgrade", "versions_source": registry,
            "source": endpoint, "tag_policy": "version-only" if version_only else "package-qualified",
            "version_count": len(expected), "pages": len(pages),
            "history": [matching[version] for version in sorted(matching, key=semver)], "gaps": gaps}


def release_evidence(parent, unit, identity, release_repo, *, refresh, version_only=False):
    binding = {"package": identity, "release_repo": release_repo, "version_only": version_only}
    path = ledger.safe_path(parent, ledger.digest(ledger.encode(binding)) + "-releases.json")
    if path.exists():
        retained = inventory.read(path)
        require(retained["binding"] == binding, "Retained release evidence has the wrong identity")
        if not refresh and not retained.get("refresh_required") and retained["release"]["status"] != "gap":
            return retained["release"]
        if refresh and not retained.get("refresh_required"):
            inventory.write(path, {**retained, "refresh_required": True})
    release = releases(parent, unit, release_repo, version_only)
    inventory.write(path, {"binding": binding, "release": release})
    return release


def prepare(root, run, refs, identity, release_repo=None, *, refresh=False, version_only=False):
    state = inventory.operate(root, run, refs)
    units = state["inventory"]["packages"]
    require(identity in units and units[identity]["location"] is not None, "Select an npm resolution package unit")
    unit = units[identity]
    parent = ledger.safe_path(run, "artifacts")
    parent.mkdir(mode=0o700, exist_ok=True)
    lock = ledger.safe_path(parent, ".lock")
    with os.fdopen(os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        artifacts, gaps = {}, []
        for side in ("before", "after"):
            if unit[side] is None:
                artifacts[side] = None
                continue
            try:
                artifacts[side] = prepare_artifact(parent, run.name, identity, unit, side)
            except (ValueError, OSError, EOFError, tarfile.TarError, zlib.error) as error:
                gaps.append(f"{side} artifact: {error}")
        try:
            release = release_evidence(parent, unit, identity, release_repo, refresh=refresh, version_only=version_only)
            gaps.extend(release["gaps"])
        except (ValueError, OSError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
            release = None
            gaps.append(f"Release evidence: {error}")
        result = {"inventory": run.name, "package": identity, "pins": state["inventory"]["pins"],
                  "artifacts": artifacts, "release": release, "gaps": gaps}
        output = ledger.safe_path(parent, identity + "-evidence.json")
        inventory.write(output, result)
        return {"evidence": str(output), **result}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("directory", type=Path)
    parser.add_argument("package")
    parser.add_argument("--release-repo")
    parser.add_argument("--version-only-tags", action="store_true",
                        help="Use only when upstream confirms unqualified version tags belong to this package")
    parser.add_argument("--refresh-releases", action="store_true")
    for role in ("comparison-base", "target-tip", "head"):
        parser.add_argument("--" + role, required=True)
    args = parser.parse_args(argv)
    try:
        root = ledger.worktree()
        config = inventory.plugin_config
        catalog = config.defaults()
        disabled = config.synchronize(str(root), catalog=catalog, strict=True, persist=False)
        if FEATURE not in catalog or FEATURE in disabled:
            result = {"enabled": False, "reason": "Use the documented manual artifact and release checks"}
        else:
            refs = {name: getattr(args, name) for name in ("comparison_base", "target_tip", "head")}
            result = prepare(root, args.directory, refs, args.package, args.release_repo,
                             refresh=args.refresh_releases, version_only=args.version_only_tags)
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"npm-review-artifacts: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
