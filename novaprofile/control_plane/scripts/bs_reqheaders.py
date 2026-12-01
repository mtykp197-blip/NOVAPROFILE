"""Print the headers of the requests the page makes, over raw CDP.

The client hints are sent only when the server asks for them, so the
headers that reach the site have to be read from the network stack
rather than from a page that fetches them itself.  This opens the
websocket directly and prints the headers of every request that goes
out.

Usage::

    python scripts\\bs_reqheaders.py "<proxy>"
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

        deadline = asyncio.get_running_loop().time() + 14
        seen: set[str] = set()
        while asyncio.get_running_loop().time() < deadline:
            try:
                raw = await asyncio.wait_for(connection.recv(), timeout=3)
            except TimeoutError:
                continue
            message = json.loads(raw)
            method = message.get("method", "")
            if method == "Network.requestWillBeSent":
                params = message.get("params", {})
                print(f"== {params.get('request', {}).get('method')} {params.get('request', {}).get('url', '')[:90]}")
                continue
            if method != "Network.requestWillBeSentExtraInfo":
                continue
            headers = message.get("params", {}).get("headers", {})
            picked = {
                key: value
                for key, value in headers.items()
                if key.lower().startswith("sec-ch")
                or key.lower() in {"user-agent", "accept-language"}
            }
            if not picked:
                continue
            fingerprint = json.dumps(picked, sort_keys=True)
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            print("---")
            for key, value in sorted(picked.items()):
                print(f"  {key}: {value}")

    shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
