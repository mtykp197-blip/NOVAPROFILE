"""Make a profile's declared version agree with the core that serves it.

A profile declares a browser version.  The version is not a decoration:
it is the number in the user agent, the number in the brand list, the
build number in the full version list and the fingerprint the TLS
handshake offers.  A site that reads two of those and compares them
learns that the profile was assembled.

The version the profile declares and the version of the core that
actually runs have to be the same version.  When a machine has one
core and a hundred profiles, the profiles cannot each have the
version they asked for -- only one core exists -- and the mismatch is
resolved in one direction only: the profile follows the core.  The
other direction -- the core following the profile -- would mean
building a hundred cores.

What is adjusted
-----------------

* the user agent, whose version token is the major;
* the brand list and the full version list, which carry the major and
  the build;
* the high-entropy ``uaFullVersion`` hint;
* the declared ``browser_version`` itself, so that every part of the
  product that reads it sees the same version;
* the ``Sec-CH-UA`` and ``Sec-CH-UA-Full-Version-List`` headers, which
  are rendered from the same lists.

What is *not* adjusted
-----------------------

The build number of the profile.  The build is drawn from the seed,
and it is what separates two handsets that run the same major.  The
core's own build number is the one the handshake is made of, so the
profile's build has to belong to the range of the major it claims --
which is checked, not replaced, because a build number from another
branch is an impossibility rather than a mismatch.

The result
----------

The function returns a new profile.  The profile it was given is not
modified: the caller may have a use for the declared version, and a
profile that was changed under it would no longer be the profile the
seed produced.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

__all__ = [
    "VersionAlignment",
    "align_version_to_core",
    "replace_ua_version",
]


#: The version token of a Chromium user agent.
#:
#: The token is the major and three zeroes -- Chromium froze the
#: minor number at zero when it reduced the user agent -- and it is
#: followed by a space and the next token of the string.
_UA_VERSION = re.compile(r"(Chrome/)\d+\.(\d+\.)?(\d+\.)?(\d+)?")


@dataclass(frozen=True)
class VersionAlignment:
    """What the alignment changed."""

    #: The major the profile declared before.
    previous_major: int

    #: The major the profile declares now.
    major: int

    #: The full version the profile declares now.
    full_version: str

    #: Whether anything was changed at all.
    changed: bool


def replace_ua_version(user_agent: str, major: int) -> str:
    """Return the user agent with its version token set to ``major``.

    Chromium's user agent carries the major and nothing else: the
    minor, the build and the patch are all zero, because a user agent
    that carried the build would tell a site exactly which build a
    device runs.  The token is therefore replaced as a whole and not
    patched field by field.
    """

    if not user_agent:
        return user_agent

    replaced, count = _UA_VERSION.subn(rf"\g<1>{major}.0.0.0", user_agent, count=1)
    if count:
        return replaced
    return user_agent


def _brands_with_major(brands: Any, major: int) -> list[Any]:
    """Return the brand list with every version set to ``major``.

    The brand list is a list of pairs, and the version of a pair is
    the *major* for the brand list and the *full version* for the full
    version list.  A GREASE brand carries a number of its own that
    Chromium randomises per browser, and it is left alone: it is not a
    version of the browser and changing it would make the profile
    look less like a browser, not more.
    """

    updated: list[Any] = []
    for brand in brands or []:
        name = getattr(brand, "brand", "")
        version = str(getattr(brand, "version", ""))
        if name.startswith("Not)") or name.startswith("Not A"):
            updated.append(brand)
            continue
        try:
            copy = brand.model_copy(update={"version": str(major)})
        except AttributeError:  # pragma: no cover - non-pydantic stand-ins
            copy = brand
        updated.append(copy)
    return updated


def _full_versions_with(uad: Any, full_version: str) -> list[Any]:
    """Return a full version list that belongs to ``full_version``.

    The list has one entry per brand, and the version of an entry is
    the full version of the browser for the real brands.  The greased
    brand keeps the number Chromium randomised for it -- that number
    is not the browser's version, and giving it the browser's version
    would make the greased brand look like a real one.
    """

    from ..schema.identity import BrandVersion

    greased = "55"
    for brand in getattr(uad, "brands", []) or []:
        name = str(getattr(brand, "brand", ""))
        if name.startswith("Not)"):
            greased = str(getattr(brand, "version", "55"))
            break

    return [
        BrandVersion(brand="Not)A;Brand", version=f"{greased}.0.0.0"),
        BrandVersion(brand="Chromium", version=full_version),
        BrandVersion(brand="Google Chrome", version=full_version),
    ]


def align_version_to_core(
    config: Any,
    *,
    core_major: int,
    core_full_version: str = "",
) -> tuple[Any, VersionAlignment]:
    """Return ``config`` with its version set to the core's version.

    Parameters
    ----------
    config:
        The profile to align.  It is not modified.
    core_major:
        The major version of the core that will serve the profile.
    core_full_version:
        The full version of that core, when it is known.  When it is
        not, the build is drawn from the range the major spans.

    Returns
    -------
    The aligned profile and a description of what changed.
    """

    version = getattr(config, "browser_version", None)
    declared_major = int(getattr(version, "major", 0) or 0)
    previous_full = str(getattr(version, "full_version", "") or "")

    if declared_major == core_major and previous_full:
        return config, VersionAlignment(
            previous_major=declared_major,
            major=core_major,
            full_version=previous_full,
            changed=False,
        )

    full_version = core_full_version or _full_version_for(core_major, previous_full)

    try:
        uad = _user_agent_data_model(
            config.user_agent_data, core_major, full_version
        )
        updated = config.model_copy(
            update={
                "browser_version": _version_model(version, core_major, full_version),
                "navigator": _navigator_model(config.navigator, core_major),
                "user_agent_data": uad,
                "http_headers": _headers_model(config.http_headers, uad),
            }
        )
    except AttributeError:  # pragma: no cover - non-pydantic stand-ins
        return config, VersionAlignment(
            previous_major=declared_major,
            major=core_major,
            full_version=full_version,
            changed=False,
        )

    return updated, VersionAlignment(
        previous_major=declared_major,
        major=core_major,
        full_version=full_version,
        changed=True,
    )


def _full_version_for(major: int, previous_full: str) -> str:
    """Return a full version that belongs to ``major``.

    The build number of the profile is kept when it belongs to the
    major: the build is what separates two handsets that run the same
    major, and replacing it with the build of the core would put every
    profile of the fleet on the same build.  A build from another
    branch is an impossibility rather than a mismatch, so it is
    replaced by one the major actually spans.
    """

    from .versions import build_range_for

    parts = previous_full.split(".")
    build = None
    patch = 0
    if len(parts) >= 4 and parts[1].isdigit() and parts[2].isdigit():
        build = int(parts[2])
        patch = int(parts[3]) if parts[3].isdigit() else 0

    low, high = build_range_for(major)
    if build is None or not (low <= build <= high):
        build = low

    return f"{major}.0.{build}.{patch}"


def _version_model(version: Any, major: int, full_version: str) -> Any:
    """Return the declared version with the core's major and build."""

    return version.model_copy(
        update={
            "major": major,
            "full_version": full_version,
            "build_revision": full_version,
        }
    )


