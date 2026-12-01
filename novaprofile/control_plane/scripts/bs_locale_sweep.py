"""Measure the BrowserScan verdict across the Vietnamese locale catalogue.

This is the *live* check: it launches a real browser core, loads
BrowserScan, and reads the server's verdict array out of the network
traffic.  The verdict is the thing the server computes, so it is the
thing that decides the score -- the rendered page is only a report of
what the page saw.

The lists are sampled rather than exhaustive, because every list costs
a browser launch and a network round trip, and the question the sample
answers is "does any list draw a verdict the server calls wrong".

Usage::

    python scripts\\bs_locale_sweep.py "<proxy>" [count] [settle-seconds]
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

    state: dict[str, str] = {"verdict": "(none)"}
    holder: dict[str, DevToolsClient] = {}

    async def on_event(method: str, params: dict, session_id: str | None) -> None:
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
            try:
                parsed = json.loads(body)
            except ValueError:
                return
            if len(parsed) == 7 and isinstance(parsed[4], str):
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

        raw = await client.evaluate(
            """
            (() => JSON.stringify({
              languages: navigator.languages,
              ua: navigator.userAgent,
              platform: navigator.platform,
              maxTouchPoints: navigator.maxTouchPoints,
              uaData: navigator.userAgentData ? {
                platform: navigator.userAgentData.platform,
                mobile: navigator.userAgentData.mobile,
                brands: navigator.userAgentData.brands,
              } : null,
              formFactors: navigator.userAgentData ? null : null,
              screen: { w: screen.width, h: screen.height, dpr: devicePixelRatio },
              tz: Intl.DateTimeFormat().resolvedOptions().timeZone,
            }))()
            """,
            session_id=sid,
        )
        return {
            "verdict": state["verdict"],
            "page": json.loads(raw) if isinstance(raw, str) else {},
        }
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)


def _force_languages(config, languages: tuple[str, ...]):
    from novaprofile.core.http_headers import accept_language_from

    full = ["vi-VN", "vi"]
    for tag in languages:
        if tag not in full:
            full.append(tag)

    navigator = config.navigator.model_copy(
        update={"languages": list(full), "language": full[0]}
    )
    headers = config.http_headers.model_copy(
        update={"accept_language": accept_language_from(full)}
    )
    return config.model_copy(update={"navigator": navigator, "http_headers": headers})


async def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    settle = float(sys.argv[3]) if len(sys.argv) > 3 else 20.0

    from novaprofile.core.generator import ProfileGenerator
    from novaprofile.core.geo_vietnam import VIETNAM_LOCALES

    proxy = _proxy_of(proxy_text) if proxy_text else None

    # Spread the sample over the catalogue rather than taking the head
    # of it: the head of the list is the lists that differ least.
    step = max(1, len(VIETNAM_LOCALES) // count)
    sample = [VIETNAM_LOCALES[i] for i in range(0, len(VIETNAM_LOCALES), step)][:count]

    failures = 0
    for index, languages in enumerate(sample):
        config = ProfileGenerator().generate(
            preset_id="pixel-8-pro-android14",
            master_seed=f"{index:08x}0000".ljust(64, "0"),
            stratum=index,
            proxy=proxy,
        )
        config = _force_languages(config, languages)
        result = await one_run(config, settle=settle)
        page = result["page"]
        verdict = result["verdict"]
        ok = verdict.startswith("[1,1,1,1")
        if not ok:
            failures += 1
        print(
            f"{'OK  ' if ok else 'FAIL'} {str(languages):<40} verdict={verdict}",
            flush=True,
        )
        if not ok:
            print(f"     ua:      {page.get('ua')}", flush=True)
            print(f"     langs:   {page.get('languages')}", flush=True)
            print(f"     screen:  {page.get('screen')}", flush=True)
            print(f"     tz:      {page.get('tz')}", flush=True)

    print(f"\n{len(sample) - failures}/{len(sample)} passed, {failures} failures")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
