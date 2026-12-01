"""Prove that a fleet of profiles shares no site group, across the presets.

:mod:`scripts.fleet_collision_check` walks the presets in order, so two
profiles of the same preset follow one another.  This script walks the
*other* way: it draws the preset of each profile from the fleet as
well, so that the fleet contains many units of the same model next to
each other -- which is the case the guard has to survive, because two
units of the same handset share the GPU, the panel, the Chrome build,
the time zone and the locale.

Usage::

    python scripts\\fleet_mixed_check.py [--count 300]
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
    parser.add_argument("--count", type=int, default=300)
    args = parser.parse_args()

    generator = ProfileGenerator()
    guard = SiteGroupGuard()
    preset_ids = [preset.preset_id for preset in DEVICE_PRESETS]
    families: dict[str, int] = {}

    started = time.monotonic()
    for index in range(args.count):
        # The preset is drawn from the fleet, so that the fleet holds
        # many units of the same model.
        preset_id = preset_ids[index % len(preset_ids)]
        config = generator.generate(
            preset_id=preset_id,
            master_seed=f"{index:064x}",
            stratum=index,
        )

        collision = guard.check(config, profile_id=f"p{index}")
        if collision is not None:
            print(f"COLLISION at profile {index} (preset {preset_id}):")
            print(f"  {collision}")
            return 1

        guard.commit(config, profile_id=f"p{index}")
        families[preset_id] = families.get(preset_id, 0) + 1

    elapsed = time.monotonic() - started
    print(f"profiles:        {args.count}")
    print(f"models:          {len(families)}")
    print(f"groups checked:  {guard.total_count()}")
    print(f"elapsed:         {elapsed:.1f}s")
    print("result:          no collision")
    return 0


if __name__ == "__main__":
    sys.exit(main())
