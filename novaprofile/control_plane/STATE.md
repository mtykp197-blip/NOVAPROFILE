# The state of the fleet

This is where the work stands, what was measured, and what a reader
has to build to reproduce the measurement.  It is written for the
person who picks the project up next, not for a visitor.

## What the project is

A fleet of browser profiles for the same site, built on a fork of
Chromium, so that no two units of the fleet are the same device to a
site that compares them.

The unit of the fleet is the *profile*: a description of a device -- a
handset -- that the browser reports.  The description is written into
the core, the JavaScript layer and the headers, and it has to be the
same description in every one of those places.

## The three ways a fleet fails

1. **The units collide.**  Two units report the same canvas hash, or
   the same audio fingerprint, or the same sensor readings.  A site
   that compares one pair of readings sees one device.

2. **A unit contradicts itself.**  The user agent says Android 16 and
   the client hints say only "Android".  The locale list carries a tag
   no device has.  The firmware build is older than the release of
   Android it claims to be.  A site that reads two halves of the same
   description sees a browser that was assembled rather than installed.

3. **The unit contradicts the network.**  The exit address belongs to
   a data centre, the time zone belongs to another country, the
   language belongs to a third.  A site that reads the address and
   the time zone sees a device that cannot exist.

The first is a property of the *fleet*: it needs more than one unit to
show.  The second and the third are properties of the *unit*: they
show on a single visit.

## What the guard compares

The guard does not compare the axes one by one.  It compares the
*groups* of axes a vendor reads together.

This is the part that was got wrong at first.  A guard that compares
per-axis signatures hands out a fleet that a single vendor clusters
into one device: two units of the same handset model share the GPU,
the panel, the Chrome build, the time zone and the locale -- in
reality, that is what a factory produces -- and a vendor that clusters
on `(gpu, panel, chrome, tz, locale)` sees one device no matter how
many units the fleet has.

So the guard has ten groups, and a unit collides when it shares a
group with a unit that is already in the fleet.  The groups are chosen
so that the axes in one group are the axes a vendor reads together,
and the axes that really differ between two units of the same model --
the canvas hash, the audio fingerprint, the sensor readings, the
storage estimate -- are the ones that separate them.

The comparison is done by the Rust sidecar, and the control plane
keeps an in-process implementation as a fallback.  The two have to
agree exactly: a signature that differs between them is a collision
one of them sees and the other does not, which is the worst kind of
bug.

They agreed exactly only after a bug was found.  The engine that
renders a number read the number as a float, and a float that has
been through a JSON round trip has lost the last digit -- the epsilon
of a profile, `3.552713678800501e-15`, came back as
`3.552713678800501e-16`.  The two engines therefore computed
different signatures for the *full* group, which is the group that
sees everything.  The engine now reads the text the document carried.

## What was measured

| Measurement | Result |
|---|---|
| Python tests | 21 pass |
| Rust tests | 15 pass |
| 300 profiles over 11 models, 1800 group signatures | no collision |
| 120 units of one model, 720 group signatures | no collision |
| Python against Rust, 6 presets, 10 groups each | 0 differences |
| BrowserScan, one profile, 8 runs | 7 at 100%, 1 at 95% |
| BrowserScan, one profile, 8 runs, after the fix | 8 at 100% |
| BrowserScan, one profile, 6 runs, second proxy, after the fix | 6 at 100% |

The last three rows are the interesting ones.

## The deduction that came and went

BrowserScan takes five points off a profile that it believes describes
two different operating systems.  It was seen on runs of a profile
that other runs of the *same* profile did not carry: over eight runs of
one profile, seven scored 100% and one scored 95%.

The profile was not the cause.  The wire was.

What the wire carried was this:

```
sec-ch-ua: "Not)A;Brand";v="55", "Chromium";v="160", "Google Chrome";v="160"
sec-ch-ua-mobile: ?1
sec-ch-ua-platform: "Android"
```

and not this:

```
sec-ch-ua-platform-version: 16.0.0
sec-ch-ua-arch: arm
sec-ch-ua-bitness: 64
sec-ch-ua-model: GC3VE
```

The user agent says "Android 16".  The hints say "Android", and say
nothing about which release.  A site that reads both sees a handset on
a particular release of Android in one place and a handset whose
release nobody said in another, and the two do not agree.

The hints were missing because Chromium sends the high-entropy hints
only after the server has asked for them in its `Accept-CH` answer, and
the server asks on some requests and not on others.  The same profile
therefore sent a *different* set of hints from one request to the next.
That is the worst kind of inconsistency: invisible in a single sample,
visible in a series of them.

Two fixes, one for each layer:

* the protocol writes the profile's hints onto every request of every
  target, through `Network.setExtraHTTPHeaders`, taking the values
  from the same metadata the user agent override carries, so the header
  and the page read the same numbers.  This one works without a
  rebuilt core.
* the browser process writes them too, in
  `content/browser/nova/nova_client_hints.{h,cc}`.  This one needs a
  rebuilt core and is the one that ships.

## The proxies

The measurements above were taken through the Viettel SOCKS5 proxies,
each of which has its own exit address:

| Proxy | Exit address |
|---|---|
| `s8.poolviettel.com:20003` | `118.71.203.78` |
| `s8.poolviettel.com:20001` | `14.186.20.142` |

Two exit addresses in two provinces is what a fleet wants: a site that
clusters on the address sees two devices.

### The rate the site allows

Both addresses were blocked by the end of the session.

BrowserScan does not refuse a request outright: it answers with a page
that says "Sign In" and nothing else, and the score is not on the page
because there is no score to show.  A measurement that reads such a
page reports no score at all, which is what a run of the sweep did
once the address had been used enough.

The limit was reached after roughly forty visits from one address
inside forty minutes.  The fleet therefore cannot run its units from
one address, and cannot run them one after another either.

What a fleet wants is:

* **an address per unit**, or at least an address per small group of
  units -- the site clusters on the exit address, so two units behind
  one address are two units of one device to it,
* **a gap between the units**, measured in minutes rather than
  seconds, and
* **more addresses than units**, because an address that has been used
  heavily is an address the site watches.

This is not a property of the profile.  It is a property of the
network the fleet runs on, and no amount of work on the fingerprint
changes it.

## To build the core

The core is a Chromium fork and it is built on Linux against the
Android NDK.  Chromium's own build configuration refuses an Android
target on a Windows host, so the build happens elsewhere:

```bash
python novaprofile/core_patch/build.py build --major 160
```

`novaprofile/core_patch/BUILDING.md` has the details, including the
Windows test bench that proves the patch compiles.

## To measure it

```bash
# one profile, many times
python novaprofile/control_plane/scripts/bs_os_flake.py "<proxy>" 8

# every model, once
python novaprofile/control_plane/scripts/bs_preset_sweep.py "<proxy>" 1

# what the wire carried
python novaprofile/control_plane/scripts/bs_payload_dump.py "<proxy>" 1

# the fleet
python novaprofile/control_plane/scripts/fleet_mixed_check.py --count 300
python novaprofile/control_plane/scripts/fleet_one_model.py --count 120
```

The scripts under `novaprofile/control_plane/scripts/` are diagnostics:
they exist to answer a question that was asked of the running browser,
and they are kept because the next question will be the same shape.
