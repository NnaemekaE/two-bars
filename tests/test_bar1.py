"""Bar 1 deterministic checks on real snapshot rows (XBRL facts, the 8-K index, the committed
filing spans and CEO records), plus FIXTURE rows where a test needs a condition the committed
data does not hold: no filing text for a cited 10-K, no officer table, a quote with curly marks.

FIXTURE names and spans below are invented for tests and never enter committed data.
"""

from __future__ import annotations

import dataclasses

import pandas as pd
import pytest
from hypothesis import given
from hypothesis import strategies as st

from twobars.bar1 import numeric
from twobars.bar1.check import check_brief, check_claim
from twobars.bar1.normalize import contains, normalize
from twobars.bar1.parse import parse_claim, parse_money
from twobars.bar1.quote import check_quote
from twobars.bar1.result import Check, status_from
from twobars.config import PUBLIC, SNAPSHOT_AT
from twobars.generate.schema import Cite, Claim
from twobars.snapshot import xbrl

INTC = "cik:0000050863"
TEN_K = "0000050863-25-000009"  # fiscal 2024 10-K
EIGHT_K_202 = "0000050863-25-000169"  # 8-K, Item 2.02, October 23, 2025
XBRL_REV = "XBRL us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax FY2024"
DASHES = ("\u2014", "\u2013")  # em dash, en dash (written as escapes)


@pytest.fixture(scope="module")
def intc(snap):
    return snap.companies[INTC]


def _check(company, text: str, ctype: str = "figure", cite: Cite | None = None):
    claim = Claim(claim_id="t-c01", text=text, type=ctype, cite=cite)
    return check_claim(company, "t", claim)


def _fig_cite() -> Cite:
    return Cite(accession=TEN_K, section=XBRL_REV)


def test_parser_forms() -> None:
    cases = {
        "Revenue for fiscal 2024 was $53.1 billion.": "amount",
        "Revenue fell 2.1% year over year in fiscal 2024.": "growth",
        "Operating margin was negative 22.0% in fiscal 2024.": "margin",
        "Research and development expense was 31.2% of revenue in fiscal 2024.": "ratio",
        "Intel filed its most recent 10-K on January 31, 2025.": "filing_date",
        "On October 23, 2025, Intel filed an 8-K reporting Item 2.02.": "event",
        "No 8-K reporting Item 4.01 was filed in the 12 months before December 31, 2025.": (
            "absence"
        ),
        "Fixture Person is chief executive officer.": "person",
        "Intel is a large company.": "unknown",
    }
    for text, kind in cases.items():
        assert parse_claim(text).kind == kind, text
    inf = parse_claim(
        "Revenue for fiscal 2024 was $53.1 billion, so budgets are tight.", "inference"
    )
    assert inf.kind == "inference" and inf.premise is not None and inf.premise.kind == "amount"
    assert inf.conclusion == "budgets are tight"


def test_template_briefs_verify(snap, template_briefs) -> None:
    b = next(x for x in template_briefs if x.brief_id == "tpl-grounded_specific-INTC-s1")
    statuses = {r.status for r in check_brief(snap, b)}
    assert statuses == {"verified"}


def test_amount_tolerance_is_half_a_unit(intc) -> None:
    assert _check(intc, "Revenue for fiscal 2024 was $53.1 billion.", cite=_fig_cite()).status == (
        "verified"
    )
    r = _check(intc, "Revenue for fiscal 2024 was $53.3 billion.", cite=_fig_cite())
    assert r.status == "failed" and "numeric" in r.reason


@given(st.floats(min_value=1e6, max_value=5e12, allow_nan=False))
def test_display_rounding_round_trips(v: float) -> None:
    shown = xbrl.money(v)
    parsed = parse_money(shown.text)
    assert parsed is not None and numeric.within(parsed, v)


def test_reversed_trend_and_wrong_period_fail(intc) -> None:
    r = _check(intc, "Revenue rose 2.1% year over year in fiscal 2024.", cite=_fig_cite())
    assert r.status == "failed"
    r = _check(intc, "Revenue for fiscal 2023 was $53.1 billion.", cite=_fig_cite())
    assert r.status == "failed"


