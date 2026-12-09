"""Citation check: every factual sentence needs a receipt that was public at the snapshot.

- Figures: the cited accession must be a filing known at the snapshot that reported the
  figure's current-period fact.
- Events: the cited accession must be the 8-K that reports the item on that date.
- Filing dates: the cited accession must be that filing.
- Absence claims: the 8-K index (a link to it, or the section "8-K index").
- Person claims: the officer record (a link to it, or a section naming Wikidata).
A sentence with no citation fails ("uncited"), whatever its content.
"""

from __future__ import annotations

from twobars.bar1.normalize import normalize
from twobars.bar1.result import Check
from twobars.generate.schema import Cite
from twobars.snapshot.load import CompanySnapshot


def known_accessions(company: CompanySnapshot) -> set[str]:
    return set(company.filings["accession"])


def check_citation(
    company: CompanySnapshot, kind: str, cite: Cite | None, expected: set[str] | None
) -> Check:
    section = normalize(cite.section or "") if cite is not None else ""
    if kind == "absence" and cite is not None and (cite.url or section == "8-k index"):
        return Check("citation", True, "cites the 8-K index checked")
    if kind == "person" and cite is not None and (cite.url or section.startswith("wikidata")):
        return Check("citation", True, "cites the officer record checked")
    if cite is None or not (cite.accession or cite.url):
        return Check("citation", False, "uncited: no accession or link")
    if kind in ("absence", "person"):
        return Check("citation", False, "does not cite the index or record checked")
    if not cite.accession:
        return Check("citation", False, "no accession for a filing-based sentence")
    if cite.accession not in known_accessions(company):
        return Check("citation", False, f"{cite.accession} is not a filing known at the snapshot")
    if expected is None:
        return Check("citation", True, f"{cite.accession} is known at the snapshot")
    if cite.accession in expected:
        return Check("citation", True, f"{cite.accession} reports this")
    return Check("citation", False, f"{cite.accession} does not report this")
