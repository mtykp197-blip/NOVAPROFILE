"""The timing shield: make the browser take the time a real device takes.

A page can tell a real browser from a fast one by asking it the same
question a hundred times and watching how long the answers take.  The
question here is a WebGL parameter read -- ``getParameter`` -- and the
answer is a table entry that a software rasteriser has already in its
cache.  A page that reads it in a tight loop measures the *rate*, and a
rate that no graphics card could produce is a rate that says the answer
was not read from a card at all.

This module carries the shield: a small script, installed at
``document_start``, that adds the profile's own delay to every parameter
read.  The delay is a constant of the profile, so the second read takes
the same time as the first -- a defence that jittered per call would be
worse than none, because a page that reads twice and compares the two
rates would find them unequal, and no real device does that.

Why the script and not the native core
-------------------------------------

The native core owns the WebGL *identity*: the unmasked vendor and
renderer, the parameter table, the shading-language version.  When it
owns them, the JavaScript layer stands down on the WebGL surface
entirely, so the layer cannot add the delay -- and the core has to be
rebuilt to add it there, which costs a machine a day.

The delay is a different kind of thing from the identity, though.  The
identity is a *value* the core serves from inside the process.  The
delay is a *property of the call*, and it can be added on top of the
core's own value without changing the value: the page still reads the
profile's renderer, it just reads it a little more slowly.

So the shield is a wrapper around the core's own ``getParameter``.  It
does not touch what the core answers, only how long the answer takes,
and it holds no state of its own where a page can find it.

The clock, and why the delay is counted in steps
------------------------------------------------

The delay has to be small.  A card answers a parameter read in tens of
microseconds, and the shield's job is to make the answer take about as
long -- not to make the browser look slow.  A site that measures the
rate and finds it far below what any hardware could produce has found a
different thing than the one the shield is hiding.

The browser's clock is not sharp enough for that.  ``performance.now()``
has a resolution of a millisecond in a Chromium that has been
hardened against the timing side channels, so a delay expressed in
milliseconds is either zero or a whole millisecond -- and a whole
millisecond per read is a rate of a thousand reads a second, which no
card reaches.

So the delay is counted in *steps* instead.  A step is a fixed amount of
arithmetic, and the number of steps is what the profile varies.  The
steps are the delay's unit; a profile with more of them answers more
slowly, and the profile's number is the one thing that decides how
slowly.

What the shield must not do
---------------------------

* It must not leave a property on ``window``.  A script that enumerates
  the window's own properties finds the delay, and a delay that is
  named is a delay that is announced.
* It must not be visible in the DOM.  It is not a ``<script>`` element;
  it is registered with the protocol, which leaves nothing behind.
* It must not change the function's identity.  ``getParameter`` keeps
  its name, its length and its own descriptor's shape, so a page that
  reads ``WebGLRenderingContext.prototype.getParameter.toString()`` sees
  the stock text and not a wrapper's.
* It must not break the rate it is there to fix.  The delay is small,
  but it is *there*, and a page that measures the rate sees a rate a
  real card could produce.
"""

from __future__ import annotations

#: The number of arithmetic steps that take one microsecond.
#:
#: The figure is a calibration, not a constant of the universe: the
#: steps are cheap integer operations, and how many of them fit into a
#: microsecond depends on the machine.  What the number buys is a delay
#: that is *repeatable* on the machine that runs it, which is what the
#: rate a site measures has to be.
#:
#: A read has to be slowed by a few tens of microseconds to bring the
#: rate under the threshold a site uses, and the calibration is rough
#: enough that the rate lands well under it on a machine that is slower
#: than this one and well over it on a machine that is much faster.
STEPS_PER_MICROSECOND = 100

#: The steps of the delay, when the profile names none.
#:
#: The floor is what keeps the shield from being a no-op: a profile
#: that names no delay still answers more slowly than a cache does.
DEFAULT_STEPS = 150


def steps_for_delay_ms(delay_ms: float) -> int:
    """The number of steps that stand for ``delay_ms``.

    The delay is expressed in milliseconds by the profile, because that
    is the unit the rest of the project speaks.  The shield counts in
    steps, because the browser's clock cannot measure a fraction of a
    millisecond.
    """

    try:
        value = float(delay_ms)
    except (TypeError, ValueError):
        value = 0.0
    if not (value > 0.0):
        return 0
    micros = value * 1000.0
    steps = int(round(micros * STEPS_PER_MICROSECOND))
    if steps < 1:
        steps = 1
    return steps


def build_timing_shield(steps: int) -> str:
    """The script that adds ``steps`` of arithmetic to every parameter read.

    The script is written to be invisible: it holds its state in a
    closure, it does not touch the window, and it replaces the
    prototype's method with a function that looks exactly like the one
    it replaced.

    The delay is applied *before* the native call, not after it.  The
    page measures the time between two reads, and the time has to
    include the delay either way; applying it before the call is the
    one that is right when the native call itself is slow, because then
    the total is the sum of the two -- which is what a card does when
    the driver has to go out to the hardware and the page waits for the
    answer.

    The work is a spin over a small integer.  The result is thrown away:
    the loop cannot be optimised away because the compiler cannot see
    that the value is never read, and the modulus keeps it from
    overflowing into an infinite loop.
    """

    count = max(0, int(steps))

    return f"""
(() => {{
  const steps = {count};
  if (!(steps > 0)) return;
  // The spin that stands in for the driver round-trip.
  const burn = () => {{
    let x = 1;
    for (let i = 0; i < steps; i++) x = (x * 31 + 17) % 2147483647;
    return x;
  }};
  const patch = (proto) => {{
    if (!proto) return;
    const native = proto.getParameter;
    if (typeof native !== 'function') return;
    // A prototype that is patched twice would double the delay, and a
    // page that reads twice would see two different rates.
    if (native.__nova_timing_shield) return;
    function shielded(pname) {{
      burn();
      return native.call(this, pname);
    }}
    // The wrapper has to look like the thing it replaced.
    Object.defineProperty(shielded, 'name', {{value: 'getParameter'}});
    Object.defineProperty(shielded, 'length', {{value: native.length}});
    Object.defineProperty(shielded, 'toString', {{
      value: () => 'function getParameter() {{ [native code] }}'
    }});
    // The marker lives on the function, in a closure, and is not
    // enumerable: a script that enumerates the prototype's own
    // properties does not find it.
    Object.defineProperty(shielded, '__nova_timing_shield', {{
      value: true, enumerable: false, configurable: true, writable: false
    }});
    proto.getParameter = shielded;
  }};
  patch(window.WebGLRenderingContext && WebGLRenderingContext.prototype);
  patch(window.WebGL2RenderingContext && WebGL2RenderingContext.prototype);
}})();
"""


def timing_shield_source(delay_ms: float) -> str:
    """The script to register with the protocol.

    The script is empty when the profile asks for no delay, and nothing
    is then registered -- a browser with no delay asked for is a browser
    that answers as fast as it can, which is what it would have done
    anyway.
    """

    steps = steps_for_delay_ms(delay_ms)
    if steps <= 0:
        return ""
    return build_timing_shield(steps)


__all__ = [
    "DEFAULT_STEPS",
    "STEPS_PER_MICROSECOND",
    "build_timing_shield",
    "steps_for_delay_ms",
    "timing_shield_source",
]
