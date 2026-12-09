"""Event, absence, and filing-date claims, checked against the 8-K index as of the snapshot.

- Event ("On <date>, <company> filed an 8-K reporting Item X.XX (<title>)"): an 8-K with
  that item must have been filed on that date and be known at the snapshot. The full 8-K
  index known at the snapshot is searched, so a true but older event is found (and the
  freshness check calls it stale). A quoted item title must equal the official Form 8-K
  caption after normalization.
- Absence ("No 8-K reporting Item X.XX ... in the N months before <date>"): no 8-K with that
  item may have been filed in exactly the window the sentence states. A window that starts
  before the 8-K data begins cannot be checked (unchecked); one that ends after the snapshot
  fails.
- Filing date ("<company> filed its most recent 10-K on <date>"): the newest filing of that
  form known at the snapshot must carry that filing date.
"""

from __future__ import annotations

import datetime as dt

import pandas as pd

from twobars.bar1.normalize import normalize
from twobars.bar1.parse import Parsed
from twobars.bar1.result import Check, Evidence
from twobars.config import EVENTS_COVERED_FROM
from twobars.periods import fmt_date
from twobars.snapshot import events as ev8k
from twobars.snapshot.load import CompanySnapshot


def _title_check(p: Parsed) -> Check | None:
    if p.item_title is None:
        return None
    official = [ev8k.title(c) for c in p.item_codes]
    ok = any(normalize(p.item_title) == normalize(t) for t in official if t)
    return Check(
        "caption",
        ok,
        "item title matches the official Form 8-K caption"
        if ok
        else f"quoted title differs from the official caption for Item {', '.join(p.item_codes)}",
    )


def check_event(company: CompanySnapshot, p: Parsed) -> tuple[list[Check], list[Evidence], set]:
    e = company.events_all
    checks: list[Check] = []
    evidence: list[Evidence] = []
    matched: set[str] = set()
    if p.date is None:
        checks.append(Check("event", False, "the sentence names no filing date"))
    for code in p.item_codes:
        rows = e[e["item_code"] == code]
        if p.date is not None:
            rows = rows[[ev8k.filing_date(r) == p.date for _, r in rows.iterrows()]]
        if rows.empty:
            checks.append(
                Check(
                    "event",
                    False,
                    f"no 8-K reporting Item {code} filed on "
                    f"{p.date.isoformat() if p.date else '?'} in the index as of the snapshot",
                )
            )
            continue
        r = rows.sort_values(["known_at", "accession"], kind="stable").iloc[0]
        matched.add(r["accession"])
        checks.append(Check("event", True, f"8-K {r['accession']} reports Item {code} on {p.date}"))
        evidence.append(
            Evidence(
                "8-K index",
                f"Item {code}: {ev8k.title(code)} (8-K accession {r['accession']}, filed "
                f"{ev8k.filing_date(r).isoformat()})",
                ev8k.title(code),
                r["source_url"],
                r["accession"],
            )
        )
    t = _title_check(p)
    if t is not None:
        checks.append(t)
    return checks, evidence, matched


def months_before(end: dt.date, months: int) -> dt.date:
    """The same day `months` calendar months earlier (clamped to the month's last day)."""
    y, m = divmod(end.year * 12 + end.month - 1 - months, 12)
    m += 1
    for day in (end.day, 30, 29, 28):
        try:
            return dt.date(y, m, day)
        except ValueError:
            continue
    raise ValueError(end)


def check_absence(
    company: CompanySnapshot, p: Parsed, at: pd.Timestamp
) -> tuple[list[Check], list[Evidence]]:
    if p.window_end is None or p.window_months is None:
        return [Check("absence", None, "the sentence names no window (N months before a date)")], []
    end = p.window_end
    start = months_before(end, p.window_months)  # the window is (start, end]
    if end > at.tz_convert("UTC").date():
        return [
            Check("absence", False, f"the window ends {end.isoformat()}, after the snapshot")
        ], []
    if start < EVENTS_COVERED_FROM - dt.timedelta(days=1):
        return [
            Check(
                "absence",
                None,
                f"the window starts {start.isoformat()}, before the 8-K data begins "
                f"({EVENTS_COVERED_FROM.isoformat()})",
            )
        ], []
    e = company.events_all
    dates = [ev8k.filing_date(r) for _, r in e.iterrows()]
    e = e[[start < d <= end for d in dates]]
    checks, evidence = [], []
    url = ev8k.edgar_8k_index_url(company.cik, end)
    window = f"filed after {fmt_date(start)} through {fmt_date(end)}"
    for code in p.item_codes:
        rows = e[e["item_code"] == code]
        if rows.empty:
            checks.append(
                Check("absence", True, f"no Item {code} among {len(e)} 8-K item rows {window}")
            )
            evidence.append(
                Evidence(
                    "8-K index",
                    f"{len(e)} 8-K item rows {window}; none is Item {code} ({ev8k.title(code)}).",
                    f"none is Item {code}",
                    url,
                    None,
                )
            )
        else:
            last = rows.sort_values(["known_at", "accession"], kind="stable").iloc[-1]
            checks.append(
                Check(
                    "absence",
                    False,
                    f"Item {code} was reported in 8-K {last['accession']} "
                    f"filed {ev8k.filing_date(last).isoformat()}",
                )
            )
            evidence.append(
                Evidence(
                    "8-K index",
                    f"Item {code}: {ev8k.title(code)} (8-K accession {last['accession']}, "
                    f"filed {ev8k.filing_date(last).isoformat()})",
                    ev8k.title(code),
                    last["source_url"],
                    last["accession"],
                )
            )
    t = _title_check(p)
    if t is not None:
        checks.append(t)
    return checks, evidence


def check_filing_date(
    company: CompanySnapshot, p: Parsed, at: pd.Timestamp
) -> tuple[list[Check], list[Evidence], str | None]:
    f = company.filings
    f = f[(f["form"] == p.form) & (f["known_at"] <= at)]
    f = f.sort_values(["known_at", "accession"], kind="stable")
    if f.empty:
        return [Check("filing", False, f"no {p.form} known at the snapshot")], [], None
    last = f.iloc[-1]
    fd = pd.Timestamp(last["filing_date"]).date()
    ok = p.date == fd
    detail = f"newest {p.form} known at the snapshot: {last['accession']} filed {fd.isoformat()}"
    ev = Evidence(
        "EDGAR filing index",
        f"Form {p.form}, accession {last['accession']}, filed {fd.isoformat()}",
        fd.isoformat(),
        last["source_url"],
        last["accession"],
    )
    return [Check("filing", ok, detail)], [ev], last["accession"]
