"""The 8-K index as of the snapshot: which items were filed, when, under which accession.

Event rows come from asofkit (one row per 8-K item, known_at = public availability). The
window is the 12 months before the snapshot. Item titles are the official Form 8-K item
captions, so a title quoted in a sentence can be checked character for character.
"""

from __future__ import annotations

import datetime as dt

import pandas as pd

from asofkit import ITEM_TITLES

# Items a seller cares about (not exhibits-only filings).
NOTABLE_ITEMS = ("5.02", "2.05", "2.01", "1.01", "2.06", "1.05", "8.01", "5.07", "7.01", "2.02")
# Items whose absence is worth stating (and checking) in a brief.
ABSENCE_ITEMS = ("5.02", "2.01", "2.05", "2.06", "1.05", "4.02", "4.01")


def edgar_8k_index_url(cik: str) -> str:
    return (
        "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany"
        f"&CIK={str(cik).zfill(10)}&type=8-K&dateb=&owner=include&count=40"
    )


def title(code: str) -> str:
    return ITEM_TITLES.get(code, "")


def filing_date(row: pd.Series) -> dt.date:
    fd = row.get("filing_date")
    if fd is not None and not (isinstance(fd, float) and pd.isna(fd)):
        return pd.Timestamp(fd).date()
    return pd.Timestamp(row["known_at"]).tz_convert("America/New_York").date()


def items_on(events: pd.DataFrame, code: str) -> pd.DataFrame:
    return events[events["item_code"] == code]


def accession_items(events: pd.DataFrame, accession: str) -> list[str]:
    return sorted(events.loc[events["accession"] == accession, "item_code"].unique())
