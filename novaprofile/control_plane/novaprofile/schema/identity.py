"""Identity schema groups: navigator, client hints, permissions, timezone/locale.

Group 3 and group 5 of the specification.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .enums import (
    CalendarType,
    HourCycle,
    NumberingSystem,
    PermissionName,
    PermissionState,
)

# --------------------------------------------------------------------------
# 3.1 Navigator
# --------------------------------------------------------------------------


class Navigator(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_agent: str
    app_version: str = Field(default="5.0 (Linux; Android 14)")
    app_name: str = "Netscape"
    app_code_name: str = "Mozilla"
    vendor: str = "Google Inc."
    vendor_sub: str = ""
    product: str = "Gecko"
    product_sub: str = "20030107"
    platform: Literal["Linux armv8l", "Linux aarch64", "Linux armv7l"]
    # ``hardwareConcurrency`` is the number of logical cores the platform
    # reports.  Chromium reads ``base::SysInfo::NumberOfProcessors()``
    # and hands that to the page, so the count is neither rounded nor
    # clamped: a workstation with eighteen threads reports eighteen.
    #
    # The values here are the counts the handsets of this fleet ship
    # with.  A big.LITTLE SoC of the era reports four, six, eight or
    # twelve logical cores, because its little cores count twice.
    #
    # The set is open rather than a fixed list: a handset is sold with
    # more than one system-on-chip, and the number of cores the
    # platform reports follows the chipset that is in the unit.  The
    # count is therefore whatever the model's chipsets report, and it
    # is bounded by the platform rather than by this list.
    hardware_concurrency: int = Field(ge=2, le=16)
    # ``deviceMemory`` is the physical memory in gigabytes, rounded to
    # the nearest power of two and clamped -- the algorithm Chromium
    # itself uses in ``ApproximatedDeviceMemory``.  A handset with 6 GB
    # reports 4, and a handset with 3 GB reports 2.
    #
    # The ceiling is eight, because Chromium clamps Android to
    # [1 GB, 8 GB]: the desktop clamp of thirty-two is what a desktop
    # Chrome reports, and the product of this project is an Android
    # browser.  A handset with twelve gigabytes therefore reports eight.
    device_memory: Literal[1, 2, 4, 8]
    # ``maxTouchPoints`` on Android is not a free choice: Chromium asks
    # the platform through JNI and the platform answers with the
    # highest touch capability the device advertises -- one (single
    # touch), two (plain multitouch), or five and above for the
    # ten-point "jazz hands" digitisers.  The count follows the
    # hardware of the handset, so every profile of one model reports
    # the same number, the way real units of that model do.
    max_touch_points: Literal[1, 2, 5, 10]
    language: str
    languages: list[str] = Field(min_length=1)
    cookie_enabled: bool = True
    do_not_track: str | None = None
    global_privacy_control: bool | None = None
    pdf_viewer_enabled: bool = True
    webdriver: bool = False
    on_line: bool = True
    java_enabled: bool = False

    # The values the *hardware* of this model is able to report.
    #
    # These are not what the profile reports -- the three values above
    # are -- but the range the model could report.  The browser core
    # draws the reported value from these lists, out of the profile's
    # own seed, so that:
    #
    #   * two units of the same model never report the same core count,
    #     which is what separates them from one another;
    #   * neither of them reports a value the model could not have,
    #     which is what a site checks the model against.
    #
    # The lists are empty when the profile does not name them, and the
    # core then reports the value above unchanged.
    hardware_concurrency_options: list[int] = Field(default_factory=list)
    device_memory_options: list[int] = Field(default_factory=list)
    max_touch_points_options: list[int] = Field(default_factory=list)

    @field_validator("languages")
    @classmethod
    def _primary_language_first(cls, v: list[str]) -> list[str]:
        return v


class BrandVersion(BaseModel):
    model_config = ConfigDict(frozen=True)

    brand: str
    version: str


class UserAgentData(BaseModel):
    """``navigator.userAgentData`` / ``Sec-CH-UA-*`` source of truth."""

    model_config = ConfigDict(frozen=True)

    brands: list[BrandVersion]
    full_version_list: list[BrandVersion]
    mobile: bool = True
    platform: str = "Android"
    platform_version: str
    architecture: Literal["", "arm"]
    bitness: Literal["", "64"]
    model: str
    wow64: bool = False

    # The full version of the browser, as the high-entropy hint
    # ``uaFullVersion`` carries it.
    #
    # The hint is the build number of the browser, and it is a value of
    # its own: the version list carries the build per brand, and the
    # hint carries the one of the real brand.  Without it the hint is
    # empty, and a page that reads the hint and the list sees a browser
    # that knows its brands but not its own version.
    ua_full_version: str = ""

    # The form factors of the device, as the high-entropy hint
    # ``formFactors`` carries them.
    #
    # Blink works this hint out from the device the browser runs on, and
    # a desktop Chromium answers with an empty list -- because a desktop
    # has no form factor to report.  A profile that claims to be a
    # handset and answers with an empty list is a profile whose two
    # halves disagree: the user agent says Android and the hint says
    # nothing.
    #
    # The list is therefore carried by the profile: "Mobile" for a
    # handset, "Tablet" for a handset whose screen is large enough to
    # be one, and "Desktop" for a desktop.
    form_factors: list[str] = Field(default_factory=list)


class PluginMimeType(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: str
    suffixes: str = ""


class PluginEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    filename: str
    description: str
    mime_types: list[PluginMimeType] = Field(default_factory=list)


class PluginsMime(BaseModel):
    model_config = ConfigDict(frozen=True)

    plugins: list[PluginEntry] = Field(default_factory=list)
    mime_types: list[PluginMimeType] = Field(default_factory=list)


class Permissions(BaseModel):
    """Per-origin permission policies.

    On Android/Chromium the *default* for most of these is ``prompt``; a
    profile that answers ``prompt`` everywhere looks synthetic, so the
    generator assigns a realistic mix.
    """

    model_config = ConfigDict(frozen=True)

    policies: dict[PermissionName, PermissionState] = Field(default_factory=dict)


# --------------------------------------------------------------------------
# 5. Timezone / locale / geolocation
# --------------------------------------------------------------------------


class Timezone(BaseModel):
    model_config = ConfigDict(frozen=True)

    iana_name: str
    offset_minutes: int = Field(ge=-840, le=840)
    dst_active: bool
    abbreviation: str


class Locale(BaseModel):
    model_config = ConfigDict(frozen=True)

    primary: str
    intl_locale: str
    numbering_system: NumberingSystem = "latn"
    calendar: CalendarType = "gregory"
    hour_cycle: HourCycle = "h23"
    currency: str


class Geolocation(BaseModel):
    model_config = ConfigDict(frozen=True)

    mode: Literal["allow_custom", "sync_proxy_ip", "prompt", "block"] = "prompt"
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    accuracy: float | None = Field(default=None, ge=0.0)
    altitude: float | None = Field(default=None)
    altitude_accuracy: float | None = Field(default=None, ge=0.0)
    heading: float | None = Field(default=None, ge=0.0, le=360.0)
    speed: float | None = Field(default=None, ge=0.0)
    timestamp_jitter_ms: int = Field(default=0, ge=0)

    # The place the fix describes.
    #
    # The region is the name of the table entry the coordinates were
    # drawn from, and the city is the part of it that a geolocation
    # service would name.  A profile that carries the coordinates but
    # not the name is a profile whose fix cannot be placed on a map
    # without an offline table -- and an operator looking at a hundred
    # profiles cannot tell whether they are in one city or a hundred.
    region: str | None = Field(default=None)
    city: str | None = Field(default=None)
    country_code: str | None = Field(default=None, max_length=2)


__all__ = [
    "Navigator",
    "BrandVersion",
    "UserAgentData",
    "PluginMimeType",
    "PluginEntry",
    "PluginsMime",
    "Permissions",
    "Timezone",
    "Locale",
    "Geolocation",
]
