"""Diff a run that was penalised against a run that was not.

The operating-system deduction was seen on runs that other runs of the
*same* profile did not carry, so the cause is something that varies
between runs.  This script runs the same profile until it gets a
penalised run, keeps the readings of both, and prints the two side by
side -- the request headers, the readings the page took, and the
verdict.

Usage::

    python scripts\\bs_os_diff.py "<proxy>" [max-runs]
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

from novaprofile.probe.browserscan import _parse_failed_checks, _parse_score, _proxy_of  # noqa: E402
from novaprofile.probe.e2e import DevToolsClient, find_browser  # noqa: E402

TARGET = "https://www.browserscan.net/"

#: The headers that describe the browser to the server.
WATCHED = (
    "user-agent",
    "accept-language",
    "sec-ch-ua",
    "sec-ch-ua-mobile",
    "sec-ch-ua-platform",
    "sec-ch-ua-platform-version",
    "sec-ch-ua-arch",
    "sec-ch-ua-bitness",
    "sec-ch-ua-model",
    "sec-ch-ua-full-version",
    "sec-ch-ua-full-version-list",
    "sec-ch-ua-form-factor",
)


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

    requests: list[dict] = []
    answers: list[str] = []
    holder: dict[str, DevToolsClient] = {}

    async def on_event(method: str, params: dict, session_id: str | None) -> None:
        if method == "Network.requestWillBeSent":
            request = params.get("request") or {}
            url = str(request.get("url") or "")
            if "/api/" not in url:
                return
            headers = {
                name.lower(): value
                for name, value in (request.get("headers") or {}).items()
            }
            requests.append(
                {
                    "url": url,
                    "headers": {
                        name: headers[name] for name in WATCHED if name in headers
                    },
                }
            )
            return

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
            answers.append(body)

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
            (async () => {
              const uad = navigator.userAgentData;
              const out = {
                ua: navigator.userAgent,
                platform: navigator.platform,
                languages: navigator.languages,
                touch: navigator.maxTouchPoints,
                screen: { w: screen.width, h: screen.height, dpr: devicePixelRatio },
                tz: Intl.DateTimeFormat().resolvedOptions().timeZone,
                intl: Intl.DateTimeFormat().resolvedOptions().locale,
              };
              if (uad) {
                out.uad = {
                  brands: uad.brands,
                  mobile: uad.mobile,
                  platform: uad.platform,
                  platformVersion: uad.platformVersion,
                };
                try {
                  out.high = await uad.getHighEntropyValues([
                    'architecture','bitness','model','platformVersion',
                    'uaFullVersion','fullVersionList','wow64','formFactors'
                  ]);
                } catch (e) { out.highError = String(e); }
              }
              return JSON.stringify(out);
            })()
            """,
            session_id=sid,
        )
        return {
            "requests": requests,
            "answers": answers,
            "page": json.loads(raw) if isinstance(raw, str) else {},
        }
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)


def _show(label: str, run: dict) -> None:
    print(f"----- {label} -----")
    print(f"  answers: {run['answers']}")
    for request in run["requests"]:
        print(f"  {request['url']}")
        for name, value in request["headers"].items():
            print(f"    {name}: {value}")
    page = run["page"]
    for key in ("ua", "platform", "languages", "touch", "screen", "tz", "intl", "uad", "high", "highError"):
        if key in page:
            print(f"    {key}: {json.dumps(page[key])[:300]}")


async def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
    max_runs = int(sys.argv[2]) if len(sys.argv) > 2 else 8

    from novaprofile.core.generator import ProfileGenerator

    proxy = _proxy_of(proxy_text) if proxy_text else None
    config = ProfileGenerator().generate(
        preset_id="pixel-8-pro-android14",
        master_seed="0" * 64,
        stratum=0,
        proxy=proxy,
    )

    good: dict | None = None
    bad: dict | None = None
    for index in range(max_runs):
        run = await one_run(config, settle=22.0)
        verdict = run["answers"][0] if run["answers"] else ""
        os_ok = verdict.startswith("[1,1")
        print(
            f"run {index + 1}: verdict={verdict} os_ok={os_ok}",
            flush=True,
        )
        if os_ok and good is None:
            good = run
        elif not os_ok and bad is None:
            bad = run
        if good is not None and bad is not None:
            break

    if good is None or bad is None:
        print(f"\nnot enough runs: good={good is not None} bad={bad is not None}")
        return 1

    print()
    _show("CLEAN", good)
    print()
    _show("PENALISED", bad)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
