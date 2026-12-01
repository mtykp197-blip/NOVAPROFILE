"""Show what the browser was actually given.

The payload is written into the user data directory and its path is
handed to the browser on the command line.  This script launches a
profile, and then prints:

* the command line the browser was started with,
* the files the payload left in the user data directory,
* whether the page ended up with the payload on it.

The last one is the question that matters: the payload has to be on
the window before the page's first script runs, or the page reads the
host's values for every axis.

Usage::

    python scripts\\bs_payload_wiring.py "<proxy>"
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

CHECK = r"""
(() => {
  const has = typeof window.__NOVA_PROFILE__ !== 'undefined';
  const out = {
    payloadOnWindow: has,
    keys: has ? Object.keys(window.__NOVA_PROFILE__).sort() : [],
  };
  try {
    const native = window.__NOVA_NATIVE_SURFACES__;
    out.nativeSurfaces = native ? Object.keys(native) : null;
  } catch (e) { out.nativeError = String(e); }
  const synth = window.speechSynthesis;
  if (synth) {
    const proto = Object.getPrototypeOf(synth);
    const desc = Object.getOwnPropertyDescriptor(proto, 'getVoices');
    out.getVoicesOverridden = !!(desc && String(desc.value).includes('__nova'));
    out.voiceCount = synth.getVoices().length;
  }
  return JSON.stringify(out, null, 2);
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

    print("=== the command line ===")
    for index, arg in enumerate(launched.command_line if hasattr(launched, "command_line") else []):
        if "nova" in arg.lower() or "payload" in arg.lower():
            print(f"  [{index}] {arg[:160]}")
    if not hasattr(launched, "command_line"):
        print("  (the launch does not record the command line)")

    print()
    print("=== the payload files ===")
    for path in sorted(launched.user_data_dir.glob("nova_*")):
        print(f"  {path.name}  {path.stat().st_size} bytes")
        if path.suffix == ".js":
            head = path.read_text(encoding="utf-8", errors="replace")[:120]
            print(f"      {head}")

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
        await asyncio.sleep(10.0)

        print()
        print("=== what the page sees ===")
        print(await client.evaluate(CHECK, session_id=sid))
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
