"""Prove that a fleet of profiles shares no site group.

The objective of NOVAPROFILE is that a site cannot tell two profiles of
the fleet apart as one person, or as one device.  The guard that answers
that is :mod:`novaprofile.core.site_groups`, which compares the *groups
of axes a vendor reads together* rather than the axes one by one.

This script builds a fleet, runs the guard over it and reports the first
collision it finds.  It is the check that has to pass before a fleet is
handed out.

Usage::

    python scripts\\fleet_collision_check.py [--count 200]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.core.devices import DEVICE_PRESETS  # noqa: E402
from novaprofile.core.generator import ProfileGenerator  # noqa: E402
from novaprofile.core.site_groups import SiteGroupGuard  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=200)
    args = parser.parse_args()

    generator = ProfileGenerator()
    guard = SiteGroupGuard()
    preset_ids = [preset.preset_id for preset in DEVICE_PRESETS]

    started = time.monotonic()
    committed = 0
    for index in range(args.count):
        preset_id = preset_ids[index % len(preset_ids)]
        seed = f"{index:064x}"
        config = generator.generate(preset_id=preset_id, master_seed=seed, stratum=index)

        collision = guard.check(config, profile_id=f"p{index}")
        if collision is not None:
            print(f"COLLISION at profile {index} (preset {preset_id}):")
            print(f"  {collision}")
            return 1

        guard.commit(config, profile_id=f"p{index}")
        committed += 1

    elapsed = time.monotonic() - started
    print(f"profiles:        {committed}")
    print(f"groups checked:  {guard.total_count()}")
    print(f"elapsed:         {elapsed:.1f}s")
    print("result:          no collision")
    return 0


if __name__ == "__main__":
    sys.exit(main())
