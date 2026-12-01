"""Measure the surfaces the site's hardware check reads.

The site's hardware check sends its readings to its own API, and the
API answers with a verdict.  The readings are what the verdict is
about, so this prints them: the WebGL values, the timing the check
also looks at, the canvas and the audio.

Usage::

    python scripts\\bs_hardware.py "<proxy>"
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

PROBE = """
(async () => {
  const out = {};

  // -- the WebGL readings -------------------------------------------------
  const canvas = document.createElement('canvas');
  const gl = canvas.getContext('webgl2') || canvas.getContext('webgl');
  if (gl) {
    const ext = gl.getExtension('WEBGL_debug_renderer_info');
    out.webgl = {
      version: gl.getParameter(gl.VERSION),
      shading: gl.getParameter(gl.SHADING_LANGUAGE_VERSION),
      vendor: gl.getParameter(gl.VENDOR),
      renderer: gl.getParameter(gl.RENDERER),
      unmaskedVendor: ext ? gl.getParameter(ext.UNMASKED_VENDOR_WEBGL) : null,
      unmaskedRenderer: ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : null,
      extensions: gl.getSupportedExtensions().length,
      maxTextureSize: gl.getParameter(gl.MAX_TEXTURE_SIZE),
    };
    // The timing the site also looks at.
    const start = performance.now();
    let count = 0;
    while (performance.now() - start < 5) {
      for (let i = 0; i < 10; i++) {
        gl.getParameter(ext.UNMASKED_RENDERER_WEBGL);
        count++;
      }
    }
    const elapsed = performance.now() - start;
    out.webgl.timingsPerSecond = Math.round(count / (elapsed / 1000));
    out.webgl.tooSlow = out.webgl.timingsPerSecond > 100;

    // The pixel reading the site compares.
    const pixels = new Uint8Array(4 * 16 * 16);
    gl.readPixels(0, 0, 16, 16, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
    out.webgl.readPixels = Array.from(pixels.slice(0, 32));
  }

  // -- the canvas ---------------------------------------------------------
  const c2 = document.createElement('canvas');
  c2.width = 300;
  c2.height = 60;
  const ctx = c2.getContext('2d');
  ctx.textBaseline = 'top';
  ctx.font = '14px Arial';
  ctx.fillStyle = '#f60';
  ctx.fillRect(10, 10, 80, 30);
  ctx.fillStyle = '#069';
  ctx.fillText('BrowserScan ✓', 2, 2);
  out.canvas = c2.toDataURL().slice(-120);
  out.canvasHash = c2.toDataURL().length;

  // -- the audio ----------------------------------------------------------
  try {
    const ac = new OfflineAudioContext(1, 5000, 44100);
    const osc = ac.createOscillator();
    osc.type = 'triangle';
    osc.frequency.value = 10000;
    const comp = ac.createDynamicsCompressor();
    osc.connect(comp);
    comp.connect(ac.destination);
    osc.start();
    const rendered = await ac.startRendering();
    const data = rendered.getChannelData(0);
    let sum = 0;
    for (let i = 4500; i < 5000; i++) sum += Math.abs(data[i]);
    out.audio = {
      sampleRate: ac.sampleRate,
      sum: sum,
      peak: Math.max.apply(null, Array.from(data.slice(4500, 5000)).map(Math.abs)),
    };
  } catch (e) {
    out.audio = { error: String(e) };
  }

  return out;
})()
"""


async def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None

    from novaprofile.core.generator import ProfileGenerator
    from novaprofile.launcher.launcher import BrowserLauncher
    from novaprofile.probe.e2e import DevToolsClient, find_browser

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

    client = DevToolsClient(ws_url, timeout=90)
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
        await asyncio.sleep(12)
        raw = await client.evaluate(PROBE, session_id=sid)
        print(json.dumps(raw, indent=2, ensure_ascii=False))
    finally:
        await client.close()
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
