#!/usr/bin/env python3
"""Add one entry to CHANGELOG.md's ``## [Unreleased]`` block, and only there.

    python3 scripts/changelog-add.py Changed "Releases now ..."

Every release repeats the ``### Added``/``### Changed``/... headings, so a plain
``sed`` edit on ``### Changed`` hits all of them (#419). This script touches only
the Unreleased block: it merges any repeated subsection headings there into one
set, in Keep a Changelog order, then appends the entry under its section.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SECTIONS = ("Added", "Changed", "Deprecated", "Removed", "Fixed", "Security")
UNRELEASED = "## [Unreleased]"
RELEASE = re.compile(r"^## \[")
SUBSECTION = re.compile(r"^### (\S.*?)\s*$")


def add_entry(text: str, section: str, entry: str) -> str:
    lines = text.splitlines()
    try:
        start = lines.index(UNRELEASED) + 1
    except ValueError:
        raise SystemExit(f"CHANGELOG.md has no '{UNRELEASED}' heading") from None
    end = next((i for i in range(start, len(lines)) if RELEASE.match(lines[i])), len(lines))

    preamble: list[str] = []
    bodies: dict[str, list[str]] = {}
    current: list[str] = preamble
    for line in lines[start:end]:
        match = SUBSECTION.match(line)
        if match:
            name = match.group(1)
            if name not in SECTIONS:
                raise SystemExit(f"unknown changelog section '### {name}' under {UNRELEASED}")
            current = bodies.setdefault(name, [])
        else:
            current.append(line)

    bullet = entry if entry.startswith("- ") else f"- {entry}"
    items = [line for line in bodies.get(section, []) if line.strip()]
    bodies[section] = [*items, bullet]

    block = [line for line in preamble if line.strip()]
    for name in SECTIONS:
        body = [line for line in bodies.get(name, []) if line.strip()]
        if body:
            block += ["", f"### {name}", "", *body]
    block.append("")
    return "\n".join([*lines[:start], *block, *lines[end:]]) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("section", choices=SECTIONS)
    parser.add_argument("entry", help="the entry text; a leading '- ' is optional")
    parser.add_argument(
        "--file", type=Path, default=Path(__file__).resolve().parents[1] / "CHANGELOG.md"
    )
    args = parser.parse_args(argv)
    path: Path = args.file
    text = add_entry(path.read_text(encoding="utf-8"), args.section, args.entry)
    path.write_text(text, encoding="utf-8")
    print(f"added to {UNRELEASED} / ### {args.section} in {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
