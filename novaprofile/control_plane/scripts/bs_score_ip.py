"""Measure the score and record the exit address the proxy handed out.

The score moved between two values while nothing in the browser
changed.  The one thing that changes between two runs is the exit
address the proxy pool hands out, so the measurement records it next
to the score: the score is then attributable rather than mysterious.

Usage::

    python scripts\\bs_score_ip.py "<proxy>" [runs]
"""

from __future__ import annotations

import asyncio
import json
import re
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

IP_PATTERN = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


async def one_run(config, settle: float) -> dict:
    from novaprofile.launcher.launcher import BrowserLauncher

    launcher = BrowserLauncher(chrome_path=find_browser(None))
    launched = launcher.launch(config)

    # The browser needs a moment to open its protocol port, and a
    # profile that was closed a moment ago may still hold the port.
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
        except Exception:  # noqa: BLE001 - the port is not up yet
            await asyncio.sleep(0.5)
    if not ws_url:
        raise RuntimeError("the browser did not report a websocket debugger URL")

    client = DevToolsClient(ws_url, timeout=60)
    await client.connect()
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

        # The launcher's own watcher emulates the target within a
        # quarter of a second of it appearing.  A browser that has just
        # been started is slower than that, so the navigation waits for
        # the emulation to have landed: a navigation that leaves before
        # it does carries the host's client hints, and the site sees the
        # two halves of the description disagree.
        await asyncio.sleep(6.0)
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)
        await asyncio.sleep(settle)

        raw = await client.evaluate(
            "document.body ? document.body.innerText : ''", session_id=sid
        )
        text = raw if isinstance(raw, str) else ""
        score = _parse_score(text)
        failed = _parse_failed_checks(text)

        ip = ""
        try:
            probe = await client.evaluate(
                """
                (async () => {
                  try {
                    const r = await fetch('https://api.ipify.org?format=json', {cache:'no-store'});
                    return await r.text();
                  } catch (e) { return 'error: ' + e; }
                })()
                """,
                session_id=sid,
            )
            if isinstance(probe, str):
                found = IP_PATTERN.search(probe)
                ip = found.group(0) if found else probe.strip()[:80]
        except Exception as exc:  # noqa: BLE001 - diagnostics only
            ip = f"error: {type(exc).__name__}"

        return {"score": score, "failed": failed, "ip": ip}
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)


async def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
    runs = int(sys.argv[2]) if len(sys.argv) > 2 else 4

    from novaprofile.core.generator import ProfileGenerator

    proxy = _proxy_of(proxy_text) if proxy_text else None

    for index in range(runs):
        # Every run gets its own profile, so that two runs never fight
        # over the same port and the same directory.
        run_config = ProfileGenerator().generate(
            preset_id="pixel-8-pro-android14",
            master_seed=f"{index:064x}",
            stratum=index,
            proxy=proxy,
        )
        result = await one_run(run_config, settle=22.0)
        score = result["score"]
        print(
            f"run {index + 1}/{runs}: score {score}  ip {result['ip']}  "
            f"{'; '.join(result['failed']) if result['failed'] else 'no deductions'}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
