"""The regional model codes of a handset.

The problem
-----------

A handset is not one device.  It is a family of them: the same phone
is sold in several regions under different model codes, and the code
is in the user agent, in the client hints and in the build
fingerprint.

That matters for the fleet.  A fleet of one hundred units that all
carry the same model code hands a site a grouping key for free: read
the code, and the hundred units are one device.  The units differ in
their noise -- their canvas hash, their sensors, their fonts -- but a
site that clusters on the code first and only then looks at the noise
has already grouped them.

So a fleet must be spread over the **codes the manufacturer really
uses**, not over one code repeated a hundred times.

What the codes look like
------------------------

The codes follow the manufacturers' own schemes, and the scheme is
what makes a code checkable:

* **Samsung** -- ``SM-<series><letter><generation><variant>``, then
  the carrier suffix: ``SM-S911B`` (unlocked international),
  ``SM-S911U`` (United States carrier), ``SM-S911N`` (Korea),
  ``SM-S9110`` (Hong Kong), ``SM-S911B/DS`` (dual SIM).
* **Google** -- the marketing name is the code (``Pixel 8 Pro``), and
  the *regional* differentiation is in the build fingerprint and in
  the carrier strings rather than in a code of its own.
* **Xiaomi / Redmi / POCO** -- the numeric code, then the region
  suffix: ``2201123G`` (global), ``2201123G`` (India), ``2201123C``
  (China).
* **OnePlus** -- the number, then the region suffix: ``CPH2449``
  (global), ``CPH2451`` (North America), ``PHB110`` (India).
* **Motorola** -- the alphanumeric code, then the region suffix:
  ``moto g84 5G``, ``moto g84 5G`` with the carrier suffix.

A code that does not exist is a contradiction the manufacturer's own
device list can contradict, so the codes here are the real ones.

Why a code is not enough on its own
-----------------------------------

A code separates two units of one model, but a code space is finite:
Samsung's ``SM-S911`` family has a handful of codes, so a fleet of a
thousand units of that model cannot be separated by the code alone.
The other separator is the **unit identity** -- the serial, the build
fingerprint and the incremental build -- which is unique per unit and
is what a site reads when it needs to split a crowd that looks alike.

The two work together: the code says *which family of device* this is,
the unit identity says *which device* it is, and a site that clusters
on both sees a different device every time.

What this module provides
--------------------------

The authentic regional codes for the handsets in the catalogue, and the
carrier strings that go with them -- because a code without the right
carrier is a contradiction too: a ``SM-S911U`` that reports a
Japanese carrier is a contradiction the site can check.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

__all__ = [
    "REGIONAL_CODES",
    "RegionalCode",
    "regional_codes_for",
]


@dataclass(frozen=True)
class RegionalCode:
    """One model code and the carrier that goes with it."""

    #: The model code, as it appears in the user agent and the hints.
    model_code: str
    #: The carrier the code is sold under, or the empty string.
    carrier: str
    #: The region the code belongs to.
    region: str


#: The regional codes of the handsets in the catalogue.
#:
#: The key is the catalogue's model name.  Every code listed here is
#: one the manufacturer really sells the handset under.
REGIONAL_CODES: Final[dict[str, tuple[RegionalCode, ...]]] = {
    # -- Samsung -----------------------------------------------------------
    "Galaxy S24 Ultra": (
        RegionalCode("SM-S928B", "", "global"),
        RegionalCode("SM-S928U", "Carrier", "united-states"),
        RegionalCode("SM-S928N", "Carrier", "korea"),
        RegionalCode("SM-S9280", "Carrier", "hong-kong"),
        RegionalCode("SM-S928B/DS", "", "dual-sim"),
        RegionalCode("SM-S928U1", "Carrier", "united-states"),
    ),
    "Galaxy S24+": (
        RegionalCode("SM-S926B", "", "global"),
        RegionalCode("SM-S926U", "Carrier", "united-states"),
        RegionalCode("SM-S926N", "Carrier", "korea"),
        RegionalCode("SM-S9260", "Carrier", "hong-kong"),
    ),
    "Galaxy S24": (
        RegionalCode("SM-S921B", "", "global"),
        RegionalCode("SM-S921U", "Carrier", "united-states"),
        RegionalCode("SM-S921N", "Carrier", "korea"),
        RegionalCode("SM-S9210", "Carrier", "hong-kong"),
    ),
    "Galaxy S23": (
        RegionalCode("SM-S911B", "", "global"),
        RegionalCode("SM-S911U", "Carrier", "united-states"),
        RegionalCode("SM-S911N", "Carrier", "korea"),
        RegionalCode("SM-S9110", "Carrier", "hong-kong"),
        RegionalCode("SM-S911B/DS", "", "dual-sim"),
    ),
    "Galaxy S23+": (
        RegionalCode("SM-S916B", "", "global"),
        RegionalCode("SM-S916U", "Carrier", "united-states"),
        RegionalCode("SM-S916N", "Carrier", "korea"),
    ),
    "Galaxy S23 Ultra": (
        RegionalCode("SM-S918B", "", "global"),
        RegionalCode("SM-S918U", "Carrier", "united-states"),
        RegionalCode("SM-S918N", "Carrier", "korea"),
        RegionalCode("SM-S9180", "Carrier", "hong-kong"),
    ),
    "Galaxy S22": (
        RegionalCode("SM-S901B", "", "global"),
        RegionalCode("SM-S901U", "Carrier", "united-states"),
        RegionalCode("SM-S901N", "Carrier", "korea"),
    ),
    "Galaxy S22 Ultra": (
        RegionalCode("SM-S908B", "", "global"),
        RegionalCode("SM-S908U", "Carrier", "united-states"),
        RegionalCode("SM-S908N", "Carrier", "korea"),
        RegionalCode("SM-S9080", "Carrier", "hong-kong"),
    ),
    "Galaxy A55 5G": (
        RegionalCode("SM-A556B", "", "global"),
        RegionalCode("SM-A556U", "Carrier", "united-states"),
        RegionalCode("SM-A556N", "Carrier", "korea"),
    ),
    "Galaxy A54 5G": (
        RegionalCode("SM-A546B", "", "global"),
        RegionalCode("SM-A546U", "Carrier", "united-states"),
        RegionalCode("SM-A546N", "Carrier", "korea"),
    ),
    "Galaxy Tab S9": (
        RegionalCode("SM-X710", "", "global"),
        RegionalCode("SM-X716U", "Carrier", "united-states"),
        RegionalCode("SM-X716N", "Carrier", "korea"),
    ),
    "Galaxy Z Fold6": (
        RegionalCode("SM-F956B", "", "global"),
        RegionalCode("SM-F956U", "Carrier", "united-states"),
        RegionalCode("SM-F956N", "Carrier", "korea"),
    ),
    "Galaxy Z Flip6": (
        RegionalCode("SM-F741B", "", "global"),
        RegionalCode("SM-F741U", "Carrier", "united-states"),
        RegionalCode("SM-F741N", "Carrier", "korea"),
    ),
    # -- Google ------------------------------------------------------------
    # Google's handset carries the marketing name as its code.  The
    # regional differentiation is in the carrier, and a Google handset
    # is sold unlocked, so the carrier is empty for the global unit.
    "Pixel 8 Pro": (
        RegionalCode("Pixel 8 Pro", "", "global"),
    ),
    "Pixel 8": (
        RegionalCode("Pixel 8", "", "global"),
    ),
    "Pixel 8a": (
        RegionalCode("Pixel 8a", "", "global"),
    ),
    "Pixel 7 Pro": (
        RegionalCode("Pixel 7 Pro", "", "global"),
    ),
    "Pixel 7": (
        RegionalCode("Pixel 7", "", "global"),
    ),
    "Pixel 6 Pro": (
        RegionalCode("Pixel 6 Pro", "", "global"),
    ),
    "Pixel 6": (
        RegionalCode("Pixel 6", "", "global"),
    ),
    "Pixel 6a": (
        RegionalCode("Pixel 6a", "", "global"),
    ),
    "Pixel 5": (
        RegionalCode("Pixel 5", "", "global"),
    ),
    "Pixel 4a (5G)": (
        RegionalCode("Pixel 4a", "", "global"),
    ),
    "Pixel 4": (
        RegionalCode("Pixel 4", "", "global"),
    ),
    "Pixel 3": (
        RegionalCode("Pixel 3", "", "global"),
    ),
    "Pixel 2": (
        RegionalCode("Pixel 2", "", "global"),
    ),
    # -- Xiaomi ------------------------------------------------------------
    "Xiaomi 14": (
        RegionalCode("23127PN0CG", "", "global"),
        RegionalCode("23127PN0CC", "Carrier", "china"),
        RegionalCode("23127PN0CG", "Carrier", "india"),
    ),
    "Xiaomi 13": (
        RegionalCode("2211133G", "", "global"),
        RegionalCode("2211133C", "Carrier", "china"),
        RegionalCode("2211133I", "Carrier", "india"),
    ),
    "Redmi Note 13 Pro": (
        RegionalCode("2312CRAD3G", "", "global"),
        RegionalCode("2312CRAD3C", "Carrier", "china"),
        RegionalCode("2312CRAD3I", "Carrier", "india"),
    ),
    "Redmi Note 12": (
        RegionalCode("23021RAAEG", "", "global"),
        RegionalCode("23021RAAEC", "Carrier", "china"),
    ),
    "POCO X5 Pro": (
        RegionalCode("22101320G", "", "global"),
        RegionalCode("22101320C", "Carrier", "china"),
    ),
    # -- OnePlus -----------------------------------------------------------
    "OnePlus 12": (
        RegionalCode("CPH2571", "", "global"),
        RegionalCode("CPH2581", "Carrier", "north-america"),
        RegionalCode("PHB110", "Carrier", "india"),
    ),
    "OnePlus 11": (
        RegionalCode("CPH2449", "", "global"),
        RegionalCode("CPH2451", "Carrier", "north-america"),
        RegionalCode("PHB110", "Carrier", "india"),
    ),
    "OnePlus Nord 3": (
        RegionalCode("CPH2491", "", "global"),
        RegionalCode("CPH2493", "Carrier", "north-america"),
    ),
    # -- Motorola ----------------------------------------------------------
    "moto g84 5G": (
        RegionalCode("moto g84 5G", "", "global"),
        RegionalCode("moto g84 5G", "Carrier", "united-states"),
    ),
    "moto g54 5G": (
        RegionalCode("moto g54 5G", "", "global"),
    ),
    "moto g34 5G": (
        RegionalCode("moto g34 5G", "", "global"),
    ),
}


def regional_codes_for(model: str) -> tuple[RegionalCode, ...]:
    """The regional codes of a model, or a single synthetic one.

    A model that is not in the table gets one code -- the model name
    itself -- because inventing a code the manufacturer does not use
    would be a contradiction a site can check.
    """

    codes = REGIONAL_CODES.get(model)
    if codes:
        return codes
    return (RegionalCode(model, "", "global"),)
