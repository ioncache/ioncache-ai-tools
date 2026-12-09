#!/usr/bin/env python3
"""Capture bounded diagnostic evidence and compare observations without inferring causes."""

import argparse
from base64 import b64encode
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
import time

import development_operations as commands
import development_manifest as plan
import review_ledger as ledger
from report_json import read_bytes, strict_loads

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks" / "scripts"))
import plugin_config


FEATURE = "triage-error-diagnostics"
PATTERNS = (
    re.compile(r"(?P<path>.+)\((?P<line>[1-9]\d*),(?P<column>[1-9]\d*)\): "
               r"(?P<level>error|warning) (?P<code>TS\d+): (?P<message>.+)"),
    re.compile(r"(?P<path>.+?):(?P<line>[1-9]\d*)(?::(?P<column>[1-9]\d*))?: "
               r"(?P<level>fatal error|error|warning|note): (?P<message>.+)"),
)


def diagnostic_line(line):
    for pattern in PATTERNS:
        match = pattern.fullmatch(line)
        if match:
            row = match.groupdict()
            code = row.get("code")
            if code is None:
                suffix = re.fullmatch(r"(.*) \[(-W[a-zA-Z0-9=-]+)\]", row["message"])
                if suffix:
                    row["message"], code = suffix.groups()
            signature = {key: row[key] for key in ("level", "message")} | {"code": code}
            return {"signature": plan.digest(plan.encode(signature)), **signature, "path": row["path"],
                    "line": int(row["line"]), "column": int(row["column"]) if row["column"] else None}
    return None


def parse(output, truncated):
    lines = output.split(b"\n")
    if truncated:
        lines.pop()
    diagnostics = []
    unmatched = 0
    for number, data in enumerate(lines, 1):
        if not data.strip():
            continue
        try:
            row = diagnostic_line(data.decode("utf-8").removesuffix("\r"))
        except (UnicodeDecodeError, ValueError):
            row = None
        if row is None:
            unmatched += 1
        else:
            diagnostics.append({**row, "output_line": number})
    return diagnostics, unmatched


def source(root):
    manifest = ledger.fingerprint(None, root)["manifest"]
    return {"head": manifest["head"], "snapshot": plan.digest(plan.encode(manifest))}


def capture(root, cwd, argv, timeout):
    plan.require(bool(argv) and isinstance(argv[0], str) and bool(argv[0]), "Supply an exact executable and arguments")
    plan.require(0 < timeout <= 1800, "Timeout must be positive and at most 1800 seconds")
    common = ledger.git(root, ["rev-parse", "--path-format=absolute", "--git-common-dir"])
    repository = str(Path(os.fsdecode(common.removesuffix(b"\n"))).resolve())
    before = source(root)
    start = datetime.now(timezone.utc).isoformat()
    clock = time.monotonic()
    try:
        observed = commands.command_result(root, {"command": argv, "cwd": cwd}, timeout, argv=argv, raw=True)
    except OSError as error:
        observed = {"status": "unavailable", "exit_code": None, "output": b"", "output_truncated": False,
                    "launch_error": str(error), "resolved_cwd": str((root / cwd).resolve())}
    elapsed = round((time.monotonic() - clock) * 1000)
    try:
        after = source(root)
        snapshot_error = None
    except (OSError, ValueError) as error:
        after, snapshot_error = None, str(error)
    output = observed.pop("output")
    diagnostics, unmatched = parse(output, observed["output_truncated"])
    return {"schema": 1, "root": str(root), "repository": repository, "argv": argv, "cwd": cwd,
            "before": before, "after": after,
            "source_error": snapshot_error, "started_at": start, "duration_ms": elapsed,
            "status": observed["status"], "exit_code": observed["exit_code"],
            "launch_error": observed.get("launch_error"), "resolved_cwd": observed["resolved_cwd"],
            "output": b64encode(output).decode("ascii"), "output_encoding": "base64",
            "output_truncated": observed["output_truncated"], "unparsed_nonblank_lines": unmatched,
            "diagnostics": diagnostics}


def occurrences(receipt, *, normalize_paths=False):
    result = defaultdict(Counter)
    for item in receipt["diagnostics"]:
        path = item["path"]
        if normalize_paths and Path(path).is_absolute() and Path(path).is_relative_to(receipt["root"]):
            path = os.path.relpath(path, receipt["resolved_cwd"])
        result[item["signature"]][(path, item["line"], item["column"] or 0)] += 1
    return result


def comparable_worktrees(previous, current):
    repository = previous.get("repository")
    if not repository or repository != current.get("repository") or previous["argv"] != current["argv"]:
        return False
    try:
        return (Path(previous["resolved_cwd"]).relative_to(previous["root"]) ==
                Path(current["resolved_cwd"]).relative_to(current["root"]))
    except ValueError:
        return False


