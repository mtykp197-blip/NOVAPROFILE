"""Capture what the page posts to the server, and what the server answers.

The browser's own description is split in two by the network:

* the *header* side -- the user agent and the client hints the network
  stack sends, which the server reads;
* the *JavaScript* side -- the user agent the page reads and the
  high-entropy hints it asks for.

The site posts the two sides to the server and asks it whether they
agree.  The answer is the verdict: the second element of the reply is
``isOSCorrect``, which is the rule the page renders as "Different
operating systems".

This script captures the request body of that post and the reply,
so that the disagreement -- if there is one -- can be read directly
rather than guessed at from the score.

Usage::

    python scripts\\bs_browser_post.py "<proxy>"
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
from novaprofile.probe.e2e import DevToolsClient, find_browser  # noqa: E402

TARGET = "https://www.browserscan.net/"
BROWSER_API = "/api/browser"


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
    port = launched.debug_port or int(
        (launched.user_data_dir / "DevToolsActivePort").read_text().splitlines()[0]
    )
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=30) as r:
        ws_url = json.loads(r.read().decode("utf-8"))["webSocketDebuggerUrl"]

    client = DevToolsClient(ws_url, timeout=60)
    await client.connect()

    posts: list[dict] = []
    replies: list[dict] = []
    bodies: dict[str, str] = {}

    async def on_event(method: str, params: dict, session_id: str | None) -> None:
        if method == "Network.requestWillBeSent":
            request = params.get("request") or {}
            url = str(request.get("url", ""))
            method_name = str(request.get("method") or "")
            if method_name.upper() != "POST" or "browserscan.net" not in url:
                return
            body = str(request.get("postData") or "")
            posts.append({"url": url, "headers": request.get("headers") or {}, "body": body})
            request_id = str(params.get("requestId") or "")
            if request_id:
                bodies[request_id] = body
        elif method == "Network.responseReceived":
            response = params.get("response") or {}
            url = str(response.get("url", ""))
            if "browserscan.net" not in url:
                return
            request_id = str(params.get("requestId") or "")
            replies.append(
                {
                    "url": url,
                    "status": response.get("status"),
                    "method": str(params.get("type") or ""),
                    "requestId": request_id,
                }
            )

    client.on_event = on_event
    try:
        targets = await client.send("Target.getTargets")
        pages = [
            item for item in targets.get("targetInfos", []) if item.get("type") == "page"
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
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)
        await asyncio.sleep(18.0)

        print("=== post to the browser API ===")
        for entry in posts:
            print(f"url: {entry['url']}")
            print("headers:")
            print(json.dumps(entry["headers"], indent=2, ensure_ascii=False))
            body = entry["body"]
            try:
                print("body:")
                print(json.dumps(json.loads(body), indent=2, ensure_ascii=False))
            except ValueError:
                print(f"body (raw): {body[:3000]}")
            print()

        print("=== replies ===")
        for entry in replies:
            request_id = entry.get("requestId") or ""
            text = bodies.get(request_id, "")
            print(f"status {entry['status']}  body {text[:500]}")
        print()

        # The server's own answer, fetched through the page so that it
        # travels the same route as the page's own request.
        raw = await client.evaluate(
            """
            (async () => {
              const out = {};
              try {
                const r = await fetch('/api/browser', {
                  method: 'POST',
                  headers: {'Content-Type': 'application/json'},
                  body: JSON.stringify({
                    browser: navigator.userAgent,
                    header: navigator.userAgent,
                    clientHints: {},
                    experimental: {},
                    speechVoice: 0
                  })
                });
                out.status = r.status;
                out.text = (await r.text()).slice(0, 2000);
              } catch (e) { out.error = String(e); }
              return JSON.stringify(out, null, 2);
            })()
            """,
            session_id=sid,
        )
        print("=== a direct probe of the API ===")
        print(raw)
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
