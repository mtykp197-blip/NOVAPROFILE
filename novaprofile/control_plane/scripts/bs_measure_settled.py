"""Measure the score with the emulation settled before the navigation.

The client hints travel with the navigation request, and the protocol
applies them to a target after it attaches to it.  A navigation that
happens before the attach leaves with the host's hints; a navigation
that happens after it leaves with the profile's.  This script waits for
the emulation to settle and then navigates, which is what an operator
does when they open the browser and then type the address.

Usage::

    python scripts\\bs_measure_settled.py "<proxy>"
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.core.generator import ProfileGenerator  # noqa: E402
from novaprofile.probe.browserscan import (  # noqa: E402
    _parse_failed_checks,
    _parse_score,
    _proxy_of,
)
from novaprofile.probe.e2e import DevToolsClient, find_browser  # noqa: E402

TARGET = "https://www.browserscan.net/"


async def measure(config, settle: float) -> tuple[float | None, list[str]]:
    from novaprofile.launcher.launcher import BrowserLauncher

    launcher = BrowserLauncher(chrome_path=find_browser(None))
    launched = launcher.launch(config)
    port = launched.debug_port or int(
        (launched.user_data_dir / "DevToolsActivePort").read_text().splitlines()[0]
    )
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=30) as r:
        ws_url = json.loads(r.read().decode("utf-8"))["webSocketDebuggerUrl"]

    client = DevToolsClient(ws_url, timeout=60)
    await client.connect()
    try:
        # The *first* target is the one the launcher emulated: the
        # launcher's watcher has been attaching to it since the browser
        # started, so the navigation below leaves with the profile's
        # client hints.  A target created here would be emulated a
        # moment later, and its first navigation would leave with the
        # host's.
        targets = await client.send("Target.getTargets")
        pages = [
            item
            for item in targets.get("targetInfos", [])
            if item.get("type") == "page"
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

        # The emulation is applied by the launcher's own watcher, which
        # attaches to a target within a second of it appearing.  The
        # navigation therefore waits for the watcher to catch up.
        await asyncio.sleep(4.0)
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)
        await asyncio.sleep(settle)

        raw = await client.evaluate(
            "document.body ? document.body.innerText : ''", session_id=sid
        )
        text = raw if isinstance(raw, str) else ""
        return _parse_score(text), _parse_failed_checks(text)
    finally:
        await client.close()
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)


def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
    proxy = _proxy_of(proxy_text) if proxy_text else None

    config = ProfileGenerator().generate(
        preset_id="pixel-8-pro-android14", master_seed="0" * 64, stratum=0, proxy=proxy
    )
    score, failed = asyncio.run(measure(config, settle=22.0))
    print(f"score: {score}")
    for item in failed:
        print(f"  - {item}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
