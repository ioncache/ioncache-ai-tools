#!/usr/bin/env python3
"""Inventory exact npm resolutions and checkpoint evidence without installing packages."""

import argparse
from collections import deque
import fcntl
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys

from report_json import strict_loads
import review_ledger as ledger
from review_records import MAX_BYTES, private_file

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks" / "scripts"))
import plugin_config


FEATURE = "npm-review-inventory"
LOCKS = ("npm-shrinkwrap.json", "package-lock.json")
OTHER_LOCKS = frozenset(("yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb", "Cargo.lock", "Gemfile.lock",
                         "Pipfile.lock", "poetry.lock", "uv.lock", "go.sum", "composer.lock", "packages.lock.json",
                         "gradle.lockfile", "Package.resolved"))
DEP_FIELDS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
MANIFEST_DEP_FIELDS = (*DEP_FIELDS, "peerDependenciesMeta", "bundleDependencies",
                       "bundledDependencies", "overrides", "workspaces")
PACKAGE_STEPS = frozenset(("usage", "release", "source", "impact", "environment"))
SEMVER = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
                    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
                    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?\Z")
PACKAGE = re.compile(r"(?:@[A-Za-z0-9_.-]+/)?[A-Za-z0-9_.-]+\Z")
IDENTITY = re.compile(r"[a-f0-9]{64}\Z")
require = ledger.require


def safe_relative(value, *, empty=False):
    if empty and value == "":
        return value
    require(isinstance(value, str) and value and not value.startswith("/")
            and "\\" not in value and "\0" not in value
            and all(part not in ("", ".", "..", ".git") for part in value.split("/")),
            f"Unsupported npm path: {value!r}")
    return value


def path_join(directory, child):
    return f"{directory}/{child}" if directory else child


def parent(path):
    return path.rpartition("/")[0]


def package_name(path, desc):
    name = desc.get("name") or path.rsplit("node_modules/", 1)[-1]
    if "/" in name and not name.startswith("@"):
        return name.rsplit("/", 1)[-1]
    return name


def version_kind(value):
    match = SEMVER.fullmatch(value) if isinstance(value, str) else None
    if value is None:
        return "absent"
    if match is None or any(part.isdigit() and part.startswith("0") and len(part) > 1
                            for part in (match[4] or "").split(".")):
        return "non-semver"
    return "pre-1.0" if match[1] == "0" else "semver"


def describe_change(prior, current):
    if prior is None or current is None:
        return ("added" if prior is None else "removed"), None
    left, right = prior["descriptor"], current["descriptor"]
    before, after = left.get("version"), right.get("version")
    if before == after:
        artifact = any(left.get(key) != right.get(key) for key in ("integrity", "resolved", "link"))
        return ("artifact-only" if artifact else "changed"), None
    if any(row["version_kind"] in ("absent", "non-semver") for row in (prior, current)):
        return "changed", "non-semver"
    a, b = SEMVER.fullmatch(before), SEMVER.fullmatch(after)
    jump = next((kind for i, kind in enumerate(("major", "minor", "patch"), 1) if a[i] != b[i]), "prerelease/build")
    return "changed", jump


def lookup(packages, location, name, *, peer=False):
    scope = location
    if peer and "node_modules/" in location:
        scope = location.rsplit("node_modules/", 1)[0].rstrip("/")
    while True:
        if scope.rsplit("/", 1)[-1] != "node_modules":
            candidate = path_join(scope, "node_modules/" + name)
            if candidate in packages:
                return candidate
        if not scope:
            return None
        scope = parent(scope)


def links(packages):
    targets, gaps = {}, []
    for path, record in packages.items():
        if not record.get("link"):
            continue
        target = record.get("resolved")
        try:
            safe_relative(target)
        except ValueError:
            gaps.append(f"{path}: link target is outside the supported project layout")
            continue
        if target not in packages or packages[target].get("link"):
            gaps.append(f"{path}: unresolved or chained link target {target}")
        else:
            targets[path] = target
    return targets, gaps


