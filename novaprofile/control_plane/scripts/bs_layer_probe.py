"""Show whether the JavaScript layer reaches the page.

This launches a profile, then reads the page's own view of itself: is
the speech engine patched, is there a marker on the window, and what
does the layer's own state say.

Usage::

    python scripts\\bs_layer_probe.py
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

from novaprofile.probe.e2e import DevToolsClient, find_browser  # noqa: E402

TARGET = "https://www.browserscan.net/"

CHECK = r"""
(() => {
  const out = {};
  const synth = window.speechSynthesis;
  if (synth) {
    const proto = Object.getPrototypeOf(synth);
    const desc = Object.getOwnPropertyDescriptor(proto, 'getVoices');
    out.getVoicesOverridden = !!(desc && String(desc.value).includes('__nova'));
    out.voiceCount = synth.getVoices().length;
    out.voiceNames = synth.getVoices().map(v => v.name);
    out.getVoicesSource = desc ? String(desc.value).slice(0, 80) : null;
  }
  out.windowOwnNames = Object.getOwnPropertyNames(window)
    .filter(n => n.toLowerCase().indexOf('nova') !== -1);
  out.windowOwnSymbols = Object.getOwnPropertySymbols(window)
    .map(s => String(s));
  out.hasProfile = typeof window.__NOVA_PROFILE__ !== 'undefined';
  out.hasRuntime = typeof window.__NOVA_RUNTIME__ !== 'undefined';
  out.hasNativeSurfaces = typeof window.__NOVA_NATIVE_SURFACES__ !== 'undefined';
  out.plugins = navigator.plugins ? navigator.plugins.length : -1;
  out.battery = typeof navigator.getBattery === 'function';
  return JSON.stringify(out, null, 2);
})()
"""


async def main() -> int:
    from novaprofile.core.generator import ProfileGenerator
    from novaprofile.launcher.launcher import BrowserLauncher

    config = ProfileGenerator().generate(
        preset_id="pixel-8-pro-android14", master_seed="0" * 64, stratum=0, proxy=None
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
        await asyncio.sleep(3.0)
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)
        await asyncio.sleep(12.0)
        print(await client.evaluate(CHECK, session_id=sid))
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
