"""Choose the eight snapshot companies from the core universe by a written rule.

Rule (deterministic, from committed data only):
1. A sector qualifies when every member has an annual value, known at the snapshot, for at
   least five of the six XBRL attributes, and the sector has at least four members. (Five, not
   six: several pharmaceutical and industrial filers do not tag operating income, and one
   beverage filer does not tag R&D; requiring all six leaves a single sector.)
2. Rank qualifying sectors by the 8-K filings their members filed in the 12 months before the
   snapshot; take the top two.
3. In each, take the four members with the most 8-K filings in that window (ties by ticker).
"""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

from twobars import core
from twobars.config import (
    EVENT_WINDOW_DAYS,
    EXCLUDE_FILE_ENV,
    SECTORS_IN_SNAPSHOT,
    SNAPSHOT_AT,
    TARGETS_PER_SECTOR,
)
from twobars.periods import as_date, duration_kind

ATTRIBUTES = ("revenue", "operating_income", "sga", "rnd", "cash", "capex")
MIN_COVERAGE = 5


def window_start() -> pd.Timestamp:
    return SNAPSHOT_AT - pd.Timedelta(days=EVENT_WINDOW_DAYS)


def annual_coverage(facts: pd.DataFrame) -> pd.Series:
    """Number of the six attributes with a known annual (or instant, for cash) value."""
    known = facts[facts["known_at"] <= SNAPSHOT_AT]
    kinds = [
        duration_kind(as_date(s), as_date(e))
        for s, e in zip(known["period_start"], known["period_end"], strict=True)
    ]
    known = known.assign(kind=kinds)
    annual = known["kind"] == "annual"
    instant_cash = (known["attribute"] == "cash") & (known["kind"] == "instant")
    ok = known[annual | instant_cash]
    return ok.groupby("entity_id")["attribute"].nunique()


def filings_in_window(events: pd.DataFrame) -> pd.Series:
    w = events[(events["known_at"] > window_start()) & (events["known_at"] <= SNAPSHOT_AT)]
    return w.groupby("entity_id")["accession"].nunique()


def excluded_names() -> tuple[str, ...]:
    """Names from the local file named by TWOBARS_EXCLUDE_FILE, or none."""
    path = os.environ.get(EXCLUDE_FILE_ENV, "").strip()
    if not path:
        return ()
    lines = Path(path).read_text("utf-8").splitlines()
    return tuple(s.strip() for s in lines if s.strip() and not s.lstrip().startswith("#"))


def is_excluded(name: str) -> bool:
    low = (name or "").lower()
    return any(x.lower() in low for x in excluded_names())


def select_targets(
    universe: pd.DataFrame | None = None,
    facts: pd.DataFrame | None = None,
    events: pd.DataFrame | None = None,
) -> pd.DataFrame:
    u = (core.universe() if universe is None else universe).copy()
    cov = annual_coverage(core.facts() if facts is None else facts)
    n8k = filings_in_window(core.events() if events is None else events)
    u["coverage"] = u["entity_id"].map(cov).fillna(0).astype(int)
    u["filings_8k_window"] = u["entity_id"].map(n8k).fillna(0).astype(int)
    u = u[~u["name"].map(is_excluded)]
    sectors = []
    for sector, g in u.groupby("sector_bucket"):
        if len(g) >= TARGETS_PER_SECTOR and (g["coverage"] >= MIN_COVERAGE).all():
            sectors.append((sector, int(g["filings_8k_window"].sum())))
    sectors.sort(key=lambda s: (-s[1], s[0]))
    chosen = [s for s, _ in sectors[:SECTORS_IN_SNAPSHOT]]
    if len(chosen) < SECTORS_IN_SNAPSHOT:
        raise SystemExit(f"only {len(chosen)} sectors qualify: {sectors}")
    picks = []
    for sector in chosen:
        g = u[u["sector_bucket"] == sector].sort_values(
            ["filings_8k_window", "ticker"], ascending=[False, True], kind="stable"
        )
        picks.append(g.head(TARGETS_PER_SECTOR))
    out = pd.concat(picks, ignore_index=True)
    out["selection_rule"] = (
        "sector with at least five of six attributes per member, ranked by 8-K filings in "
        "the 12 months before the snapshot; top four members by the same count"
    )
    return out[
        [
            "entity_id",
            "cik",
            "ticker",
            "name",
            "sic",
            "sic_description",
            "sector_bucket",
            "coverage",
            "filings_8k_window",
            "selection_rule",
        ]
    ]
