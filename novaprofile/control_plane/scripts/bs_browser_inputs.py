"""Print the four values the site posts to the server about the browser.

The site posts one object about the browser, and the server answers
with seven values.  The second of them is the rule the page renders as
"Different operating systems".  The four inputs are:

* ``browser`` -- the user agent as the page's own parser reads it;
* ``header`` -- the user agent the server saw in the request;
* ``clientHints`` -- the high-entropy hints the page read;
* ``speechVoice`` -- how many voices the browser offers.

The speech voices are the interesting one on a desktop: the browser
offers the voices of the machine it runs on, and the machine is a
Windows desktop while the profile claims an Android handset.

Usage::

    python scripts\\bs_browser_inputs.py "<proxy>"
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.probe.browserscan import _proxy_of  # noqa: E402
from novaprofile.probe.e2e import DevToolsClient, find_browser  # noqa: E402

TARGET = "https://www.browserscan.net/"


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
    port = launched.debug_port or int(
        (launched.user_data_dir / "DevToolsActivePort").read_text().splitlines()[0]
    )
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=30) as r:
        ws_url = json.loads(r.read().decode("utf-8"))["webSocketDebuggerUrl"]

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
        await asyncio.sleep(4.0)
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)
        await asyncio.sleep(12.0)

        raw = await client.evaluate(
            """
            (async () => {
              const out = {};
              out.userAgent = navigator.userAgent;
              out.appVersion = navigator.appVersion;
              out.platform = navigator.platform;
              out.vendor = navigator.vendor;
              try {
                out.high = await navigator.userAgentData.getHighEntropyValues([
                  'architecture','bitness','model','platform','platformVersion',
                  'fullVersionList','uaFullVersion','wow64','mobile'
                ]);
              } catch (e) { out.highError = String(e); }

              // The voices of the machine the browser runs on.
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
                  out.voices = voices.map(v => ({
                    name: v.name,
                    lang: v.lang,
                    voiceURI: v.voiceURI,
                    localService: v.localService,
                    default: v.default
                  }));
                  out.voiceCount = voices.length;
                  out.voiceLangs = [...new Set(voices.map(v => v.lang))].sort();
                }
              } catch (e) { out.voiceError = String(e); }

              // The other surfaces the site reads for the operating
              // system: the fonts, the time zone, the language.
              out.timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
              out.languages = navigator.languages;
              out.hardwareConcurrency = navigator.hardwareConcurrency;
              out.deviceMemory = navigator.deviceMemory;
              out.maxTouchPoints = navigator.maxTouchPoints;
              out.webdriver = navigator.webdriver;
              out.plugins = navigator.plugins.length;
              return JSON.stringify(out, null, 2);
            })()
            """,
            session_id=sid,
        )
        print(raw)
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
