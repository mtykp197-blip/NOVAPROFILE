"""Find which launch flag breaks the proxied connection.

The core reaches the internet through a loopback relay when it is given
the right flags, and it fails with ``ERR_PROXY_CONNECTION_FAILED`` when
it is given the launcher's full set.  This script bisects the flag set:
it tries the working minimum, then adds the launcher's flags one by
one, and reports the first one that breaks the connection.

Usage::

    python scripts\proxy_flag_bisect.py <proxy-port> <user> <pass>
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.launcher.proxy_relay import ProxyRelay  # noqa: E402

CORE = Path(
    r"C:\Users\ezycloudx-admin\Desktop\NOVAPROFILE\core\build\cores\160.0.8177.0\NOVAPROFILE.exe"
)

#: The flags the launcher adds on top of the working minimum.
EXTRA_FLAGS = [
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-background-networking",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-background-timer-throttling",
    "--disable-popup-blocking",
    "--disable-sync",
    "--disable-translate",
    "--no-service-autorun",
    "--password-store=basic",
    "--use-mock-keychain",
    "--touch-events=enabled",
    "--touch-point-count=5",
    "--blink-settings=primaryPointerType=2,availablePointerTypes=2,primaryHoverType=1,availableHoverTypes=1",
    "--window-size=441,984",
    "--proxy-bypass-list=<-loopback>",
    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--disable-gpu",
    "--use-gl=angle",
    "--use-angle=swiftshader",
    "--disable-gpu-compositing",
    "--disable-webrtc-hw-decoding",
    "--disable-ipc-flooding-protection",
    "--disable-component-update",
    "--disable-domain-reliability",
    "--disable-client-side-phishing-detection",
    "--disable-webgpu",
    "--disable-quic",
]


def try_flags(flags: list[str], relay_url: str) -> tuple[bool, str]:
    """Return whether the browser reached the internet, and what it saw."""

    with tempfile.TemporaryDirectory(prefix="nova-bisect-") as directory:
        process = subprocess.run(
            [
                str(CORE),
                f"--user-data-dir={directory}",
                f"--proxy-server={relay_url}",
                *flags,
                "--headless=new",
                "--dump-dom",
                "https://api.ipify.org",
            ],
            capture_output=True,
            text=True,
            timeout=90,
        )
    out = process.stdout or ""
    err = process.stderr or ""
    if "ERR_PROXY_CONNECTION_FAILED" in out or "ERR_PROXY_CONNECTION_FAILED" in err:
        return False, "proxy connection failed"
    if "ERR_TUNNEL_CONNECTION_FAILED" in out or "ERR_TUNNEL_CONNECTION_FAILED" in err:
        return False, "tunnel connection failed"
    if "ERR_NAME_NOT_RESOLVED" in out or "ERR_NAME_NOT_RESOLVED" in err:
        return False, "name not resolved"
    for line in out.splitlines():
        if line.strip() and "<pre" in line:
            return True, line.strip()[:200]
    return False, (out.strip()[:160] or err.strip()[:160] or "no output")


def main() -> int:
    port, user, password = sys.argv[1], sys.argv[2], sys.argv[3]
    relay = ProxyRelay(
        {
            "type": "http",
            "ip": "s8.poolviettel.com",
            "port": int(port),
            "user": user,
            "pass": password,
        }
    )
    try:
        ok, detail = try_flags([], relay.url)
        print(f"minimum            : {'OK ' if ok else 'FAIL'} {detail}")

        for flag in EXTRA_FLAGS:
            ok, detail = try_flags([flag], relay.url)
            print(f"{flag[:52]:<52}: {'OK ' if ok else 'FAIL'} {detail}")
            if not ok:
                # Confirm it is this flag, by trying the set without it.
                others = [f for f in EXTRA_FLAGS if f != flag]
                ok2, detail2 = try_flags(others, relay.url)
                print(
                    f"  -> without it    : {'OK ' if ok2 else 'FAIL'} {detail2}"
                )
    finally:
        relay.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
