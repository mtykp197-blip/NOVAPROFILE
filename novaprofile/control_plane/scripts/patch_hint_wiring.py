"""Wire the profile's client hints into every request.

Chromium sends the high-entropy hints -- the platform version, the
architecture, the bitness, the model, the full version list -- only
after the server has asked for them in its ``Accept-CH`` answer.

For a profile that is a problem, and the problem was measured: the
server's ``Accept-CH`` answer arrives on some requests and not on
others, so the same profile sends a *different* set of hints from one
request to the next.  A site that reads the user agent and the hints
together then sees a request that describes "Android 16" in one place
and "Android" in another, and concludes that the browser is not what
it says it is -- which is the deduction worth five points.

This script adds the call that puts the profile's hints on every
request, into the hunk that patches Chromium's own client hints code.

Usage::

    python scripts\\patch_hint_wiring.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATCH = ROOT / "core_patch" / "patches" / "0001-nova-profile-core.patch"

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")

#: The hunk that patches Chromium's own client hints code.
ANCHOR = "    if (content::HasNovaUserAgentMetadata()) {"

#: The call that is added after the metadata has been taken.
CALL = """
    // NOVA Profile Core: the profile's hints go on every request.
    //
    // Chromium sends the high-entropy hints only after the server has
    // asked for them, and the asking is not something a profile can
    // predict.  The same profile therefore sent a different set of
    // hints from one request to the next, and a request that carries
    // "Android 16" in the user agent and only "Android" in the hints
    // describes two different machines to a site that reads both.
    //
    // The profile's hints replace the host's: the host's describe the
    // desktop the browser runs on, and the profile's describe the
    // device it claims to be.
    content::AddNovaClientHints(&client_hints);
"""


def main() -> int:
    text = PATCH.read_text(encoding="utf-8")
    lines = text.split("\n")

    if "content::AddNovaClientHints(&client_hints);" in text:
        print("the series already carries the call")
        return 0

    # The hunk that patches the Chromium file is the one that holds
    # the anchor.  The call is added right after it, and the hunk
    # header is repaired afterwards.
    index = 0
    while index < len(lines):
        if lines[index] != f"+{ANCHOR}":
            index += 1
            continue

        # Walk back to the end of the metadata block: the anchor is
        # followed by the assignment and a blank line.
        end = index
        while end < len(lines) and not lines[end].startswith("+"):
            end += 1
        # The block ends with the closing brace of the ``if`` and the
        # blank line after it.
        while end < len(lines) and lines[end] != "+":
            end += 1
        end += 1

        for entry in CALL.strip("\n").split("\n"):
            lines.insert(end, f"+{entry}")
            end += 1
        lines.insert(end, "+")
        break

    PATCH.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print("the call was added to the client hints hunk")
    return 0


if __name__ == "__main__":
    sys.exit(main())
