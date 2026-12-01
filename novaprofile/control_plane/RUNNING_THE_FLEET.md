# Running the fleet

How to use a fleet of profiles against a site, and what the site will
do when the fleet is run carelessly.

This is written for the operator.  The engineering is in
`novaprofile/core_patch/` and `novaprofile/control_plane/novaprofile/`;
the reasoning behind the measurements is in `STATE.md`.

## The shape of the fleet

A fleet is *N* profiles, each one a separate device, and each one with
its own browser.  They share a machine, a build server and -- if the
operator is not careful -- a network address, and those three shared
things are what a site clusters on.

Every unit therefore needs:

* **its own exit address.**  The site reads the address and groups on
  it.  Two units behind one address are one device to the site.  The
  addresses also have to be in the country the profiles claim: a
  Vietnamese profile behind an address in another country is a
  contradiction, and it is the cheapest contradiction there is.
* **its own place in the fleet.**  The generator takes a `stratum`,
  and the stratum is the unit's place: it is what spreads the units
  across the choice space of every axis that a vendor groups on.
* **its own seed.**  The seed is the unit's identity, and the units
  must not share one.

## The rules

1. **One address per unit, or per small group of units.**  The site
   watches an address that has been used heavily.
2. **A gap between the units.**  Minutes, not seconds.  See the rate
   the site allows in `STATE.md`: roughly forty visits from one
   address inside forty minutes is enough for the site to answer with
   a page that says "Sign In" and shows nothing else.
3. **The unit must be warmed up before it is measured.**  The first
   visit of a browser is the one that looks the most like a browser
   that has just been installed.  A unit that is measured on its first
   visit is a unit whose first impression is the measurement.
4. **The browser is a real browser.**  The profile is a description of
   a device; the browser that carries it is a real Chromium with the
   NOVA core in it.  A stock Chromium with the profile bolted on
   through the protocol is a Chromium that says Android and measures
   like a desktop.

## The score

BrowserScan is a useful instrument because it publishes its own
reasoning: it says which check failed and what the deduction was.
The score is only meaningful when the whole of it is read.

| Score | What it means |
|---|---|
| 100% | every check passed |
| 95% | "Different operating systems (-5)" -- the two halves of the description disagree |
| 90% | two deductions of five |

The deduction that came and went is described in `STATE.md`.  It was
not the profile: it was the client hints, which Chromium sends only
after the server asks, so the same profile sent a different set of
hints from one request to the next.

## Measuring

```bash
# one profile, many times -- this is how the flake was found
python novaprofile/control_plane/scripts/bs_os_flake.py "<proxy>" 8

# every model, once
python novaprofile/control_plane/scripts/bs_preset_sweep.py "<proxy>" 1

# one model, with a long settle
python novaprofile/control_plane/scripts/bs_preset_one.py "<proxy>" <preset-id> 2

# what the wire carried, and what the server answered
python novaprofile/control_plane/scripts/bs_payload_dump.py "<proxy>" 3

# the fleet, before it is ever used
python novaprofile/control_plane/scripts/fleet_mixed_check.py --count 300
python novaprofile/control_plane/scripts/fleet_one_model.py --count 120
```

**A measurement that reads no score has measured nothing.**  The site
answers a blocked address with a page that says "Sign In", and the
script reports no score, which is not the same as a score of zero and
is not the same as a failure.  When the sweep of the models returned
nothing but "Sign In", the address had been used too much.

## What is left

The core patch carries the browser-process half of the client hints
fix, and it needs a rebuilt core:

```bash
python novaprofile/core_patch/build.py build --major 160
```

Until that is built, the protocol writes the hints on every request
and the measurement holds; the core half makes it hold without a
protocol attached, which is what a real operator runs.
