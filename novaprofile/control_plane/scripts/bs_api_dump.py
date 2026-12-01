"""Watch what the site sends to its own back end, and what it answers.

The site sends the fingerprint to its server and the server answers with
the verdict.  Reading both sides shows exactly which values were sent
and which of them the server rejected.

This script intercepts the requests to the site's API, prints their
bodies, and prints the answers.
"""

from __future__ import annotations

import asyncio
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.probe.e2e import DevToolsClient  # noqa: E402

#: The request patterns the site's API answers on.
#:
#: The site's own endpoints live under a versioned path (``/v1/...``)
#: and are reached with ``POST``, so the pattern matches every request
#: that is not a document, a script or a stylesheet.
PATTERNS = [
    {
        "urlPattern": "*browserscan.net/*",
        "requestStage": "Request",
        "resourceType": "XHR",
    },
    {
        "urlPattern": "*browserscan.net/*",
        "requestStage": "Request",
        "resourceType": "Fetch",
    },
    {
        "urlPattern": "*ip-scan.browserscan.net/*",
        "requestStage": "Request",
    },
]


class Interceptor:
    """A tiny Fetch-domain interceptor built on the raw websocket.

    The project's ``DevToolsClient`` answers request/response pairs and
    ignores events, so the interception needs its own client.  It is
    written here rather than in the shared module because it is a
    diagnostic, not part of the product.
    """

    def __init__(self, ws_url: str) -> None:
        self._ws_url = ws_url
        self._next_id = 1
        self._pending: dict[int, asyncio.Future] = {}
        self._events: list[dict] = []
        self._reader: asyncio.Task | None = None
        self._connection = None
        self._enabled = False

    async def connect(self) -> None:
        from websockets.asyncio.client import connect

        self._connection = await connect(self._ws_url, max_size=None)
        self._reader = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        try:
            async for message in self._connection:
                data = json.loads(message)
                if isinstance(data.get("id"), int):
                    future = self._pending.pop(data["id"], None)
                    if future is not None and not future.done():
                        future.set_result(data)
                else:
                    self._events.append(data)
        except Exception:
            pass

    async def send(self, method: str, params: dict | None = None, session_id: str | None = None) -> dict:
        message = {"id": self._next_id, "method": method, "params": params or {}}
        if session_id:
            message["sessionId"] = session_id
        self._next_id += 1
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[message["id"]] = future
        await self._connection.send(json.dumps(message))
        answer = await asyncio.wait_for(future, timeout=60)
        # Unwrap the CDP envelope so that the callers see the result.
        return answer.get("result", {}) if isinstance(answer, dict) else {}

    async def close(self) -> None:
        if self._reader is not None:
            self._reader.cancel()
        if self._connection is not None:
            await self._connection.close()


async def main() -> int:
    from novaprofile.core.generator import ProfileGenerator
    from novaprofile.launcher.launcher import BrowserLauncher
    from novaprofile.probe.browserscan import _proxy_of
    from novaprofile.probe.e2e import find_browser

    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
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

    client = Interceptor(ws_url)
    await client.connect()
    try:
        created = await client.send("Target.createTarget", {"url": "about:blank"})
        target_id = created.get("targetId")
        if not target_id:
            listed = await client.send("Target.getTargets")
            for entry in listed.get("targetInfos", []):
                if entry.get("type") == "page":
                    target_id = entry.get("targetId")
                    break
        if not target_id:
            raise RuntimeError("no page target")
        attached = await client.send(
            "Target.attachToTarget", {"targetId": target_id, "flatten": True}
        )
        sid = attached.get("sessionId")
        await client.send("Page.enable", session_id=sid)
        await client.send("Runtime.enable", session_id=sid)
        await client.send("Network.enable", session_id=sid)
        await client.send(
            "Fetch.enable", {"patterns": PATTERNS}, session_id=sid
        )

        await client.send(
            "Page.navigate", {"url": "https://www.browserscan.net/"}, session_id=sid
        )

        paused: dict[str, dict] = {}
        deadline = asyncio.get_event_loop().time() + 45
        while asyncio.get_event_loop().time() < deadline:
            await asyncio.sleep(0.4)
            events = list(client._events)
            client._events.clear()
            for event in events:
                method = event.get("method", "")
                params = event.get("params", {})
                if method != "Fetch.requestPaused":
                    continue
                request = params.get("request", {})
                request_id = params.get("requestId", "")
                body = request.get("postData", "")
                print("=== REQUEST", request.get("method"), request.get("url", "")[:110])
                if body:
                    try:
                        print(json.dumps(json.loads(body), indent=1)[:4000])
                    except Exception:
                        print(body[:2000])
                # Read the answer before letting the request go on.
                try:
                    body_result = await client.send(
                        "Fetch.getResponseBody", {"requestId": request_id}, session_id=sid
                    )
                    answer = body_result.get("body", "")
                    if answer:
                        try:
                            print("--- ANSWER:", json.dumps(json.loads(answer), indent=1)[:3000])
                        except Exception:
                            print("--- ANSWER:", answer[:1500])
                except Exception as exc:
                    print("--- (no answer yet:", exc, ")")
                await client.send(
                    "Fetch.continueRequest",
                    {"requestId": request_id},
                    session_id=sid,
                )

        # Now dump the answers the site got, from the page's own state.
        raw = await client.send(
            "Runtime.evaluate",
            {
                "expression": "JSON.stringify({ua: navigator.userAgent, lang: navigator.language})",
                "returnByValue": True,
            },
            session_id=sid,
        )
        print("=== page:", raw.get("result", {}).get("result", {}).get("value"))
    finally:
        await client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
