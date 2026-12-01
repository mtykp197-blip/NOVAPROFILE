"""Read the speech voice list at the moment the page sends it.

The page reads the speech engine once, early, and sends the number it
found.  Reading the list after the page has settled reads whatever is
there *now*, which is not necessarily what the page sent.  This script
hooks the request itself: the moment the page posts its fingerprint,
the speech engine is read again, in the same instant, so the two agree.

Usage::

    python scripts\\bs_voice_at_request.py "<proxy>" [runs]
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

from novaprofile.probe.browserscan import (  # noqa: E402
    _parse_failed_checks,
    _parse_score,
    _proxy_of,
)
from novaprofile.probe.e2e import DevToolsClient, find_browser  # noqa: E402

TARGET = "https://www.browserscan.net/"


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

    state: dict[str, object] = {"verdict": "(none)", "atRequest": "(not yet)"}
    holder: dict[str, DevToolsClient] = {}

    async def on_event(method: str, params: dict, session_id: str | None) -> None:
        if method == "Network.requestWillBeSent":
            url = str((params.get("request") or {}).get("url") or "")
            if "/api/" not in url:
                return
            # The moment the page sends something, read the speech
            # engine in the same instant.
            try:
                raw = await holder["client"].evaluate(
                    """
                    (() => {
                      const s = window.speechSynthesis;
                      const v = s ? s.getVoices() : [];
                      return JSON.stringify({
                        count: v.length,
                        names: v.map(x => x.name),
                        isArray: Array.isArray(v),
                        firstIsVoice: v.length
                          ? (v[0] instanceof SpeechSynthesisVoice)
                          : null,
                      });
                    })()
                    """,
                    session_id=session_id,
                )
                state["atRequest"] = raw
            except Exception as exc:  # noqa: BLE001
                state["atRequest"] = f"error: {exc}"
        elif method == "Network.responseReceived":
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
            # The operating system verdict is the array of seven: the user
            # agent verdict, the operating system verdict, the browser
            # version verdict, the browser verdict, the full version, the
            # platform version and the mobile flag.
            if body.startswith("[") and body.count(",") == 6 and "160.0" in body:
                state["verdict"] = body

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

        text = await client.evaluate(
            "document.body ? document.body.innerText : ''", session_id=sid
        )
        body = text if isinstance(text, str) else ""
        return {
            "score": _parse_score(body),
            "failed": _parse_failed_checks(body),
            "verdict": state["verdict"],
            "atRequest": state["atRequest"],
        }
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)


async def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
    runs = int(sys.argv[2]) if len(sys.argv) > 2 else 8

    from novaprofile.core.generator import ProfileGenerator

    proxy = _proxy_of(proxy_text) if proxy_text else None

    for index in range(runs):
        config = ProfileGenerator().generate(
            preset_id="pixel-8-pro-android14",
            master_seed=f"{index:064x}",
            stratum=index,
            proxy=proxy,
        )
        result = await one_run(config, settle=24.0)
        print(
            f"run {index + 1}: score {result['score']}  "
            f"{'; '.join(result['failed']) if result['failed'] else 'no deductions'}"
        )
        print(f"    verdict:     {result['verdict']}")
        print(f"    at request:  {result['atRequest']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
