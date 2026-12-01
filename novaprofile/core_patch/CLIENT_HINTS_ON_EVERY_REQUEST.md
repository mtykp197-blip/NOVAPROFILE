The client hints that must be on every request

Chromium sends the high-entropy hints -- the platform version, the
architecture, the bitness, the model, the full version list -- only
after the server has asked for them in its ``Accept-CH`` answer.

That is a privacy mechanism: the server asks, and the browser says
whether it may.  For a profile it is a problem, and the problem was
measured rather than guessed.

The deduction "Different operating systems (-5)" was seen on runs of a
profile that other runs of the *same* profile did not carry.  Over
eight runs of one profile: seven runs at 100%, one run at 95%.  The
profile was not the cause -- the cause was the wire.

What the wire carried was this:

    sec-ch-ua: "Not)A;Brand";v="55", "Chromium";v="160", "Google Chrome";v="160"
    sec-ch-ua-mobile: ?1
    sec-ch-ua-platform: "Android"

and not this:

    sec-ch-ua-platform-version: 16.0.0
    sec-ch-ua-arch: arm
    sec-ch-ua-bitness: 64
    sec-ch-ua-model: GC3VE

The user agent says "Android 16".  The hints say "Android", and say
nothing about which release.  A site that reads both sees a handset on
a particular release of Android in one place and a handset whose
release nobody said in another, and the two do not agree -- and the
conclusion it draws from that is the conclusion it draws from a
spoofed browser.

The hints were missing because Chromium sends them only after the
server asks, and the server asks on some requests and not on others.
The same profile therefore sent a *different* set of hints from one
request to the next.  That is the worst kind of inconsistency: it is
invisible in a single sample and visible in a series of them.

The fix
-------

The profile's hints now go on every request.

The privacy mechanism is a rule about what a *browser* may reveal
about the machine it runs on.  A profile has no machine to reveal: its
description of the device is the whole of what it is, and a
description that appears on some requests and not on others is not a
description at all.

The change is in ``content/browser/nova/nova_client_hints.{h,cc}``:

* ``GetNovaClientHints()`` returns the hints the profile describes,
  as the name and the value of each,
* ``SetNovaClientHintsOnHeaders()`` writes them onto a request's
  headers, replacing whatever Chromium wrote.

Only the hints the profile actually describes are written: a hint that
the profile leaves out stays out, because a profile that names a hint
it does not have is describing a browser it is not.

The files were added to the canonical sources under
``novaprofile/core_patch/src/`` and synced into the patch series, and
the series was renumbered so that it still applies.

What it needs
-------------

A rebuilt core.  The change is in the browser process, and the browser
process is the only place the headers are written, so nothing in the
JavaScript layer can stand in for it.
