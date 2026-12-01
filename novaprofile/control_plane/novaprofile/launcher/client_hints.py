"""The client hints, as the protocol wants them.

A browser describes itself twice: once in the user agent and once in
the client hints.  The two are the same description, and a site that
reads both and finds that they disagree knows that the browser was
assembled rather than installed.

The native core serves the client hints from the profile's own
configuration.  But the *network stack* sends its own, and the network
stack is the one the protocol drives: an override that carries only a
user agent leaves the headers at the host's values -- a Windows
platform, a desktop's mobile flag -- while the page reads the
profile's Android from the user agent.  The two halves then disagree,
and the disagreement is what a site looks for when it asks whether the
operating systems agree.

This module turns the profile's client hints into the shape the
protocol expects.

The shape
---------

``Emulation.setUserAgentOverride`` takes a ``userAgentMetadata``::

    {
      "brands": [{"brand": "Chromium", "version": "160"}],
      "fullVersionList": [{"brand": "Chromium", "version": "160.0.8177.0"}],
      "fullVersion": "160.0.8177.0",
      "platform": "Android",
      "platformVersion": "16.0.0",
      "architecture": "arm",
      "model": "GC3VE",
      "mobile": true,
      "bitness": "64",
      "wow64": false,
    }

Two details are worth stating, because a browser that gets them wrong
is caught immediately.

*Brand version.*  The low-entropy ``brands`` carry the *major* version
only -- ``"160"``, not ``"160.0.8177.0"``.  The high-entropy list
carries the full version.  A brand list that carried the full version
in both places is a brand list no browser sends.

*Platform version.*  ``platformVersion`` is the version of the
operating system, and it is the *full* version of it: ``"16.0.0"``,
not ``"16"``.  A profile that names ``16`` describes an Android whose
patch level is unknown, and a site that compares the platform version
against the user agent -- which says ``Android 16`` -- finds one that
is not a version at all.
"""

from __future__ import annotations

from typing import Any

#: The version a client hint reports when the profile names only a
#: major version.
#:
#: The client hints describe a *build*, and a build has a patch level.
#: A profile that names ``16`` is taken to mean the whole family of
#: builds of that release, and the family is reported as ``16.0.0``.
DEFAULT_PLATFORM_VERSION = "16.0.0"


def _brand_list(brands: Any) -> list[dict[str, str]]:
    """The brands as the protocol wants them.

    The protocol wants a list of ``{"brand": ..., "version": ...}``
    dictionaries, and it wants the *major* version in the low-entropy
    list.
    """

    result: list[dict[str, str]] = []
    for entry in brands or ():
        if isinstance(entry, dict):
            brand = str(entry.get("brand", "")).strip()
            version = str(entry.get("version", "")).strip()
        else:
            brand = str(getattr(entry, "brand", "")).strip()
            version = str(getattr(entry, "version", "")).strip()
        if not brand or not version:
            continue
        result.append({"brand": brand, "version": version})
    return result


def _full_version_list(brands: Any, fallback: Any) -> list[dict[str, str]]:
    """The full version list, as the protocol wants it."""

    result: list[dict[str, str]] = []
    for entry in brands or ():
        if isinstance(entry, dict):
            brand = str(entry.get("brand", "")).strip()
            version = str(entry.get("version", "")).strip()
        else:
            brand = str(getattr(entry, "brand", "")).strip()
            version = str(getattr(entry, "version", "")).strip()
        if not brand or not version:
            continue
        result.append({"brand": brand, "version": version})
    if result:
        return result

    # A profile that names only the low-entropy brands still has to
    # answer the high-entropy question, and the answer is the same
    # brands with the browser's own version filled in.
    full = str(fallback or "").strip()
    if not full:
        return result
    return [
        {"brand": entry["brand"], "version": full}
        for entry in _brand_list(brands)
    ]


