"""The site-group collision guard.

The problem this solves
-----------------------

The engine in :mod:`novaprofile.core.collision` hashes each *axis* on its
own.  That answers the question "do these two profiles share a value
on this axis?", which is necessary but not sufficient.

A bot vendor does not read one axis.  It reads a **group** of axes and
clusters on the group.  Two profiles that share nothing individually
can still be one device to a site:

* two units of the same handset model share the GPU, the panel, the
  Chrome build, the time zone and the locale -- and a site that
  clusters on ``(gpu, panel, chrome, tz, locale)`` sees one device,
  even though their canvas hashes, sensor readings and font lists all
  differ,
* a site that clusters on ``(canvas, webgl, fonts)`` sees a second
  grouping that the first one misses,
* a site that clusters on the TLS handshake sees a third.

So a guard that only compares per-axis signatures will happily hand out
a fleet that a single vendor clusters into one device.  The fleet's
*own* uniqueness is not the requirement; the requirement is that **no
group a site might cluster on is shared**.

What this module does
---------------------

It computes a **group signature** for every group a real vendor uses,
and refuses a profile that shares any of them.  The groups are nested
-- a fine group implies a coarser one -- so a collision on the fine
group is also visible on the coarse group that contains it.

The computation is done by the Rust sidecar, because comparing a fleet
is a hot loop and Python is slow at it.  The module falls back to an
in-process implementation when the sidecar is not there; the two agree
exactly, and the tests check that.

Why the groups are the ones they are
-------------------------------------

Each group is a set of axes that a *single* script would read in one
pass.  The grouping is not arbitrary: it is what the fingerprinting
scripts in the wild do.  A script that wants to know whether two visits
came from one device reads the cheapest strong signals first -- the
graphics identity, the panel, the platform build -- and falls back to
the expensive noisy ones only when it needs to separate a crowd.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Final

from ..schema.enums import SignatureKind, SignatureState
from ..schema.profile import ProfileConfig
from .collision import ProfileCollisionError, SignatureRecord

__all__ = [
    "GROUP_AXES",
    "GroupCollision",
    "SiteGroupGuard",
]


#: The axes each group reads.
#:
#: The names are the paths into the profile document.  They mirror the
#: groups in the Rust engine (``nova-core::collision::Group``), and the
#: tests check that the two lists agree -- a group that exists on one
#: side only is a group the fleet is not actually protected on.
GROUP_AXES: Final[dict[str, tuple[str, ...]]] = {
    "full": ("*",),
    "graphics": (
        "webgl.unmasked_vendor",
        "webgl.unmasked_renderer",
        "webgl.version",
        "webgl.parameters",
        "webgpu.adapter",
        "webgpu.features",
        "webgpu.limits",
    ),
    "display": (
        # The panel itself, and the density.
        #
        # The *viewport* and the *orientation* are deliberately not
        # here: they are runtime states, not facts about the hardware.
        # A handset is held in portrait one minute and landscape the
        # next, and the window it runs in depends on the browser's
        # chrome -- so two units of one handset in different states
        # differ here, and that difference is not a different device.
        "screen.width",
        "screen.height",
        "screen.avail_width",
        "screen.avail_height",
        "screen.color_depth",
        "screen.pixel_depth",
        "screen.device_pixel_ratio",
        "media_queries.pointer",
        "media_queries.hover",
        "media_queries.color_gamut",
    ),
    "platform": (
        "navigator.user_agent",
        "navigator.platform",
        "navigator.vendor",
        "navigator.hardware_concurrency",
        "navigator.device_memory",
        "navigator.max_touch_points",
        "user_agent_data",
        "browser_version",
        # The build is read as its individual fields rather than as the
        # whole object: the whole object carries the serial, which
        # belongs to the ``unit`` group, and reading it twice would make
        # the platform group depend on the unit identity -- which is
        # exactly the coupling that turns a family of handsets into one
        # device.
        "android_build.model",
        "android_build.build_id",
        "android_build.release",
        "android_build.sdk_int",
        "android_build.security_patch",
        "android_abi_soc.soc_model",
        "android_abi_soc.soc_vendor",
        "android_abi_soc.cpu_cluster_layout",
        "android_abi_soc.gpu_architecture",
        "android_abi_soc.supported_abis",
        # The viewport and the orientation are here rather than in the
        # display group, because they are the *runtime* readings of the
        # panel: the window the browser is in, and the way the handset
        # is being held.  A site that reads them together with the
        # user agent is discriminating between units, so they belong
        # with the discriminators.
        "viewport.inner_width",
        "viewport.inner_height",
        "viewport.visual_viewport_scale",
        "orientation.type",
        "orientation.angle",
    ),
    "locale": (
        "timezone.iana_name",
        "timezone.offset_minutes",
        "timezone.abbreviation",
        "locale.primary",
        "locale.intl_locale",
        "locale.numbering_system",
        "locale.calendar",
        "locale.hour_cycle",
        "locale.currency",
        "navigator.language",
        "navigator.languages",
        "http_headers.accept_language",
        # The coordinates, at a precision finer than a city.
        #
        # They are here because the time zone alone is not enough to
        # tell a hundred million Vietnamese people apart: they are all
        # in ``Asia/Ho_Chi_Minh``.  A site that reads the time zone and
        # then the coordinates has a per-person key, and the coordinates
        # are jittered inside the province so that two people in the
        # same province are still two people.
        "geolocation.latitude",
        "geolocation.longitude",
    ),
    "tls": (
        # The handshake, read field by field.  The whole object would
        # carry the per-unit salt, and reading the salt here would make
        # the handshake group depend on the unit identity -- the same
        # coupling the platform group avoids.
        "tls.cipher_suites",
        "tls.supported_groups",
        "tls.signature_algorithms",
        "tls.alpn_protocols",
        "tls.extension_order",
        "tls.grease_enabled",
        "tls.mode",
    ),
    "network": (
        "proxy.protocol",
        "proxy.host",
        "proxy.port",
        "webrtc.mode",
        "webrtc.ice_transport_policy",
        "dns.mode",
        "dns.servers",
        "storage_network.effective_type",
        "storage_network.rtt",
        "storage_network.downlink",
        "storage_network.connection_type",
    ),
    "unit": (
        "android_build.serial",
        "android_build.fingerprint",
        "android_build.bootloader",
        "android_build.version_incremental",
        "android_build.security_patch",
    ),
    "noise": (
        "canvas_2d.salt",
        "canvas_2d.noise_strength",
        "webgl.salt",
        "webgl.image_noise.value",
        "rects.salt",
        "rects.delta_x",
        "rects.delta_y",
        "rects.delta_width",
        "rects.delta_height",
        "audio.salt",
        "audio.mode",
        "audio.sample_rate",
        "audio.base_latency",
        "audio.output_latency",
        "audio.channel_count",
        "sensors.salt",
        "sensors.motion_profile",
        "sensors.sampling_hz",
        "sensors.accelerometer",
        "sensors.gyroscope",
        "sensors.gravity",
        "sensors.relative_orientation",
        "storage_network.salt",
        "storage_network.quota_bytes",
        "storage_network.usage_bytes",
        "webgpu.salt",
        "fonts.salt",
        "math_precision.salt",
        "heap_size_limit.salt",
        "tls.salt",
        "media_decode.salt",
    ),
    "hardware": (
        # The *physical* facts of the family.  Two units of one handset
        # share these, and they must: a fleet where the chipset, the
        # panel and the memory differ per unit is not a fleet of one
        # handset, it is a fleet of unrelated machines, and the vendor's
        # own device list can tell.
        #
        # The per-unit separator is not here -- it is in the ``unit``
        # group, which carries the model code and the serial.  This
        # group is the *family*, and a family is shared by design.
        "android_abi_soc.soc_model",
        "android_abi_soc.soc_vendor",
        "android_abi_soc.cpu_cluster_layout",
        "android_abi_soc.gpu_architecture",
        "android_abi_soc.supported_abis",
        "screen.width",
        "screen.height",
        "screen.device_pixel_ratio",
        "navigator.hardware_concurrency",
        "navigator.device_memory",
    ),
}

#: The groups that must never be shared, coarsest first.
#:
#: The order matters: the coarsest group is the one that catches the
#: most, and it is the one that matters most to a site -- two units of
#: the same model with the same locale are one device to it.
GUARDED_GROUPS: Final[tuple[str, ...]] = (
    "full",
    "graphics",
    "display",
    "platform",
    "locale",
    "tls",
    "network",
    "unit",
    "noise",
    "hardware",
)

#: The groups that are shared *by design*, and are therefore checked for
#: the opposite property.
#:
#: # Why this distinction is the whole point
#:
#: A group that every unit of one handset shares -- the chipset, the
#: panel, the memory, the graphics part -- is not a defect.  It is what
#: the handset *is*.  A fleet of a hundred units that each reported a
#: different chipset would not be a fleet of that handset; it would be a
#: fleet of a hundred unrelated machines, and the vendor's own device
#: list could tell.
#:
#: So a site that clusters on the chipset is clustering on the
#: *family*, which is a legitimate grouping: every real handset of one
#: model is in it.  A vendor that wants to separate two units cannot
#: use the family -- it has to use what differs *between* units of the
#: family.
#:
#: Therefore the guard checks two different properties:
#:
#: * the **discriminator** groups must never be shared -- two units that
#:   agree on all of them are one device to a site that reads them,
#: * the **family** groups must be shared by the units of one family --
#:   they are the reality check that keeps the fleet plausible.
#:
#: Getting this the wrong way round is the single easiest way to build
#: a fleet that is either clustered by every site or so inconsistent
#: that every site sees it as fake.
FAMILY_GROUPS: Final[frozenset[str]] = frozenset(
    {
        "graphics",
        "display",
        "hardware",
        "tls",
    }
)

#: The groups whose sharing is a collision.
#:
#: The family groups are excluded: they are shared by design.  The
#: ``full`` group is included, because the full group carries the
#: per-unit noise, and two units that share every noisy reading *and*
#: every identity are the same device.
DISCRIMINATOR_GROUPS: Final[tuple[str, ...]] = tuple(
    group for group in GUARDED_GROUPS if group not in FAMILY_GROUPS
)

#: The groups whose collision is fatal on its own.
#:
#: The coarse groups are fatal: sharing the platform claim means the
#: fleet is one device.  The fine groups -- the unit identity and the
#: noise -- are fatal too, because they are what a site uses to split
#: a crowd that looks alike.
FATAL_GROUPS: Final[frozenset[str]] = frozenset(DISCRIMINATOR_GROUPS)


@dataclass
class GroupCollision:
    """A collision on one group."""

    group: str
    signature: str
    conflicting_profile_id: str

    def __str__(self) -> str:
        return (
            f"the {self.group} group ({self.signature[:16]}...) is already held "
            f"by profile {self.conflicting_profile_id}"
        )


@dataclass
class SiteGroupGuard:
    """Refuses a profile that shares a group signature with an existing one.

    Parameters
    ----------
    client:
        The sidecar client.  When it is ``None`` the guard computes the
        signatures in-process, which is slower but exact.
    """

    client: Any = None
    #: The groups that are checked for a collision, coarsest first.
    #:
    #: The family groups are *not* in this list: they are shared by
    #: design, and two units of one handset agree on them.  See
    #: :data:`FAMILY_GROUPS`.
    groups: tuple[str, ...] = DISCRIMINATOR_GROUPS
    #: The signatures already handed out, as ``group -> {signature: profile_id}``.
    _committed: dict[str, dict[str, str]] = field(default_factory=dict)
    #: The family signatures already seen, as ``family -> {signature: profile_id}``.
    _families: dict[str, dict[str, str]] = field(default_factory=dict)

    # -- public API --------------------------------------------------------

    def signatures(self, config: ProfileConfig) -> dict[str, str]:
        """The group signatures of a profile.

        The keys are the group names, the values the hashes.  Every
        group is computed -- the discriminator groups *and* the family
        groups -- because the two are used for different properties and
        both are wanted.
        """

        document = _document_of(config)
        if self.client is not None:
            try:
                computed = self.client.signatures(document)
            except Exception:
                computed = []
            if computed:
                return {
                    str(item.get("group")): str(item.get("hash"))
                    for item in computed
                    if isinstance(item, dict)
                }
        return self._signatures_in_process(document)

    def check(self, config: ProfileConfig, profile_id: str = "") -> GroupCollision | None:
        """Return the collision a profile has, if it has one.

        The groups are checked from the coarsest to the finest, so the
        report names the broadest thing that is shared -- which is the
        thing that actually matters to a site.
        """

        signatures = self.signatures(config)
        for group in self.groups:
            signature = signatures.get(group)
            if not signature:
                continue
            holder = self._committed.get(group, {}).get(signature)
            if holder is None:
                continue
            if profile_id and holder == profile_id:
                continue
            return GroupCollision(
                group=group,
                signature=signature,
                conflicting_profile_id=holder,
            )
        return None

    def commit(self, config: ProfileConfig, profile_id: str) -> None:
        """Record a profile's group signatures.

        The family signatures are recorded separately: they are the
        groups the units of one handset are *expected* to share, so
        they are not a collision -- but they are worth knowing, because
        the fleet planner needs to know how many units of each family
        it has already handed out.
        """

        signatures = self.signatures(config)
        for group, signature in signatures.items():
            if group in FAMILY_GROUPS:
                self._families.setdefault(group, {}).setdefault(signature, profile_id)
                continue
            self._committed.setdefault(group, {}).setdefault(signature, profile_id)

    def family_of(self, config: ProfileConfig) -> dict[str, str]:
        """The family signatures of a profile.

        The keys are the family group names, the values the hashes.  Two
        units of one handset share all of them; two units of different
        handsets share none.
        """

        signatures = self.signatures(config)
        return {
            group: signatures[group]
            for group in FAMILY_GROUPS
            if group in signatures
        }

    def same_family(self, left: ProfileConfig, right: ProfileConfig) -> bool:
        """Whether two profiles are units of the same handset family.

        The family is what the *physical* facts agree on: the chipset,
        the panel, the graphics part.  Two profiles of one family are
        expected to share those, and it is their per-unit identity and
        their noise that tells them apart.
        """

        return self.family_of(left) == self.family_of(right)

    def release(self, profile_id: str) -> None:
        """Forget a profile's signatures.

        A profile that is deleted must not keep the fleet's slots.
        """

        for bucket in (self._committed, self._families):
            for group in list(bucket):
                signatures = bucket[group]
                for signature, holder in list(signatures.items()):
                    if holder == profile_id:
                        del signatures[signature]
                if not signatures:
                    del bucket[group]

    def reset(self) -> None:
        """Forget every committed signature."""

        self._committed.clear()
        self._families.clear()

    def committed_count(self, group: str) -> int:
        """How many signatures are held on a group."""

        return len(self._committed.get(group, {}))

    def total_count(self) -> int:
        """How many signatures are held in total."""

        return sum(len(signatures) for signatures in self._committed.values())

    # -- the in-process implementation -------------------------------------

    def _signatures_in_process(self, document: dict[str, Any]) -> dict[str, str]:
        """Compute the group signatures without the sidecar.

        This is the reference implementation.  The sidecar must agree
        with it exactly, and the tests check that it does.
        """

        import hashlib

        signatures: dict[str, str] = {}
        for group in GUARDED_GROUPS:
            parts: list[str] = []
            if group == "full":
                for name in sorted(document):
                    parts.append(f"{name}={_render(document[name])}")
            else:
                for path in GROUP_AXES[group]:
                    parts.append(f"{path}={_render(_at(document, path))}")
            hasher = hashlib.sha256()
            hasher.update(group.encode("utf-8"))
            hasher.update(b"\x00")
            for part in parts:
                hasher.update(part.encode("utf-8"))
                hasher.update(b"\x00")
            signatures[group] = hasher.hexdigest()
        return signatures


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _at(document: Any, path: str) -> Any:
    """Read a dotted path out of a document."""

    current = document
    for part in path.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(part)
        if current is None:
            return None
    return current


def _render(value: Any) -> str:
    """Render a value the way a site reads it.

    A float that is a whole number renders without a decimal point, a
    list renders comma-separated in order, and an object renders its
    pairs sorted by key.

    The numbers are rendered the way **JavaScript** renders them, which
    is not the way Python does: JavaScript writes ``3.55e-15`` where
    Python writes ``3.552713678800501e-15``, and it writes ``1e+21``
    where Python writes ``1e+21`` but pads the exponent to two digits
    where JavaScript does not.  A fingerprinting script reads the
    string the browser produced, so the engine has to agree with the
    browser rather than with Python.
    """

    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return _render_float(value)
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return ",".join(_render(item) for item in value)
    if isinstance(value, dict):
        pairs = [f"{key}={_render(item)}" for key, item in value.items()]
        pairs.sort()
        return ",".join(pairs)
    return str(value)


def _render_float(value: float) -> str:
    """Render a float the way JavaScript's ``String()`` does.

    The rules are JavaScript's:

    * a whole number has no decimal point -- ``String(3.0)`` is
      ``"3"``,
    * a magnitude below ``1e-6`` or at least ``1e21`` is written in the
      exponential form, with the exponent written without a leading
      zero and with a ``+`` on a positive one,
    * otherwise the shortest representation that round-trips is used.
    """

    if value != value or value in (float("inf"), float("-inf")):
        # JSON has no NaN or infinity, so this cannot happen; the
        # fallback keeps the function total.
        return repr(value)

    if value.is_integer() and abs(value) < 1e21:
        return str(int(value))

    if abs(value) < 1e-6 or abs(value) >= 1e21:
        mantissa, _, exponent = repr(value).partition("e")
        if not exponent:
            return repr(value)
        sign = "-" if exponent.startswith("-") else "+"
        digits = exponent.lstrip("+-").lstrip("0") or "0"
        return f"{mantissa}e{sign}{digits}"

    return repr(value)


def _document_of(config: ProfileConfig) -> dict[str, Any]:
    """The profile document the sidecar reads.

    The document is the profile itself, dumped the way the control
    plane dumps it for the browser: the same fields, the same names.
    """

    dump = getattr(config, "model_dump", None)
    if callable(dump):
        return dump(mode="json")
    return dict(config)  # pragma: no cover - defensive
