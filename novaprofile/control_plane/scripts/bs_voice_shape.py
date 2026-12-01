"""Look at the speech voices the way a script would.

The voice list is read through the prototype, and a script that wants
to know whether the list is real asks the objects themselves: is this a
``SpeechSynthesisVoice``?  What does its prototype chain look like?
Which of the five attributes are own properties, and what do the
accessors on the prototype report?

A real Android handset answers four things the same way:

  * ``voice instanceof SpeechSynthesisVoice`` is true,
  * ``Object.prototype.toString.call(voice)`` is
    ``[object SpeechSynthesisVoice]``,
  * ``Object.getOwnPropertyNames(voice)`` is empty -- the attributes
    live on the interface prototype, not on the object,
  * the accessors on ``SpeechSynthesisVoice.prototype`` are the stock
    ones: a getter, no setter, enumerable, configurable.

Usage::

    python scripts\\bs_voice_shape.py "<proxy>"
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
  const out = {};

  // The accessors on the interface prototype, and the text they
  // report.  A stock accessor reports "[native code]"; one that was
  // written by hand reports its own source.
  const proto = (typeof SpeechSynthesisVoice === 'function')
    ? SpeechSynthesisVoice.prototype
    : null;
  if (proto) {
    const d = {};
    for (const name of ['voiceURI', 'name', 'lang', 'localService', 'default']) {
      const desc = Object.getOwnPropertyDescriptor(proto, name);
      let text = null;
      try {
        text = desc && desc.get
          ? Function.prototype.toString.call(desc.get)
          : null;
      } catch (e) {
        text = 'error: ' + e;
      }
      d[name] = {
        hasGet: !!(desc && desc.get),
        hasSet: !!(desc && desc.set),
        enumerable: desc ? desc.enumerable : null,
        configurable: desc ? desc.configurable : null,
        source: text,
      };
    }
    out.protoAccessors = d;
  }

  // The voices themselves.
  const s = window.speechSynthesis;
  const list = s ? s.getVoices() : [];
  out.count = list.length;
  out.voices = list.map(v => ({
    name: v.name,
    lang: v.lang,
    voiceURI: v.voiceURI,
    localService: v.localService,
    default: v.default,
    isVoice: v instanceof SpeechSynthesisVoice,
    tag: Object.prototype.toString.call(v),
    ctor: v.constructor && v.constructor.name,
    ownNames: Object.getOwnPropertyNames(v),
    protoIsInterface: Object.getPrototypeOf(v) === proto,
  }));

  // The markers the layer must not leave behind.
  out.leakedNames = Object.getOwnPropertyNames(window)
    .filter(n => n.toLowerCase().indexOf('nova') !== -1);
  out.leakedSymbols = Object.getOwnPropertySymbols(window).map(String);

  return JSON.stringify(out, null, 1);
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
        await asyncio.sleep(12.0)

        raw = await client.evaluate(PROBE, session_id=sid)
        print(raw if isinstance(raw, str) else str(raw))
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
