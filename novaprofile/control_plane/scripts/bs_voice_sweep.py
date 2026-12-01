"""Find out what the server thinks of each speech voice count.

BrowserScan sends the *number* of voices the speech engine reports to
its server, and the server decides whether the platform is consistent
with that number.  The number is therefore a dial.

The page builds its own encrypted request, so the request cannot be
edited.  The number can be: the count is what the page *reads*, and the
read can be changed.  The override is installed as soon as the document
is there, and it is installed again a few times, because the core's own
runtime installs its speech override at the start of every document.

The verdict comes back in the small JSON array the page fetches.  That
array holds, in order: the user agent verdict, the *operating system*
verdict, the browser version verdict, the browser verdict, the full
version, the platform version and the mobile flag.

Usage::

    python scripts\\bs_voice_sweep.py "<proxy>" 1 2 3 4 5 6 7 8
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


def override_source(count: int) -> str:
    """Return the script that makes the speech engine report ``count`` voices."""

    return f"""
(function () {{
  var wanted = {count};
  var proto = Object.getPrototypeOf(window.speechSynthesis);
  var real = proto.getVoices;
  Object.defineProperty(proto, 'getVoices', {{
    value: function () {{
      var list = real.call(this);
      if (!list || !list.length) return list;
      var out = list.slice(0, wanted);
      while (out.length < wanted) {{
        out.push(list[out.length % list.length]);
      }}
      return out;
    }},
    configurable: true,
    writable: true
  }});
}})();
"""


async def one_count(config, count: int) -> tuple[str, str]:
    """Return what the page read and what the server said about it."""

    from novaprofile.launcher.launcher import BrowserLauncher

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

    verdicts: dict[str, str] = {}
    holder: dict[str, DevToolsClient] = {}

    async def on_event(method: str, params: dict, session_id: str | None) -> None:
        if method != "Network.responseReceived":
            return
        response = params.get("response") or {}
        url = str(response.get("url") or "")
        if "/api/" not in url:
            return
        request_id = params.get("requestId")
        try:
            raw = await holder["client"].send(
                "Network.getResponseBody",
                {"requestId": request_id},
                session_id=session_id,
            )
            body = str(raw.get("body") or "")
        except Exception:  # noqa: BLE001
            return
        # The verdict is the array of seven: the user agent verdict, the
        # operating system verdict, the browser version verdict, the
        # browser verdict, the full version, the platform version and
        # the mobile flag.
        if body.startswith("[") and body.count(",") >= 5:
            verdicts[url] = body

    client = DevToolsClient(ws_url, timeout=60)
    client.on_event = on_event
    holder["client"] = client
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
        await client.send("Network.enable", session_id=sid)
        await asyncio.sleep(1.0)
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)

        # The core's own runtime installs its speech override at the
        # start of every document, so the override this script needs
        # has to be installed *after* the document is there -- and
        # re-installed, because the core's runtime runs last.
        for _ in range(30):
            await asyncio.sleep(0.3)
            try:
                await client.evaluate(override_source(count), session_id=sid)
            except Exception:  # noqa: BLE001
                continue
        await asyncio.sleep(14.0)

        raw = await client.evaluate(
            """
            (() => {
              const s = window.speechSynthesis;
              const v = s ? s.getVoices() : [];
              return JSON.stringify({count: v.length, names: v.map(x => x.name)});
            })()
            """,
            session_id=sid,
        )
        verdict = next(iter(verdicts.values()), "(no verdict)")
        return (raw if isinstance(raw, str) else ""), verdict
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)


async def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
    counts = [int(x) for x in sys.argv[2:]] or [1, 2, 3, 4, 5, 6, 7, 8]

    from novaprofile.core.generator import ProfileGenerator

    proxy = _proxy_of(proxy_text) if proxy_text else None

    for count in counts:
        config = ProfileGenerator().generate(
            preset_id="pixel-8-pro-android14",
            master_seed=f"{count:064x}",
            stratum=count,
            proxy=proxy,
        )
        read, verdict = await one_count(config, count)
        print(f"count={count:2d}  page reads {read}")
        print(f"          verdict: {verdict}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
