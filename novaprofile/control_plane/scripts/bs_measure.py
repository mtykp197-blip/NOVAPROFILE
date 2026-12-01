"""Measure the BrowserScan score of a profile with parts of it changed.

The score is the objective, and the site publishes one number for it.
This script takes a profile, applies a named set of edits to it, and
reports the score with the deductions the site named.  It is the loop
the work is done in: change one thing, read the number, keep or revert.

Usage::

    python scripts\\bs_measure.py "<proxy>" [edit ...]
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.probe.browserscan import (  # noqa: E402
    BrowserScanRunner,
    _parse_failed_checks,
    _parse_score,
    _proxy_of,
)
from novaprofile.probe.e2e import DevToolsClient  # noqa: E402


#: The edits this script knows how to apply.
#:
#: Each edit is a function that takes the profile and returns the
#: profile.  They are here rather than in the product because they are
#: the experiments, not the behaviour.
EDITS: dict[str, str] = {
    "none": "change nothing",
    "webgl_native": "report the host's own GPU instead of the profile's",
    "canvas_native": "report the host's own canvas instead of the profile's",
    "audio_native": "report the host's own audio instead of the profile's",
    "lang_header": "make the Accept-Language header match navigator.languages",
    "version_core": "claim the version of the core that is running",
    "version_138": "claim Chrome 138.0.7151.120",
    "version_160": "claim Chrome 160.0.8177.0",
    "platform_android": "report navigator.platform as Android",
}


def apply_edits(config, names: list[str]):
    """Apply the named edits to ``config`` and return it."""

    for name in names:
        if name in ("none",):
            continue
        if name == "lang_header":
            languages = list(config.navigator.languages)
            parts = [languages[0]] if languages else []
            for index, locale in enumerate(languages[1:], start=1):
                quality = max(0.1, 1.0 - 0.1 * index)
                parts.append(f"{locale};q={quality:.1f}")
            config = config.model_copy(
                update={
                    "http_headers": config.http_headers.model_copy(
                        update={"accept_language": ",".join(parts)}
                    )
                }
            )
            continue
        if name.startswith("version_"):
            major = int(name.split("_")[1])
            full = {
                138: "138.0.7151.120",
                160: "160.0.8177.0",
            }[major]
            config = config.model_copy(
                update={
                    "browser_version": config.browser_version.model_copy(
                        update={"major": major, "full_version": full}
                    )
                }
            )
            continue
        if name == "platform_android":
            config = config.model_copy(
                update={
                    "navigator": config.navigator.model_copy(
                        update={"platform": "Linux armv8l"}
                    )
                }
            )
            continue
        if name == "webgl_native":
            config = config.model_copy(
                update={
                    "webgl": config.webgl.model_copy(
                        update={
                            "mode": "native",
                            "unmasked_vendor": "Google Inc. (Google)",
                            "unmasked_renderer": "ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 Direct3D11 vs_5_0 ps_5_0, D3D11)",
                            "image_noise": config.webgl.image_noise.model_copy(
                                update={"enabled": False}
                            ),
                        }
                    )
                }
            )
            continue
        if name == "canvas_native":
            config = config.model_copy(
                update={
                    "canvas_2d": config.canvas_2d.model_copy(update={"mode": "native"})
                }
            )
            continue
        if name == "audio_native":
            config = config.model_copy(
                update={
                    "audio": config.audio.model_copy(
                        update={"mode": "native", "noise_strength": 0.0}
                    )
                }
            )
            continue
        raise SystemExit(f"unknown edit: {name!r}")
    return config


async def measure(config, settle: float) -> tuple[float | None, list[str]]:
    """Return the score and the deductions the site published."""

    from novaprofile.launcher.launcher import BrowserLauncher
    from novaprofile.probe.e2e import find_browser

    launcher = BrowserLauncher(chrome_path=find_browser(None))
    launched = launcher.launch(config)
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
        raw = await client.evaluate(
            "document.body ? document.body.innerText : ''", session_id=sid
        )
        text = raw if isinstance(raw, str) else ""
        return _parse_score(text), _parse_failed_checks(text)
    finally:
        await client.close()
        import shutil

        shutil.rmtree(launched.user_data_dir, ignore_errors=True)


def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
    edits = sys.argv[2:] or ["none"]
    proxy = _proxy_of(proxy_text) if proxy_text else None

    from novaprofile.core.generator import ProfileGenerator

    config = ProfileGenerator().generate(
        preset_id="pixel-8-pro-android14", master_seed="0" * 64, stratum=0, proxy=proxy
    )
    config = apply_edits(config, edits)

    print(f"edits: {', '.join(edits)}")
    score, failed = asyncio.run(measure(config, settle=22.0))
    print(f"score: {score}")
    for item in failed:
        print(f"  - {item}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
