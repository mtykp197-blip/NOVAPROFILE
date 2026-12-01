"""Try the graphics flag combinations and report the call rate each one gives.

BrowserScan reads ``UNMASKED_RENDERER_WEBGL`` in a tight loop and fails
the WebGL rule when the loop answers more than 100 times a millisecond.
Whether the renderer answers in-process or across the GPU process
boundary decides that number, so this script measures the rate for each
combination and reads the score next to it.

Usage::

    python scripts\\bs_gl_variants.py "<proxy>"
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from bs_webgl_rate import MEASURE_JS  # noqa: E402
from novaprofile.core.generator import ProfileGenerator  # noqa: E402
from novaprofile.launcher.leak_guard import LeakGuardConfig  # noqa: E402
from novaprofile.probe.browserscan import (  # noqa: E402
    _parse_failed_checks,
    _parse_score,
    _proxy_of,
)
from novaprofile.probe.e2e import DevToolsClient, find_browser  # noqa: E402

#: The combinations to try.  Each entry is a label, the leak-guard
#: configuration and the extra arguments appended to the launch.
VARIANTS: list[tuple[str, LeakGuardConfig, list[str]]] = [
    ("baseline", LeakGuardConfig(), []),
    (
        "gpu-process-swiftshader",
        LeakGuardConfig(disable_gpu=False, force_software_renderer=True),
        [],
    ),
    (
        "gpu-process-swiftshader-vulkan",
        LeakGuardConfig(disable_gpu=False, force_software_renderer=True),
        ["--use-angle=swiftshader-vulkan"],
    ),
    (
        "gpu-process-no-gl-flag",
        LeakGuardConfig(disable_gpu=False, force_software_renderer=False),
        ["--use-gl=angle", "--use-angle=swiftshader"],
    ),
    (
        "gpu-process-in-process-gpu",
        LeakGuardConfig(disable_gpu=False, force_software_renderer=True),
        ["--in-process-gpu"],
    ),
]


async def run(
    config, guard: LeakGuardConfig, extra_args: list[str], settle: float
) -> tuple[dict, float | None, list[str]]:
    from novaprofile.launcher.launcher import BrowserLauncher

    launcher = BrowserLauncher(chrome_path=find_browser(None), leak_guard=guard)
    launched = launcher.launch(config, extra_args=extra_args)
    port = launched.debug_port or int(
        (launched.user_data_dir / "DevToolsActivePort").read_text().splitlines()[0]
    )
    import urllib.request

    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=30) as r:
        ws_url = json.loads(r.read().decode("utf-8"))["webSocketDebuggerUrl"]

    client = DevToolsClient(ws_url, timeout=60)
    await client.connect()
    try:
        target = await client.send("Target.createTarget", {"url": "about:blank"})
        attached = await client.send(
            "Target.attachToTarget", {"targetId": target["targetId"], "flatten": True}
        )
        sid = attached.get("sessionId")
        await client.send("Page.enable", session_id=sid)
        await client.send("Runtime.enable", session_id=sid)
        await client.send(
            "Page.navigate", {"url": "https://www.browserscan.net/"}, session_id=sid
        )
        await asyncio.sleep(settle)
        raw = await client.evaluate(MEASURE_JS, session_id=sid)
        info = raw if isinstance(raw, dict) else {"raw": str(raw)}
        text = await client.evaluate(
            "document.body ? document.body.innerText : ''", session_id=sid
        )
        body = text if isinstance(text, str) else ""
        return info, _parse_score(body), _parse_failed_checks(body)
    finally:
        await client.close()
        import shutil

        shutil.rmtree(launched.user_data_dir, ignore_errors=True)


def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
    proxy = _proxy_of(proxy_text) if proxy_text else None

    for label, guard, extra in VARIANTS:
        config = ProfileGenerator().generate(
            preset_id="pixel-8-pro-android14", master_seed="0" * 64, stratum=0, proxy=proxy
        )
        try:
            info, score, failed = asyncio.run(run(config, guard, extra, settle=22.0))
        except Exception as exc:
            print(f"{label:34s} ERROR {exc!r}")
            continue
        print(
            f"{label:34s} score={score} rate={info.get('rate')} "
            f"paramRate={info.get('paramRate')} "
            f"renderer={info.get('unmaskedRenderer')!r} failed={failed}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
