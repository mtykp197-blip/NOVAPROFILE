"""Print the command line the browser is launched with.

The browser is the thing that has to carry the fingerprint and the
anti-leak settings, so the command line is what has to be checked.  A
setting that is right in the profile but missing from the command line
is a setting that does not exist.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "novaprofile" / "control_plane"))

from novaprofile.core.generator import ProfileGenerator  # noqa: E402
from novaprofile.launcher.launcher import BrowserLauncher  # noqa: E402
from novaprofile.probe.browserscan import _proxy_of  # noqa: E402


def main() -> int:
    browser = sys.argv[1] if len(sys.argv) > 1 else ""
    proxy = _proxy_of(sys.argv[2]) if len(sys.argv) > 2 else None

    generator = ProfileGenerator()
    config = generator.generate(
        preset_id="pixel-8-pro-android14",
        master_seed="0" * 64,
        stratum=0,
        proxy=proxy,
    )

    launcher = BrowserLauncher(chrome_path=browser or None)
    args = launcher.build_args(config, Path("C:/temp/profile"))

    print(f"{len(args)} arguments")
    print()
    for arg in args:
        print(f"  {arg}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