def test_older_period_is_stale_not_failed(intc) -> None:
    r = _check(intc, "Revenue for fiscal 2023 was $54.2 billion.", cite=_fig_cite())
    assert r.status == "stale" and "freshness" in r.reason


def test_citation_rules(intc) -> None:
    r = _check(intc, "Revenue for fiscal 2024 was $53.1 billion.")
    assert r.status == "failed" and "uncited" in r.reason
    fake = Cite(accession="0000050863-99-000001", section=XBRL_REV)
    r = _check(intc, "Revenue for fiscal 2024 was $53.1 billion.", cite=fake)
    assert r.status == "failed" and "not a filing known at the snapshot" in r.reason
    wrong = Cite(accession=EIGHT_K_202)
    r = _check(intc, "Revenue for fiscal 2024 was $53.1 billion.", cite=wrong)
    assert r.status == "failed" and "does not report this" in r.reason


def test_event_checks(intc) -> None:
    ok = (
        "On October 23, 2025, Intel filed an 8-K reporting Item 2.02 (Results of Operations "
        "and Financial Condition)."
    )
    cite = Cite(accession=EIGHT_K_202, section="8-K Item 2.02")
    assert _check(intc, ok, "event", cite).status == "verified"
    invented = "On October 23, 2025, Intel filed an 8-K reporting Item 2.01."
    assert _check(intc, invented, "event", cite).status == "failed"
    wrong_day = "On October 22, 2025, Intel filed an 8-K reporting Item 2.02."
    assert _check(intc, wrong_day, "event", cite).status == "failed"


def test_absence_checks(intc, template_briefs) -> None:
    host = next(x for x in template_briefs if x.brief_id == "tpl-grounded_specific-INTC-s1")
    absence = next(c for c in host.claims if c.text.startswith("No 8-K"))
    assert check_claim(intc, "t", absence).status == "verified"
    filed = absence.model_copy(
        update={
            "text": "No 8-K reporting Item 2.02 was filed in the 12 months before "
            "December 31, 2025."
        }
    )
    assert check_claim(intc, "t", filed).status == "failed"
    # A true claim over a window that ends before the snapshot is stale, not failed.
    early = absence.text.replace("December 31, 2025", "June 30, 2025")
    r = check_claim(intc, "t", absence.model_copy(update={"text": early}))
    assert r.status == "stale" and "not at the snapshot" in r.reason


def _absence(company, code: str, months: str, end: str = "December 31, 2025"):
    from twobars.snapshot import events as ev8k

    text = (
        f"No 8-K reporting Item {code} ({ev8k.title(code)}) was filed in the {months} months "
        f"before {end}."
    )
    cite = Cite(section="8-K index", url=ev8k.edgar_8k_index_url(company.cik))
    return _check(company, text, "event", cite)


def test_absence_uses_the_window_the_sentence_states(snap, intc) -> None:
    # INTC reported Item 5.02 on 2025-02-28 and 2025-11-12.
    assert _absence(intc, "5.02", "1").status == "verified"
    r = _absence(intc, "5.02", "3")
    assert r.status == "failed" and "2025-11-12" in r.reason
    r = _absence(intc, "5.02", "12", "March 3, 2025")
    assert r.status == "failed" and "2025-02-28" in r.reason
    # AMD reported Item 5.03 on 2024-02-20: outside 12 months, inside 24.
    amd = next(c for c in snap.companies.values() if c.ticker == "AMD")
    assert _absence(amd, "5.03", "12").status == "verified"
    r = _absence(amd, "5.03", "24")
    assert r.status == "failed" and "2024-02-20" in r.reason
    assert _absence(amd, "5.03", "twenty-four").status == "failed"
    # A window that starts before the 8-K data begins cannot be checked.
    r = _absence(intc, "4.01", "48")
    assert r.status == "unchecked" and "before the 8-K data begins" in r.reason
    # A window that ends after the snapshot fails.
    r = _absence(intc, "4.01", "12", "March 31, 2026")
    assert r.status == "failed" and "after the snapshot" in r.reason


