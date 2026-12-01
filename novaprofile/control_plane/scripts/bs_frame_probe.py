"""Check every frame of the page for the layer.

BrowserScan runs parts of its check in a frame.  A frame that the
layer did not reach reports the host's values, and the server compares
the two halves of the description and finds them in disagreement.

This walks the frame tree and reports, for each frame, what the layer
left behind.

Usage::

    python scripts\\bs_frame_probe.py "<proxy>"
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

CHECK = r"""
(() => {
  const out = {};
  const s = window.speechSynthesis;
  out.url = location.href;
  out.voices = s ? s.getVoices().length : -1;
  out.novaNames = Object.getOwnPropertyNames(window)
    .filter(n => n.toLowerCase().indexOf('nova') !== -1);
  out.ua = navigator.userAgent;
  out.platform = navigator.platform;
  return JSON.stringify(out);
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

    # The execution contexts, one per frame.
    contexts: dict[int, dict] = {}

    async def on_event(method: str, params: dict, session_id: str | None) -> None:
        if method == "Runtime.executionContextCreated":
            context = params.get("context") or {}
            aux = context.get("auxData") or {}
            contexts[context.get("id")] = {
                "frame": aux.get("frameId"),
                "url": context.get("origin"),
                "name": context.get("name"),
                "default": aux.get("isDefault"),
            }

    client = DevToolsClient(ws_url, timeout=60)
    client.on_event = on_event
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
        await asyncio.sleep(25.0)

        print("=== the execution contexts ===")
        for cid, info in contexts.items():
            print(f"  ctx {cid}: frame={str(info['frame'])[:12]} {info['url']}")

        print()
        print("=== each context ===")
        for cid, info in contexts.items():
            if not info.get("default"):
                continue
            try:
                raw = await client.evaluate(
                    CHECK, session_id=sid, frame_id=cid
                )
                print(f"  ctx {cid}: {raw}")
            except Exception as exc:  # noqa: BLE001
                print(f"  ctx {cid}: error {type(exc).__name__}: {exc}")
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
