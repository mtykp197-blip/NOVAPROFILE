"""Measure several presets, several times, and report the score of each.

The score is measured on the page, not on the verdict: the page is
what the operator sees, and the operator has to be able to trust it.

The presets are walked in order, so that two measurements of the same
model follow one another -- the case in which a fingerprint that was
the same twice would be caught.

Usage::

    python scripts\\bs_preset_sweep.py "<proxy>" [rounds]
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

    client = DevToolsClient(ws_url, timeout=60)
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
        await asyncio.sleep(6.0)
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)
        await asyncio.sleep(settle)

        raw = await client.evaluate(
            "document.body ? document.body.innerText : ''", session_id=sid
        )
        text = raw if isinstance(raw, str) else ""
        return {"score": _parse_score(text), "failed": _parse_failed_checks(text)}
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)


async def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
    rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 2

    from novaprofile.core.devices import DEVICE_PRESETS
    from novaprofile.core.generator import ProfileGenerator

    proxy = _proxy_of(proxy_text) if proxy_text else None
    generator = ProfileGenerator()

    results: list[tuple[str, float, list[str]]] = []
    index = 0
    for preset in DEVICE_PRESETS:
        for round_index in range(rounds):
            config = generator.generate(
                preset_id=preset.preset_id,
                master_seed=f"{index:064x}",
                stratum=index,
                proxy=proxy,
            )
            outcome = await one_run(config, settle=20.0)
            results.append(
                (preset.preset_id, outcome["score"], outcome["failed"])
            )
            print(
                f"{preset.preset_id:34} round {round_index + 1}  "
                f"score {outcome['score']}  deductions={outcome['failed']}",
                flush=True,
            )
            index += 1

    scores = [score for _, score, _ in results]
    perfect = [name for name, score, _ in results if score >= 100.0]
    print(f"\nruns:     {len(results)}")
    print(f"perfect:  {len(perfect)}/{len(results)}")
    print(f"scores:   {sorted(set(scores))}")
    worst = min(scores)
    print(f"worst:    {worst}")
    return 0 if worst >= 100.0 else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
