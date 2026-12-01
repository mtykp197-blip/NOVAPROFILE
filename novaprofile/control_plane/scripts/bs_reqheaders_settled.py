"""Print the client hints of the first navigation, over raw CDP.

The client hints travel with the navigation request, and the network
stack builds them from the browser's own metadata.  This opens the
websocket directly and prints the hints of the requests that go out,
so that the value the site reads is the value that was on the wire.

Usage::

    python scripts\\bs_reqheaders_settled.py "<proxy>"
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

        # The first target is the one the launcher emulated.
        targets = await send("Target.getTargets")
        pages = [
            item
            for item in targets.get("targetInfos", [])
            if item.get("type") == "page"
        ]
        if pages:
            target_id = pages[0].get("targetId")
        else:
            created = await send("Target.createTarget", {"url": "about:blank"})
            target_id = created["targetId"]
        attached = await send(
            "Target.attachToTarget",
            {"targetId": target_id, "flatten": True},
        )
        sid = attached.get("sessionId")
        await send("Page.enable", session=sid)
        await send("Runtime.enable", session=sid)
        await send("Network.enable", session=sid)

        # The launcher's watcher attaches to the target and applies the
        # emulation; the navigation waits for it.
        await asyncio.sleep(4.0)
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
                url = params.get("request", {}).get("url", "")
                print(f"== {params.get('request', {}).get('method')} {url[:90]}")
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
