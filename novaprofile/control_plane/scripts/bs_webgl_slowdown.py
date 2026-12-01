"""Check whether the WebGL call rate is what the WebGL rule is about.

The rule fails when the page can read the unmasked renderer faster than
a hundred times a millisecond.  This script slows that read down from
the outside -- a script that adds a spin to every parameter read -- and
reports the score next to the rate that results.  If the score follows
the rate, the rate is the rule.

Usage::

    python scripts\\bs_webgl_slowdown.py "<proxy>"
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
from novaprofile.probe.browserscan import (  # noqa: E402
    _parse_failed_checks,
    _parse_score,
    _proxy_of,
)
from novaprofile.probe.e2e import DevToolsClient, find_browser  # noqa: E402

#: A spin of this many iterations stands in for the time a driver call
#: takes on real hardware.
SPIN_SIZES = [0, 200, 600, 1200, 2400]


def slow_script(spin: int) -> str:
    return f"""
(() => {{
  const spin = {spin};
  function burn() {{
    if (!spin) return;
    const end = performance.now() + 0.0001;
    let x = 0;
    while (performance.now() < end) x += 1;
    for (let i = 0; i < spin; i++) x = (x * 31 + 17) % 2147483647;
  }}
  function patch(proto) {{
    if (!proto) return;
    const native = proto.getParameter;
    if (!native || native.__novaSlow) return;
    function slowGetParameter(pname) {{
      burn();
      return native.call(this, pname);
    }}
    Object.defineProperty(slowGetParameter, 'name', {{value: 'getParameter'}});
    slowGetParameter.__novaSlow = true;
    proto.getParameter = slowGetParameter;
  }}
  patch(window.WebGLRenderingContext && WebGLRenderingContext.prototype);
  patch(window.WebGL2RenderingContext && WebGL2RenderingContext.prototype);
}})();
"""


async def run(config, spin: int, settle: float) -> tuple[dict, float | None, list[str]]:
    from novaprofile.launcher.launcher import BrowserLauncher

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
        if spin:
            await client.add_script_to_evaluate_on_new_document(
                slow_script(spin), session_id=sid
            )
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

    for spin in SPIN_SIZES:
        config = ProfileGenerator().generate(
            preset_id="pixel-8-pro-android14", master_seed="0" * 64, stratum=0, proxy=proxy
        )
        try:
            info, score, failed = asyncio.run(run(config, spin, settle=22.0))
        except Exception as exc:
            print(f"spin={spin:6d} ERROR {exc!r}")
            continue
        print(
            f"spin={spin:6d} score={score} rate={info.get('rate')} "
            f"failed={failed}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
