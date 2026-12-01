"""Prove that many units of *one* model share no site group.

This is the hard case.  Two units of the same handset model share the
GPU, the panel, the Chrome build, the time zone and the locale -- in
reality, that is what a factory produces.  A site that clusters on
``(gpu, panel, chrome, tz, locale)`` therefore sees one device, and a
fleet built that way is one device to that site no matter how many
units it has.

The guard has to separate the units on the axes that actually differ
between two units of the same model -- the canvas hash, the audio
fingerprint, the sensor readings, the storage estimate -- and it has
to do so while the shared axes stay shared, because a fleet whose
units differ in the GPU is a fleet that lies about the hardware it
claims to have.

Usage::

    python scripts\\fleet_one_model.py [--count 120] [--preset pixel-8-pro-android14]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.core.generator import ProfileGenerator  # noqa: E402
from novaprofile.core.site_groups import SiteGroupGuard  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=120)
    parser.add_argument("--preset", default="pixel-8-pro-android14")
    args = parser.parse_args()

    generator = ProfileGenerator()
    guard = SiteGroupGuard()

    started = time.monotonic()
    for index in range(args.count):
        config = generator.generate(
            preset_id=args.preset,
            master_seed=f"{index:064x}",
            stratum=index,
        )

        collision = guard.check(config, profile_id=f"p{index}")
        if collision is not None:
            print(f"COLLISION at profile {index}:")
            print(f"  {collision}")
            return 1

        guard.commit(config, profile_id=f"p{index}")

    elapsed = time.monotonic() - started
    print(f"preset:          {args.preset}")
    print(f"units:           {args.count}")
    print(f"groups checked:  {guard.total_count()}")
    print(f"elapsed:         {elapsed:.1f}s")
    print("result:          no collision")
    return 0


if __name__ == "__main__":
    sys.exit(main())
