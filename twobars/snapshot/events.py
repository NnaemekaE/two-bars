"""The 8-K index as of the snapshot: which items were filed, when, under which accession.

Event rows come from asofkit (one row per 8-K item, known_at = public availability). The
window is the 12 months before the snapshot. Item titles are the official Form 8-K item
captions, so a title quoted in a sentence can be checked character for character.
"""

from __future__ import annotations

import datetime as dt

import pandas as pd

from asofkit import ITEM_TITLES
from twobars.config import SNAPSHOT_AT

# Items a seller cares about (not exhibits-only filings).
NOTABLE_ITEMS = ("5.02", "2.05", "2.01", "1.01", "2.06", "1.05", "8.01", "5.07", "7.01", "2.02")
# Items whose absence is worth stating (and checking) in a brief.
ABSENCE_ITEMS = ("5.02", "2.01", "2.05", "2.06", "1.05", "4.02", "4.01")


def edgar_8k_index_url(cik: str, until: dt.date | None = None) -> str:
    """The company's 8-K list on sec.gov, ending at `until` (the snapshot date by default), so
    the link opens on the window a check used rather than on today's newest filings."""
    until = until or SNAPSHOT_AT.date()
    return (
        "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany"
        f"&CIK={str(cik).zfill(10)}&type=8-K&dateb={until.strftime('%Y%m%d')}"
        "&owner=include&count=100"
    )


def title(code: str) -> str:
    return ITEM_TITLES.get(code, "")


def filing_date(row: pd.Series) -> dt.date:
    fd = row.get("filing_date")
    if fd is not None and not (isinstance(fd, float) and pd.isna(fd)):
        return pd.Timestamp(fd).date()
    return pd.Timestamp(row["known_at"]).tz_convert("America/New_York").date()


def ordered(events: pd.DataFrame) -> pd.DataFrame:
    """Newest first, then by accession, then by item priority (NOTABLE_ITEMS order, then code).

    A total order with a stable sort, so ties in known_at (one 8-K reports several items)
    never depend on how a sort algorithm breaks them.
    """
    rank = {c: i for i, c in enumerate(NOTABLE_ITEMS)}
    e = events.assign(
        _neg=-events["known_at"].astype("int64"),
        _rank=events["item_code"].map(lambda c: rank.get(c, len(rank))),
    )
    e = e.sort_values(["_neg", "accession", "_rank", "item_code"], kind="stable")
    return e.drop(columns=["_neg", "_rank"])


def items_on(events: pd.DataFrame, code: str) -> pd.DataFrame:
    return events[events["item_code"] == code]


def accession_items(events: pd.DataFrame, accession: str) -> list[str]:
    return sorted(events.loc[events["accession"] == accession, "item_code"].unique())
