"""Measure one profile repeatedly, and record what the site saw.

The score moved between runs while the profile stayed the same, so the
question is whether the score follows the profile or the run.  This
script measures the *same* profile several times and prints, next to
the score, the values the site read: the operating system it printed,
the platform version, the model and the browser version.

When the score falls while the values stay the same, the deduction is
not about the description of the browser but about the run.

Usage::

    python scripts\\bs_repeat_one.py "<proxy>" [runs]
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

from novaprofile.probe.browserscan import (  # noqa: E402
    _parse_failed_checks,
    _parse_score,
    _proxy_of,
)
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
        except Exception:  # noqa: BLE001 - the port is not up yet
            await asyncio.sleep(0.5)
    if not ws_url:
        raise RuntimeError("the browser did not report a websocket debugger URL")

    client = DevToolsClient(ws_url, timeout=60)
    await client.connect()
    try:
        targets = await client.send("Target.getTargets")
        pages = [
            item for item in targets.get("targetInfos", []) if item.get("type") == "page"
        ]
        if pages:
            target_id = pages[0].get("targetId")
        else:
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
        score = _parse_score(text)
        failed = _parse_failed_checks(text)

        # What the site printed about the browser.
        seen: dict[str, str] = {}
        for label in ("Browser:", "Platform:", "Detection"):
            index = text.find(label)
            if index >= 0:
                seen[label] = text[index : index + 90].replace("\n", " | ")
        return {"score": score, "failed": failed, "seen": seen}
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)


async def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
    runs = int(sys.argv[2]) if len(sys.argv) > 2 else 4

    from novaprofile.core.generator import ProfileGenerator

    proxy = _proxy_of(proxy_text) if proxy_text else None
    config = ProfileGenerator().generate(
        preset_id="pixel-8-pro-android14", master_seed="0" * 64, stratum=0, proxy=proxy
    )
    print(f"profile: {config.identity.id}")
    print(f"chrome major in the profile: {config.navigator.user_agent}")

    for index in range(runs):
        result = await one_run(config, settle=22.0)
        print(f"\nrun {index + 1}: score {result['score']}")
        for label, value in result["seen"].items():
            print(f"  {label} {value}")
        if result["failed"]:
            print(f"  deductions: {'; '.join(result['failed'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
