"""Find the flag set that stops the WebRTC STUN leak.

With an HTTP proxy in front, Chromium's ICE stack still talks to a
STUN server over TCP, and the answer carries the host's own public
address.  The page reads it and the host is exposed.

This script measures the ICE candidates the browser gathers, with and
without candidate flags, so that the flag that actually stops the leak
is chosen by evidence rather than by belief.
"""

from __future__ import annotations

import asyncio
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.launcher.proxy_relay import ProxyRelay  # noqa: E402
from novaprofile.probe.e2e import DevToolsClient, find_browser  # noqa: E402

CORE = Path(
    r"C:\Users\ezycloudx-admin\Desktop\NOVAPROFILE\core\build\cores\160.0.8177.0\NOVAPROFILE.exe"
)

COLLECT = r"""
(async () => {
  const out = { candidates: [], errors: [] };
  try {
    const pc = new RTCPeerConnection({iceServers: [
      {urls: 'stun:stun.l.google.com:19302'},
      {urls: 'stun:stun1.l.google.com:19302'},
    ]});
    pc.createDataChannel('t');
    pc.onicecandidate = (e) => {
      if (e.candidate) out.candidates.push(e.candidate.candidate);
      else out.done = true;
    };
    pc.onicegatheringstatechange = () => {
      if (pc.iceGatheringState === 'complete') out.done = true;
    };
    pc.createOffer().then(o => pc.setLocalDescription(o)).catch(e => out.errors.push(String(e)));
    await new Promise(r => setTimeout(r, 12000));
  } catch (e) { out.errors.push(String(e)); }
  return JSON.stringify(out);
})()
"""

FLAG_SETS: list[tuple[str, list[str]]] = [
    ("none", []),
    ("disable_non_proxied_udp", ["--force-webrtc-ip-handling-policy=disable_non_proxied_udp"]),
    ("default_public_interface_only", ["--force-webrtc-ip-handling-policy=default_public_interface_only"]),
    ("default", ["--force-webrtc-ip-handling-policy=default"]),
    ("disable_non_proxied_udp + webrtc-ip-handling", [
        "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
        "--webrtc-ip-handling-policy=disable_non_proxied_udp",
    ]),
    ("udp_only + no leak", [
        "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
        "--disable-features=WebRtcHideLocalIpsWithMdns",
    ]),
    ("disable + mdns off", [
        "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
        "--enable-features=WebRtcAllowInputVolumeAdjustment",
        "--disable-webrtc-hw-decoding",
        "--force-webrtc-ip-handling-policy=default_public_interface_only",
    ]),
    ("socks5 + udp only", [
        "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
        "--disable-features=WebRtcAllowIPLeak",
    ]),
]


async def measure(flags: list[str], relay_url: str) -> tuple[list[str], list[str]]:
    import tempfile

    with tempfile.TemporaryDirectory(prefix="nova-webrtc-") as directory:
        import subprocess

        process = subprocess.Popen(
            [
                str(CORE),
                f"--user-data-dir={directory}",
                f"--proxy-server={relay_url}",
                *flags,
                "--headless=new",
                "--remote-debugging-port=0",
                "--no-first-run",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            port_file = Path(directory) / "DevToolsActivePort"
            deadline = asyncio.get_event_loop().time() + 40
            port = 0
            while asyncio.get_event_loop().time() < deadline:
                if port_file.exists():
                    lines = port_file.read_text().splitlines()
                    if lines and lines[0].strip().isdigit():
                        port = int(lines[0].strip())
                        break
                await asyncio.sleep(0.2)
            if not port:
                return [], ["no devtools port"]

            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/json/version", timeout=20
            ) as r:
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
                await client.send("Runtime.enable", session_id=sid)
                raw = await client.evaluate(COLLECT, session_id=sid)
                data = json.loads(raw) if isinstance(raw, str) else raw
                return list(data.get("candidates", [])), list(data.get("errors", []))
            finally:
                await client.close()
        finally:
            process.terminate()
            try:
                process.wait(timeout=15)
            except Exception:
                process.kill()


async def main() -> int:
    # The proxy is given on the command line: ``host:port:user:pass``.
    # A credential that is written into a file expires, and an expired
    # credential in a file is a credential that fails for a reason that
    # has nothing to do with the code.
    parts = (sys.argv[1] if len(sys.argv) > 1 else "").split(":")
    if len(parts) != 4:
        print("usage: python scripts\\webrtc_flag_test.py <host:port:user:pass>")
        return 2
    host, port, user, password = parts
    relay = ProxyRelay(
        {
            "type": "http",
            "ip": host,
            "port": int(port),
            "user": user,
            "pass": password,
        }
    )
    try:
        for name, flags in FLAG_SETS:
            candidates, errors = await measure(flags, relay.url)
            public = [
                c for c in candidates if "1.53.94.110" not in c and "14.186" not in c
            ]
            leaked = [c for c in candidates if "14.186.20.142" in c]
            print(f"--- {name}")
            print(f"    candidates: {len(candidates)}  leaked_host_ip: {len(leaked)}")
            for c in candidates[:6]:
                print(f"      {c[:120]}")
            for e in errors[:3]:
                print(f"    error: {e[:150]}")
    finally:
        relay.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