def edges(packages, targets, roots, gaps):
    graph = {path: [] for path in packages}
    for path, original in packages.items():
        location = targets.get(path, path)
        details = packages[location]
        if original.get("link"):
            graph[path].append({"name": package_name(location, details), "request": original.get("resolved"),
                                "kind": "link", "resolved": targets.get(path), "optional": False})
            continue
        fields = DEP_FIELDS if location in roots else tuple(field for field in DEP_FIELDS if field != "devDependencies")
        for kind in fields:
            requests = details.get(kind, {})
            require(isinstance(requests, dict), f"{path}: invalid {kind}")
            for name, requested in sorted(requests.items()):
                require(PACKAGE.fullmatch(name) and ".." not in name.split("/") and isinstance(requested, str),
                        f"{path}: unsupported dependency name or request")
                if kind == "dependencies" and name in details.get("optionalDependencies", {}):
                    continue
                resolved = lookup(packages, location, name, peer=kind == "peerDependencies")
                optional = (kind == "optionalDependencies" or kind == "peerDependencies"
                            and details.get("peerDependenciesMeta", {}).get(name, {}).get("optional") is True)
                graph[path].append({"name": name, "request": requested, "kind": kind,
                                    "resolved": resolved, "optional": optional})
                if resolved is None and not optional:
                    gaps.append(f"{path or '<root>'}: unresolved required {kind}/{name}")
    return graph


def root_paths(graph, roots):
    output = {path: [] for path in graph}
    for root in sorted(roots):
        for edge in graph[root]:
            direct = edge["resolved"]
            if direct is None or edge["kind"] == "link":
                continue
            pending = deque([(direct, [direct])])
            seen = {root}
            while pending:
                location, visited = pending.popleft()
                if location in seen:
                    continue
                seen.add(location)
                output[location].append({"root": root, "dependency": edge["name"], "kind": edge["kind"],
                                         "direct": len(visited) == 1, "locations": visited})
                for child in graph[location]:
                    if child["kind"] != "devDependencies" and child["resolved"] is not None and child["resolved"] not in seen:
                        pending.append((child["resolved"], [*visited, child["resolved"]]))
    return output


def graph(lock):
    require(isinstance(lock, dict) and type(lock.get("lockfileVersion")) is int
            and lock["lockfileVersion"] in (2, 3), "Only npm lockfile versions 2 and 3 are supported")
    packages = lock.get("packages")
    require(isinstance(packages, dict) and "" in packages, "Expected npm packages map and root package")
    for path, record in packages.items():
        safe_relative(path, empty=True)
        require(isinstance(record, dict), f"{path}: package entry must be an object")
    targets, gaps = links(packages)
    roots = {"", *{path for path in targets.values() if "node_modules" not in PurePosixPath(path).parts}}
    dependency_edges = edges(packages, targets, roots, gaps)
    paths = root_paths(dependency_edges, roots)
    return {path: {"name": package_name(path, descriptor), "version_kind": version_kind(descriptor.get("version")),
                   "descriptor": descriptor, "edges": dependency_edges[path], "root_paths": paths[path],
                   "project_root": path in roots}
            for path, descriptor in sorted(packages.items())}, sorted(set(gaps))


def tree(root, commit):
    entries = {}
    for raw in ledger.git(root, ["ls-tree", "-r", "-z", commit]).split(b"\0"):
        if raw:
            header, _, name = raw.partition(b"\t")
            mode, kind, oid = header.decode().split()
            entries[os.fsdecode(name)] = (mode, kind, oid)
    return entries


def blob_json(root, entries, path):
    mode, kind, oid = entries[path]
    require(mode in ("100644", "100755") and kind == "blob", f"{path} is not a regular committed file")
    size = int(ledger.git(root, ["cat-file", "-s", oid]))
    require(size <= MAX_BYTES, f"{path} exceeds the inventory input limit")
    return strict_loads(ledger.git(root, ["cat-file", "blob", oid]))


def roles(root, refs):
    require(set(refs) == {"comparison_base", "target_tip", "head"}, "Pin comparison base, target tip and head separately")
    return {role: ledger.git(root, ["rev-parse", "--verify", "--end-of-options", ledger.text(ref) + "^{commit}"])
            .decode().strip() for role, ref in refs.items()}


def root_metadata(root, entries, directory):
    manifest = path_join(directory, "package.json")
    package = blob_json(root, entries, manifest) if manifest in entries else {}
    require(isinstance(package, dict), f"{manifest} must be an object")
    patches = {name: value[2] for name, value in entries.items() if
               name.startswith(path_join(directory, "patches/")) and name.endswith(".patch")}
    return {"manifest": entries.get(manifest, (None, None, None))[2],
            **({"workspace_patterns": package["workspaces"]} if "workspaces" in package else {}),
            "overrides": package.get("overrides", {}), "patches": patches,
            "patch_package": "patch-package" in package.get("devDependencies", {}),
            "scripts": {name: script for name, script in package.get("scripts", {}).items()
                        if "patch-package" in str(script)}}


