"""Recompute every figure from XBRL facts known at the snapshot.

A sentence passes when its number matches the fact for the attribute and fiscal period it
names, within the tolerance its own rounding implies (half a unit in the last digit shown).
Units are US dollars for amounts and percentage points for percentages. Derived figures
(growth, operating margin, share of revenue) are recomputed from the underlying facts and the
arithmetic is kept for the "Show the math" verb.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from twobars.bar1.parse import Number, Parsed, PeriodRef
from twobars.bar1.result import Check, Evidence
from twobars.periods import Period
from twobars.snapshot import xbrl
from twobars.snapshot.load import CompanySnapshot

KIND_OF = {
    "annual": "annual",
    "latest_annual": "annual",
    "quarter": "quarter",
    "latest_quarter": "quarter",
    "instant": "instant",
}
EPS = 1e-9


@dataclass
class FigureCheck:
    checks: list[Check]
    period: Period | None
    attribute: str | None
    evidence: list[Evidence]
    math: str | None
    reported_by: set[str]  # accessions that reported the current-period fact(s)


def resolve(company: CompanySnapshot, attribute: str, ref: PeriodRef) -> Period | None:
    kind = KIND_OF[ref.kind]
    periods = company.periods(attribute, kind)
    if ref.kind.startswith("latest"):
        return periods[-1] if periods else None
    for p in periods:
        if kind == "annual" and p.fiscal_year == ref.fiscal_year:
            return p
        if kind == "quarter" and p.fiscal_year == ref.fiscal_year and p.quarter == ref.quarter:
            return p
        if kind == "instant" and p.end == ref.date:
            return p
    return None


def within(claimed: Number, actual: float) -> bool:
    return abs(claimed.value - actual) <= claimed.tolerance + EPS * max(1.0, abs(actual))


def reporters(company: CompanySnapshot, attribute: str, period: Period) -> set[str]:
    f = company.facts_all
    starts = f["period_start"].map(lambda x: None if x is None or pd.isna(x) else str(x)[:10])
    ends = f["period_end"].map(lambda x: str(x)[:10])
    mask = (
        (f["attribute"] == attribute)
        & (ends == period.end.isoformat())
        & (starts == (period.start.isoformat() if period.start else None))
    )
    return set(f.loc[mask, "accession"])


def _evidence(company: CompanySnapshot, row: pd.Series, highlight: str | None) -> Evidence:
    url = row["source_url"] if str(row["source_url"]).startswith("http") else None
    concept = xbrl.concept_of(row["method"])
    data_url = xbrl.concept_url(company.cik, concept) if concept else None
    return Evidence("XBRL fact", xbrl.fact_card(row), highlight, url, row["accession"], data_url)


def _fmt_b(v: float) -> str:
    return f"{v / 1e9:,.3f}B" if abs(v) >= 1e9 else f"{v / 1e6:,.1f}M"


def check_figure(company: CompanySnapshot, p: Parsed) -> FigureCheck:
    assert p.attribute is not None and p.period is not None
    attr = "operating_income" if p.kind == "margin" else p.attribute
    period = resolve(company, attr, p.period)
    if period is None:
        return FigureCheck(
            [
                Check(
                    "numeric",
                    False,
                    f"no {attr} value for {p.period.label()} known at the snapshot",
                )
            ],
            None,
            attr,
            [],
            None,
            set(),
        )
    row = company.fact(attr, period)
    assert row is not None
    value = float(row["value"])
    reported = reporters(company, attr, period)
    if p.kind == "amount":
        assert p.money is not None
        ok = within(p.money, value)
        detail = (
            f"{p.money.text} vs XBRL {value:,.0f} USD for {period.label()} "
            f"(tolerance {p.money.tolerance:,.0f})"
        )
        if row["unit"] != "USD":
            ok, detail = False, f"unit {row['unit']} is not USD"
        ev = [_evidence(company, row, f"{value:,.0f}")]
        return FigureCheck([Check("numeric", ok, detail)], period, attr, ev, None, reported)

    if p.kind == "growth":
        assert p.percent is not None
        prior = xbrl.prior_period(period, company.periods(attr, period.kind))
        prow = company.fact(attr, prior) if prior else None
        if prow is None:
            return FigureCheck(
                [Check("numeric", False, f"no prior-year {attr} value for {period.label()}")],
                period,
                attr,
                [_evidence(company, row, None)],
                None,
                reported,
            )
        pv = float(prow["value"])
        g = xbrl.growth(value, pv)
        claimed = p.percent.value * (1 if p.direction >= 0 else -1)
        if p.percent.value < 0:  # "rose -3%" is read literally
            claimed = p.percent.value
        ok_dir = g is not None and ((g >= 0) == (claimed >= 0) or abs(g) <= p.percent.tolerance)
        ok_mag = g is not None and abs(abs(g) - abs(claimed)) <= p.percent.tolerance + EPS
        checks = [
            Check(
                "numeric",
                bool(ok_dir and ok_mag),
                f"claimed {claimed:+.1f}% vs recomputed {g:+.2f}% "
                f"({prior.label() if prior else ''} to {period.label()})",
            )
        ]
        if p.from_to is not None:
            a, b = p.from_to
            ok_ft = within(a, pv) and within(b, value)
            checks.append(
                Check("numeric", ok_ft, f"from {a.text} to {b.text} vs {pv:,.0f} to {value:,.0f}")
            )
        math = (
            f"({_fmt_b(value)} - {_fmt_b(pv)}) / {_fmt_b(abs(pv))} = {g:+.2f}% "
            f"[{attr}, {prior.label() if prior else ''} to {period.label()}]"
        )
        ev = [_evidence(company, row, f"{value:,.0f}"), _evidence(company, prow, f"{pv:,.0f}")]
        return FigureCheck(checks, period, attr, ev, math, reported)

    # margin and ratio: numerator over revenue for the same period
    assert p.percent is not None
    rev = company.fact("revenue", period)
    if rev is None:
        return FigureCheck(
            [Check("numeric", False, f"no revenue value for {period.label()}")],
            period,
            attr,
            [_evidence(company, row, None)],
            None,
            reported,
        )
    rv = float(rev["value"])
    r = xbrl.ratio(value, rv)
    ok = r is not None and abs(p.percent.value - r) <= p.percent.tolerance + EPS
    name = "operating margin" if p.kind == "margin" else f"{attr} share of revenue"
    math = f"{_fmt_b(value)} / {_fmt_b(rv)} = {r:.2f}% [{name}, {period.label()}]"
    ev = [_evidence(company, row, f"{value:,.0f}"), _evidence(company, rev, f"{rv:,.0f}")]
    return FigureCheck(
        [Check("numeric", ok, f"claimed {p.percent.value:.1f}% vs recomputed {r:.2f}%")],
        period,
        attr,
        ev,
        math,
        reported,
    )
