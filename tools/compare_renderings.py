"""Compare the Python and the Rust rendering of one profile document.

The script asks the sidecar to render the document and compares it with
the Python rendering, field by field.  It is the diagnostic for the
"the two engines must agree" contract.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "novaprofile" / "control_plane"))

from novaprofile.core.generator import ProfileGenerator  # noqa: E402
from novaprofile.core.site_groups import _render  # noqa: E402

SIDECAR = REPO / "novaprofile" / "sidecar" / "target" / "release" / "nova-sidecar.exe"

PROFILES = [
    ("pixel-8-pro-android14", "0" * 64, 0),
    ("pixel-8-pro-android14", "1" * 64, 1),
    ("samsung-samsung-galaxy-s23", "2" * 64, 0),
    ("google-pixel-8-pro", "3" * 64, 2),
]


def rust_render(sidecar: Path, document: dict) -> dict:
    request = {
        "id": 1,
        "method": "debug.render",
        "params": {"document": document},
    }
    result = subprocess.run(
        [str(sidecar)],
        input=json.dumps(request) + "\n",
        capture_output=True,
        text=True,
        timeout=60,
    )
    response = json.loads(result.stdout.strip().splitlines()[0])
    return response["result"]["rendered"]


def main() -> int:
    generator = ProfileGenerator()
    failures = 0

    for preset_id, seed, stratum in PROFILES:
        profile = generator.generate(
            preset_id=preset_id, name="U", master_seed=seed, stratum=stratum
        )
        document = profile.model_dump(mode="json")
        theirs = rust_render(SIDECAR, document)

        for name in sorted(document):
            mine = _render(document[name])
            other = theirs.get(name, "")
            if mine == other:
                continue
            failures += 1
            print(f"DISAGREES: {preset_id} / {name}")
            print(f"  python: {mine[:400]}")
            print(f"  rust:   {other[:400]}")

    if failures:
        print(f"\n{failures} fields disagree")
        return 1
    print("every field agrees, on every profile")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
