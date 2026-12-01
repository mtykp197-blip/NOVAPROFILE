"""Print the command line of every process of the core.

The renderer is a separate process, and Chromium rebuilds the command
line of every child from scratch.  The profile therefore has to be
handed to the renderer explicitly, and this script shows whether it
was: the command line of the running processes says whether the
payload switch is there and whether it carries anything.

Usage::

    python scripts\\bs_process_cmdline.py "<proxy>"
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.probe.browserscan import _proxy_of  # noqa: E402
from novaprofile.probe.e2e import find_browser  # noqa: E402


async def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None

    from novaprofile.core.generator import ProfileGenerator
    from novaprofile.launcher.launcher import BrowserLauncher

    proxy = _proxy_of(proxy_text) if proxy_text else None
    config = ProfileGenerator().generate(
        preset_id="pixel-8-pro-android14", master_seed="0" * 64, stratum=0, proxy=proxy
    )

    launcher = BrowserLauncher(chrome_path=find_browser(None))
    launched = launcher.launch(config)
    try:
        await asyncio.sleep(10.0)
        result = subprocess.run(
            [
                "wmic",
                "process",
                "get",
                "ProcessId,CommandLine",
                "/format:list",
            ],
            capture_output=True,
            text=True,
            errors="replace",
        )
        blocks = result.stdout.split("\n\n")
        seen = 0
        for block in blocks:
            if "nova-config" not in block and "nova-js-payload" not in block:
                continue
            seen += 1
            for line in block.splitlines():
                if "nova-" in line:
                    stripped = line.strip()
                    # The payload itself is long; its length says more
                    # than its first characters do.
                    if stripped.startswith("CommandLine="):
                        head = stripped[len("CommandLine=") :]
                        print(f"  [cmd] {head[:200]}")
                        for switch in ("nova-js-payload-source=", "nova-config-source="):
                            index = head.find(switch)
                            if index >= 0:
                                tail = head[index + len(switch) :]
                                value = tail.split(" ")[0]
                                print(f"      {switch[:-1]} -> {len(value)} chars")
                    else:
                        print(f"  {stripped[:200]}")
            print("  ---")
        if not seen:
            print("(no process carries a nova switch)")
    finally:
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
