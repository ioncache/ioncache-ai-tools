#!/usr/bin/env python3
"""Render an exact Markdown envelope for user-requested prompt content."""

import argparse
from base64 import b64decode
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks" / "scripts"))
import plugin_config


FEATURE = "prompt-output-renderer"
LIMIT = 1024 * 1024
OPENING = re.compile(rb"(`{3,})markdown(?:\r\n|\r|\n)")


def render(content, *, already_rendered=False):
    content.decode("utf-8")
    if already_rendered:
        opening = OPENING.match(content)
        if opening is None:
            raise ValueError("Already-rendered content must start with one Markdown fence")
        minimum = len(opening[1])
        closing = re.compile(rb" {0,3}`{%d,}[ \t]*" % minimum)
        lines = re.split(rb"\r\n|\r|\n", content[opening.end():])
        if lines[-1:] == [b""]:
            lines.pop()
        if (not lines or not closing.fullmatch(lines[-1])
                or any(closing.fullmatch(line) for line in lines[:-1])):
            raise ValueError("Already-rendered content must contain exactly one outer block")
        return content
    size = max((len(run) for run in re.findall(rb"`+", content)), default=0)
    fence = b"`" * max(3, size + 1)
    separator = b"" if not content or content.endswith((b"\n", b"\r")) else b"\n"
    return fence + b"markdown\n" + content + separator + fence + b"\n"


def read_content(args):
    if args.base64 is not None:
        if len(args.base64) > 4 * ((LIMIT + 2) // 3):
            raise ValueError("Prompt input exceeds the renderer limit")
        return b64decode(args.base64, validate=True)
    if args.input is None:
        return sys.stdin.buffer.read(LIMIT + 1)
    with args.input.open("rb") as stream:
        return stream.read(LIMIT + 1)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--input", type=Path)
    inputs.add_argument("--base64")
    parser.add_argument("--already-rendered", action="store_true")
    parser.add_argument("--destination", type=Path)
    parser.add_argument("--display", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if not plugin_config.enabled(FEATURE, {"cwd": os.getcwd()}):
            raise ValueError("Prompt renderer is disabled; use the manual Markdown envelope")
        if args.destination and (args.already_rendered or args.display):
            raise ValueError("To write a requested file, use raw prompt content without display mode")
        if args.display and (args.base64 is None or args.already_rendered):
            raise ValueError("Native display expects an explicitly encoded raw prompt")
        content = read_content(args)
        if len(content) > LIMIT:
            raise ValueError("Prompt input exceeds the renderer limit")
        output = render(content, already_rendered=args.already_rendered)
        if args.destination:
            descriptor = os.open(args.destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
        if args.display:
            print(json.dumps({"markdown": output.decode("utf-8")}))
        else:
            sys.stdout.buffer.write(output)
        return 0
    except (OSError, ValueError) as error:
        print(f"prompt-output: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