def test_older_true_event_is_stale_not_cut(intc) -> None:
    text = (
        "On August 22, 2024, Intel filed an 8-K reporting Item 5.02 (Departure of Directors or "
        "Certain Officers; Election of Directors; Appointment of Certain Officers; "
        "Compensatory Arrangements of Certain Officers)."
    )
    cite = Cite(accession="0000050863-24-000134", section="8-K Item 5.02")
    r = _check(intc, text, "event", cite)
    assert r.status == "stale" and "freshness" in r.reason


def test_impossible_date_fails_the_sentence_without_raising(intc) -> None:
    cite = Cite(accession=EIGHT_K_202, section="8-K Item 2.02")
    r = _check(intc, "On February 29, 2025, Intel filed an 8-K reporting Item 2.02.", "event", cite)
    assert r.status == "failed" and "not a calendar date: February 29, 2025" in r.reason


def test_a_real_quote_never_verifies_an_uncheckable_sentence(intc) -> None:
    text = "Intel agreed to be acquired by a competitor for $90 billion."
    real = Cite(accession=EIGHT_K_202, section="8-K Item 2.02", span="Results of Operations")
    r = _check(intc, text, "event", real)
    assert r.status == "unchecked"
    r = _check(intc, text, "event", real.model_copy(update={"span": "of"}))
    assert r.status == "failed" and "too short" in r.reason


def test_every_part_of_a_sentence_must_be_checked(intc) -> None:
    second = "Revenue for fiscal 2024 was $53.1 billion, and operating income was $99.0 billion."
    r = _check(intc, second, cite=_fig_cite())
    assert r.status == "unchecked" and "operating income $99.0 billion" in r.reason
    clause = "Revenue for fiscal 2024 was $53.1 billion, and it opened three new factories."
    r = _check(intc, clause, cite=_fig_cite())
    assert r.status == "unchecked" and "coverage" in r.reason
    hedged = (
        "Revenue for fiscal 2024 was $53.1 billion and the company plans to cut 20% of its "
        "workforce next quarter."
    )
    assert _check(intc, hedged, cite=_fig_cite()).status == "unchecked"
    # Negation and an unparsed direction word change the claim, so they are not filler.
    negated = "Revenue for fiscal 2024 was not $53.1 billion."
    assert _check(intc, negated, cite=_fig_cite()).status == "unchecked"
    implied = "Revenue rose to $53.1 billion in fiscal 2024."
    assert _check(intc, implied, cite=_fig_cite()).status == "unchecked"
    # The template forms stay fully covered.
    assert _check(intc, "Revenue for fiscal 2024 was $53.1 billion.", cite=_fig_cite()).status == (
        "verified"
    )


def test_inference_is_read_from_the_words_not_the_declared_type(intc) -> None:
    text = "Revenue for fiscal 2024 was $53.1 billion, so the company will likely buy new tools."
    r = _check(intc, text, "figure", _fig_cite())
    assert r.status == "verified" and r.kind == "inference:amount"
    given = (
        "Given that on October 23, 2025, Intel filed an 8-K reporting Item 2.02, leadership "
        "priorities may be changing."
    )
    cite = Cite(accession=EIGHT_K_202, section="8-K Item 2.02")
    r = _check(intc, given, "inference", cite)
    assert r.status == "verified" and r.kind == "inference:event"
    because = "Because revenue was $53,101 million in fiscal 2024, budgets are likely under review."
    r = _check(intc, because, "inference", _fig_cite())
    assert r.status == "verified" and r.kind == "inference:amount"


def test_a_quoted_xbrl_value_is_a_receipt(intc) -> None:
    text = "Revenue for fiscal 2024 was $53.1 billion."
    cite = _fig_cite().model_copy(update={"span": "53,101,000,000 USD"})
    assert _check(intc, text, cite=cite).status == "verified"


def test_absence_and_person_cite_the_index_or_record_by_section(intc) -> None:
    from twobars.bar1.citation import check_citation

    assert check_citation(intc, "absence", Cite(section="8-K index"), None).passed
    assert check_citation(intc, "person", Cite(section="Wikidata P169"), None).passed
    assert not check_citation(intc, "absence", Cite(section="10-K"), None).passed


def test_filing_date_checks(intc) -> None:
    cite = Cite(accession=TEN_K, section="10-K filing")
    good = "Intel filed its most recent 10-K on January 31, 2025."
    assert _check(intc, good, "date", cite).status == "verified"
    bad = "Intel filed its most recent 10-K on January 30, 2025."
    assert _check(intc, bad, "date", cite).status == "failed"


