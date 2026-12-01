"""Read which surfaces the native core claims.

The core publishes the list of the surfaces it patches, so that the
JavaScript layer stands down on them.  A page, on the other hand, can
see which surfaces *look* patched -- that is what BrowserScan's
"tampering" checks are about.

This script prints the claim and then the evidence, side by side.
"""

from __future__ import annotations

import asyncio
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.probe.e2e import DevToolsClient  # noqa: E402

READ = r"""
(() => {
  const out = {};
  const ns = (typeof __NOVA_NATIVE_SURFACES__ !== 'undefined')
      ? __NOVA_NATIVE_SURFACES__
      : window.__NOVA_NATIVE_SURFACES__;
  out.nativeSurfaces = ns === undefined ? 'undefined' : ns;
  out.profilePresent = typeof window.__NOVA_PROFILE__ !== 'undefined';

  // A page that wants to know whether a surface was patched looks at the
  // descriptor of the accessor: a patched one is a plain function, an
  // unpatched one is a getter whose source is native code.
  function desc(obj, name) {
    try {
      const d = Object.getOwnPropertyDescriptor(obj, name);
      if (!d) return 'absent';
      if (d.get) return 'getter:' + String(d.get).slice(0, 60);
      if (d.value) return 'value:' + String(d.value).slice(0, 60);
      return 'other';
    } catch (e) { return 'err:' + e.message; }
  }

  out.descriptors = {
    'HTMLCanvasElement.toDataURL': desc(HTMLCanvasElement.prototype, 'toDataURL'),
    'HTMLCanvasElement.toBlob': desc(HTMLCanvasElement.prototype, 'toBlob'),
    'HTMLCanvasElement.getContext': desc(HTMLCanvasElement.prototype, 'getContext'),
    'CanvasRenderingContext2D.getImageData': desc(CanvasRenderingContext2D.prototype, 'getImageData'),
    'CanvasRenderingContext2D.fillText': desc(CanvasRenderingContext2D.prototype, 'fillText'),
    'OffscreenCanvas.convertToBlob': typeof OffscreenCanvas !== 'undefined'
      ? desc(OffscreenCanvas.prototype, 'convertToBlob') : 'n/a',
    'WebGLRenderingContext.getParameter': desc(WebGLRenderingContext.prototype, 'getParameter'),
    'WebGLRenderingContext.readPixels': desc(WebGLRenderingContext.prototype, 'readPixels'),
    'AudioBuffer.getChannelData': desc(AudioBuffer.prototype, 'getChannelData'),
    'OscillatorNode.frequency': desc(OscillatorNode.prototype, 'frequency'),
    'OfflineAudioContext.startRendering': desc(OfflineAudioContext.prototype, 'startRendering'),
    'Navigator.plugins': desc(Navigator.prototype, 'plugins'),
    'Navigator.languages': desc(Navigator.prototype, 'languages'),
    'Navigator.hardwareConcurrency': desc(Navigator.prototype, 'hardwareConcurrency'),
    'Screen.width': desc(Screen.prototype, 'width'),
    'Intl.DateTimeFormat': desc(Intl, 'DateTimeFormat'),
    'Function.prototype.toString': desc(Function.prototype, 'toString'),
  };

  // The classic tamper probe: build a function, read its source, and
  // see whether it still looks native.
  try {
    const c = document.createElement('canvas');
    const ctx = c.getContext('2d');
    out.ctxGetImageDataNative = /native code/.test(
      String(Object.getOwnPropertyDescriptor(CanvasRenderingContext2D.prototype, 'getImageData').get)
    );
  } catch (e) { out.ctxGetImageDataNative = 'err'; }

  try {
    const gl = document.createElement('canvas').getContext('webgl');
    out.glGetParameterNative = /native code/.test(
      String(Object.getOwnPropertyDescriptor(WebGLRenderingContext.prototype, 'getParameter').get)
    );
  } catch (e) { out.glGetParameterNative = 'err'; }

  try {
    out.audioGetChannelDataNative = /native code/.test(
      String(Object.getOwnPropertyDescriptor(AudioBuffer.prototype, 'getChannelData').get)
    );
  } catch (e) { out.audioGetChannelDataNative = 'err'; }

  return JSON.stringify(out, null, 1);
})()
"""


async def main() -> int:
    from novaprofile.core.generator import ProfileGenerator
    from novaprofile.launcher.launcher import BrowserLauncher
    from novaprofile.probe.browserscan import _proxy_of
    from novaprofile.probe.e2e import find_browser

    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None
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
        target = await client.send("Target.createTarget", {"url": "https://example.org/"})
        attached = await client.send(
            "Target.attachToTarget", {"targetId": target["targetId"], "flatten": True}
        )
        sid = attached.get("sessionId")
        await client.send("Runtime.enable", session_id=sid)
        await asyncio.sleep(4)
        raw = await client.evaluate(READ, session_id=sid)
        print(raw if isinstance(raw, str) else json.dumps(raw, indent=1))
    finally:
        await client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
