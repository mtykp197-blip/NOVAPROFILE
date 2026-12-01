#!/usr/bin/env python
"""Measure the BrowserScan authenticity score for one or more profiles.

Why this module exists
-----------------------

The internal harness (:mod:`novaprofile.probe.verify`) answers "does the
browser report what the profile says".  BrowserScan answers a different
question -- "does this browser look like the device it claims to be, to
somebody who wants to know" -- and it publishes a single number: the
*authenticity* score.

That number is the objective this work is measured against.  A profile
that reports every axis the profile declares can still score badly,
because the score also asks whether the *declared* device is plausible:
does the screen match the panel, does the GPU match the chipset, does
the time zone match the coordinates, does the font list match the
platform.

This module drives the real site, captures the score, and reports it
together with the individual checks the site performed, so that a bad
score can be traced to the axis that caused it.

Usage
-----

    python -m novaprofile.probe.browserscan --preset pixel-8-pro-android14
    python -m novaprofile.probe.browserscan --count 20 --headful
    python -m novaprofile.probe.browserscan --fleet 100 --json out.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from ..core.generator import ProfileGenerator
from ..schema.profile import ProfileConfig
from .e2e import DevToolsClient, find_browser

__all__ = [
    "BrowserScanResult",
    "BrowserScanRunner",
    "SCORE_THRESHOLD",
]

#: The score this project holds itself to.  Below it the profile is
#: considered to be telling a lie that a site can see.
SCORE_THRESHOLD: Final[float] = 91.0

BROWSERSCAN_URL: Final[str] = "https://www.browserscan.net/"

#: The page publishes the score as a bare percentage next to the words
#: "Browser fingerprint authenticity".  The number is read out of the
#: rendered text rather than out of an element id, because the site's
#: markup changes without notice and the words do not.
_SCORE_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(r"fingerprint authenticity[^0-9]{0,40}(\d{1,3}(?:\.\d+)?)\s*%", re.I),
    re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%[^0-9]{0,40}fingerprint authenticity", re.I),
    re.compile(r"authenticity[^0-9]{0,40}(\d{1,3}(?:\.\d+)?)\s*%", re.I),
)

#: The individual checks the site renders as a table of rows.  Each row
#: carries a label and a status word.  A row whose status is not one of
#: the good words is a check the site did not pass.
_CHECK_ROW: Final[re.Pattern[str]] = re.compile(
    r"<(tr|div)[^>]*>\s*(?:<[^>]+>\s*)*([^<>]{3,80}?)"
    r"(?:</[^>]+>\s*)*</[^>]+>\s*"
    r"(?:<[^>]+>\s*)*([^<>]{2,40}?)"
    r"(?:</[^>]+>\s*)*</",
    re.I,
)

_GOOD_STATUSES: Final[frozenset[str]] = frozenset(
    {
        "ok",
        "pass",
        "passed",
        "good",
        "success",
        "real",
        "genuine",
        "normal",
        "match",
        "consistent",
        "yes",
    }
)

#: A line that is nothing but the percentage the site took away.
#:
#: The site renders a deduction as three lines: the name of the check,
#: the percentage, and a sentence.  The percentage is the anchor.
_PENALTY_LINE: Final[re.Pattern[str]] = re.compile(r"^(-?\d{1,3}(?:\.\d+)?)\s*%$")


@dataclass
class BrowserScanResult:
    """What BrowserScan said about one profile."""

    profile_id: str
    preset_id: str = ""
    score: float | None = None
    passed: bool = False
    failed_checks: list[str] = field(default_factory=list)
    observed: dict[str, str] = field(default_factory=dict)
    error: str = ""

    def summary(self) -> str:
        """Return a one-line summary of the result."""

        if self.error:
            return f"{self.profile_id}: ERROR {self.error}"
        if self.score is None:
            return f"{self.profile_id}: no score"
        verdict = "PASS" if self.passed else "FAIL"
        detail = ""
        if self.failed_checks:
            detail = " | " + "; ".join(self.failed_checks[:8])
        return f"{self.profile_id}: {self.score:.1f}% {verdict}{detail}"


class BrowserScanRunner:
    """Launches profiles against BrowserScan and reads the score."""

    def __init__(
        self,
        *,
        browser_path: str | None = None,
        headless: bool = True,
        timeout: float = 60.0,
        settle: float = 6.0,
        browser_finder: Any = find_browser,
    ) -> None:
        self._browser_path = browser_path
        self._headless = headless
        self._timeout = timeout
        self._settle = settle
        self._browser_finder = browser_finder

    # -- public API --------------------------------------------------------

    def measure(self, config: ProfileConfig) -> BrowserScanResult:
        """Measure one profile and return the result."""

        return asyncio.run(self._measure(config))

    async def _measure(self, config: ProfileConfig) -> BrowserScanResult:
        result = BrowserScanResult(
            profile_id=config.identity.id,
            preset_id=config.seed_config.preset_id,
        )

        try:
            browser_path = self._browser_finder(self._browser_path)
        except Exception as exc:
            result.error = f"the browser could not be found: {exc}"
            return result

        launched: _Launched | None = None
        client: DevToolsClient | None = None
        session_id: str | None = None
        try:
            launched = await asyncio.to_thread(self._launch, browser_path, config)
            version = await asyncio.to_thread(
                self._fetch_json, f"http://127.0.0.1:{launched.port}/json/version"
            )
            ws_url = str(version.get("webSocketDebuggerUrl", ""))
            if not ws_url:
                raise RuntimeError("the browser did not report a websocket debugger URL")

            client = DevToolsClient(ws_url, timeout=self._timeout)
            await client.connect()

            target = await client.send("Target.createTarget", {"url": "about:blank"})
            target_id = target.get("targetId")
            if not isinstance(target_id, str):
                raise RuntimeError("Target.createTarget did not return a targetId")
            attached = await client.send(
                "Target.attachToTarget", {"targetId": target_id, "flatten": True}
            )
            raw_session = attached.get("sessionId")
            session_id = raw_session if isinstance(raw_session, str) else None

            await client.send("Page.enable", session_id=session_id)
            await client.send("Runtime.enable", session_id=session_id)

            await client.send(
                "Page.navigate", {"url": BROWSERSCAN_URL}, session_id=session_id
            )
            await asyncio.sleep(self._settle)

            score, failed, observed = await self._read_score(client, session_id)
            result.score = score
            result.failed_checks = failed
            result.observed = observed
            result.passed = score is not None and score >= SCORE_THRESHOLD
        except Exception as exc:
            result.error = f"{type(exc).__name__}: {exc}"
        finally:
            if client is not None:
                with contextlib_suppress():
                    await client.close()
            if launched is not None:
                await asyncio.to_thread(self._terminate, launched)
        return result

    # -- reading the page --------------------------------------------------

    async def _read_score(
        self,
        client: DevToolsClient,
        session_id: str | None,
    ) -> tuple[float | None, list[str], dict[str, str]]:
        """Return the score, the failed checks and the observed values."""

        try:
            text = await client.evaluate(
                "document.body ? document.body.innerText : ''", session_id=session_id
            )
        except Exception:
            text = ""
        if not isinstance(text, str):
            text = ""

        score = _parse_score(text)
        failed = _parse_failed_checks(text)
        observed = _parse_observed(text)
        return score, failed, observed

    # -- launching ---------------------------------------------------------

    def _launch(self, browser_path: str, config: ProfileConfig) -> _Launched:
        """Launch the browser the way the product does."""

        from ..launcher.launcher import BrowserLauncher

        launcher = BrowserLauncher(chrome_path=browser_path)
        launched = launcher.launch(config)
        port = launched.debug_port or _read_debug_port(
            launched.user_data_dir, timeout=30.0
        )
        return _Launched(
            process=launched.process,
            port=port,
            user_data_dir=launched.user_data_dir,
        )

    @staticmethod
    def _fetch_json(url: str) -> Any:
        import urllib.request

        with urllib.request.urlopen(url, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))

    @staticmethod
    def _terminate(launched: _Launched) -> None:
        """Stop the browser and everything it spawned."""

        import psutil

        directory = launched.user_data_dir
        try:
            for process in psutil.process_iter(["name"]):
                info = process.info()
                if info.get("name", "").lower() != "novaprofile.exe":
                    continue
                cmdline = process.cmdline()
                if any(str(directory) in part for part in cmdline):
                    process.kill()
        except Exception:
            pass
        shutil.rmtree(directory, ignore_errors=True)


@dataclass
class _Launched:
    process: subprocess.Popen[bytes] | None
    port: int
    user_data_dir: Path


class contextlib_suppress:
    """A tiny ``contextlib.suppress(Exception)`` without the import."""

    def __enter__(self) -> None:
        return None

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return exc_type is not None and issubclass(exc_type, Exception)


def _read_debug_port(user_data_dir: Path, timeout: float = 30.0) -> int:
    """Read the DevTools port the browser wrote into ``DevToolsActivePort``."""

    port_file = Path(user_data_dir) / "DevToolsActivePort"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if port_file.exists():
            try:
                content = port_file.read_text(encoding="utf-8").splitlines()
            except OSError:
                content = []
            for line in content:
                line = line.strip()
                if line.isdigit():
                    return int(line)
        time.sleep(0.1)
    raise TimeoutError("the browser did not report a DevTools port in time")


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------


def _parse_score(text: str) -> float | None:
    """Return the authenticity score the page published."""

    for pattern in _SCORE_PATTERNS:
        match = pattern.search(text)
        if match is None:
            continue
        try:
            value = float(match.group(1))
        except (TypeError, ValueError):
            continue
        if 0.0 <= value <= 100.0:
            return value
    return None


def _parse_failed_checks(text: str) -> list[str]:
    """Return the checks the site marked as anything but a pass.

    The site renders every deduction as a title, then the percentage
    that was taken away, then a sentence explaining it.  The title is
    therefore the line *before* a line that is nothing but a
    percentage, and the deduction is the pair of the two.

    The percentage is also the site's own account of the deduction, so
    the total of the deductions is the difference between a perfect
    score and the score that was published.  A parser that reads the
    title alone loses that, and with it the ability to say *which* axis
    cost the points.
    """

    failed: list[str] = []
    seen: set[str] = set()

    lines = [line.strip() for line in text.splitlines()]
    for index, line in enumerate(lines):
        if not line:
            continue
        match = _PENALTY_LINE.match(line)
        if match is None:
            continue
        # The title is the nearest non-empty line above the percentage.
        title = ""
        for back in range(index - 1, max(-1, index - 4), -1):
            candidate = lines[back]
            if not candidate:
                continue
            if _PENALTY_LINE.match(candidate):
                # The line above is another deduction's percentage; the
                # title is above that.
                continue
            title = candidate
            break
        if not title:
            continue
        # The score itself is written the same way -- a percentage on a
        # line of its own -- under the words "fingerprint authenticity".
        # It is not a deduction.
        if "authenticity" in title.lower():
            continue
        key = title.lower()
        if key in seen:
            continue
        seen.add(key)
        failed.append(f"{title} ({match.group(1)})")

    return failed


def _parse_observed(text: str) -> dict[str, str]:
    """Return the values the site observed, as ``label -> value``."""

    observed: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or len(stripped) > 200:
            continue
        parts = [part.strip() for part in re.split(r"\s{2,}|\t", stripped) if part.strip()]
        if len(parts) != 2:
            continue
        label, value = parts
        if not label or not value:
            continue
        if label.lower() in observed:
            continue
        observed[label.lower()] = value
    return observed


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------


def _proxy_of(text: str):
    """Build a proxy from ``host:port`` or ``host:port:user:password``.

    The measurement runs through a proxy in production, and the point of
    the measurement is that the *browser* goes through it -- not the
    script that drives the browser.  The proxy therefore has to be part
    of the profile, so that the launcher hands it to the browser.
    """

    from ..schema.network import Proxy

    parts = text.split(":")
    if len(parts) < 2:
        raise ValueError(f"the proxy {text!r} is not host:port[:user:password]")

    host = parts[0].strip()
    port = int(parts[1])
    username = parts[2] if len(parts) > 2 else ""
    password = parts[3] if len(parts) > 3 else ""

    return Proxy(
        enabled=True,
        protocol="http",
        host=host,
        port=port,
        username=username,
        password=password,
        auth_method="userpass" if username else "none",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="novaprofile.probe.browserscan",
        description="Measure the BrowserScan authenticity score of NOVA profiles.",
    )
    parser.add_argument("--preset", default="pixel-8-pro-android14", help="the preset to use")
    parser.add_argument("--count", type=int, default=1, help="how many profiles to measure")
    parser.add_argument("--fleet", type=int, default=0, help="measure a whole fleet instead")
    parser.add_argument("--browser", default=None, help="the browser executable")
    parser.add_argument("--headful", action="store_true", help="show the browser window")
    parser.add_argument("--json", default=None, help="write the results to this file")
    parser.add_argument("--settle", type=float, default=6.0, help="seconds to wait for the page")
    parser.add_argument(
        "--proxy",
        default=None,
        help=(
            "route the measurement through a proxy, written as "
            "host:port or host:port:user:password"
        ),
    )
    args = parser.parse_args(argv)

    generator = ProfileGenerator()

    proxy = _proxy_of(args.proxy) if args.proxy else None

    if args.fleet:
        from ..core.fleet import FleetBuilder

        builder = FleetBuilder()
        configs = builder.build_fleet(args.fleet)
    else:
        configs = []
        for index in range(args.count):
            config = generator.generate(
                preset_id=args.preset,
                master_seed=f"{index:064x}",
                stratum=index,
                proxy=proxy,
            )
            configs.append(config)

    runner = BrowserScanRunner(
        browser_path=args.browser,
        headless=not args.headful,
        settle=args.settle,
    )

    results: list[BrowserScanResult] = []
    for index, config in enumerate(configs):
        result = runner.measure(config)
        results.append(result)
        print(f"[{index + 1}/{len(configs)}] {result.summary()}", flush=True)

    passed = sum(1 for result in results if result.passed)
    scores = [result.score for result in results if result.score is not None]
    print()
    print(f"passed {passed}/{len(results)} (threshold {SCORE_THRESHOLD:.0f}%)")
    if scores:
        print(f"mean {sum(scores) / len(scores):.1f}%  min {min(scores):.1f}%  max {max(scores):.1f}%")

    if args.json:
        Path(args.json).write_text(
            json.dumps(
                [
                    {
                        "profile_id": result.profile_id,
                        "preset_id": result.preset_id,
                        "score": result.score,
                        "passed": result.passed,
                        "failed_checks": result.failed_checks,
                        "observed": result.observed,
                        "error": result.error,
                    }
                    for result in results
                ],
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        print(f"written to {args.json}")

    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
