"""Quoted-span check: a cited span must be present, after normalization, in its source.

Sources by citation:
- a 10-K or 10-Q accession: the committed spans for that filing (data/public/spans.parquet);
- an 8-K accession: the official captions of the items that 8-K reports;
- a Wikidata citation: the record's English label.
When the filing text for a cited 10-K or 10-Q has not been fetched, the check is pending
(passed is None), never assumed.
"""

from __future__ import annotations

from twobars.bar1.normalize import contains, normalize
from twobars.bar1.result import Check, Evidence
from twobars.generate.schema import Cite
from twobars.snapshot import events as ev8k
from twobars.snapshot.load import CompanySnapshot


def check_quote(company: CompanySnapshot, cite: Cite | None) -> tuple[Check | None, list[Evidence]]:
    if cite is None or not cite.span:
        return None, []
    span = cite.span
    acc = cite.accession
    if cite.url and "wikidata.org" in cite.url:
        labels = list(company.officers["person"]) if len(company.officers) else []
        ok = any(normalize(span) == normalize(lab) for lab in labels)
        return Check("quote", ok, "span equals a Wikidata label" if ok else "no such label"), []
    if acc:
        items = ev8k.accession_items(company.events, acc)
        if items:
            titles = [ev8k.title(c) for c in items]
            ok = any(contains(t, span) for t in titles)
            detail = "span found in the 8-K item captions" if ok else "span not in the 8-K"
            return Check("quote", ok, detail), []
        spans = company.spans[company.spans["accession"] == acc]
        if spans.empty:
            return (
                Check("quote", None, f"pending: no committed filing text for {acc}"),
                [],
            )
        hit = spans[[contains(t, span) for t in spans["text"]]]
        if hit.empty:
            return Check("quote", False, f"span not found in the committed text of {acc}"), []
        r = hit.iloc[0]
        ev = Evidence("filing span", r["text"], span, r["source_url"], acc)
        return Check("quote", True, f"span found in {r['section']} of {acc}"), [ev]
    return Check("quote", False, "a quoted span with no accession to check it against"), []
