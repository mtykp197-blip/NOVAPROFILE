"""Apply the ``form_factors`` change to the Chromium patch series.

The patch series carries the NOVA sources *inline* -- every line of
``nova_core_config.h`` and ``nova_core_config.cc`` is a ``+`` line of
a diff against a file that did not exist.  Editing those lines by hand
means keeping the hunk headers honest, which is the part a text
editor gets wrong.

This script makes the three edits the change needs and repairs the
hunk headers that follow, so the patch still applies.

Usage::

    python scripts\\patch_form_factors.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATCH = ROOT / "core_patch" / "patches" / "0001-nova-profile-core.patch"

#: The header of a hunk: ``@@ -a,b +c,d @@``.
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def _hunk_ranges(lines: list[str]) -> list[tuple[int, int, int, int]]:
    """Return the ``(old_start, old_count, new_start, new_count)`` of every hunk."""

    ranges: list[tuple[int, int, int, int]] = []
    for line in lines:
        match = HUNK.match(line)
        if match is None:
            continue
        old_start = int(match.group(1))
        old_count = int(match.group(2)) if match.group(2) is not None else 1
        new_start = int(match.group(3))
        new_count = int(match.group(4)) if match.group(4) is not None else 1
        ranges.append((old_start, old_count, new_start, new_count))
    return ranges


def _renumber(lines: list[str]) -> list[str]:
    """Repair the hunk headers after lines have been added to a hunk.

    The header of a hunk says how many lines the hunk covers on each
    side of the diff.  A line that is added to the hunk changes the
    count of the new side, and every hunk after it changes its start.
    """

    out: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        match = HUNK.match(line)
        if match is None:
            out.append(line)
            index += 1
            continue

        # Walk the body of the hunk and count the lines on each side.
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
        out.append(
            f"@@ -{old_start},{old_count} +{new_start},{new_count} @@"
            + match.group(0)[match.group(0).index("@@", 3) + 2 :]
        )
        out.extend(body)
    return out


def main() -> int:
    text = PATCH.read_text(encoding="utf-8")
    lines = text.split("\n")

    edits = 0

    # -- 1. the struct gains the field -------------------------------
    needle = "+  std::string ua_full_version;\n"
    addition = (
        "+  std::string ua_full_version;\n"
        "+\n"
        "+  // The form factors of the device, as the high-entropy hint\n"
        "+  // ``formFactors`` carries them.\n"
        "+  //\n"
        "+  // Blink works this hint out from the device it runs on, and a desktop\n"
        "+  // Chromium answers with an empty list -- because a desktop has no form\n"
        "+  // factor to report.  A core that emulates a handset and answers with\n"
        "+  // an empty list is a core whose two halves disagree: the user agent\n"
        "+  // says Android and the hint says nothing.\n"
        "+  std::vector<std::string> form_factors;\n"
    )
    if needle in text:
        text = text.replace(needle, addition, 1)
        lines = text.split("\n")
        edits += 1

    # -- 2. the parser reads the list ---------------------------------
    needle = (
        '+         ReadString(dict, "ua_full_version", &out->ua_full_version, error);\n'
    )
    addition = (
        '+         ReadString(dict, "ua_full_version", &out->ua_full_version, error) &&\n'
        '+         ReadStringListOrDefault(dict, "form_factors", &out->form_factors,\n'
        '+                                  error);\n'
    )
    if needle in text:
        text = text.replace(needle, addition, 1)
        lines = text.split("\n")
        edits += 1

    # -- 3. the reader of the list ------------------------------------
    needle = (
        "+bool ReadStringList(const base::DictValue& dict,\n"
    )
    addition = (
        "+// The same as ReadStringList, but a field that is not there at all is\n"
        "+// accepted and leaves the list as it was.\n"
        "+//\n"
        "+// A field that is *new* in the configuration has to be optional: a profile\n"
        "+// written by an older control plane does not carry it, and the core has to\n"
        "+// serve that profile rather than refuse to start.\n"
        "+bool ReadStringListOrDefault(const base::DictValue& dict,\n"
        "+                              const char* key,\n"
        "+                              std::vector<std::string>* out,\n"
        "+                              std::string* error) {\n"
        "+  const base::Value* value = dict.Find(key);\n"
        "+  if (!value) {\n"
        "+    return true;\n"
        "+  }\n"
        "+  return ReadStringList(dict, key, out, error);\n"
        "+}\n"
        "+\n"
        "+bool ReadStringList(const base::DictValue& dict,\n"
    )
    if needle in text:
        text = text.replace(needle, addition, 1)
        lines = text.split("\n")
        edits += 1

    if not edits:
        print("nothing to do -- the patch already carries the change")
        return 0

    lines = _renumber(lines)
    PATCH.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(f"applied {edits} edits and renumbered the hunks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
