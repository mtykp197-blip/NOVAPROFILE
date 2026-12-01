"""Dump what BrowserScan actually renders.

The score is read out of ``document.body.innerText``, so the text is
what the parser has to work with.  This script prints it, so that the
parser can be written against the real thing rather than against a
guess about the markup.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "novaprofile" / "control_plane"))

from novaprofile.core.generator import ProfileGenerator  # noqa: E402
from novaprofile.probe.browserscan import (  # noqa: E402
    BROWSERSCAN_URL,
    BrowserScanRunner,
    _proxy_of,
)


async def main() -> int:
    browser = sys.argv[1] if len(sys.argv) > 1 else ""
    proxy = _proxy_of(sys.argv[2]) if len(sys.argv) > 2 else None

    generator = ProfileGenerator()
    config = generator.generate(
        preset_id="pixel-8-pro-android14",
        master_seed="0" * 64,
        stratum=0,
        proxy=proxy,
    )

    runner = BrowserScanRunner(browser_path=browser or None, headless=True, settle=16.0)

    from novaprofile.probe.browserscan import DevToolsClient

    browser_path = runner._browser_finder(browser or None)
    launched = await asyncio.to_thread(runner._launch, browser_path, config)
    try:
        version = await asyncio.to_thread(
            runner._fetch_json, f"http://127.0.0.1:{launched.port}/json/version"
        )
        client = DevToolsClient(str(version.get("webSocketDebuggerUrl", "")), timeout=60)
        await client.connect()
        target = await client.send("Target.createTarget", {"url": "about:blank"})
        attached = await client.send(
            "Target.attachToTarget",
            {"targetId": target.get("targetId"), "flatten": True},
        )
        session_id = attached.get("sessionId")
        await client.send("Page.enable", session_id=session_id)
        await client.send("Runtime.enable", session_id=session_id)
        await client.send(
            "Page.navigate", {"url": BROWSERSCAN_URL}, session_id=session_id
        )
        await asyncio.sleep(16.0)

        text = await client.evaluate(
            "document.body ? document.body.innerText : ''", session_id=session_id
        )
        print("========== innerText ==========")
        print(text)
        print("========== end ==========")

        html = await client.evaluate(
            "document.documentElement ? document.documentElement.outerHTML : ''",
            session_id=session_id,
        )
        Path(__file__).with_name("browserscan_page.html").write_text(
            str(html), encoding="utf-8"
        )
        print(f"html written to {Path(__file__).with_name('browserscan_page.html')}")
    finally:
        runner._terminate(launched)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