def difference(previous, current, *, baseline=False):
    result = {"status": "unknown", "rows": []}
    if previous is None:
        return result
    same = all(previous[key] == current[key] for key in ("root", "resolved_cwd", "argv"))
    if not same and baseline and not comparable_worktrees(previous, current):
        return {**result, "limitations": ["Supplied base does not identify the same Git repository, working directory and argv"]}
    plan.require(same or baseline, "Results use different Git roots, working directories or argv; retain them separately")
    limits = [limit for label, receipt in (("prior", previous), ("current", current))
              for limit in limitations(receipt, label)]
    old = occurrences(previous, normalize_paths=not same)
    new = occurrences(current, normalize_paths=not same)
    rows = []
    for signature in sorted(old.keys() | new.keys()):
        earlier, later = old[signature], new[signature]
        common = sum((earlier & later).values())
        overlap = min(earlier.total(), later.total())
        rows.append({"signature": signature, "prior_locations": locations(earlier),
                     "current_locations": locations(later), "persistent": overlap,
                     "location_changes": overlap - common, "disappeared": earlier.total() - overlap,
                     "new": later.total() - overlap})
    return {"status": "partial" if limits else "observed", "limitations": limits, "rows": rows,
            "source_changed_between_runs": previous["before"] != current["before"]}


def locations(counts):
    return [{"path": path, "line": line, "column": col or None, "count": count}
            for (path, line, col), count in sorted(counts.items())]


def limitations(receipt, label):
    reasons = []
    if receipt["status"] not in ("passed", "failed"):
        reasons.append(receipt["status"])
    if receipt["before"] != receipt["after"]:
        reasons.append("source drift or unavailable final snapshot")
    if receipt["output_truncated"]:
        reasons.append("truncated output")
    if unmatched := receipt["unparsed_nonblank_lines"]:
        reasons.append(f"{unmatched} unparsed nonblank line(s); inspect raw output")
    if receipt["status"] == "failed" and not receipt["diagnostics"]:
        reasons.append("nonzero exit without supported diagnostics")
    return [f"{label}: {reason}" for reason in reasons]


def group_progress(rows, groups):
    plan.require(isinstance(groups, dict), "Supply a mapping of group names to observed signature lists")
    indexed = {item["signature"]: item for item in rows}
    result = {}
    for name, members in groups.items():
        plan.text(name)
        plan.require(isinstance(members, list) and bool(members) and
                     all(isinstance(item, str) and item in indexed for item in members) and
                     len(set(members)) == len(members), "Group members must be unique observed signatures")
        result[name] = {key: sum(indexed[member][key] for member in members)
                        for key in ("persistent", "disappeared", "new", "location_changes")}
    return result


def compare(prior, current, base, groups):
    observed = difference(prior, current)
    baseline = difference(base, current, baseline=True)
    counts = group_progress(observed["rows"], groups)
    limits = limitations(current, "current")
    return {"comparison": observed, "supplied_base": baseline, "groups": counts,
            "supplied_group_relationships": groups, "current_limits": limits,
            "current_status": current["status"],
            "no_observed_progress": observed["status"] == "observed" and any(
                row["persistent"] for row in observed["rows"]) and not any(
                row["disappeared"] for row in observed["rows"])}


def read_record(path):
    value = strict_loads(read_bytes(Path(path)))
    plan.require(isinstance(value, dict) and value.get("schema") == 1, "Expected a version-1 capture receipt")
    return value


def read_baseline(path, current):
    try:
        return difference(read_record(path), current, baseline=True)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"status": "unknown", "rows": [], "limitations": [f"Cannot use supplied base: {error}"]}


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands_cli = cli.add_subparsers(dest="mode", required=True)
    run = commands_cli.add_parser("capture")
    run.add_argument("--root", type=Path, default=Path.cwd())
    run.add_argument("--cwd", default=".")
    run.add_argument("--receipt", type=Path, required=True)
    run.add_argument("--timeout", type=float, default=120)
    run.add_argument("argv", nargs=argparse.REMAINDER)
    diff = commands_cli.add_parser("compare")
    diff.add_argument("prior")
    diff.add_argument("current")
    diff.add_argument("--base")
    diff.add_argument("--groups", type=Path)
    args = cli.parse_args(argv)
    try:
        if args.mode == "capture":
            root = args.root.resolve()
            top = Path(os.fsdecode(ledger.git(root, ["rev-parse", "--show-toplevel"])).strip()).resolve()
            plan.require(top == root, "Use the actual Git worktree root and set --cwd for subdirectories")
            plan.require(plugin_config.enabled(FEATURE, {"cwd": str(root)}),
                         "Diagnostic capture is disabled; use manual triage without changing retry limits")
            receipt = args.receipt
            plan.require(not receipt.resolve().is_relative_to(root) and not receipt.exists(),
                         "Use a new private receipt path outside the captured Git root")
            plan.require(receipt.parent.is_dir() and not receipt.is_symlink(),
                         "Use an existing private directory and a new regular receipt path")
            command = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
            result = capture(root, args.cwd, command, args.timeout)
            with os.fdopen(os.open(receipt, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
                stream.write(plan.encode(result))
                stream.flush()
                os.fsync(stream.fileno())
            print(json.dumps({"receipt": str(receipt), "status": result["status"],
                              "diagnostics": result["diagnostics"], "limitations": limitations(result, "current")}))
        else:
            prior, current = read_record(args.prior), read_record(args.current)
            groups = strict_loads(read_bytes(args.groups)) if args.groups else {}
            result = compare(prior, current, None, groups)
            if args.base:
                result["supplied_base"] = read_baseline(args.base, current)
            print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"triage-diagnostics: {error}. Use the retained command output or the manual triage path.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
