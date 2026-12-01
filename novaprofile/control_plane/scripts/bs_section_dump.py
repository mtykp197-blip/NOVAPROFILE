"""Read one section of the site's page, with everything it shows.

The page renders each check as a section.  A section that is still
collapsed says nothing, so this script opens every section and then
reads the text of the one that is asked for.

Usage::

    python scripts\\bs_section_dump.py "Browser Version"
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
(() => {
  const target = window.__SECTION__;
  const out = [];
  const wanted = (target || '').toLowerCase();
  document.querySelectorAll('section, div').forEach(el => {
    const heading = el.querySelector('h2, h3');
    if (!heading) return;
    const title = (heading.textContent || '').trim();
    if (!title) return;
    if (wanted && !title.toLowerCase().includes(wanted)) return;
    if (el.children.length > 40) return;
    const text = (el.innerText || '').trim();
    if (text.length > 2500) return;
    out.push({ title, text });
  });
  // De-duplicate, keeping the longest text per title.
  const best = {};
  for (const item of out) {
    if (!best[item.title] || item.text.length > best[item.title].text.length) {
      best[item.title] = item;
    }
  }
  return JSON.stringify(Object.values(best), null, 1);
})()
"""


async def main() -> int:
    from novaprofile.core.generator import ProfileGenerator
    from novaprofile.launcher.launcher import BrowserLauncher
    from novaprofile.probe.browserscan import _proxy_of
    from novaprofile.probe.e2e import find_browser

    section = sys.argv[1] if len(sys.argv) > 1 else ""
    proxy_text = sys.argv[2] if len(sys.argv) > 2 else None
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
        await asyncio.sleep(20)
        raw = await client.evaluate(
            READ.replace("window.__SECTION__", json.dumps(section)), session_id=sid
        )
        print(raw if isinstance(raw, str) else json.dumps(raw, indent=1))
    finally:
        await client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
