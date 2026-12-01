"""Find the value the two engines render differently.

The site-group guard has two implementations: the one in the control
plane (Python) and the one in the sidecar (Rust).  They have to agree
exactly -- a signature that differs between them is a collision one of
them sees and the other does not, which is the worst kind of bug.

This script renders the document value by value in Python and asks the
sidecar for the same, and prints the first value the two render
differently.

Usage::

    python scripts\\parity_check.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.core.generator import ProfileGenerator  # noqa: E402
from novaprofile.core.site_groups import _document_of, _render  # noqa: E402
from novaprofile.sidecar.client import shared_client  # noqa: E402


def main() -> int:
    generator = ProfileGenerator()
    config = generator.generate(
        preset_id="pixel-8-pro-android14", master_seed="0" * 64, stratum=0
    )
    document = _document_of(config)

    client = shared_client()
    if client is None or not client.available:
        print("the sidecar is not running")
        return 1

    # The sidecar renders the whole document for the full group; the
    # pieces of it are compared here by asking it for the axes it can
    # render individually.
    signatures = {item["group"]: item["hash"] for item in client.signatures(document)}
    print("rust groups:", len(signatures))

    # Recompute the full group the way the control plane does, and the
    # way the sidecar does, and compare the *pieces* rather than the
    # hashes: a hash says that they differ, not where.
    pieces_python = [
        f"{name}={_render(document[name])}" for name in sorted(document)
    ]

    # Ask the sidecar to render the document itself, one key at a time.
    rendered = client.call("debug.render", {"document": document})["rendered"]
    rust_pieces = [f"{name}={rendered[name]}" for name in sorted(rendered)]

    differences = 0
    for python_piece, rust_piece in zip(pieces_python, rust_pieces):
        if python_piece != rust_piece:
            differences += 1
            if differences <= 5:
                print("DIFFERENT")
                print("  python:", python_piece[:200])
                print("  rust:  ", rust_piece[:200])

    print(f"pieces: {len(pieces_python)}, differences: {differences}")
    return 0 if differences == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
