"""Measure how often the operating-system deduction fires.

The deduction "Different operating systems (-5)" was seen on a profile
that other runs of the same profile scored 100% on, so it does not
follow the profile.  This script runs one profile many times and
reports how many runs were penalised, and whether the penalty falls on
the first run -- a cold start is slower than the runs after it, and a
slower run is a run in which the page's own timings differ.

Usage::

    python scripts\\bs_os_flake.py "<proxy>" [runs]
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.probe.browserscan import _parse_failed_checks, _parse_score, _proxy_of  # noqa: E402
from novaprofile.probe.e2e import DevToolsClient, find_browser  # noqa: E402

TARGET = "https://www.browserscan.net/"


async def one_run(config, settle: float) -> dict:
    from novaprofile.launcher.launcher import BrowserLauncher

    launcher = BrowserLauncher(chrome_path=find_browser(None))
    launched = launcher.launch(config)

    port = launched.debug_port or 0
    deadline = time.monotonic() + 30.0
    ws_url = ""
    while time.monotonic() < deadline and not ws_url:
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/json/version", timeout=10
            ) as response:
                ws_url = json.loads(response.read().decode("utf-8")).get(
                    "webSocketDebuggerUrl", ""
                )
        except Exception:  # noqa: BLE001
            await asyncio.sleep(0.5)
    if not ws_url:
        raise RuntimeError("no websocket debugger URL")

    client = DevToolsClient(ws_url, timeout=60)
    await client.connect()
    try:
        targets = await client.send("Target.getTargets")
        pages = [
            item for item in targets.get("targetInfos", []) if item.get("type") == "page"
        ]
        target_id = pages[0].get("targetId") if pages else None
        if not target_id:
            created = await client.send("Target.createTarget", {"url": "about:blank"})
            target_id = created["targetId"]
        attached = await client.send(
            "Target.attachToTarget", {"targetId": target_id, "flatten": True}
        )
        sid = attached.get("sessionId")
        await client.send("Page.enable", session_id=sid)
        await client.send("Runtime.enable", session_id=sid)
        await asyncio.sleep(6.0)
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)
        await asyncio.sleep(settle)

        raw = await client.evaluate(
            "document.body ? document.body.innerText : ''", session_id=sid
        )
        text = raw if isinstance(raw, str) else ""
        return {
            "score": _parse_score(text),
            "failed": _parse_failed_checks(text),
        }
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)


async def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
    runs = int(sys.argv[2]) if len(sys.argv) > 2 else 6

    from novaprofile.core.generator import ProfileGenerator

    proxy = _proxy_of(proxy_text) if proxy_text else None
    config = ProfileGenerator().generate(
        preset_id="pixel-8-pro-android14",
        master_seed="0" * 64,
        stratum=0,
        proxy=proxy,
    )
    print(f"profile: {config.identity.id}")

    scores: list[float] = []
    penalised: list[int] = []
    for index in range(runs):
        result = await one_run(config, settle=22.0)
        scores.append(result["score"])
        os_penalty = any("operating system" in item for item in result["failed"])
        if os_penalty:
            penalised.append(index + 1)
        print(
            f"run {index + 1}: score {result['score']}  "
            f"deductions={result['failed']}",
            flush=True,
        )

    print(f"\nscores: {scores}")
    print(f"runs with the operating-system deduction: {penalised}")
    print(f"clean runs: {runs - len(penalised)}/{runs}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
