"""Capture the requests BrowserScan makes while it scores a profile.

The site decides the WebGL rule on its server, so the request it sends
and the answer it gets back are the two halves of that decision.  This
script records both: the URL, the request body, and the response body,
for every request the page makes.

Usage::

    python scripts\\bs_net.py "<proxy>"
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


class Recorder:
    """Collects request/response pairs for the interesting endpoints."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self._entries: dict[int, dict] = {}
        self._finished: list[int] = []

    async def handle(self, method: str, params: dict, sid: str | None = None):
        if method == "Network.requestWillBeSent":
            req = params.get("request", {})
            self._entries[params["requestId"]] = {
                "url": req.get("url"),
                "method": req.get("method"),
                "postData": req.get("postData"),
                "headers": req.get("headers"),
                "session": sid,
            }
        elif method == "Network.responseReceived":
            entry = self._entries.setdefault(params["requestId"], {})
            entry["status"] = params.get("response", {}).get("status")
        elif method == "Network.loadingFinished":
            self._finished.append(params["requestId"])

    async def collect(self, client: DevToolsClient) -> list[dict]:
        """Fetch the bodies of the finished requests and return the log."""

        for rid in self._finished:
            entry = self._entries.get(rid)
            if entry is None:
                continue
            try:
                result = await client.send(
                    "Network.getResponseBody",
                    {"requestId": str(rid)},
                    session_id=entry.get("session"),
                )
                entry["responseBody"] = result.get("body", "")
            except Exception as exc:
                entry["responseBody"] = f"<{exc!r}>"
        self.requests = [e for e in self._entries.values() if e.get("url")]
        return self.requests


async def run(config, settle: float) -> list[dict]:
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
    recorder = Recorder()
    client.on_event = recorder.handle
    try:
        target = await client.send("Target.createTarget", {"url": "about:blank"})
        attached = await client.send(
            "Target.attachToTarget", {"targetId": target["targetId"], "flatten": True}
        )
        sid = attached.get("sessionId")
        await client.send("Page.enable", session_id=sid)
        await client.send("Runtime.enable", session_id=sid)
        await client.send("Network.enable", session_id=sid)
        await client.send(
            "Page.navigate", {"url": "https://www.browserscan.net/"}, session_id=sid
        )
        await asyncio.sleep(settle)
        return await recorder.collect(client)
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
    requests = asyncio.run(run(config, settle=22.0))
    for entry in requests:
        url = entry.get("url", "")
        if "browserscan" not in url:
            continue
        print("=" * 80)
        print(entry.get("method"), url, entry.get("status"))
        if entry.get("postData"):
            print("-- request body --")
            print(entry["postData"][:4000])
        if entry.get("responseBody"):
            print("-- response body --")
            print(entry["responseBody"][:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
