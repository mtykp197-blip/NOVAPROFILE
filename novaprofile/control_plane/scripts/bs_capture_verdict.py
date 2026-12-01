"""Capture the request that carries the fingerprint and the answer.

BrowserScan does not decide the score in the page: it posts what it
read to its own server and the server answers with the verdict.  The
request is the fingerprint, so it is worth looking at, and the answer
names the endpoint that has to be satisfied.

Usage::

    python scripts\\bs_capture_verdict.py "<proxy>"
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

    # Every response body, keyed by the request that asked for it.
    requests: dict[str, dict] = {}
    bodies: dict[str, str] = {}

    async def on_event(method: str, params: dict, session_id: str | None) -> None:
        if method == "Network.requestWillBeSent":
            request = params.get("request") or {}
            url = str(request.get("url") or "")
            if "/api/" in url:
                requests[params.get("requestId")] = {
                    "url": url,
                    "method": str(request.get("method") or ""),
                    "post": request.get("postData") or "",
                }
        elif method == "Network.responseReceived":
            request_id = params.get("requestId")
            if request_id in requests:
                requests[request_id]["status"] = (
                    (params.get("response") or {}).get("status")
                )
        elif method == "Network.loadingFinished":
            request_id = params.get("requestId")
            if request_id in requests:
                try:
                    raw = await client.send(
                        "Network.getResponseBody",
                        {"requestId": request_id},
                        session_id=session_id,
                    )
                    bodies[request_id] = str(raw.get("body") or "")
                except Exception:  # noqa: BLE001
                    pass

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
        await client.send("Network.enable", session_id=sid)
        await asyncio.sleep(6.0)
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)
        await asyncio.sleep(30.0)

        print("=== the api requests and their answers ===")
        for request_id, info in requests.items():
            body = bodies.get(request_id, "")
            print(f"--- {info['method']:5s} {info['url'][:140]}")
            print(f"    status: {info.get('status')}")
            if body:
                print(f"    body: {body[:2500]}")
            print()
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
