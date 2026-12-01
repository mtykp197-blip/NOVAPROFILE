"""Write a file the patch series adds back into the series.

The series carries the NOVA sources *inline*: a file the series adds is
a hunk of ``+`` lines against a file that did not exist.  When a source
under ``src/`` changes, the series has to change with it, and the hunk
header -- which says how many lines the file has -- has to be repaired.

This script replaces the series' copy of a file with the one under
``src/`` and renumbers the hunks that follow.

Usage::

    python scripts\\sync_patch_sources.py <path-in-the-tree> [...]
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATCH_DIR = ROOT / "core_patch" / "patches"
SRC_DIR = ROOT / "core_patch" / "src"

#: The header of a hunk: ``@@ -a,b +c,d @@``.
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def _renumber(lines: list[str]) -> list[str]:
    """Repair the hunk headers after the body of a hunk has changed."""

    out: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        match = HUNK.match(line)
        if match is None:
            out.append(line)
            index += 1
            continue

        body: list[str] = []
        index += 1
        while index < len(lines) and not HUNK.match(lines[index]):
            if lines[index].startswith("diff --git "):
                break
            body.append(lines[index])
            index += 1

        old_count = sum(1 for entry in body if entry[:1] in (" ", "-"))
        new_count = sum(1 for entry in body if entry[:1] in (" ", "+"))

        old_start = int(match.group(1))
        new_start = int(match.group(3))
        # The context after the header is the function name Git records.
        context = match.group(0)[match.group(0).index("@@", 3) + 2 :]
        out.append(f"@@ -{old_start},{old_count} +{new_start},{new_count} @@{context}")
        out.extend(body)
    return out


def _replace_file(lines: list[str], tree_path: str, source: str) -> list[str]:
    """Replace the series' copy of ``tree_path`` with ``source``."""

    out: list[str] = []
    index = 0
    replaced = False
    while index < len(lines):
        line = lines[index]
        if not line.startswith("diff --git "):
            out.append(line)
            index += 1
            continue

        header = line
        index += 1
        body: list[str] = []
        while index < len(lines) and not lines[index].startswith("diff --git "):
            body.append(lines[index])
            index += 1

        match = re.match(r"^diff --git a/(\S+) b/(\S+)$", header)
        if match is None or match.group(2) != tree_path or replaced:
            out.append(header)
            out.extend(body)
            continue

        replaced = True
        out.append(header)
        # The index line of a new file is a hash; it is left alone.
        for entry in body:
            if entry.startswith("index "):
                out.append(entry)
                break
            out.append(entry)
            break

        # The "---" and "+++" lines stay as they are.
        tail = body[1:] if body and body[0].startswith("index ") else body
        while tail and not tail[0].startswith("---"):
            tail = tail[1:]
        if tail:
            out.append(tail[0])
            tail = tail[1:]
            if tail:
                out.append(tail[0])
                tail = tail[1:]

        content = source.split("\n")
        if content and content[-1] == "":
            content = content[:-1]
        out.append(f"@@ -0,0 +1,{len(content)} @@")
        for entry in content:
            out.append(f"+{entry}")

    if not replaced:
        raise SystemExit(f"the series does not carry {tree_path}")
    return out


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: sync_patch_sources.py <path-in-the-tree> [...]")
        return 2

    for tree_path in sys.argv[1:]:
        source_path = SRC_DIR / Path(tree_path).name
        if not source_path.exists():
            print(f"no source for {tree_path} (expected {source_path})")
            return 1
        source = source_path.read_text(encoding="utf-8")

        for patch in sorted(PATCH_DIR.glob("*.patch")):
            lines = patch.read_text(encoding="utf-8").split("\n")
            if not any(
                line.startswith(f"diff --git ") and line.endswith(f" b/{tree_path}")
                for line in lines
            ):
                continue
            lines = _replace_file(lines, tree_path, source)
            lines = _renumber(lines)
            patch.write_text("\n".join(lines), encoding="utf-8", newline="\n")
            print(f"{patch.name}: {tree_path} synced")

    return 0


if __name__ == "__main__":
    sys.exit(main())