def workspace_patterns(declaration):
    require(isinstance(declaration, list), "Unsupported npm workspace declaration")
    patterns = []
    for pattern in declaration:
        require(isinstance(pattern, str), "Unsupported npm workspace pattern")
        path = safe_relative(pattern.removeprefix("./").rstrip("/"))
        require(re.fullmatch(r"[\w./*?-]+", path) is not None, f"Unsupported npm workspace pattern: {pattern!r}")
        patterns.append(path.split("/"))
    return patterns


def matches_workspace(parts, pattern):
    positions = {0}
    for segment in pattern:
        if segment == "**":
            for index in range(len(parts)):
                if index in positions and not parts[index].startswith("."):
                    positions.add(index + 1)
        else:
            positions = {index + 1 for index in positions if index < len(parts)
                         and (not parts[index].startswith(".") or segment.startswith("."))
                         and fnmatchcase(parts[index], segment)}
    return len(parts) in positions


def workspace_manifests(entries, directory, packages, declaration, changed_manifests, gaps):
    workspaces = {path_join(directory, path_join(path, "package.json"))
                  for path, package in packages.items() if path and package["project_root"]}
    patterns = workspace_patterns(declaration)
    prefix = path_join(directory, "")
    for path in sorted((changed_manifests & entries.keys()) - workspaces):
        if not path.startswith(prefix):
            continue
        parts = path[len(prefix):].split("/")[:-1]
        if parts and "node_modules" not in parts and any(matches_workspace(parts, pattern) for pattern in patterns):
            workspaces.add(path)
            gaps.append(f"{path}: declared workspace is missing from the selected npm lockfile")
    return {path: list(entries[path]) if path in entries else None for path in sorted(workspaces)}


def project_side(root, entries, directory, changed_manifests):
    selected = next((path_join(directory, name) for name in LOCKS if path_join(directory, name) in entries), None)
    if selected is None:
        return {"lock": None, "packages": {}, "metadata": {}, "unsupported": True,
                "gaps": ["missing npm lockfile; exact resolutions are unavailable"]}
    result = {"lock": {"path": selected, "blob": entries[selected][2]}, "packages": {}, "metadata": {}, "gaps": []}
    try:
        lock = blob_json(root, entries, selected)
        result["packages"], result["gaps"] = graph(lock)
        result["lock"]["version"] = lock["lockfileVersion"]
        result["metadata"] = {**root_metadata(root, entries, directory),
                              "lock_format": {"path": selected, "version": lock["lockfileVersion"]}}
        workspaces = workspace_manifests(entries, directory, result["packages"],
                                         result["metadata"].get("workspace_patterns", []),
                                         changed_manifests, result["gaps"])
        if workspaces:
            result["metadata"]["workspace_manifests"] = workspaces
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        result["gaps"].append(f"{selected}: {error}")
        result["unsupported"] = True
    return result


def changed_units(directory, before, after):
    units = {}
    if before.get("unsupported") or after.get("unsupported"):
        return units
    left, right = before["packages"], after["packages"]
    metadata_changed = before["metadata"] != after["metadata"]
    for path in sorted(left.keys() | right.keys()):
        prior, current = left.get(path), right.get(path)
        if prior == current:
            continue
        if path == "":
            continue
        replacements = prior is not None and current is not None and prior["name"] != current["name"]
        pairs = [(prior, None), (None, current)] if replacements else [(prior, current)]
        for old, new in pairs:
            change, jump = describe_change(old, new)
            identity = ledger.digest(ledger.encode([directory, path, change if replacements else None]))
            units[identity] = {"directory": directory, "location": path,
                               "before": old, "after": new, "change": change, "jump": jump}
    if metadata_changed:
        identity = ledger.digest(ledger.encode([directory, "project-metadata"]))
        units[identity] = {"directory": directory, "location": None, "change": "project-metadata",
                           "before": before["metadata"], "after": after["metadata"]}
    return units


def manifest_dependency_gap(root, before, after, name, changed_message):
    def dependency_fields(entries):
        package = blob_json(root, entries, name) if name in entries else {}
        require(isinstance(package, dict), "Expected a package manifest object")
        return {key: package[key] for key in MANIFEST_DEP_FIELDS if key in package}

    try:
        if dependency_fields(before) != dependency_fields(after):
            return f"{name}: {changed_message}"
    except (ValueError, TypeError, OSError) as error:
        return f"{name}: dependency manifest could not be inspected: {error}"
    return None


