"""Capture the browser-summary request and its answer.

The site decides the operating-system rule on its server: it is handed
the user agent the page saw, the user agent the request carried, the
client hints and the speech voices, and it answers with what it thinks
about each of them.  This prints both halves of that exchange.

Usage::

    python scripts\\bs_browser_api.py "<proxy>"
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.core.generator import ProfileGenerator  # noqa: E402
from novaprofile.probe.browserscan import _proxy_of  # noqa: E402
from novaprofile.probe.e2e import DevToolsClient, find_browser  # noqa: E402


class Recorder:
    """Collects the requests to the browser endpoint and their answers."""

    def __init__(self) -> None:
        self.entries: dict[str, dict] = {}
        self.order: list[str] = []

    async def handle(self, method: str, params: dict, sid: str | None = None):
        if method == "Network.requestWillBeSent":
            request = params.get("request", {})
            url = str(request.get("url", ""))
            if "/api/" not in url:
                return
            rid = params["requestId"]
            self.entries[rid] = {
                "url": url,
                "method": request.get("method"),
                "postData": request.get("postData"),
                "session": sid,
            }
            self.order.append(rid)
        elif method == "Network.loadingFinished":
            rid = params["requestId"]
            if rid in self.entries:
                self.entries[rid]["finished"] = True


async def run(config, settle: float) -> list[dict]:
    from novaprofile.launcher.launcher import BrowserLauncher

    launcher = BrowserLauncher(chrome_path=find_browser(None))
    launched = launcher.launch(config)
    port = launched.debug_port or int(
        (launched.user_data_dir / "DevToolsActivePort").read_text().splitlines()[0]
    )
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=30) as r:
        ws_url = json.loads(r.read().decode("utf-8"))["webSocketDebuggerUrl"]

    client = DevToolsClient(ws_url, timeout=60)
    await client.connect()
    recorder = Recorder()
    client.on_event = recorder.handle
    try:
        targets = await client.send("Target.getTargets")
        pages = [
            item
            for item in targets.get("targetInfos", [])
            if item.get("type") == "page"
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
        await client.send("Network.enable", session_id=sid)
        await asyncio.sleep(4.0)
        await client.send(
            "Page.navigate", {"url": "https://www.browserscan.net/"}, session_id=sid
        )
        await asyncio.sleep(settle)

        results: list[dict] = []
        for rid in recorder.order:
            entry = recorder.entries[rid]
            body = ""
            try:
                got = await client.send(
                    "Network.getResponseBody",
                    {"requestId": rid},
                    session_id=entry.get("session"),
                )
                body = str(got.get("body", ""))
            except Exception as exc:  # noqa: BLE001 - the body may be gone
                body = f"<{exc!r}>"
            entry["responseBody"] = body
            results.append(entry)
        return results
    finally:
        await client.close()
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)


def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
    proxy = _proxy_of(proxy_text) if proxy_text else None

    config = ProfileGenerator().generate(
        preset_id="pixel-8-pro-android14", master_seed="0" * 64, stratum=0, proxy=proxy
    )
    entries = asyncio.run(run(config, settle=22.0))
    for entry in entries:
        print("=" * 70)
        print(entry.get("method"), entry.get("url"))
        if entry.get("postData"):
            try:
                print("-- request --")
                print(json.dumps(json.loads(entry["postData"]), indent=2)[:3000])
            except (TypeError, ValueError):
                print(entry["postData"][:2000])
        if entry.get("responseBody"):
            print("-- response --")
            print(entry["responseBody"][:3000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
