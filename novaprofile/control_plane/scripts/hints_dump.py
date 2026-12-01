"""Read the client hints and the version the browser reports.

The site compares the version in the user agent with the version the
browser reports elsewhere -- the client hints, the high-entropy hints,
and the version strings of the rendering engines.  A profile that
patches the user agent but not the hints is caught by the comparison.

This script prints all of them side by side.
"""

from __future__ import annotations

import asyncio
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.probe.e2e import DevToolsClient  # noqa: E402

READ = r"""
(async () => {
  const out = {};
  const nav = navigator;
  out.ua = nav.userAgent;
  out.platform = nav.platform;
  out.language = nav.language;
  out.languages = Array.from(nav.languages || []);
  out.appVersion = nav.appVersion;
  out.appName = nav.appName;
  out.oscpu = nav.oscpu;
  out.vendor = nav.vendor;
  out.product = nav.product;

  if (nav.userAgentData) {
    const uad = nav.userAgentData;
    out.brands = uad.brands;
    out.mobile = uad.mobile;
    out.platformUAD = uad.platform;
    try {
      const he = await uad.getHighEntropyValues([
        'architecture', 'bitness', 'model', 'platformVersion',
        'uaFullVersion', 'fullVersionList', 'wow64',
      ]);
      out.highEntropy = he;
    } catch (e) { out.highEntropy = 'err: ' + e.message; }
  } else {
    out.uaData = null;
  }

  // The rendering engines report their own version.
  out.cssVersion = document.styleSheets.length ? 'n/a' : 'n/a';
  try {
    const d = document.createElement('div');
    d.style.cssText = 'color: red';
    document.body.appendChild(d);
    out.supportsCSS = typeof d.style.color === 'string';
    document.body.removeChild(d);
  } catch (e) { out.supportsCSS = 'err'; }

  return JSON.stringify(out, null, 1);
})()
"""


async def main() -> int:
    from novaprofile.core.generator import ProfileGenerator
    from novaprofile.launcher.launcher import BrowserLauncher
    from novaprofile.probe.browserscan import _proxy_of
    from novaprofile.probe.e2e import find_browser

    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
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
        target = await client.send("Target.createTarget", {"url": "https://example.org/"})
        attached = await client.send(
            "Target.attachToTarget", {"targetId": target["targetId"], "flatten": True}
        )
        sid = attached.get("sessionId")
        await client.send("Runtime.enable", session_id=sid)
        await asyncio.sleep(4)
        raw = await client.evaluate(READ, session_id=sid)
        print(raw if isinstance(raw, str) else json.dumps(raw, indent=1))
    finally:
        await client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
