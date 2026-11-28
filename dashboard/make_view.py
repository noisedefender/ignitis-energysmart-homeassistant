#!/usr/bin/env python3
"""Builds the Lovelace tab for one or more Ignitis metering objects.

    python make_view.py 123456                    # prints the tab to the screen
    python make_view.py 123456 789012 -o my_view.yaml

Every number is the id of one metering object (see "Dashboard tab" in the README).
An existing output file is never overwritten unless you add --force.
Needs only Python 3.9 or newer (no extra packages).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

TEMPLATE = Path(__file__).with_name("ignitis_view.template.yaml")
BEGIN = "  # >>> OBJECT SECTION"
END = "  # <<< OBJECT SECTION"
PLACEHOLDER = "__OBJECT_ID__"
HEADER = (
    "# Ignitis EnergySmart: ONE tab (view) for a Home Assistant dashboard, layout \"sections\".\n"
    "# Needs two frontend cards from HACS: \"Mushroom\" and \"card-mod\".\n"
    "# Made by make_view.py for the metering objects: {ids}\n"
    "#\n"
    "# Paste into the YAML editor of a NEW, EMPTY tab:\n"
    "# Edit view -> three dots -> Edit in YAML -> select all (Ctrl+A) -> paste -> Save.\n"
    "# Pasting replaces everything that was in that tab.\n"
)


def build_view(object_ids: list[str], template: str | None = None) -> str:
    """Return the text of the tab with one section for every metering object."""
    if not object_ids:
        raise ValueError("give at least one object id")
    for object_id in object_ids:
        if not re.fullmatch(r"\d{1,12}", object_id):
            raise ValueError(f"'{object_id}' is not an object id (digits only)")
    if len(set(object_ids)) != len(object_ids):
        raise ValueError("an object id is listed twice")

    text = TEMPLATE.read_text(encoding="utf-8") if template is None else template
    lines = text.split("\n")
    try:
        first = next(i for i, line in enumerate(lines) if line.startswith("title:"))
        begin = next(i for i, line in enumerate(lines) if line.startswith(BEGIN))
        end = next(i for i, line in enumerate(lines) if line.startswith(END))
    except StopIteration as err:
        raise ValueError("the template file is damaged (markers not found)") from err
    head = "\n".join(lines[first:begin])
    section = "\n".join(lines[begin + 1 : end])
    if PLACEHOLDER not in section:
        raise ValueError("the template file is damaged (no placeholder)")

    parts = [HEADER.format(ids=", ".join(object_ids)) + head]
    parts += [section.replace(PLACEHOLDER, object_id) for object_id in object_ids]
    return "\n".join(parts).rstrip("\n") + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the Ignitis EnergySmart dashboard tab.")
    parser.add_argument("object_ids", nargs="+", help="metering object id(s), digits only")
    parser.add_argument("-o", "--output", help="write to this new file instead of the screen")
    parser.add_argument("--force", action="store_true", help="overwrite the output file if it exists")
    args = parser.parse_args(argv)
    try:
        result = build_view(args.object_ids)
    except ValueError as err:
        print(f"Error: {err}", file=sys.stderr)
        return 2
    if not args.output:
        sys.stdout.write(result)
        return 0
    path = Path(args.output)
    if path.exists() and not args.force:
        print(f"Error: {path} already exists. Choose another name or add --force.", file=sys.stderr)
        return 2
    path.write_text(result, encoding="utf-8")
    print(f"Written: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
