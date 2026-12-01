"""The rules that bind the HTTP headers to the rest of the profile.

A browser sends two descriptions of the same thing -- the languages it
has installed and the languages it offers a page in -- and it sends them
in two places: the ``Accept-Language`` header and the
``navigator.languages`` property.  A site that reads both compares
them, and a profile that fills them from two different sources is caught
by the comparison.

The rules in this module live here because they are shared by the
generator, which builds the profile, and by the consistency resolver,
which repairs it.  One rule in one place means the two cannot drift
apart: a repair that rebuilt the header the old way would undo the
generator's work, and the profile would go out with the same
contradiction it had before.

The same reasoning applies to the client hints.  The ``Sec-CH-UA``
family describes the browser, and the version in the hints has to be
the version in the user agent and the version the browser actually is.
"""

from __future__ import annotations

from collections.abc import Sequence

__all__ = [
    "accept_language_from",
    "accept_language_matches",
]


def accept_language_from(languages: Sequence[str]) -> str:
    """Render the ``Accept-Language`` header for a list of locales.

    The header is the mirror of ``navigator.languages``: the same
    locales, in the same order.  The first one carries no quality
    value -- it is the language the page is offered in -- and every one
    after it carries a quality that steps down, which is what Chrome
    does with the list it builds from the installed languages.

    A profile that names one language in the property and another in
    the header is caught by any site that reads both, so the two are
    produced from the same list here.

    Parameters
    ----------
    languages:
        The installed languages, in the order the browser reports them.
        The first entry is the primary language of the device.
    """

    if not languages:
        return ""

    parts: list[str] = [languages[0]]
    for index, locale in enumerate(languages[1:], start=1):
        # Chrome's own ladder: the first language has no quality, the
        # second is 0.9, and every one after it loses a tenth.
        quality = max(0.1, 1.0 - 0.1 * index)
        parts.append(f"{locale};q={quality:.1f}")
    return ",".join(parts)


def accept_language_matches(header: str, languages: Sequence[str]) -> bool:
    """Return whether the header names the same languages as the property.

    The comparison is on the *set* of locales, not on the text: a
    header that spells the same languages in a different order, or with
    different quality values, still describes the same device.  What
    matters is that the header does not name a language the property
    does not, and does not leave one out.
    """

    if not header:
        return not languages

    def locales_of(text: str) -> list[str]:
        names: list[str] = []
        for part in text.split(","):
            name = part.split(";")[0].strip()
            if name:
                names.append(name)
        return names

    return locales_of(header) == list(languages)
