"""Check whether the control plane's layer can win over the core's own.

The native core compiles a copy of the runtime into the browser and
runs it at the start of every document.  The control plane injects a
second copy over the protocol.  Which of the two the page sees is the
question this script answers: the core's copy installs the voice list
one way, the control plane's another, and the page sees the one that
ran last.

Usage::

    python scripts\\bs_layer_race.py "<proxy>"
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
  const s = window.speechSynthesis;
  const list = s ? s.getVoices() : [];
  const proto = (typeof SpeechSynthesisVoice === 'function')
    ? SpeechSynthesisVoice.prototype
    : null;
  let source = null;
  try {
    const d = proto && Object.getOwnPropertyDescriptor(proto, 'name');
    source = d && d.get ? Function.prototype.toString.call(d.get) : null;
  } catch (e) { source = 'error'; }
  return JSON.stringify({
    count: list.length,
    isVoice: list.length ? list[0] instanceof SpeechSynthesisVoice : null,
    tag: list.length ? Object.prototype.toString.call(list[0]) : null,
    ownNames: list.length ? Object.getOwnPropertyNames(list[0]) : [],
    protoGetterSource: source,
    leaked: Object.getOwnPropertyNames(window)
      .filter(n => n.toLowerCase().indexOf('nova') !== -1),
  });
})()
"""


async def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None

    from novaprofile.core.generator import ProfileGenerator
    from novaprofile.js_runtime.protocol_layer import layer_source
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

        # Without the layer: the core's own copy is what the page sees.
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)
        await asyncio.sleep(10.0)
        raw = await client.evaluate(PROBE, session_id=sid)
        print(f"=== without the control plane's layer: {raw}")

        # With the layer, injected over the protocol.
        await client.send("Page.navigate", {"url": "about:blank"}, session_id=sid)
        await asyncio.sleep(1.0)
        await client.add_script_to_evaluate_on_new_document(
            layer_source(config), session_id=sid
        )
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)
        await asyncio.sleep(10.0)
        raw = await client.evaluate(PROBE, session_id=sid)
        print(f"=== with the control plane's layer:    {raw}")
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
