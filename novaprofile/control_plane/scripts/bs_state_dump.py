"""Read the site's own state out of the page.

The site computes its verdict on the client and keeps the result in a
state object.  Reading that object gives the *reason* for every
deduction: which value it compared and what it expected.

This script dumps the state, so that the deductions can be traced to
the axis that caused them.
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
  const out = {};
  const seen = new WeakSet();
  function plain(value, depth) {
    if (value === null) return null;
    if (depth > 6) return '...';
    const t = typeof value;
    if (t === 'string' || t === 'number' || t === 'boolean') return value;
    if (t === 'function') return '[fn]';
    if (t === 'undefined') return undefined;
    if (seen.has(value)) return '[cycle]';
    seen.add(value);
    if (Array.isArray(value)) return value.slice(0, 60).map(v => plain(v, depth + 1));
    if (value instanceof Error) return String(value);
    const o = {};
    for (const k of Object.keys(value)) {
      try { o[k] = plain(value[k], depth + 1); } catch (e) { o[k] = 'err'; }
    }
    return o;
  }
  const nuxt = window.__NUXT__;
  if (nuxt) {
    out.nuxtData = plain(nuxt.data, 0);
    out.nuxtState = plain(nuxt.state, 0);
    out.nuxtPayload = plain(nuxt.payload, 0);
  }
  // The checks themselves, as the page renders them.
  const rows = [];
  document.querySelectorAll('*').forEach(el => {
    if (el.children.length === 0) {
      const t = (el.textContent || '').trim();
      if (t && t.length < 200) rows.push({ tag: el.tagName, cls: el.className, text: t });
    }
  });
  out.rows = rows.slice(0, 400);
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
        raw = await client.evaluate(READ, session_id=sid)
        Path("scripts/bs_state.json").write_text(
            raw if isinstance(raw, str) else json.dumps(raw, indent=1), encoding="utf-8"
        )
        data = json.loads(raw) if isinstance(raw, str) else raw
        for key in ("nuxtData", "nuxtState", "nuxtPayload"):
            print(f"=== {key} ===")
            print(json.dumps(data.get(key), indent=1)[:6000])
    finally:
        await client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