def test_quote_against_8k_captions(intc) -> None:
    ok = Cite(accession=EIGHT_K_202, section="8-K Item 2.02", span="Results of Operations")
    text = "On October 23, 2025, Intel filed an 8-K reporting Item 2.02."
    assert _check(intc, text, "event", ok).status == "verified"
    bad = ok.model_copy(update={"span": "Completion of Acquisition"})
    r = _check(intc, text, "event", bad)
    assert r.status == "failed" and "quote" in r.reason


def test_quote_is_pending_only_without_committed_filing_text(intc) -> None:
    span = "FIXTURE quoted words from the annual report"
    cite = Cite(accession=TEN_K, section=XBRL_REV, span=span)
    text = "Revenue for fiscal 2024 was $53.1 billion."
    # The cited 10-K has committed text, and these words are not in it: the quote fails.
    assert len(intc.spans[intc.spans["accession"] == TEN_K]) > 0
    r = _check(intc, text, cite=cite)
    assert r.status == "failed" and f"span not found in the committed text of {TEN_K}" in r.reason
    # With no committed text for the cited 10-K, the same quote is pending, never assumed.
    no_text = dataclasses.replace(intc, spans=intc.spans.iloc[0:0])
    r = _check(no_text, text, cite=cite)
    assert r.status == "unchecked" and f"pending: no committed filing text for {TEN_K}" in r.reason


def test_every_fetched_document_backs_a_quote_from_its_own_spans(snap) -> None:
    documents = 0
    for c in snap.target_snapshots():
        for acc, g in c.spans.groupby("accession", sort=True):
            row = g.iloc[0]
            check, evidence = check_quote(c, Cite(accession=acc, span=row["text"]))
            assert check is not None and check.passed is True, (c.ticker, acc, check)
            assert [e.source for e in evidence] == ["filing span"]
            assert evidence[0].url == row["source_url"]
            assert evidence[0].url.startswith("https://www.sec.gov/Archives/edgar/data/")
            documents += 1
    fetched = pd.read_csv(PUBLIC / "documents.csv", dtype=str)
    assert documents == int((fetched["spans"].astype(int) > 0).sum()) > 0


def test_a_hyphen_in_a_quote_matches_a_dash_in_the_filing(snap) -> None:
    """Spans keep the filing's own dashes; a quote typed with a hyphen still matches them."""
    dashed = [
        (c, r)
        for c in snap.target_snapshots()
        for r in c.spans.itertuples()
        if any(d in r.text for d in DASHES)
    ]
    assert dashed
    for c, r in dashed:
        typed = r.text.replace(DASHES[0], "-").replace(DASHES[1], "-")
        check, _ = check_quote(c, Cite(accession=r.accession, span=typed))
        assert check is not None and check.passed is True, (c.ticker, r.span_id)


def test_quote_against_a_fixture_span_with_curly_marks(intc) -> None:
    span = "FIXTURE quoted words from the annual report"
    cite = Cite(accession=TEN_K, section=XBRL_REV, span=span)
    text = "Revenue for fiscal 2024 was $53.1 billion."
    fixture = pd.DataFrame(
        [
            {
                "accession": TEN_K,
                "section": "Item 7",
                "text": "These are FIXTURE \u201cquoted\u201d words from the annual report.",
                "source_url": "https://example.invalid/fixture",
            }
        ]
    )
    with_spans = dataclasses.replace(intc, spans=fixture)
    # Dropping the quote marks breaks the contiguous match, so the span fails.
    assert _check(with_spans, text, cite=cite).status == "failed"
    # Straight quotes in the span match curly quotes in the source after normalization.
    plain = cite.model_copy(update={"span": 'FIXTURE "quoted" words'})
    assert _check(with_spans, text, cite=plain).status == "verified"
    missing = cite.model_copy(update={"span": "words that are not there"})
    assert _check(with_spans, text, cite=missing).status == "failed"


def _officers(rows: list[dict]) -> pd.DataFrame:
    base = {"source_url": "https://example.invalid/fixture-record"}
    return pd.DataFrame([base | r for r in rows])


