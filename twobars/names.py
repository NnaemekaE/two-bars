"""Display names for companies, derived by rule from the SEC registrant name.

SEC names are often upper case with legal suffixes ("INTEL CORP"). Briefs use a short form
("Intel"). The rule is mechanical so a check can re-derive it: title-case upper-case words,
keep tokens that contain digits ("3M"), drop state tags ("/DE"), then drop one trailing legal
suffix for the short form.
"""

from __future__ import annotations

import re

SUFFIXES = {
    "inc", "inc.", "corp", "corp.", "corporation", "co", "co.", "company", "n.v.", "plc",
    "ltd", "ltd.", "llc", "holdings", "group",
}  # fmt: skip
KEEP_UPPER = {"N.V.", "LLC", "PLC", "II", "III", "US", "USA"}


def _word(w: str) -> str:
    if any(ch.isdigit() for ch in w) or w in KEEP_UPPER or w == "&":
        return w
    if w.isupper():
        return w[:1] + w[1:].lower()
    return w


def display_name(sec_name: str) -> str:
    name = re.sub(r"\s*/[A-Z]{2}/?\s*$", "", sec_name.strip())
    name = re.sub(r"\s+", " ", name).strip(" ,")
    if name.isupper() or name == name.upper():
        name = " ".join(_word(w) for w in name.split(" "))
    return name


def short_name(sec_name: str) -> str:
    words = display_name(sec_name).replace(",", "").split(" ")
    while len(words) > 1 and words[-1].lower() in SUFFIXES:
        words = words[:-1]
    return " ".join(words)


def name_variants(sec_name: str, ticker: str = "") -> list[str]:
    """Every surface form a brief may use for the company (for masking)."""
    out = {sec_name.strip(), display_name(sec_name), short_name(sec_name)}
    if ticker:
        out.add(ticker)
    return sorted((v for v in out if v), key=len, reverse=True)
