"""Capture what the page sends to the site's back end.

The site sends the fingerprint to its own server and the server answers
with the verdict.  The verdict is the server's reading of *what the page
sent*, so the request body is the thing that is judged -- and the
headers of that request are part of what the server reads.

This script prints the request the page makes, with its headers, and
the answer.  Running it several times shows which reading moves.

Usage::

    python scripts\\bs_payload_dump.py "<proxy>" [runs]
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

#: The headers that describe the browser to the server.
WATCHED = (
    "user-agent",
    "accept-language",
    "sec-ch-ua",
    "sec-ch-ua-mobile",
    "sec-ch-ua-platform",
    "sec-ch-ua-platform-version",
    "sec-ch-ua-arch",
    "sec-ch-ua-bitness",
    "sec-ch-ua-model",
    "sec-ch-ua-full-version",
    "sec-ch-ua-full-version-list",
    "sec-ch-ua-platform-version-list",
)


async def one_run(config, settle: float) -> dict:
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

    requests: list[dict] = []
    answers: list[str] = []
    holder: dict[str, DevToolsClient] = {}

    async def on_event(method: str, params: dict, session_id: str | None) -> None:
        if method == "Network.requestWillBeSent":
            request = params.get("request") or {}
            url = str(request.get("url") or "")
            if "/api/" not in url:
                return
            headers = {
                name.lower(): value
                for name, value in (request.get("headers") or {}).items()
            }
            requests.append(
                {
                    "url": url,
                    "headers": {
                        name: headers[name]
                        for name in WATCHED
                        if name in headers
                    },
                    "body": str(request.get("postData") or "")[:4000],
                }
            )
            return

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
        if body.startswith("[") and body.count(",") == 6:
            answers.append(body)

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
        await asyncio.sleep(6.0)
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)
        await asyncio.sleep(settle)
        return {"requests": requests, "answers": answers}
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)


async def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
    runs = int(sys.argv[2]) if len(sys.argv) > 2 else 3

    from novaprofile.core.generator import ProfileGenerator

    proxy = _proxy_of(proxy_text) if proxy_text else None
    config = ProfileGenerator().generate(
        preset_id="pixel-8-pro-android14",
        master_seed="0" * 64,
        stratum=0,
        proxy=proxy,
    )

    for index in range(runs):
        result = await one_run(config, settle=22.0)
        print(f"===== run {index + 1} =====", flush=True)
        for answer in result["answers"]:
            print(f"  answer: {answer}", flush=True)
        for request in result["requests"]:
            print(f"  request: {request['url']}", flush=True)
            for name, value in request["headers"].items():
                print(f"    {name}: {value}", flush=True)
            if request["body"]:
                print(f"    body: {request['body'][:1500]}", flush=True)
        print(flush=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