def inventory(root, pins):
    sides = {role: tree(root, sha) for role, sha in pins.items()}
    before, after = sides["comparison_base"], sides["head"]
    candidates = before.keys() | after.keys()
    changes = {name for name in candidates if before.get(name) != after.get(name)}
    directories = {parent(name) for name in candidates if name.rsplit("/", 1)[-1] in LOCKS
                   and "node_modules" not in PurePosixPath(name).parts}
    projects, packages = {}, {}
    gaps = [f"Unsupported ecosystem input: {name}" for name in sorted(changes)
            if name.rsplit("/", 1)[-1] in OTHER_LOCKS]
    manifests = {name for name in changes if name.rsplit("/", 1)[-1] == "package.json"
                 and "node_modules" not in PurePosixPath(name).parts}
    covered = set()
    for directory in sorted(directories):
        direct_change = any(path_join(directory, name) in changes for name in (*LOCKS, "package.json")) or any(
            path.startswith(path_join(directory, "patches/")) for path in changes)
        if not direct_change and not any(path.startswith(path_join(directory, "")) for path in manifests):
            continue
        project = {role: project_side(root, entries, directory, manifests) for role, entries in sides.items()}
        prior, current = project["comparison_base"], project["head"]
        workspace_changes = manifests & (prior["metadata"].get("workspace_manifests", {}).keys() |
                                         current["metadata"].get("workspace_manifests", {}).keys())
        if not direct_change and not workspace_changes and not any(side.get("unsupported") for side in (prior, current)):
            continue
        projects[directory] = project
        covered.update(workspace_changes)
        manifest = path_join(directory, "package.json")
        covered.add(manifest)
        packages.update(changed_units(directory, prior, current))
        if prior["lock"] is not None and prior["lock"] == current["lock"]:
            gaps.extend(f"{name}: workspace manifest changed without a change to the selected npm lockfile"
                        for name in sorted(workspace_changes))
            if manifest in manifests and (gap := manifest_dependency_gap(
                    root, before, after, manifest,
                    "root dependency manifest changed without a change to the selected npm lockfile")):
                gaps.append(gap)
    for directory, project in projects.items():
        for role, side in project.items():
            gaps.extend(f"{directory or '<root>'} [{role}]: {gap}" for gap in side["gaps"])
    for name in sorted(manifests - covered):
        if gap := manifest_dependency_gap(root, before, after, name,
                                          "dependency manifest changed without a selected npm lockfile"):
            gaps.append(gap)
    return {"schema": 1, "root": str(root), "pins": pins, "projects": projects,
            "packages": packages, "gaps": gaps}


def write(path, data):
    content = ledger.encode(data)
    require(len(content) <= MAX_BYTES, "Inventory record exceeds the storage limit; use manual analysis")
    ledger.atomic_write(path, content)


def read(path):
    return strict_loads(private_file(path))


def initialize(root, refs, destination=None):
    data = inventory(root, roles(root, refs))
    identity = ledger.digest(ledger.encode(data))
    parent_directory = ledger.external_directory(destination or ledger.state_directory() / "npm-review-inventory", root)
    folder = parent_directory / identity
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = ledger.safe_path(folder, "INVENTORY.json")
    if path.exists():
        require(read(path) == data, "Inventory identity conflict; preserve prior work")
    else:
        write(path, data)
    return folder, data


def package_record(value):
    ledger.fields(value, "package step status evidence name")
    require(value["step"] in PACKAGE_STEPS or value["step"] == "shared-check", "Unsupported analysis step")
    require((value["package"] is None) == (value["step"] == "shared-check"),
            "Keep shared checks distinct from package analysis")
    require(value["status"] in ("complete", "gap") and isinstance(value["evidence"], list)
            and bool(value["evidence"]), "Record explicit progress and evidence")
    for item in value["evidence"]:
        ledger.text(item)
    if value["package"] is None:
        ledger.text(value["name"])
    else:
        require(value["name"] is None, "Package steps do not need a shared-check name")
    key = [value["package"], value["step"], value["name"]]
    return ledger.digest(ledger.encode(key))


