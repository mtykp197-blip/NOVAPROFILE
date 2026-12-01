"""Measure the canvas and the audio the way a fingerprinting site does.

The site reads the canvas twice and compares the two readings, and it
reads the audio and compares the value against the value a real device
would produce.  A surface that is rewritten *between* the two readings
is caught; a surface that is rewritten *consistently* is not.

This script repeats the readings and reports whether they agree.
"""

from __future__ import annotations

import asyncio
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.probe.e2e import DevToolsClient  # noqa: E402

CANVAS = r"""
(() => {
  function draw() {
    const c = document.createElement('canvas');
    c.width = 280; c.height = 60;
    const ctx = c.getContext('2d');
    ctx.textBaseline = 'top';
    ctx.font = '14px Arial';
    ctx.fillStyle = '#f60';
    ctx.fillRect(125, 1, 62, 20);
    ctx.fillStyle = '#069';
    ctx.fillText('Cwm fjordbank glyphs vext quiz \u{1F603}', 2, 15);
    ctx.fillStyle = 'rgba(102,204,0,0.7)';
    ctx.fillText('Cwm fjordbank glyphs vext quiz \u{1F603}', 4, 17);
    return c;
  }
  const out = { dataUrls: [], toBlobs: [], imageDatas: [] };
  for (let i = 0; i < 5; i++) {
    const c = draw();
    out.dataUrls.push(c.toDataURL());
    const d = c.getContext('2d').getImageData(0, 0, 10, 10).data;
    out.imageDatas.push(Array.from(d).join(','));
  }
  const c = draw();
  c.toBlob((blob) => { out.blobSize = blob ? blob.size : null; out.blobType = blob ? blob.type : null; });
  out.uniqueDataUrls = new Set(out.dataUrls).size;
  out.uniqueImageDatas = new Set(out.imageDatas).size;
  out.dataUrlLengths = out.dataUrls.map(s => s.length);
  out.dataUrlSample = out.dataUrls[0].slice(0, 120);
  return JSON.stringify(out, null, 1);
})()
"""

AUDIO = r"""
(async () => {
  const out = {};
  try {
    const ctx = new OfflineAudioContext(1, 44100, 44100);
    const osc = ctx.createOscillator();
    osc.type = 'triangle';
    osc.frequency.value = 10000;
    const comp = ctx.createDynamicsCompressor();
    osc.connect(comp);
    comp.connect(ctx.destination);
    osc.start(0);
    const buffer = await ctx.startRendering();
    const data = buffer.getChannelData(0);
    let sum = 0;
    for (let i = 4500; i < 5000; i++) sum += Math.abs(data[i]);
    out.sum = sum;
    out.sampleRate = ctx.sampleRate;
    out.length = data.length;
    // A second rendering with the same parameters: a surface that is
    // rewritten consistently gives the same answer twice.
    const ctx2 = new OfflineAudioContext(1, 44100, 44100);
    const osc2 = ctx2.createOscillator();
    osc2.type = 'triangle';
    osc2.frequency.value = 10000;
    const comp2 = ctx2.createDynamicsCompressor();
    osc2.connect(comp2); comp2.connect(ctx2.destination);
    osc2.start(0);
    const buffer2 = await ctx2.startRendering();
    const data2 = buffer2.getChannelData(0);
    let sum2 = 0;
    for (let i = 4500; i < 5000; i++) sum2 += Math.abs(data2[i]);
    out.sum2 = sum2;
    out.stable = sum === sum2;
    out.baseLatency = ctx.baseLatency;
    out.outputLatency = ctx.outputLatency;
  } catch (e) {
    out.error = String(e);
  }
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
        print("=== CANVAS ===")
        raw = await client.evaluate(CANVAS, session_id=sid)
        print(raw if isinstance(raw, str) else json.dumps(raw, indent=1))
        print("=== AUDIO ===")
        raw = await client.evaluate(AUDIO, session_id=sid)
        print(raw if isinstance(raw, str) else json.dumps(raw, indent=1))
    finally:
        await client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
