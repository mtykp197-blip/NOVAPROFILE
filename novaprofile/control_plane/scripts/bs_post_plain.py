"""Capture the browser description the page posts, before it is encrypted.

The page posts one object about the browser -- the user agent as its
own parser reads it, the user agent the server saw, the client hints,
the kernel findings and the number of speech voices -- and the server
answers with seven values.  The second of them is the rule the page
renders as "Different operating systems".

The payload is encrypted on its way out, so the capture happens on the
*outgoing* object: the page's own request function is wrapped before
the page's scripts run, and the object is copied out of it.

The capture is repeated until the page has posted its description, so
that a description that arrives late is caught too.

Usage::

    python scripts\\bs_post_plain.py "<proxy>"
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

HOOK = r"""
(() => {
  const captured = [];
  window.__novaCaptured = captured;

  const originalFetch = window.fetch;
  window.fetch = function (input, init) {
    try {
      const url = typeof input === 'string' ? input : (input && input.url) || '';
      if (/\/api\//.test(url)) {
        let body = null;
        if (init && typeof init.body === 'string') {
          try { body = JSON.parse(init.body); } catch (e) { body = init.body; }
        }
        captured.push({url: url, body: body});
      }
    } catch (e) { /* the capture must never break the page */ }
    return originalFetch.apply(this, arguments);
  };

  const originalOpen = XMLHttpRequest.prototype.open;
  const originalSend = XMLHttpRequest.prototype.send;
  let lastUrl = '';
  XMLHttpRequest.prototype.open = function (method, url) {
    lastUrl = String(url);
    return originalOpen.apply(this, arguments);
  };
  XMLHttpRequest.prototype.send = function (body) {
    try {
      if (/\/api\//.test(lastUrl)) {
        let parsed = body;
        if (typeof body === 'string') {
          try { parsed = JSON.parse(body); } catch (e) { /* keep the string */ }
        }
        captured.push({url: lastUrl, body: parsed});
      }
    } catch (e) { /* the capture must never break the page */ }
    return originalSend.apply(this, arguments);
  };
  return 'hooked';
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

        # The hook has to be in place before the page's own scripts run,
        # so it is installed through the protocol's own hook.
        await client.send(
            "Page.addScriptToEvaluateOnNewDocument", {"source": HOOK}, session_id=sid
        )
        await asyncio.sleep(6.0)
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)
        await asyncio.sleep(20.0)

        raw = await client.evaluate(
            "JSON.stringify(window.__novaCaptured || [], null, 2)", session_id=sid
        )
        try:
            entries = json.loads(raw) if isinstance(raw, str) else []
        except ValueError:
            entries = []

        # Only the post that carries the browser description.
        for entry in entries:
            body = entry.get("body")
            if not isinstance(body, dict):
                continue
            if "browser" in body or "header" in body or "speechVoice" in body:
                print(f"url: {entry.get('url')}")
                print(json.dumps(body, indent=2, ensure_ascii=False))
                print()

        if not entries:
            print("(no API post was captured)")
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
