"""Find which part of a profile makes the server call the OS wrong.

The server's verdict is an array of seven flags.  The second one is
``isOSCorrect``: the server took the operating system out of the
profile -- the user agent, the client hints, the header -- and found
that two of those readings do not describe the same machine.

This script takes one profile per language list of the Vietnamese
catalogue, forces the language list onto the profile so that the test
is isolated, and prints the verdict next to everything the server can
see.

Usage::

    python scripts\\bs_os_bisect.py "<proxy>" [runs-per-list]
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
              language: navigator.language,
              ua: navigator.userAgent,
              platform: navigator.platform,
              maxTouchPoints: navigator.maxTouchPoints,
              uaData: navigator.userAgentData ? {
                platform: navigator.userAgentData.platform,
                mobile: navigator.userAgentData.mobile,
                brands: navigator.userAgentData.brands,
              } : null,
              voices: speechSynthesis.getVoices().map(v => v.lang + '=' + v.name),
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
    """Force the language list of the profile onto ``config``.

    The list a profile reports is written in two places: the property
    and the header.  Both are rewritten here so that the test really
    is about the language list and about nothing else.

    The profile is frozen, so the new one is built from the old one
    rather than written into.
    """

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
    per_list = int(sys.argv[2]) if len(sys.argv) > 2 else 1

    from novaprofile.core.generator import ProfileGenerator
    from novaprofile.core.geo_vietnam import VIETNAM_LOCALES

    proxy = _proxy_of(proxy_text) if proxy_text else None

    failures = 0
    total = 0
    for list_index, languages in enumerate(VIETNAM_LOCALES):
        for attempt in range(per_list):
            config = ProfileGenerator().generate(
                preset_id="pixel-8-pro-android14",
                master_seed=f"{list_index:08x}{attempt:04x}".ljust(64, "0"),
                stratum=list_index,
                proxy=proxy,
            )
            config = _force_languages(config, languages)
            result = await one_run(config, settle=20.0)
            page = result["page"]
            total += 1
            ok = result["verdict"].startswith("[1,1")
            if not ok:
                failures += 1
            print(
                f"{'OK  ' if ok else 'FAIL'} {str(languages):<40} "
                f"verdict={result['verdict']}",
                flush=True,
            )
            if not ok:
                print(f"     ua:      {page.get('ua')}", flush=True)
                print(f"     platform:{page.get('platform')}", flush=True)
                print(f"     uaData:  {page.get('uaData')}", flush=True)
                print(f"     langs:   {page.get('languages')}", flush=True)
                print(f"     voices:  {page.get('voices')}", flush=True)
                print(f"     screen:  {page.get('screen')}", flush=True)
                print(f"     touch:   {page.get('maxTouchPoints')}", flush=True)
    print(f"\n{total - failures}/{total} passed, {failures} failures")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
