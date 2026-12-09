"""Fiscal periods: kinds, fiscal years named by the calendar year they end in, quarters."""

from __future__ import annotations

import datetime as dt

from hypothesis import given
from hypothesis import strategies as st

from twobars.periods import FiscalCalendar, Period, duration_kind, fmt_date

D = dt.date


def test_duration_kinds() -> None:
    assert duration_kind(None, D(2025, 9, 27)) == "instant"
    assert duration_kind(D(2024, 1, 1), D(2024, 12, 31)) == "annual"
    assert duration_kind(D(2025, 6, 29), D(2025, 9, 27)) == "quarter"
    assert duration_kind(D(2025, 1, 1), D(2025, 6, 30)) is None  # six months, not used


def test_calendar_year_filer() -> None:
    cal = FiscalCalendar([(D(2023, 12, 31), D(2024, 12, 28)), (D(2024, 12, 29), D(2025, 12, 27))])
    p = cal.period(D(2025, 6, 29), D(2025, 9, 27))
    assert p == Period("quarter", D(2025, 6, 29), D(2025, 9, 27), fiscal_year=2025, quarter=3)
    assert p.label() == "the third quarter of fiscal 2025"
    assert p.short() == "Q3 FY2025"
    a = cal.period(D(2023, 12, 31), D(2024, 12, 28))
    assert a is not None and a.label() == "fiscal 2024" and a.short() == "FY2024"


def test_non_calendar_fiscal_year() -> None:
    # A fiscal year ending in late October or early November, named by its end year.
    cal = FiscalCalendar([(D(2023, 10, 29), D(2024, 11, 2))])
    q1 = cal.period(D(2024, 11, 3), D(2025, 2, 1))
    assert q1 is not None and q1.quarter == 1 and q1.fiscal_year == 2025
    q2 = cal.period(D(2024, 2, 4), D(2024, 5, 4))
    assert q2 is not None and q2.quarter == 2 and q2.fiscal_year == 2024


def test_instant_label() -> None:
    p = FiscalCalendar([]).period(None, D(2025, 9, 27))
    assert p is not None and p.label() == "September 27, 2025"


@given(st.dates(min_value=D(2000, 1, 1), max_value=D(2040, 12, 31)))
def test_fmt_date_round_trips(d: dt.date) -> None:
    month, rest = fmt_date(d).split(" ", 1)
    day, year = rest.split(", ")
    assert dt.datetime.strptime(f"{month} {day} {year}", "%B %d %Y").date() == d
