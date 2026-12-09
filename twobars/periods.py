"""Fiscal periods: classify XBRL periods and name them the way a brief does.

ASSUMPTION: a fiscal year is labeled by the calendar year in which it ends ("fiscal 2025" ends
in 2025). This holds for the eight snapshot companies (fiscal years ending in August, November,
and December). Retailers whose year ends in late January label the other way; none is in the
snapshot.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Literal

import pandas as pd

Kind = Literal["annual", "quarter", "instant"]
ORDINALS = {1: "first", 2: "second", 3: "third", 4: "fourth"}
ORDINAL_TO_Q = {v: k for k, v in ORDINALS.items()}
MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


def as_date(x: object) -> dt.date | None:
    if x is None or (isinstance(x, float) and pd.isna(x)) or x is pd.NaT:
        return None
    if isinstance(x, dt.datetime):
        return x.date()
    if isinstance(x, dt.date):
        return x
    return pd.Timestamp(x).date()


def fmt_date(d: dt.date) -> str:
    return f"{MONTHS[d.month - 1]} {d.day}, {d.year}"


def duration_kind(start: dt.date | None, end: dt.date) -> Kind | None:
    if start is None:
        return "instant"
    days = (end - start).days + 1
    if 350 <= days <= 380:
        return "annual"
    if 80 <= days <= 100:
        return "quarter"
    return None  # six- and nine-month year-to-date rows are not used in briefs


@dataclass(frozen=True)
class Period:
    kind: Kind
    start: dt.date | None
    end: dt.date
    fiscal_year: int | None = None
    quarter: int | None = None

    def label(self) -> str:
        if self.kind == "annual":
            return f"fiscal {self.fiscal_year}"
        if self.kind == "quarter":
            return f"the {ORDINALS[self.quarter or 0]} quarter of fiscal {self.fiscal_year}"
        return fmt_date(self.end)

    def short(self) -> str:
        if self.kind == "annual":
            return f"FY{self.fiscal_year}"
        if self.kind == "quarter":
            return f"Q{self.quarter} FY{self.fiscal_year}"
        return self.end.isoformat()


class FiscalCalendar:
    """Fiscal years and quarters for one company, inferred from its reported periods."""

    def __init__(self, periods: list[tuple[dt.date | None, dt.date]]) -> None:
        annual = sorted(
            {(s, e) for s, e in periods if s is not None and duration_kind(s, e) == "annual"},
            key=lambda p: (p[1], p[0]),
        )
        self.annual: list[tuple[dt.date, dt.date]] = annual  # type: ignore[assignment]

    @classmethod
    def from_facts(cls, facts: pd.DataFrame) -> FiscalCalendar:
        rows = [
            (as_date(s), as_date(e))
            for s, e in zip(facts["period_start"], facts["period_end"], strict=True)
        ]
        return cls([(s, e) for s, e in rows if e is not None])

    def fiscal_year_start(self, d: dt.date) -> dt.date | None:
        for s, e in self.annual:
            if s <= d <= e:
                return s
        prior = [e for _, e in self.annual if e < d]
        return (max(prior) + dt.timedelta(days=1)) if prior else None

    def period(self, start: dt.date | None, end: dt.date) -> Period | None:
        kind = duration_kind(start, end)
        if kind is None:
            return None
        if kind == "instant":
            return Period("instant", None, end)
        if kind == "annual":
            return Period("annual", start, end, fiscal_year=end.year)
        assert start is not None
        fy_start = self.fiscal_year_start(start)
        if fy_start is None:
            return None
        containing = [e for s, e in self.annual if s == fy_start]
        fy_end = containing[0] if containing else fy_start + dt.timedelta(days=360)
        quarter = 1 + round((start - fy_start).days / 91.3)
        if not 1 <= quarter <= 4:
            return None
        return Period("quarter", start, end, fiscal_year=fy_end.year, quarter=quarter)
