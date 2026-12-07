#!/usr/bin/env python3
"""Discover PR templates and apply scoped, freshness-checked description edits."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

import review_ledger as ledger
from report_json import strict_loads
from review_comments import command, encode, graphql, parse_pr_url

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks" / "scripts"))
import plugin_config


FEATURE = "pr-description-preservation"
TEMPLATE = re.compile(r"(?i)(?:\.github/|docs/)?(?:pull_request_template(?:\.md)?|pull_request_template/[^/]+\.md)")
FALLBACK = "# Overview\n\n# Details\n"
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*$")
UNDERLINE = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
LIST_ITEM = re.compile(r"^ {0,3}(?:[-*+]|\d{1,9}[.)])(?:[ \t]|$)")
QUOTE = re.compile(r"^ {0,3}>")
INDENT = re.compile(r"^(?: {4}| {0,3}\t)")
THEMATIC_BREAK = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
REFERENCE_DEFINITION = re.compile(
    r" {0,3}\[((?:\\[^\n]|[^\[\]\\]){1,999})\]:[ \t]*(?:\n[ \t]*)?"
    r"(?:<(?:\\[^\n]|[^<>\\\n])*>|((?!<)[^\s\x00-\x1f\x7f]+))"
    r"""(?:(?:[ \t]+|\n[ \t]*)(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\((?:\\.|[^()\\])*\)))?"""
    r"[ \t]*\n"
)
CHECKBOX = re.compile(r"^([ \t]*(?:[-*+]|\d+[.)])[ \t]+\[)([ xX])(\][ \t]+\S.*)$")
AUDIT_START = "<!-- ioncache-audit:start -->"
AUDIT_END = "<!-- ioncache-audit:end -->"
require = ledger.require

PULL = """
query($owner: String!, $repo: String!, $number: Int!) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $number) {
      id number title body url lastEditedAt viewerCanUpdate
      userContentEdits(first: 100) { totalCount nodes { id editedAt deletedAt } }
    }
  }
}
"""


def templates(root, ref):
    commit = ledger.git(root, ["rev-parse", "--verify", "--end-of-options", ref + "^{commit}"]).decode().strip()
    entries = ledger.git(root, ["ls-tree", "-r", "-z", commit]).split(b"\0")
    candidates = {}
    for entry in filter(None, entries):
        header, path = entry.decode(errors="surrogateescape").split("\t", 1)
        mode, kind, oid = header.split()
        if mode in ("100644", "100755") and kind == "blob" and TEMPLATE.fullmatch(path):
            candidates[path] = oid
    return commit, candidates


def markdown_lines(value, *, comments=True):
    lines = value.splitlines(keepends=True)
    fence = None
    comment = False
    for i, line in enumerate(lines):
        match = FENCE.match(line)
        if comment:
            comment = "-->" not in line
            yield i, line, False
        elif fence:
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence = None
            yield i, line, False
        elif match:
            fence = match[1]
            yield i, line, False
        elif comments and line.lstrip().startswith("<!--"):
            comment = "-->" not in line
            yield i, line, False
        else:
            yield i, line, True


def remove_guidance(source):
    output = []
    pending = []
    for _, line, active in markdown_lines(source, comments=False):
        stripped = line.strip()
        if pending:
            pending.append(line)
            if "-->" in line:
                if not line.split("-->", 1)[1].strip():
                    pending.clear()
                else:
                    output.extend(pending)
                    pending.clear()
        elif active and stripped.startswith("<!--"):
            marker = stripped[4:]
            if "-->" not in marker:
                pending.append(line)
            elif marker.split("-->", 1)[1].strip():
                output.append(line)
        else:
            output.append(line)
    return "".join([*output, *pending])


def valid_reference_destination(destination):
    depth = 0
    for token in re.findall(r"\\[\\()]|[()]", destination):
        if token == "(":
            depth += 1
        elif token == ")":
            depth -= 1
            if depth < 0:
                return False
    return True


def reference_prefix(lines):
    if not lines or not lines[0].lstrip(" ").startswith("["):
        return 0
    text = "\n".join(lines) + "\n"
    offset = 0
    while match := REFERENCE_DEFINITION.match(text, offset):
        if not match[1].strip() or (match[2] and not valid_reference_destination(match[2])):
            break
        offset = match.end()
    return text.count("\n", 0, offset)


def heading_rows(source):
    paragraph = []
    start = 0
    for i, line, active in markdown_lines(source):
        if not active:
            paragraph.clear()
            continue
        heading = HEADING.match(line)
        body = line.rstrip("\r\n")
        marker = UNDERLINE.fullmatch(body)
        if heading:
            yield i, i, len(heading[1]), re.sub(r"[ \t]+#+$", "", heading[2]).strip()
        elif marker:
            first = reference_prefix(paragraph)
            if first < len(paragraph):
                yield start + first, i, 1 if marker[1].startswith("=") else 2, " ".join(
                    line.strip() for line in paragraph[first:])
        elif body.strip() and not (QUOTE.match(body) or LIST_ITEM.match(body) or THEMATIC_BREAK.fullmatch(body)):
            if paragraph or not INDENT.match(body):
                if not paragraph:
                    start = i
                paragraph.append(body.rstrip(" \t"))
                continue
        paragraph.clear()


def scaffold(source, sections, checklist):
    lines = remove_guidance(source).splitlines(keepends=True)
    headings = list(heading_rows("".join(lines)))
    if not headings:
        require(not sections, "Template has no named sections; use its preserved text as the draft scaffold")
    require(isinstance(sections, dict) and set(sections) <= {str(i + 1) for i in range(len(headings))},
            "Select only section IDs returned by the scaffold")
    require(isinstance(checklist, dict), "Checklist evidence must map exact task text to evidence")
    found = set()
    for i, line, active in markdown_lines("".join(lines)):
        match = CHECKBOX.fullmatch(line.rstrip("\r\n")) if active else None
        if match and match[3][1:].strip() in checklist:
            key = match[3][1:].strip()
            require(key not in found, "Checklist text is ambiguous; preserve it unchanged")
            ledger.text(checklist[key])
            found.add(key)
            lines[i] = match[1] + "x" + match[3] + line[len(line.rstrip("\r\n")):]
    require(found == checklist.keys(), "Checklist evidence must name an existing task")
    for ordinal, (start, end, _, name) in reversed(list(enumerate(headings, 1))):
        title_end = end if start == end else end - 1
        title = re.sub(r"[ \t]*\(optional\)(?=[ \t#\r\n]*$)", "", lines[title_end], flags=re.IGNORECASE)
        if not title.strip() and start < title_end:
            del lines[title_end]
            end -= 1
        elif name.casefold() != "(optional)":
            lines[title_end] = title
        if str(ordinal) in sections:
            content = ledger.text(sections[str(ordinal)])
            require(not list(heading_rows(content)), "Supply section content without adding headings")
            newline = "\r\n" if lines[end].endswith("\r\n") else "\n"
            if not lines[end].endswith(("\r", "\n")):
                lines[end] += newline
            separator = "" if end + 1 < len(lines) and not lines[end + 1].strip() else newline
            lines[end + 1:end + 1] = [newline + content.strip() + newline + separator]
    return {"body": "".join(lines),
            "sections": [{"id": str(i + 1), "heading": row[3]} for i, row in enumerate(headings)]}


def managed(body, *, include_known=True):
    blocks = []
    if AUDIT_START in body or AUDIT_END in body:
        require(body.count(AUDIT_START) == body.count(AUDIT_END) == 1, "Audit link markers are ambiguous")
        start, end = body.index(AUDIT_START), body.index(AUDIT_END)
        require(start < end, "Audit link markers are inverted")
        blocks.append(body[start:end + len(AUDIT_END)])
    if not include_known:
        return blocks
    return blocks + known_issues(body)


def known_issues(body):
    blocks = []
    lines = body.splitlines(keepends=True)
    headings = list(heading_rows(body))
    for i, (start, _, level, name) in enumerate(headings):
        if name.casefold() == "known issues not fixed here":
            end = next((later[0] for later in headings[i + 1:] if later[2] <= level), len(lines))
            blocks.append("".join(lines[start:end]))
    return blocks


def region_sections(body, start, end):
    offsets = [0]
    for line in body.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    headings, lineage = [(0, ())], []
    for first, _, level, name in heading_rows(body):
        while lineage and lineage[-1][0] >= level:
            lineage.pop()
        lineage.append((level, name))
        headings.append((offsets[first], tuple(lineage)))
    selected = tuple(next(path for offset, path in reversed(headings) if offset <= position)
                     for position in (start, end - 1))
    require(all(sum(path == section for _, path in headings) == 1 for section in selected),
            "Requested section is ambiguous; inspect the fresh description")
    return selected


def edit_body(original, live, edits, *, owned_known=None):
    require(isinstance(edits, list), "Body edits must be an ordered list of exact regions")
    positions = []
    for edit in edits:
        ledger.fields(edit, "before after")
        before, after = edit["before"], edit["after"]
        require(isinstance(before, str) and isinstance(after, str), "Region values must be exact text")
        if before:
            old = original.find(before)
            start = live.find(before)
            require(old >= 0 and original.find(before, old + 1) < 0
                    and start >= 0 and live.find(before, start + 1) < 0,
                    "Requested region changed or is ambiguous; inspect the fresh description")
            if original != live:
                require(region_sections(original, old, old + len(before)) ==
                        region_sections(live, start, start + len(before)),
                        "Requested region moved to a different section; inspect the fresh description")
        else:
            require(not original and not live and len(edits) == 1, "An empty region requires an unchanged empty body")
            start = 0
        positions.append((start, start + len(before), after))
    result, boundary = live, len(live)
    for start, end, after in sorted(positions, reverse=True):
        require(end <= boundary, "Requested body regions overlap")
        result = result[:start] + after + result[end:]
        boundary = start
    if owned_known is not None:
        ledger.fields(owned_known, "before after")
        require(isinstance(owned_known["before"], list) and isinstance(owned_known["after"], list)
                and known_issues(original) == known_issues(live) == owned_known["before"]
                and known_issues(result) == owned_known["after"] and len(owned_known["after"]) <= 1,
                "Existing known-issue section changed or proposed section differs from reviewed text")
    preserve_known = owned_known is None
    require(managed(result, include_known=preserve_known) == managed(live, include_known=preserve_known),
            "Scoped edits must preserve managed audit and known-issue regions")
    require(checklist_lines(result) == checklist_lines(live), "Scoped prose edits must preserve existing checklist lines")
    return result


def checklist_lines(body):
    return [line for _, line, active in markdown_lines(body) if active and CHECKBOX.fullmatch(line.rstrip("\r\n"))]


def coordinates(url):
    parsed = parse_pr_url(url)
    require(parsed is not None, "Use an exact github.com pull request URL")
    return parsed


def observe(url):
    repo, number = coordinates(url)
    owner, name = repo.split("/")
    data = graphql(PULL, {"owner": owner, "repo": name, "number": number})
    request = (data.get("repository") or {}).get("pullRequest")
    require(isinstance(request, dict) and request["url"].casefold() == url.rstrip("/").casefold(),
            "Pull request is unavailable or moved; resolve the exact target")
    verify_history(request)
    return request


def verify_history(observed):
    history = observed.get("userContentEdits")
    require(isinstance(history, dict) and isinstance(history.get("nodes"), list) and
            type(history.get("totalCount")) is int, "PR edit history is unavailable")
    nodes = history["nodes"]
    require(len(nodes) == min(history["totalCount"], 100) and all(
        isinstance(row, dict) and row.get("id") and row.get("editedAt") for row in nodes),
        "PR edit history is incomplete")
    if observed.get("lastEditedAt"):
        require(any(row["editedAt"] == observed["lastEditedAt"] and not row.get("deletedAt") for row in nodes),
                "Latest PR edit is unavailable; inspect edit history on GitHub")
    return history


def history_continuity(observed, live):
    before, after = verify_history(observed), verify_history(live)
    previous, current = before["nodes"], after["nodes"]
    require(live["id"] == observed["id"] and after["totalCount"] >= before["totalCount"],
            "Pull request identity or edit history changed unexpectedly")
    if before != after:
        delta = after["totalCount"] - before["totalCount"]
        overlap = current[delta:]
        require(0 < delta <= len(current) and (not previous or overlap and overlap == previous[:len(overlap)])
                and not any(node["deletedAt"] for node in current[:delta]),
                "Cannot establish edit history continuity; take a fresh observation")
    else:
        require(live["lastEditedAt"] == observed["lastEditedAt"] and live["body"] == observed["body"],
                "Body changed without visible edit history; take a fresh observation")


def mutation(url, patch):
    repo, number = coordinates(url)
    return command(["gh", "api", "--hostname", "github.com", "--method", "PATCH",
                    f"repos/{repo}/pulls/{number}", "--input", "-"], data=encode(patch))


def apply(url, observed, edits, title, *, execute=False, owned_known=None, before_write=None):
    live = observe(url)
    history_continuity(observed, live)
    require(isinstance(edits, list), "Body edits must be an ordered list of exact regions")
    body = edit_body(observed["body"], live["body"], edits, owned_known=owned_known) if edits or owned_known else live["body"]
    patch = {"body": body} if body != live["body"] else {}
    if title is not None:
        ledger.text(title)
        require(observed["title"] == live["title"], "PR title changed; inspect the fresh title before editing")
        if title != live["title"]:
            patch["title"] = title
    if not execute or not patch:
        return {"url": live["url"], "observed": live, "patch": patch, "applied": False}
    require(live["viewerCanUpdate"], "The authenticated account cannot edit this pull request")
    if before_write is not None:
        before_write(live, patch)
    uncertain = False
    try:
        mutation(url, patch)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        uncertain = True
    checked = observe(url)
    require(checked["id"] == live["id"] and all(
        checked[field] == patch.get(field, live[field]) for field in ("body", "title")),
        "Read-back differs; inspect current PR content and history before any retry")
    return {"url": checked["url"], "observed": checked, "patch": patch, "applied": True, "reconciled": uncertain}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    draft = commands.add_parser("scaffold")
    draft.add_argument("--ref", default="HEAD")
    draft.add_argument("--template")
    draft.add_argument("--content", action="store_true")
    for name in ("observe", "preview", "apply"):
        commands.add_parser(name).add_argument("url")
    args = parser.parse_args(argv)
    try:
        root = ledger.worktree()
        catalog = plugin_config.defaults()
        disabled = plugin_config.synchronize(str(root), catalog=catalog, strict=True, persist=False)
        if FEATURE not in catalog or FEATURE in disabled:
            result = {"enabled": False, "reason": "Use the existing manual PR description workflow."}
        elif args.command == "scaffold":
            commit, candidates = templates(root, args.ref)
            selected = args.template or (next(iter(candidates)) if len(candidates) == 1 else None)
            if not selected and candidates:
                result = {"commit": commit, "candidates": sorted(candidates), "selection_required": True}
            else:
                require(selected is None or selected in candidates, "Choose a discovered template")
                source = ledger.git(root, ["cat-file", "blob", candidates[selected]]).decode() if selected else FALLBACK
                content = strict_loads(sys.stdin.read()) if args.content else {"sections": {}, "checklist": {}}
                ledger.fields(content, "sections checklist")
                result = {"commit": commit, "template": selected, "candidates": sorted(candidates),
                          **scaffold(source, content["sections"], content["checklist"])}
        elif args.command == "observe":
            result = observe(args.url)
        else:
            data = strict_loads(sys.stdin.read())
            ledger.fields(data, "observed edits title")
            result = apply(args.url, data["observed"], data["edits"], data["title"], execute=args.command == "apply")
        print(json.dumps(result, indent=2))
        return 0
    except (KeyError, OSError, TypeError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"pr-description: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
