"""Dump BrowserScan's own view of which rules failed.

The score number alone does not say which rule produced a deduction, and
the rule names live in the page's own i18n bundle.  So ask the page: read
the summary list, then read each rule's title and its state from the DOM.

Usage::

    python scripts\\bs_dump.py "<proxy>"
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.core.generator import ProfileGenerator  # noqa: E402
from novaprofile.probe.browserscan import _proxy_of  # noqa: E402
from novaprofile.probe.e2e import DevToolsClient, find_browser  # noqa: E402

#: Reads the rendered summary plus every rule row, with the class names the
#: page uses to mark a row as failed.
DUMP_JS = r"""
(() => {
  const out = {text: document.body ? document.body.innerText : '', rules: []};
  const rows = document.querySelectorAll('[class*="summary"] li, [class*="rules"] li, [class*="rule"]');
  for (const row of rows) {
    const t = (row.innerText || '').replace(/\s+/g, ' ').trim();
    if (!t) continue;
    out.rules.push({
      text: t,
      cls: row.className || '',
      html: (row.outerHTML || '').slice(0, 600),
    });
  }
  out.html = document.body ? document.body.innerHTML.slice(0, 200000) : '';
  return out;
})()
"""


async def dump(config, settle: float) -> dict:
    from novaprofile.launcher.launcher import BrowserLauncher

    launcher = BrowserLauncher(chrome_path=find_browser(None))
    launched = launcher.launch(config)
    port = launched.debug_port or int(
        (launched.user_data_dir / "DevToolsActivePort").read_text().splitlines()[0]
    )
    import urllib.request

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
        await asyncio.sleep(settle)
        raw = await client.evaluate(DUMP_JS, session_id=sid)
        return raw if isinstance(raw, dict) else {"text": str(raw)}
    finally:
        await client.close()
        import shutil

        shutil.rmtree(launched.user_data_dir, ignore_errors=True)


def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
    proxy = _proxy_of(proxy_text) if proxy_text else None

    config = ProfileGenerator().generate(
        preset_id="pixel-8-pro-android14", master_seed="0" * 64, stratum=0, proxy=proxy
    )
    result = asyncio.run(dump(config, settle=22.0))
    Path("bs_dump.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(result.get("text", ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
