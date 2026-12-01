"""Read what the site answers its own questions.

The site sends its readings to its own API and the API answers with a
verdict.  The answer is the only place the verdict exists, so this
prints the bodies of the API responses.

Usage::

    python scripts\\bs_api.py "<proxy>"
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


async def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None

    from novaprofile.core.generator import ProfileGenerator
    from novaprofile.launcher.launcher import BrowserLauncher
    from novaprofile.probe.e2e import find_browser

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

    from websockets.asyncio.client import connect

    async with connect(ws_url, max_size=None) as connection:
        counter = 0
        bodies: dict[str, str] = {}

        async def send(method: str, params: dict | None = None, session: str | None = None) -> dict:
            nonlocal counter
            counter += 1
            payload: dict = {"id": counter, "method": method}
            if params is not None:
                payload["params"] = params
            if session is not None:
                payload["sessionId"] = session
            await connection.send(json.dumps(payload))
            while True:
                raw = await connection.recv()
                message = json.loads(raw)
                if message.get("id") == counter:
                    return message.get("result", {})

        target = await send("Target.createTarget", {"url": "about:blank"})
        attached = await send(
            "Target.attachToTarget",
            {"targetId": target["targetId"], "flatten": True},
        )
        sid = attached.get("sessionId")
        await send("Page.enable", session=sid)
        await send("Runtime.enable", session=sid)
        await send("Network.enable", session=sid)
        await send("Page.navigate", {"url": "https://www.browserscan.net/"}, session=sid)

        pending: dict[str, str] = {}
        deadline = asyncio.get_running_loop().time() + 25
        while asyncio.get_running_loop().time() < deadline:
            try:
                raw = await asyncio.wait_for(connection.recv(), timeout=3)
            except TimeoutError:
                continue
            message = json.loads(raw)
            method = message.get("method", "")
            params = message.get("params", {})
            if method == "Network.requestWillBeSent":
                url = params.get("request", {}).get("url", "")
                if "/api/" in url:
                    pending[params.get("requestId", "")] = url
                    post_data = params.get("request", {}).get("postData", "")
                    if post_data:
                        print(f"### POST {url}")
                        print(post_data[:900])
                        print()
            elif method == "Network.loadingFinished":
                request_id = params.get("requestId", "")
                url = pending.get(request_id, "")
                if "/api/" in url:
                    try:
                        body = await send(
                            "Network.getResponseBody", {"requestId": request_id}, session=sid
                        )
                        bodies[url] = body.get("body", "")
                    except Exception as exc:
                        bodies[url] = f"<{exc}>"

        for url, body in bodies.items():
            print(f"=== {url}")
            print(body[:1500])
            print()

    shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
