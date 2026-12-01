"""Extract a file the patch series adds into the canonical source tree.

The patch series carries the NOVA sources *inline*: a file the series
adds is a hunk of ``+`` lines against a file that did not exist.  The
same file also has to exist under ``src/``, because that is where the
build reads it from.

This script writes the file out of the patch, so that the two copies
can be compared and the patch can be regenerated from the source.

Usage::

    python scripts\\extract_patch_source.py <path-in-the-tree>
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATCH_DIR = ROOT / "core_patch" / "patches"
SRC_DIR = ROOT / "core_patch" / "src"

#: The header of a hunk.
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def extract(tree_path: str) -> str | None:
    """Return the content of ``tree_path`` as the patch series carries it."""

    for patch in sorted(PATCH_DIR.glob("*.patch")):
        lines = patch.read_text(encoding="utf-8").split("\n")
        index = 0
        while index < len(lines):
            if not lines[index].startswith("diff --git "):
                index += 1
                continue
            header = lines[index]
            index += 1
            body: list[str] = []
            while index < len(lines) and not lines[index].startswith("diff --git "):
                body.append(lines[index])
                index += 1

            match = re.match(
                r"^diff --git a/(\S+) b/(\S+)$", header
            )
            if match is None or match.group(2) != tree_path:
                continue
            if not any(line.startswith("+") for line in body):
                continue

            content: list[str] = []
            for line in body:
                if line.startswith("+++") or line.startswith("---"):
                    continue
                if line.startswith("@@"):
                    continue
                if line.startswith("+"):
                    content.append(line[1:])
            return "\n".join(content)
    return None


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: extract_patch_source.py <path-in-the-tree>")
        return 2

    tree_path = sys.argv[1]
    content = extract(tree_path)
    if content is None:
        print(f"the series does not carry {tree_path}")
        return 1

    target = SRC_DIR / Path(tree_path).name
    target.write_text(content, encoding="utf-8", newline="\n")
    print(f"wrote {len(content)} bytes to {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