def _navigator_model(navigator: Any, major: int) -> Any:
    """Return the navigator with the user agent on the core's version."""

    user_agent = replace_ua_version(str(getattr(navigator, "user_agent", "")), major)
    app_version = str(getattr(navigator, "app_version", ""))
    if app_version:
        app_version = replace_ua_version(app_version, major)
    return navigator.model_copy(
        update={"user_agent": user_agent, "app_version": app_version}
    )


def _user_agent_data_model(uad: Any, major: int, full_version: str) -> Any:
    """Return the user agent data with the core's version."""

    brands = _brands_with_major(getattr(uad, "brands", []), major)
    full_list = _full_versions_with(uad, full_version)
    return uad.model_copy(
        update={
            "brands": brands,
            "full_version_list": full_list,
            "ua_full_version": full_version,
        }
    )


def _headers_model(headers: Any, uad: Any) -> Any:
    """Return the headers with the client hints on the core's version.

    The hints are rendered from the brand list, so the headers have to
    be rendered again from the new list -- a header that still names
    the old version is the contradiction the alignment exists to
    remove.
    """

    sec_ch_ua = ", ".join(f'"{b.brand}";v="{b.version}"' for b in uad.brands)
    full_list = ", ".join(
        f'"{b.brand}";v="{b.version}"' for b in uad.full_version_list
    )
    return headers.model_copy(
        update={
            "sec_ch_ua": sec_ch_ua,
            "sec_ch_ua_full_version_list": full_list,
        }
    )
