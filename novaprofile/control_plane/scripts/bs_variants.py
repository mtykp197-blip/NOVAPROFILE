"""Try a few settings and report the score of each.

The site's checks are a verdict on readings the browser sends, and the
readings are configurable.  This script runs the benchmark once per
setting, so the effect of a setting on the score is measured rather
than guessed.

Usage::

    python scripts\\bs_variants.py "<proxy>"
"""

from __future__ import annotations

import asyncio
import copy
import json
import shutil
import sys
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.probe.browserscan import _proxy_of  # noqa: E402

VARIANTS: dict[str, dict[str, Any]] = {
    "audio-fixed": {
        "audio": {"noise_strength": 0.0, "mode": "native_quantized"},
    },
    "swiftshader-webgl": {
        "webgl": {
            "mode": "native_passthrough",
            "image_noise": {"enabled": False},
        },
        "audio": {"noise_strength": 0.0, "mode": "native_quantized"},
    },
    "webgl-disabled": {
        "webgl": {"mode": "disabled"},
        "audio": {"noise_strength": 0.0, "mode": "native_quantized"},
    },
}


async def measure(config: Any, settle: float = 22.0) -> tuple[float, list[str]]:
    from novaprofile.launcher.launcher import BrowserLauncher
    from novaprofile.probe.e2e import DevToolsClient, find_browser

    launcher = BrowserLauncher(chrome_path=find_browser(None))
    launched = launcher.launch(config)
    port = launched.debug_port or int(
        (launched.user_data_dir / "DevToolsActivePort").read_text().splitlines()[0]
    )
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=30) as r:
        ws_url = json.loads(r.read().decode("utf-8"))["webSocketDebuggerUrl"]

    client = DevToolsClient(ws_url, timeout=60)
    await client.connect()
    try:
        target = await client.send("Target.createTarget", {"url": "about:blank"})
        attached = await client.send(
            "Target.attachToTarget",
            {"targetId": target["targetId"], "flatten": True},
        )
        sid = attached.get("sessionId")
        await client.send("Page.enable", session_id=sid)
        await client.send("Runtime.enable", session_id=sid)
        await client.send(
            "Page.navigate", {"url": "https://www.browserscan.net/"}, session_id=sid
        )
        await asyncio.sleep(settle)
        raw = await client.evaluate(
            """
            (() => {
              const text = document.body ? document.body.innerText : '';
              const score = /fingerprint authenticity: *(\\d+)%/i.exec(text);
              const failed = [];
              const re = /\\n([^\\n]*?)\\n-5%/g;
              let m;
              while ((m = re.exec(text))) failed.push(m[1].trim());
              return JSON.stringify({
                score: score ? Number(score[1]) : -1,
                failed: failed,
              });
            })()
            """,
            session_id=sid,
        )
        data = json.loads(raw) if isinstance(raw, str) else {"score": -1, "failed": []}
        return float(data["score"]), list(data["failed"])
    finally:
        await client.close()
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)


def apply_variant(config: Any, changes: dict[str, Any]) -> Any:
    """Return the profile with the block replaced."""

    if not changes:
        return config
    updates = {}
    for name, block in changes.items():
        current = getattr(config, name, None)
        if current is None:
            continue
        merged = current.model_dump()
        for key, value in block.items():
            if isinstance(value, dict) and isinstance(merged.get(key), dict):
                merged[key] = {**merged[key], **value}
            else:
                merged[key] = value
        updates[name] = type(current)(**merged)
    return config.model_copy(update=updates) if updates else config


async def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None

    from novaprofile.core.generator import ProfileGenerator

    proxy = _proxy_of(proxy_text) if proxy_text else None
    results = {}
    for name, changes in VARIANTS.items():
        config = ProfileGenerator().generate(
            preset_id="pixel-8-pro-android14",
            master_seed="0" * 64,
            stratum=0,
            proxy=proxy,
        )
        config = apply_variant(config, changes)
        try:
            score, failed = await measure(config)
        except Exception as exc:  # noqa: BLE001 - a failed run is a result
            score, failed = -1.0, [f"<{exc}>"]
        results[name] = (score, failed)
        print(f"{name:28s} {score:5.1f}  {', '.join(failed)}", flush=True)

    print()
    print(json.dumps({k: v[0] for k, v in results.items()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