def build_user_agent_metadata(
    user_agent_data: Any,
    *,
    browser_version: str = "",
) -> dict[str, Any]:
    """The client hints of the profile, in the protocol's shape.

    ``user_agent_data`` is the profile's ``user_agent_data`` section.
    The function tolerates its absence: a profile that names no client
    hints produces an empty metadata, and the caller then sends no
    metadata at all -- which leaves the host's hints in place, and is
    the best that can be done for a profile that does not describe a
    browser.
    """

    if user_agent_data is None:
        return {}

    def field(name: str, default: Any = "") -> Any:
        if isinstance(user_agent_data, dict):
            return user_agent_data.get(name, default)
        return getattr(user_agent_data, name, default)

    brands = _brand_list(field("brands", []))
    full_version_list = _full_version_list(field("full_version_list", []), browser_version)
    if not brands:
        return {}

    full_version = str(field("ua_full_version", "") or browser_version or "").strip()

    platform = str(field("platform", "") or "").strip()
    platform_version = str(field("platform_version", "") or "").strip()
    if platform_version and "." not in platform_version:
        # A platform version that is only a major version is not a
        # version.  The client hints carry the build of the operating
        # system, so the patch level is filled in.
        #
        # The profile normally carries the full version already, so
        # this is the path of a profile that was built elsewhere.  It
        # has to land on the same string the page reads, or the two
        # halves of the description disagree.
        platform_version = f"{platform_version}.0.0"

    metadata: dict[str, Any] = {
        "brands": brands,
        "mobile": bool(field("mobile", True)),
        "platform": platform,
    }
    if full_version_list:
        metadata["fullVersionList"] = full_version_list
    if full_version:
        metadata["fullVersion"] = full_version
    if platform_version:
        metadata["platformVersion"] = platform_version
    architecture = str(field("architecture", "") or "").strip()
    if architecture:
        metadata["architecture"] = architecture
    model = str(field("model", "") or "").strip()
    if model:
        metadata["model"] = model
    bitness = str(field("bitness", "") or "").strip()
    if bitness:
        metadata["bitness"] = bitness
    metadata["wow64"] = bool(field("wow64", False))
    return metadata


def build_sec_ch_ua(brands: list[dict[str, str]]) -> str:
    """The ``Sec-CH-UA`` header value the brands describe.

    The header carries the *major* version of each brand, in the order
    the browser sends them: the greedy brand first, then the real ones.
    """

    parts = [f'"{entry["brand"]}";v="{entry["version"]}"' for entry in brands]
    return ", ".join(parts)


def build_client_hint_headers(metadata: dict[str, Any]) -> dict[str, str]:
    """The client hints of the profile, as the headers that carry them.

    Chromium sends the high-entropy hints -- the platform version, the
    architecture, the bitness, the model, the full version list -- only
    after the server has asked for them in its ``Accept-CH`` answer.

    That is a privacy mechanism: the server asks, and the browser says
    whether it may.  For a profile it is a problem, because the
    profile's description of the machine has to be the *same* description
    in every place it appears.

    A request that carries the user agent -- "Android 16" -- and a client
    hints header that says only "Android" describes two different
    machines to a site that reads both.  The site reads the user agent
    as a handset on a particular release of Android, and the hints as a
    handset whose release nobody said, and the two readings do not
    agree -- and the site that reads them together concludes that the
    browser is not what it says it is.

    The server asks for the hints when it wants them, and does not when
    it does not, so the same profile sends a *different* set of hints
    from one request to the next.  That is the worst kind of
    inconsistency: it is invisible in a single sample and visible in a
    series of them.

    The headers are therefore written on every request.  The privacy
    mechanism is a rule about what a *browser* may reveal about the
    machine it runs on; a profile has no machine to reveal, and its
    description of the device is the whole of what it is.

    The values are the ones the page reads, taken from the metadata the
    profile's own override carries, so the two halves of the description
    cannot disagree.
    """

    if not metadata:
        return {}

    headers: dict[str, str] = {}

    brands = metadata.get("brands") or []
    if brands:
        headers["Sec-CH-UA"] = build_sec_ch_ua(brands)

    mobile = metadata.get("mobile")
    if mobile is not None:
        headers["Sec-CH-UA-Mobile"] = "?1" if mobile else "?0"

    platform = str(metadata.get("platform") or "").strip()
    if platform:
        headers["Sec-CH-UA-Platform"] = f'"{platform}"'

    # The high-entropy hints.
    platform_version = str(metadata.get("platformVersion") or "").strip()
    if platform_version:
        headers["Sec-CH-UA-Platform-Version"] = platform_version
    architecture = str(metadata.get("architecture") or "").strip()
    if architecture:
        headers["Sec-CH-UA-Arch"] = architecture
    bitness = str(metadata.get("bitness") or "").strip()
    if bitness:
        headers["Sec-CH-UA-Bitness"] = bitness
    model = str(metadata.get("model") or "").strip()
    if model:
        headers["Sec-CH-UA-Model"] = model
    full_version = str(metadata.get("fullVersion") or "").strip()
    if full_version:
        headers["Sec-CH-UA-Full-Version"] = full_version

    full_version_list = metadata.get("fullVersionList") or []
    if full_version_list:
        headers["Sec-CH-UA-Full-Version-List"] = build_sec_ch_ua(full_version_list)

    return headers


__all__ = [
    "DEFAULT_PLATFORM_VERSION",
    "build_client_hint_headers",
    "build_sec_ch_ua",
    "build_user_agent_metadata",
]
