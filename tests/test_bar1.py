"""Bar 1 deterministic checks on real snapshot rows, plus FIXTURE rows where the committed data
has none (officer records and filing spans are pending a fetch; see docs/VERIFICATION.md).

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
from twobars.bar1.result import Check, status_from
from twobars.generate.schema import Cite, Claim
from twobars.snapshot import xbrl

INTC = "cik:0000050863"
TEN_K = "0000050863-25-000009"  # fiscal 2024 10-K
EIGHT_K_202 = "0000050863-25-000169"  # 8-K, Item 2.02, October 23, 2025
XBRL_REV = "XBRL us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax FY2024"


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
    early = absence.text.replace("December 31, 2025", "June 30, 2025")
    r = check_claim(intc, "t", absence.model_copy(update={"text": early}))
    assert r.status in ("stale", "failed")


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


def test_quote_pending_without_filing_text_then_checked_with_fixture(intc) -> None:
    span = "FIXTURE quoted words from the annual report"
    cite = Cite(accession=TEN_K, section=XBRL_REV, span=span)
    text = "Revenue for fiscal 2024 was $53.1 billion."
    assert intc.spans.empty
    assert _check(intc, text, cite=cite).status == "unchecked"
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
    r = _check(intc, "Fixture Person Two is chief executive officer.", "person", cite)
    assert r.status == "failed" and "no officer record" in r.reason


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
    assert status_from([ok, Check("citation", True, "ok")])[0] == "verified"


def test_normalize() -> None:
    assert normalize("\u201cA\u201d \u2014 B\u00a0C\u200b") == normalize('"A" - B C')
    assert contains("Results of Operations and Financial Condition", "results of operations")
