"""Show the command lines of every child process the browser starts.

The renderer's command line is what tells the renderer what it is
allowed to know.  This prints the ones that mention ``nova``.

Usage::

    python scripts\\bs_child_cmdlines.py
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.core.generator import ProfileGenerator  # noqa: E402
from novaprofile.launcher.launcher import BrowserLauncher  # noqa: E402
from novaprofile.probe.e2e import find_browser  # noqa: E402


def child_command_lines() -> list[str]:
    """The command lines of the browser and every child it started."""

    out = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            "Get-CimInstance Win32_Process | "
            "Where-Object { $_.Name -match '^(chrome|NOVAPROFILE)\\.exe$' } | "
            "ForEach-Object { $_.ProcessId.ToString() + ' || ' + $_.CommandLine }",
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    return [line for line in out.stdout.splitlines() if line.strip()]


async def main() -> int:
    from novaprofile.core.generator import ProfileGenerator as PG

    config = PG().generate(
        preset_id="pixel-8-pro-android14", master_seed="0" * 64, stratum=0, proxy=None
    )

    launcher = BrowserLauncher(chrome_path=find_browser(None))
    launched = launcher.launch(config)
    try:
        time.sleep(8.0)
        lines = child_command_lines()
        print(f"=== {len(lines)} browser processes ===")
        for line in lines:
            pid, _, cmd = line.partition(" || ")
            # The payload switch is long; the interesting part is its name.
            interesting = [
                part
                for part in cmd.split()
                if part.startswith("--nova") or part.startswith("--type")
            ]
            print(f"[{pid}] {' '.join(interesting) if interesting else cmd[:160]}")
            if "--nova-js-payload" in cmd:
                idx = cmd.find("--nova-js-payload")
                print(f"      ...nova-js-payload... {cmd[idx:idx + 120]}")
    finally:
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