def checkpoint_index(folder, data):
    records = {}
    stages = {identity: set() for identity in data["packages"]}
    for path in folder.glob("*.json"):
        if path.name in ("INVENTORY.json", "INDEX.json"):
            continue
        require(IDENTITY.fullmatch(path.stem), "Unexpected checkpoint file; preserve the run and inspect it")
        entry = read(path)
        require(isinstance(entry, dict) and (entry.get("package") is None or entry["package"] in data["packages"]),
                "Checkpoint refers to an unknown package")
        require(package_record(entry) == path.stem, "Checkpoint identity mismatch")
        records[path.stem] = entry
        if entry["package"] is not None and entry["status"] == "complete":
            stages[entry["package"]].add(entry["step"])
    pending = [identity for identity, steps in stages.items() if steps != PACKAGE_STEPS]
    return {"records": records, "pending_packages": sorted(pending),
            "shared_checks": [item for item in records.values() if item["package"] is None],
            "inventory_gaps": data["gaps"], "overall_compatibility": "reviewer judgment required"}


def reconcile_invalidation(folder):
    pending = ledger.safe_path(folder, ".INVALIDATION.json")
    if not pending.exists():
        return
    staged = read(pending)
    ledger.fields(staged, "records reason")
    archive = ledger.safe_path(folder, "invalidated")
    archive.mkdir(mode=0o700, exist_ok=True)
    for key, value in staged["records"].items():
        require(IDENTITY.fullmatch(key) and package_record(value) == key, "Invalid retained checkpoint identity")
        retained = {"record": value, "reason": ledger.text(staged["reason"])}
        write(ledger.safe_path(archive, ledger.digest(ledger.encode(retained)) + ".json"), retained)
        current = ledger.safe_path(folder, key + ".json")
        if current.exists():
            require(read(current) == value, "Checkpoint changed during invalidation")
            current.unlink()
    ledger.sync_directory(folder)
    pending.unlink()
    ledger.sync_directory(folder)


def operate(root, folder, refs, *, record=None, invalidate=None):
    require(folder.is_absolute(), "Use the absolute inventory directory")
    folder = ledger.external_directory(folder, root)
    owner = folder.stat()
    require(stat.S_IMODE(owner.st_mode) == 0o700 and owner.st_uid == os.getuid(), "Inventory directory must be owner-only")
    lock = ledger.safe_path(folder, ".lock")
    with os.fdopen(os.open(lock, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600), "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        data = read(ledger.safe_path(folder, "INVENTORY.json"))
        require(data["root"] == str(root) and ledger.digest(ledger.encode(data)) == folder.name,
                "Inventory identity does not match this checkout")
        require(data["pins"] == roles(root, refs), "Snapshot roles changed; preserve this run and prepare a new inventory")
        reconcile_invalidation(folder)
        index = checkpoint_index(folder, data)
        if record is not None:
            identity = record["package"]
            require(identity is None or identity in data["packages"], "Unknown package identity")
            key = package_record(record)
            previous = index["records"].get(key)
            require(not previous or previous == record or previous["status"] == "gap",
                    "Clear only affected checkpoints before replacing complete evidence")
            write(ledger.safe_path(folder, key + ".json"), record)
        if invalidate is not None:
            ledger.fields(invalidate, "records reason")
            ledger.text(invalidate["reason"])
            keys = list(index["records"]) if invalidate["records"] is None else invalidate["records"]
            require(isinstance(keys, list) and set(keys) <= index["records"].keys(),
                    "Invalidation must identify existing checkpoint records, or null for all")
            write(ledger.safe_path(folder, ".INVALIDATION.json"),
                  {"records": {key: index["records"][key] for key in keys}, "reason": invalidate["reason"]})
            reconcile_invalidation(folder)
        index = checkpoint_index(folder, data)
        write(ledger.safe_path(folder, "INDEX.json"), index)
        return {"directory": str(folder), "inventory": data, **index}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("inventory", "status", "record", "invalidate"):
        entry = commands.add_parser(name)
        for role in ("comparison-base", "target-tip", "head"):
            entry.add_argument("--" + role, required=True)
        if name == "inventory":
            entry.add_argument("--storage", type=Path)
        else:
            entry.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    try:
        root = ledger.worktree()
        catalog = plugin_config.defaults()
        disabled = plugin_config.synchronize(str(root), catalog=catalog, strict=True, persist=False)
        if FEATURE not in catalog or FEATURE in disabled:
            result = {"enabled": False, "reason": "Use the existing dependency review workflow."}
        else:
            refs = {name: getattr(args, name) for name in ("comparison_base", "target_tip", "head")}
            if args.command == "inventory":
                folder, _ = initialize(root, refs, args.storage)
                result = operate(root, folder, refs)
            else:
                payload = strict_loads(sys.stdin.read()) if args.command in ("record", "invalidate") else None
                result = operate(root, args.directory, refs, **({args.command: payload} if payload is not None else {}))
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"npm-review-inventory: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
