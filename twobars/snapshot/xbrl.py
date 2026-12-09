"""XBRL facts as a brief uses them: phrases, display rounding, and derived figures.

The same functions render a figure in a template and recompute it in a check, so the
rounding rule is written once. A displayed amount carries a tolerance of half a unit in its
last digit ("$53.1 billion" covers 53.05 to 53.15 billion).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

import pandas as pd

from twobars.periods import Period

ATTRIBUTE_PHRASE = {
    "revenue": "revenue",
    "operating_income": "operating income",
    "sga": "selling, general and administrative expense",
    "rnd": "research and development expense",
    "cash": "cash and cash equivalents",
    "capex": "capital expenditures",
}
CONCEPT = re.compile(r"us-gaap:(\w+)")


def concept_of(method: str) -> str:
    m = CONCEPT.search(method or "")
    return f"us-gaap:{m.group(1)}" if m else ""


def concept_url(cik: str, concept: str) -> str:
    """Every value the company reported for one us-gaap concept, on data.sec.gov."""
    tag = concept.removeprefix("us-gaap:")
    return (
        f"https://data.sec.gov/api/xbrl/companyconcept/CIK{str(cik).zfill(10)}/us-gaap/{tag}.json"
    )


def cash_phrase(concept: str) -> str:
    if "RestrictedCash" in concept:
        return "cash, cash equivalents, and restricted cash"
    return "cash and cash equivalents"


@dataclass(frozen=True)
class Shown:
    """A number as displayed, with the tolerance its rounding implies."""

    value: float
    tolerance: float
    text: str


def money(v: float) -> Shown:
    """'$53.1 billion' or '$812 million' (sign handled by the sentence)."""
    a = abs(v)
    if a >= 1e9:
        x = round(a / 1e9, 1)
        return Shown(x * 1e9, 0.05e9, f"${x:,.1f} billion")
    x = round(a / 1e6)
    return Shown(x * 1e6, 0.5e6, f"${x:,.0f} million")


def percent(p: float) -> Shown:
    x = round(abs(p), 1)
    return Shown(x, 0.05, f"{x:.1f}%")


def growth(cur: float, prior: float) -> float | None:
    if prior == 0 or math.isnan(prior) or math.isnan(cur):
        return None
    return (cur - prior) / abs(prior) * 100.0


def ratio(num: float, den: float) -> float | None:
    if den == 0 or math.isnan(den) or math.isnan(num):
        return None
    return num / den * 100.0


def prior_period(p: Period, periods: list[Period]) -> Period | None:
    """Same kind, one fiscal year earlier (same quarter for quarters)."""
    for q in periods:
        if q.kind != p.kind:
            continue
        if p.kind == "annual" and q.fiscal_year == (p.fiscal_year or 0) - 1:
            return q
        if (
            p.kind == "quarter"
            and q.quarter == p.quarter
            and q.fiscal_year == (p.fiscal_year or 0) - 1
        ):
            return q
    return None


def fact_card(row: pd.Series) -> str:
    """One line a reader can check against the filing's XBRL viewer."""
    p: Period = row["period"]
    span = f"{p.start.isoformat()} to {p.end.isoformat()}" if p.start else f"at {p.end.isoformat()}"
    return (
        f"{concept_of(row['method'])} {p.short()} ({span}): {row['value']:,.0f} {row['unit']}, "
        f"accession {row['accession']}, known {pd.Timestamp(row['known_at']).date().isoformat()}"
    )
