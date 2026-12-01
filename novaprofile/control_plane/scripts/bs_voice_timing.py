"""Check what the browser itself says about the speech voices.

The site counts the voices the browser offers, and it counts them
*once*, early: the count is zero when the voice list has not arrived
within a second.  A desktop loads its voices from the operating
system, and the operating system loads them when it feels like it, so
the count is sometimes eight and sometimes zero -- and a count of zero
is what a site calls an operating system that does not match.

This script reads the voices several times, from the first moment the
page can run a script, and prints when the list arrived.  A list that
is already there when the page starts is a list the browser carries,
not one the operating system delivered.

Usage::

    python scripts\\bs_voice_timing.py "<proxy>"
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

from novaprofile.probe.browserscan import _proxy_of  # noqa: E402
from novaprofile.probe.e2e import DevToolsClient, find_browser  # noqa: E402

TARGET = "https://www.browserscan.net/"

PROBE = r"""
(() => {
  const synth = window.speechSynthesis;
  if (!synth || typeof synth.getVoices !== 'function') {
    return JSON.stringify({error: 'no speechSynthesis'});
  }
  const proto = Object.getPrototypeOf(synth);
  const desc = Object.getOwnPropertyDescriptor(proto, 'getVoices');
  const owner = window.__NOVA_PROFILE__ ? 'payload-present' : 'no-payload';
  const first = synth.getVoices();
  return JSON.stringify({
    payload: owner,
    count: first ? first.length : -1,
    names: first ? first.map(v => v.name) : [],
    getVoicesIsOwn: !!desc,
    getVoicesEnumerable: desc ? !!desc.enumerable : null,
    getVoicesHasMarker: desc ? String(desc.value).includes('__nova') : null
  }, null, 2);
})()
"""

TIMED = r"""
(async () => {
  const synth = window.speechSynthesis;
  const samples = [];
  const t0 = performance.now();
  for (let i = 0; i < 12; i++) {
    const voices = synth && synth.getVoices ? synth.getVoices() : [];
    samples.push({ms: Math.round(performance.now() - t0), count: voices.length});
    await new Promise(r => setTimeout(r, 120));
  }
  return JSON.stringify(samples);
})()
"""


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
        await asyncio.sleep(12.0)

        print("=== the voices, as the page sees them ===")
        print(await client.evaluate(PROBE, session_id=sid))
        print()
        print("=== the count over time ===")
        print(await client.evaluate(TIMED, session_id=sid))
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
