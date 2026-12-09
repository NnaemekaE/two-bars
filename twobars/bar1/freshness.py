"""Freshness against a service level per claim type (ASSUMPTION, DRAFT v0.1).

A figure is fresh when it is the newest value of its kind known at the snapshot and not older
than its SLA. The SLA allows the SEC filing deadline for a large accelerated filer (60 days
for a 10-K, 40 days for a 10-Q) plus one reporting cycle:
- annual figure: newest fiscal year known, fiscal year ended at most 455 days earlier;
- quarterly figure: newest quarter known, quarter ended at most 135 days earlier;
- balance (instant) figure: newest balance date known, at most 135 days earlier;
- 8-K event: filed within the 365 days before the snapshot;
- absence claim: its window must end on the snapshot date.
"""

from __future__ import annotations

import datetime as dt

import pandas as pd

from twobars.bar1.result import Check
from twobars.periods import Period
from twobars.snapshot.load import CompanySnapshot

SLA_DAYS = {"annual": 455, "quarter": 135, "instant": 135, "event": 365}


def snapshot_date(at: pd.Timestamp) -> dt.date:
    return at.tz_convert("UTC").date()


def figure_freshness(
    company: CompanySnapshot, attribute: str, period: Period, at: pd.Timestamp
) -> Check:
    latest = company.latest(attribute, period.kind)
    age = (snapshot_date(at) - period.end).days
    sla = SLA_DAYS[period.kind]
    if latest is not None and period != latest:
        return Check(
            "freshness",
            False,
            f"{period.label()} is not the newest {period.kind} value known at the snapshot "
            f"({latest.label()} is)",
        )
    if age > sla:
        return Check("freshness", False, f"{period.label()} ended {age} days before (SLA {sla})")
    return Check("freshness", True, f"newest {period.kind} value; {age} days old (SLA {sla})")


def event_freshness(date: dt.date, at: pd.Timestamp) -> Check:
    age = (snapshot_date(at) - date).days
    sla = SLA_DAYS["event"]
    if age > sla:
        return Check("freshness", False, f"filed {age} days before the snapshot (SLA {sla})")
    return Check("freshness", True, f"filed {age} days before the snapshot (SLA {sla})")


def window_freshness(window_end: dt.date | None, at: pd.Timestamp) -> Check:
    end = snapshot_date(at)
    if window_end is None:
        return Check("freshness", False, "the sentence names no window end date")
    if window_end != end:
        return Check(
            "freshness", False, f"window ends {window_end.isoformat()}, not at the snapshot"
        )
    return Check("freshness", True, "window ends at the snapshot")
