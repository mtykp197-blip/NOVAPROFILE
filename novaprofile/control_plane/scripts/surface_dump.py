"""Read what the browser actually reports, next to what the profile says.

BrowserScan compares the values it can read from JavaScript with the
values the browser sends in the headers.  A profile that patches one and
not the other is caught by the comparison, so the two have to be looked
at side by side.

This script prints the observable surface of the running browser.
"""

from __future__ import annotations

import asyncio
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.probe.e2e import DevToolsClient  # noqa: E402

SURFACE = r"""
(() => {
  const out = {};
  const nav = navigator;
  out.userAgent = nav.userAgent;
  out.platform = nav.platform;
  out.vendor = nav.vendor;
  out.language = nav.language;
  out.languages = Array.from(nav.languages || []);
  out.hardwareConcurrency = nav.hardwareConcurrency;
  out.deviceMemory = nav.deviceMemory;
  out.maxTouchPoints = nav.maxTouchPoints;
  out.webdriver = nav.webdriver;
  out.doNotTrack = nav.doNotTrack;
  out.screen = {
    width: screen.width, height: screen.height,
    availWidth: screen.availWidth, availHeight: screen.availHeight,
    colorDepth: screen.colorDepth, pixelDepth: screen.pixelDepth,
    dpr: window.devicePixelRatio,
    innerWidth: innerWidth, innerHeight: innerHeight,
    outerWidth: outerWidth, outerHeight: outerHeight,
  };
  out.media = {
    'pointer:coarse': matchMedia('(pointer: coarse)').matches,
    'pointer:fine': matchMedia('(pointer: fine)').matches,
    'hover:hover': matchMedia('(hover: hover)').matches,
    'any-pointer:coarse': matchMedia('(any-pointer: coarse)').matches,
    'any-hover:hover': matchMedia('(any-hover: hover)').matches,
    'prefers-color-scheme:dark': matchMedia('(prefers-color-scheme: dark)').matches,
    'display-mode:standalone': matchMedia('(display-mode: standalone)').matches,
    'forced-colors:active': matchMedia('(forced-colors: active)').matches,
  };
  out.touch = 'ontouchstart' in window;
  out.touchEvent = typeof TouchEvent !== 'undefined';
  out.maxTouchPointsReal = nav.maxTouchPoints;
  out.uaData = nav.userAgentData ? {
    brands: nav.userAgentData.brands,
    mobile: nav.userAgentData.mobile,
    platform: nav.userAgentData.platform,
  } : null;
  out.timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  out.intlLocale = Intl.DateTimeFormat().resolvedOptions().locale;

  // Canvas
  try {
    const c = document.createElement('canvas');
    c.width = 200; c.height = 50;
    const ctx = c.getContext('2d');
    ctx.textBaseline = 'top';
    ctx.font = '14px Arial';
    ctx.fillStyle = '#f60'; ctx.fillRect(100, 0, 62, 20);
    ctx.fillStyle = '#069'; ctx.fillText('Cwm fjordbank glyphs vext quiz 😃', 2, 15);
    ctx.fillStyle = 'rgba(102,204,0,0.7)';
    ctx.fillText('Cwm fjordbank glyphs vext quiz 😃', 4, 17);
    out.canvas2d = c.toDataURL().length;
    out.canvas2dHash = c.toDataURL().slice(-64);
    // toBlob path
    out.canvas2dToBlob = typeof c.toBlob === 'function';
  } catch (e) { out.canvas2d = 'ERR ' + e.message; }

  // WebGL
  try {
    const gl = document.createElement('canvas').getContext('webgl');
    if (!gl) { out.webgl = 'null'; }
    else {
      const dbg = gl.getExtension('WEBGL_debug_renderer_info');
      out.webgl = {
        vendor: gl.getParameter(gl.VENDOR),
        renderer: gl.getParameter(gl.RENDERER),
        version: gl.getParameter(gl.VERSION),
        shading: gl.getParameter(gl.SHADING_LANGUAGE_VERSION),
        unmaskedVendor: dbg ? gl.getParameter(dbg.UNMASKED_VENDOR_WEBGL) : null,
        unmaskedRenderer: dbg ? gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) : null,
        params: gl.getParameter(gl.MAX_TEXTURE_SIZE),
        extensions: (gl.getSupportedExtensions() || []).length,
      };
    }
  } catch (e) { out.webgl = 'ERR ' + e.message; }

  // Audio
  try {
    const ctx2 = new (window.OfflineAudioContext || window.webkitOfflineAudioContext)(1, 44100, 44100);
    const osc = ctx2.createOscillator();
    osc.type = 'triangle';
    osc.frequency.value = 10000;
    const comp = ctx2.createDynamicsCompressor();
    osc.connect(comp); comp.connect(ctx2.destination);
    osc.start(0);
    ctx2.startRendering();
    ctx2.oncomplete = () => {};
    out.audio = 'created';
  } catch (e) { out.audio = 'ERR ' + e.message; }

  // WebRTC
  out.webrtc = {
    hasRTCPeerConnection: typeof RTCPeerConnection !== 'undefined',
    hasRTCIceCandidate: typeof RTCIceCandidate !== 'undefined',
  };

  // Fonts
  try {
    const fonts = ['Roboto','Noto Sans','Droid Sans','Arial','Times New Roman','sans-serif'];
    out.fonts = {};
    const c = document.createElement('canvas').getContext('2d');
    for (const f of fonts) {
      c.font = '72px "' + f + '"';
      out.fonts[f] = c.measureText('mmmwww').width;
    }
  } catch (e) { out.fonts = 'ERR ' + e.message; }

  // Feature detection that a patch often breaks
  out.featureDetect = {
    nativeToBlob: (() => {
      try {
        const c = document.createElement('canvas');
        return c.toBlob.toString().includes('[native code]');
      } catch (e) { return false; }
    })(),
    webglToString: (() => {
      try {
        const gl = document.createElement('canvas').getContext('webgl');
        return gl.getParameter.toString().includes('[native code]');
      } catch (e) { return false; }
    })(),
    toStringGetter: (() => {
      try {
        const d = Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype, 'toDataURL');
        return d ? String(d.get) : null;
      } catch (e) { return null; }
    })(),
    getParameterDesc: (() => {
      try {
        const proto = WebGLRenderingContext.prototype;
        const d = Object.getOwnPropertyDescriptor(proto, 'getParameter');
        return d && d.get ? d.get.toString().includes('[native code]') : null;
      } catch (e) { return null; }
    })(),
    audioBufferGetter: (() => {
      try {
        const d = Object.getOwnPropertyDescriptor(AudioBuffer.prototype, 'getChannelData');
        return d && d.get ? d.get.toString().includes('[native code]') : null;
      } catch (e) { return null; }
    })(),
    oscProto: (() => {
      try {
        const d = Object.getOwnPropertyDescriptor(OscillatorNode.prototype, 'frequency');
        return d && d.get ? d.get.toString().includes('[native code]') : null;
      } catch (e) { return null; }
    })(),
  };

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
        target = await client.send("Target.createTarget", {"url": "about:blank"})
        attached = await client.send(
            "Target.attachToTarget", {"targetId": target["targetId"], "flatten": True}
        )
        sid = attached.get("sessionId")
        await client.send("Page.enable", session_id=sid)
        await client.send("Runtime.enable", session_id=sid)
        await client.send("Page.navigate", {"url": "https://www.browserscan.net/"}, session_id=sid)
        await asyncio.sleep(8)
        raw = await client.evaluate(SURFACE, session_id=sid)
        print(raw if isinstance(raw, str) else json.dumps(raw, indent=1))

        # The headers the site receives.
        headers = await client.send(
            "Network.enable", session_id=sid
        )
        await client.send("Page.reload", session_id=sid)
        await asyncio.sleep(5)
    finally:
        await client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
