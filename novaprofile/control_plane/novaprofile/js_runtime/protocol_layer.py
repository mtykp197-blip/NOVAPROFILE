"""The JavaScript layer, installed through the DevTools protocol.

Why the layer is installed this way
-----------------------------------

The native Chromium core reaches the surfaces that a site reads most
heavily -- the navigator, the panel, the client hints, the canvas, the
WebGL identity strings -- from inside the browser process, where the
property descriptors keep the stock shape and no page can tell that
anything was done.

There is a second set of surfaces the core does not reach: the speech
voices, the plugins, the battery, the gamepads, the motion sensors, the
media devices, the audio contexts, the permissions.  Those need a
JavaScript layer, and the layer has to be in place *before* the page's
first script -- a layer that arrives later is a layer the page has
already measured.

The layer used to be run by the core itself: ``nova_js_layer.cc``
defined ``RunProfileScriptIfPending``, and a Blink hook was supposed to
call it when a document committed.  That hook was never written, so the
function was never called and the layer never ran.  The native core's own
surfaces worked -- the profile's user agent, the panel and the core
count were all correct -- and everything the layer owns reported the
host's values.

BrowserScan reads the speech voices as part of its "operating system"
check.  A profile that claims to be an Android handset and reports no
speech voices at all is a profile that fails that check, and the failure
costs five points: the score lands on ninety-five instead of a hundred.

The fix
-------

The layer is installed through ``Page.addScriptToEvaluateOnNewDocument``,
which the protocol runs in the page's own world at ``document_start``,
before any script of the page.  It leaves nothing in the document, and it
is inherited by every frame.

Nothing is published on the window
-----------------------------------

The layer needs two things: the profile's values, and the list of the
surfaces the native core owns.  Both are handed to it as *locals* of a
wrapper the layer itself opens, so neither becomes a property of the
window.  A window property that does not exist otherwise is a marker of
its own, and a marker that says "this browser carries a fingerprint" is
exactly what the browser must not carry.

The native core's list
----------------------

The list of the surfaces the native core owns is computed here, from the
profile's own configuration, with the same rules the core uses in
``GetNativeOwnedSurfaces()``.  The two must agree: the layer stands down
on exactly the surfaces that are named, so a surface named on one side
and not on the other leaves the page with either two values for one
surface or with the host's value for a surface nobody patched.
"""

from __future__ import annotations

from typing import Any

from ..schema.profile import ProfileConfig

__all__ = [
    "NATIVE_OWNED_SURFACES",
    "layer_source",
    "native_owned_surfaces",
]


def _get(config: ProfileConfig, path: str, default: Any = None) -> Any:
    """Read a dotted path out of the configuration."""

    node: Any = config
    for part in path.split("."):
        if node is None:
            return default
        node = getattr(node, part, None)
    if node is None:
        return default
    return node


#: The surfaces the native core owns, and the rules that decide it.
#:
#: Each entry is a pair: the name of the surface, and the condition under
#: which the native core takes it.  The conditions are the ones in
#: ``GetNativeOwnedSurfaces()`` in ``nova_blink_patch.cc``.
#:
#: A surface that is claimed but not implemented is the one mistake this
#: list must never make: the layer stands down on the claimed surfaces,
#: so a claim without an implementation leaves that surface reporting the
#: host's values.
NATIVE_OWNED_SURFACES: tuple[tuple[str, str], ...] = (
    # -- the navigator surface ---------------------------------------------
    ("navigator", "navigator.user_agent|navigator.platform|navigator.languages"),
    # -- the panel and the window geometry ----------------------------------
    ("screen", "screen.width|screen.height"),
    ("viewport", "screen.width|screen.height"),
    # -- the client hints ---------------------------------------------------
    ("user_agent_data", "user_agent_data.brands"),
    # -- the surfaces the core reads back with noise -------------------------
    ("webgl", "webgl.unmasked_vendor|webgl.unmasked_renderer"),
    ("fonts", "fonts.installed"),
    ("rects", "rects.mode"),
    ("media_devices", "media_devices.mode"),
    ("canvas", "canvas_2d.mode"),
    # -- the storage estimate -----------------------------------------------
    ("storage", "storage_network.quota_bytes"),
)


def _claim_is_native(config: ProfileConfig, claim: str) -> bool:
    """Whether the native core takes the surface named by ``claim``.

    The claim is a small expression: the names of the configuration
    fields that make the native core take the surface, separated by
    ``|``.  A field that is set means the native core takes it.
    """

    for term in claim.split("|"):
        path, _, mode = term.partition(":")
        value = _get(config, path)
        if mode == "mode":
            # A mode is "native" when it is neither a passthrough nor a
            # disabled one: those two are the values that say the core
            # does not patch the surface.
            if value not in (None, "", "native_passthrough", "disabled", "block"):
                return True
            continue
        if mode == "nonempty":
            if value:
                return True
            continue
        if isinstance(value, (list, tuple, dict, str)):
            if value:
                return True
            continue
        if value:
            return True
    return False


def native_owned_surfaces(config: ProfileConfig) -> list[str]:
    """The surfaces the native core owns, for this profile.

    The list is computed from the profile's own configuration, with the
    same rules the core uses, so that the layer stands down on exactly
    the surfaces the core has already taken.
    """

    owned: list[str] = []
    for name, claim in NATIVE_OWNED_SURFACES:
        if _claim_is_native(config, claim):
            owned.append(name)
    return owned


def layer_source(config: ProfileConfig, *, publish: bool = False) -> str:
    """The script that installs the layer, for the protocol to run.

    The script is the runtime -- which is the same for every profile and
    never changes -- with the profile's payload and the list of the
    native surfaces bound as locals of a wrapper.  The wrapper closes
    before the page's first script runs, so nothing is left on the
    window.

    ``publish`` puts the payload on the window under
    ``window.__NOVA_PROFILE__``.  It is off by default and it is only
    for the verification harness, which has to read the profile it is
    comparing the browser against.  A profile on the window is a
    fingerprint of its own -- it carries the salts, the device
    identifiers and the font list -- so nothing that a site can reach
    ever asks for it.
    """

    from .builder import RUNTIME_JS, JSRuntimeBuilder

    payload = JSRuntimeBuilder().build_payload_json(config)
    surfaces = native_owned_surfaces(config)

    surfaces_json = "[" + ",".join('"' + name + '"' for name in surfaces) + "]"

    # The wrapper opens a scope of its own and binds the two values
    # inside it.  The runtime reads them as locals; the fallback to the
    # window is there for a browser that carries the layer some other
    # way, and it is a no-op here because the locals are always found.
    publish_line = ""
    if publish:
        publish_line = (
            "try { Object.defineProperty(window, '__NOVA_PROFILE__', "
            "{ value: __NOVA_PAYLOAD__, enumerable: false, "
            "writable: false, configurable: true }); } catch (e) {}\n"
            "try { Object.defineProperty(window, '__NOVA_RUNTIME__', "
            "{ value: true, enumerable: false, writable: false, "
            "configurable: true }); } catch (e) {}\n"
        )

    return (
        "(function () {\n"
        "var __NOVA_NATIVE_SURFACES__ = " + surfaces_json + ";\n"
        "var __NOVA_PAYLOAD__ = " + payload + ";\n"
        + publish_line
        + RUNTIME_JS
        + "\n})();\n"
    )
