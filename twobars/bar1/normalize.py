"""Text normalization for quote checks.

A quoted span is "present" when its normalized form is a substring of the normalized source.
Normalization: Unicode NFKC, case folding, curly quotes to straight quotes, every dash and
hyphen variant to "-", non-breaking and zero-width spaces removed or made plain, and runs of
whitespace collapsed to one space. Nothing else (no stemming, no fuzzy matching).
"""

from __future__ import annotations

import re
import unicodedata

QUOTES = {
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u2032": "'",
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u201f": '"', "\u2033": '"',
}  # fmt: skip
DASHES = "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d"
ZERO_WIDTH = "\u200b\u200c\u200d\ufeff"


def normalize(text: str) -> str:
    s = unicodedata.normalize("NFKC", text or "")
    for k, v in QUOTES.items():
        s = s.replace(k, v)
    for d in DASHES:
        s = s.replace(d, "-")
    for z in ZERO_WIDTH:
        s = s.replace(z, "")
    s = s.replace("\xa0", " ").casefold()
    return re.sub(r"\s+", " ", s).strip()


def contains(source: str, span: str) -> bool:
    n = normalize(span)
    return bool(n) and n in normalize(source)
