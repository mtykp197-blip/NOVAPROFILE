"""Run a relay on a known port and keep it alive for a test."""

from __future__ import annotations

import sys
import time

sys.path.insert(0, r"C:\Users\ezycloudx-admin\Desktop\NOVAPROFILE\novaprofile\control_plane")

from novaprofile.launcher.proxy_relay import ProxyRelay  # noqa: E402

relay = ProxyRelay(
    {
        "type": "http",
        "ip": "s8.poolviettel.com",
        "port": int(sys.argv[1]),
        "user": sys.argv[2],
        "pass": sys.argv[3],
    }
)
print(relay.url, flush=True)
time.sleep(float(sys.argv[4]) if len(sys.argv) > 4 else 300.0)
