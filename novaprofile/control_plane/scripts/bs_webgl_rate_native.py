"""Measure the WebGL parameter call rate with the profile's spoofing turned off.

The point of this script is the comparison: the spoofed core answers the
parameter calls instantly, and BrowserScan reads a call rate above 100 a
second as a sign that the answer is synthetic.  This measures the same
loop against the stock renderer so the two numbers can be compared.

Usage::

    python scripts\\bs_webgl_rate_native.py "<proxy>"
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.core.generator import ProfileGenerator  # noqa: E402
from novaprofile.probe.browserscan import _proxy_of  # noqa: E402
from novaprofile.probe.e2e import DevToolsClient, find_browser  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bs_webgl_rate import MEASURE_JS  # noqa: E402


async def measure(config, settle: float) -> dict:
    from novaprofile.launcher.launcher import BrowserLauncher

    launcher = BrowserLauncher(chrome_path=find_browser(None))
    launched = launcher.launch(config)
    port = launched.debug_port or int(
        (launched.user_data_dir / "DevToolsActivePort").read_text().splitlines()[0]
    )
    import urllib.request

    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=30) as r:
        ws_url = json.loads(r.read().decode("utf-8"))["webSocketDebuggerUrl"]

    client = DevToolsClient(ws_url, timeout=60)
    await client.connect()
    try:
        target = await client.send("Target.createTarget", {"url": "about:blank"})
        attached = await client.send(
            "Target.attachToTarget", {"targetId": target["targetId"], "flatten": True}
        )
        sid = attached.get("sessionId")
        await client.send("Page.enable", session_id=sid)
        await client.send("Runtime.enable", session_id=sid)
        await client.send(
            "Page.navigate", {"url": "https://www.browserscan.net/"}, session_id=sid
        )
        await asyncio.sleep(settle)
        raw = await client.evaluate(MEASURE_JS, session_id=sid)
        return raw if isinstance(raw, dict) else {"raw": str(raw)}
    finally:
        await client.close()
        import shutil

        shutil.rmtree(launched.user_data_dir, ignore_errors=True)


def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
    proxy = _proxy_of(proxy_text) if proxy_text else None

    config = ProfileGenerator().generate(
        preset_id="pixel-8-pro-android14", master_seed="0" * 64, stratum=0, proxy=proxy
    )
    config = config.model_copy(
        update={
            "webgl": config.webgl.model_copy(
                update={"mode": "native_passthrough"}
            )
        }
    )
    print(json.dumps(asyncio.run(measure(config, settle=22.0)), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
