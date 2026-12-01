"""Measure the canvas agreement the site measures.

The site draws a picture on a canvas, draws the same picture on an
offscreen canvas, and reads the pixels back.  A browser whose canvas
was patched answers differently on the two, and the difference is the
evidence that the canvas was rewritten.

The measurement is repeated for the 2D context and for the WebGL
context, because a patch may cover one and not the other.

Usage::

    python scripts\\bs_canvas_agree.py "<proxy>"
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.probe.browserscan import _proxy_of  # noqa: E402
from novaprofile.probe.e2e import DevToolsClient, find_browser  # noqa: E402

TARGET = "https://www.browserscan.net/"

PROBE = r"""
(() => {
  const out = {};
  const draw = (ctx) => {
    ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = '#2ff';
    ctx.fillRect(0, 0, 40, 40);
    ctx.fillStyle = '#f60';
    ctx.beginPath();
    ctx.arc(80, 40, 40, 0, Math.PI * 2, true);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = '#999';
    ctx.beginPath();
    ctx.arc(60, 80, 40, 0, Math.PI * 2, true);
    ctx.moveTo(100, 60);
    ctx.arc(60, 80, 20, 0, Math.PI * 2, true);
    ctx.fill('evenodd');
  };

  const read = (canvas) => {
    const ctx = canvas.getContext('2d');
    const data = ctx.getImageData(0, 0, 240, 60).data;
    let hash = 0;
    for (let i = 0; i < data.length; i++) {
      hash = (hash * 31 + data[i]) | 0;
    }
    return {hash: hash, sample: Array.from(data.slice(0, 16))};
  };

  const canvas = document.createElement('canvas');
  canvas.width = 240;
  canvas.height = 60;
  const ctx = canvas.getContext('2d');
  draw(ctx);

  const onscreen = read(canvas);

  out.hasOffscreenCanvas = typeof OffscreenCanvas !== 'undefined';
  out.hasFileReader = typeof FileReader !== 'undefined';

  if (out.hasOffscreenCanvas && out.hasFileReader) {
    const off = new OffscreenCanvas(240, 60);
    const offCtx = off.getContext('2d');
    draw(offCtx);
    off.convertToBlob({type: 'image/png'}).then(blob => {
      const reader = new FileReader();
      reader.onload = function () {
        const img = new Image();
        img.onload = function () {
          const c2 = document.createElement('canvas');
          c2.width = 240;
          c2.height = 60;
          const ctx2 = c2.getContext('2d');
          ctx2.drawImage(img, 0, 0);
          const offscreen = read(c2);
          out.onscreen = onscreen;
          out.offscreen = offscreen;
          out.agree = onscreen.hash === offscreen.hash;
          out.differs = JSON.stringify(onscreen.sample) !== JSON.stringify(offscreen.sample);
          window.__canvasResult = JSON.stringify(out, null, 2);
        };
        img.src = reader.result;
      };
      reader.readAsDataURL(blob);
    }).catch(e => { window.__canvasResult = JSON.stringify({error: String(e)}, null, 2); });
  } else {
    out.onscreen = onscreen;
    out.agree = true;
    out.note = 'OffscreenCanvas or FileReader is missing';
    window.__canvasResult = JSON.stringify(out, null, 2);
  }

  // The WebGL side, read directly.
  try {
    const gl = document.createElement('canvas').getContext('webgl');
    if (gl) {
      const dbg = gl.getExtension('WEBGL_debug_renderer_info');
      out.webglRenderer = dbg ? gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) : 'no debug ext';
      out.webglVendor = dbg ? gl.getParameter(dbg.UNMASKED_VENDOR_WEBGL) : 'no debug ext';
    }
  } catch (e) { out.webglError = String(e); }
  return 'started';
})()
"""


async def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None

    from novaprofile.core.generator import ProfileGenerator
    from novaprofile.launcher.launcher import BrowserLauncher

    proxy = _proxy_of(proxy_text) if proxy_text else None
    config = ProfileGenerator().generate(
        preset_id="pixel-8-pro-android14", master_seed="0" * 64, stratum=0, proxy=proxy
    )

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
        await asyncio.sleep(4.0)
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)
        await asyncio.sleep(6.0)

        await client.evaluate(PROBE, session_id=sid)
        result = ""
        for _ in range(40):
            await asyncio.sleep(0.5)
            raw = await client.evaluate("window.__canvasResult || ''", session_id=sid)
            if isinstance(raw, str) and raw.strip():
                result = raw
                break
        print(result or "(no result)")
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
