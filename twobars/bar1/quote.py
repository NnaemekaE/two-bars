"""Quoted-span check: a cited span must be present, after normalization, in its source.

Sources by citation:
- a 10-K or 10-Q accession: the committed spans for that filing (data/public/spans.parquet),
  and the XBRL facts that filing reported (a model may quote a fact's value as written);
- an 8-K accession: the official captions of the items that 8-K reports;
- a Wikidata citation: the record's English label.
A span shorter than MIN_SPAN_CHARS is not a receipt and fails. When the filing text for a
cited 10-K or 10-Q has not been fetched and no fact matches, the check is pending (passed is
None), never assumed.

A passing quote check corroborates a sentence; it never verifies one by itself (see
result.CONTENT_CHECKS): a real quote can sit under a sentence that says something else.
"""

from __future__ import annotations

from twobars.bar1.normalize import contains, normalize
from twobars.bar1.result import Check, Evidence
from twobars.generate.schema import Cite
from twobars.snapshot import events as ev8k
from twobars.snapshot import xbrl
from twobars.snapshot.load import CompanySnapshot

MIN_SPAN_CHARS = 12


def fact_lines(company: CompanySnapshot, accession: str) -> list[str]:
    """The XBRL facts a filing reported, one line each, as the fact sheet shows them."""
    f = company.facts_all[company.facts_all["accession"] == accession]
    return [
        f"{r.attribute} | {float(r.value):,.0f} {r.unit} | {xbrl.concept_of(r.method)}"
        for r in f.itertuples()
    ]


def check_quote(company: CompanySnapshot, cite: Cite | None) -> tuple[Check | None, list[Evidence]]:
    if cite is None or not cite.span:
        return None, []
    span = cite.span
    acc = cite.accession
    wikidata = (cite.url and "wikidata.org" in cite.url) or normalize(
        cite.section or ""
    ).startswith("wikidata")
    if wikidata:
        labels = list(company.officers["person"]) if len(company.officers) else []
        ok = any(normalize(span) == normalize(lab) for lab in labels)
        return Check("quote", ok, "span equals a Wikidata label" if ok else "no such label"), []
    if len(normalize(span)) < MIN_SPAN_CHARS:
        return Check("quote", False, f"span too short to be a receipt: {span!r}"), []
    if acc:
        items = ev8k.accession_items(company.events_all, acc)
        if items:
            titles = [ev8k.title(c) for c in items]
            ok = any(contains(t, span) for t in titles)
            detail = "span found in the 8-K item captions" if ok else "span not in the 8-K"
            return Check("quote", ok, detail), []
        spans = company.spans[company.spans["accession"] == acc]
        hit = spans[[contains(t, span) for t in spans["text"]]] if len(spans) else spans
        if len(hit):
            r = hit.iloc[0]
            ev = Evidence("filing span", r["text"], span, r["source_url"], acc)
            return Check("quote", True, f"span found in {r['section']} of {acc}"), [ev]
        if any(contains(line, span) for line in fact_lines(company, acc)):
            return Check("quote", True, f"span found in an XBRL fact reported by {acc}"), []
        if spans.empty:
            return (
                Check("quote", None, f"pending: no committed filing text for {acc}"),
                [],
            )
        return Check("quote", False, f"span not found in the committed text of {acc}"), []
    return Check("quote", False, "a quoted span with no accession to check it against"), []