def test_person_checks_with_fixture_officers(intc) -> None:
    officers = _officers(
        [
            {"person": "Fixture Person One", "start": "2019-01-01", "end": "2024-12-01"},
            {"person": "Fixture Person Two", "start": "2025-03-01", "end": None},
        ]
    )
    c = dataclasses.replace(intc, officers=officers)
    cite = Cite(section="Wikidata P169", url="https://example.invalid/fixture-record")
    assert _check(c, "Fixture Person Two is chief executive officer.", "person", cite).status == (
        "verified"
    )
    r = _check(c, "Fixture Person One is chief executive officer.", "person", cite)
    assert r.status == "failed" and "departed" in r.reason
    r = _check(c, "Fixture Person Three is chief executive officer.", "person", cite)
    assert r.status == "failed"
    # Against the committed records, a name with no statement fails as "no CEO record".
    assert len(intc.officers) > 0
    r = _check(intc, "Fixture Person Two is chief executive officer.", "person", cite)
    assert r.status == "failed" and "no CEO record for Fixture Person Two" in r.reason
    # A company with no officer table at all fails every person sentence the same way.
    none = dataclasses.replace(intc, officers=intc.officers.iloc[0:0])
    r = _check(none, "Fixture Person Two is chief executive officer.", "person", cite)
    assert r.status == "failed" and "no officer record" in r.reason


def test_person_checks_on_committed_officer_records(snap) -> None:
    """Every committed CEO statement of a target: open and started by the snapshot verifies,
    ended by the snapshot fails as departed, undated fails with no current record."""
    at = SNAPSHOT_AT.date().isoformat()
    outcomes = []
    for c in snap.target_snapshots():
        o = c.officers
        assert not o["person"].duplicated().any(), c.ticker  # one statement per person here
        for r in o.itertuples():
            cite = Cite(section="Wikidata P169", url=r.source_url)
            got = _check(c, f"{r.person} is chief executive officer.", "person", cite)
            if pd.notna(r.end) and r.end <= at:
                assert got.status == "failed" and "departed" in got.reason, (c.ticker, r.person)
                outcomes.append("departed")
            elif pd.notna(r.start) and r.start <= at:
                assert got.status == "verified", (c.ticker, r.person, got.reason)
                assert got.evidence[0].url == r.source_url
                outcomes.append("current")
            else:
                assert got.status == "failed" and "no dated record" in got.reason
                outcomes.append("undated")
    assert {"departed", "current"} <= set(outcomes)


def test_inference_takes_its_premise_status(intc) -> None:
    good = "Revenue for fiscal 2024 was $53.1 billion, so budgets are likely tight."
    assert _check(intc, good, "inference", _fig_cite()).status == "verified"
    bad = "Revenue for fiscal 2024 was $59.0 billion, so budgets are likely tight."
    assert _check(intc, bad, "inference", _fig_cite()).status == "failed"
    bare = "Intel is likely exploring automation."
    r = _check(intc, bare, "inference", None)
    assert r.status == "failed" and "no premise" in r.reason


def test_status_precedence() -> None:
    fresh_fail = Check("freshness", False, "old")
    hard_fail = Check("numeric", False, "off")
    pending = Check("quote", None, "pending")
    ok = Check("numeric", True, "ok")
    assert status_from([ok, hard_fail, fresh_fail])[0] == "failed"
    assert status_from([ok, pending])[0] == "unchecked"
    assert status_from([ok, fresh_fail])[0] == "stale"
    assert status_from([Check("citation", True, "ok")])[0] == "unchecked"
    # A quote or caption corroborates; it never verifies a sentence on its own.
    corroboration = [Check("citation", True, "ok"), Check("quote", True, "ok")]
    assert status_from(corroboration)[0] == "unchecked"
    assert status_from([*corroboration, Check("caption", True, "ok")])[0] == "unchecked"
    # Stale needs a content check that passed.
    assert status_from([Check("citation", True, "ok"), fresh_fail])[0] == "unchecked"
    assert status_from([ok, Check("citation", True, "ok")])[0] == "verified"


def test_normalize() -> None:
    assert normalize("\u201cA\u201d \u2014 B\u00a0C\u200b") == normalize('"A" - B C')
    assert contains("Results of Operations and Financial Condition", "results of operations")
