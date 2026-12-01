"""Read the values the site compares, and the answer it received.

The site posts a description of the browser and the server answers
with seven values; the second of them is the rule the page renders as
"Different operating systems".  This script reads the description the
page would post, posts it the same way the page does, and prints the
answer next to the values -- so that a run that lost the points can be
compared with a run that did not.

The speech voices are the interesting part: on a desktop the browser
offers the voices of the machine it runs on, and the machine is a
Windows desktop while the profile claims an Android handset.

Usage::

    python scripts\\bs_os_verdict.py "<proxy>"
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

READ = r"""
(async () => {
  const out = {};
  out.userAgent = navigator.userAgent;
  try {
    out.high = await navigator.userAgentData.getHighEntropyValues([
      'architecture','bitness','model','platform','platformVersion',
      'fullVersionList','uaFullVersion','wow64','mobile'
    ]);
  } catch (e) { out.highError = String(e); }

  out.voices = [];
  try {
    const synth = window.speechSynthesis;
    if (synth && typeof synth.getVoices === 'function') {
      const voices = await new Promise((resolve) => {
        const current = synth.getVoices();
        if (current && current.length) { resolve(current); return; }
        let done = false;
        synth.onvoiceschanged = () => {
          if (done) { return; }
          done = true;
          resolve(synth.getVoices());
        };
        setTimeout(() => { if (!done) { done = true; resolve([]); } }, 1500);
      });
      out.voices = voices.map(v => v.name + '|' + v.lang);
      out.voiceCount = voices.length;
    }
  } catch (e) { out.voiceError = String(e); }

  out.timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  out.languages = navigator.languages;
  out.hardwareConcurrency = navigator.hardwareConcurrency;
  out.deviceMemory = navigator.deviceMemory;
  out.maxTouchPoints = navigator.maxTouchPoints;
  out.platform = navigator.platform;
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
        await asyncio.sleep(18.0)

        raw = await client.evaluate(READ, session_id=sid)
        print(raw)
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
