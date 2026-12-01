"""Measure the WebGL parameter call rate the page sees.

BrowserScan reads ``UNMASKED_RENDERER_WEBGL`` in a tight loop and treats a
rate above 100 calls per second as a sign that the value is synthetic.
This script measures that rate in the profile's own browser so the number
that decides the rule is a number we can see.

Usage::

    python scripts\\bs_webgl_rate.py "<proxy>"
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.core.generator import ProfileGenerator  # noqa: E402
from novaprofile.probe.browserscan import _proxy_of  # noqa: E402
from novaprofile.probe.e2e import DevToolsClient, find_browser  # noqa: E402

MEASURE_JS = r"""
(() => {
  const canvas = document.createElement('canvas');
  const gl = canvas.getContext('webgl2') || canvas.getContext('webgl');
  if (!gl) return {error: 'no webgl'};
  const ext = gl.getExtension('WEBGL_debug_renderer_info');
  const out = {};
  out.unmaskedRenderer = ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : null;
  out.unmaskedVendor = ext ? gl.getParameter(ext.UNMASKED_VENDOR_WEBGL) : null;
  out.version = gl.getParameter(gl.VERSION);
  out.renderer = gl.getParameter(gl.RENDERER);
  out.vendor = gl.getParameter(gl.VENDOR);

  // The same loop BrowserScan runs.
  const start = performance.now();
  let calls = 0;
  while (performance.now() - start < 5) {
    if (ext) {
      gl.getParameter(ext.UNMASKED_RENDERER_WEBGL);
      gl.getParameter(ext.UNMASKED_RENDERER_WEBGL);
      gl.getParameter(ext.UNMASKED_RENDERER_WEBGL);
      gl.getParameter(ext.UNMASKED_RENDERER_WEBGL);
      gl.getParameter(ext.UNMASKED_RENDERER_WEBGL);
      gl.getParameter(ext.UNMASKED_RENDERER_WEBGL);
      gl.getParameter(ext.UNMASKED_RENDERER_WEBGL);
      gl.getParameter(ext.UNMASKED_RENDERER_WEBGL);
      gl.getParameter(ext.UNMASKED_RENDERER_WEBGL);
      gl.getParameter(ext.UNMASKED_RENDERER_WEBGL);
    }
    calls += 10;
  }
  const elapsed = performance.now() - start;
  out.rate = Math.round(calls / elapsed);
  out.calls = calls;
  out.elapsedMs = Math.round(elapsed);

  // A second rate, over the parameters a page reads while rendering.
  const start2 = performance.now();
  let calls2 = 0;
  while (performance.now() - start2 < 5) {
    gl.getParameter(gl.MAX_TEXTURE_SIZE);
    gl.getParameter(gl.MAX_RENDERBUFFER_SIZE);
    gl.getParameter(gl.MAX_VIEWPORT_DIMS);
    gl.getParameter(gl.MAX_VERTEX_ATTRIBS);
    gl.getParameter(gl.MAX_VARYING_VECTORS);
    calls2 += 5;
  }
  const elapsed2 = performance.now() - start2;
  out.paramRate = Math.round(calls2 / elapsed2);
  return out;
})()
"""


async def measure(config, settle: float) -> dict:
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
        await client.send(
            "Page.navigate", {"url": "https://www.browserscan.net/"}, session_id=sid
        )
        await asyncio.sleep(settle)
        raw = await client.evaluate(MEASURE_JS, session_id=sid)
        return raw if isinstance(raw, dict) else {"raw": str(raw)}
    finally:
        await client.close()
        import shutil

        shutil.rmtree(launched.user_data_dir, ignore_errors=True)


def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
    proxy = _proxy_of(proxy_text) if proxy_text else None

    config = ProfileGenerator().generate(
        preset_id="pixel-8-pro-android14", master_seed="0" * 64, stratum=0, proxy=proxy
    )
    print(json.dumps(asyncio.run(measure(config, settle=22.0)), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
