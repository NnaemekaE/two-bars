"""Load the committed snapshot as of SNAPSHOT_AT through asofkit's bitemporal store.

Every row a generator or a check sees passes `AsOfStore.asof(entity, SNAPSHOT_AT)`, so
nothing with known_at after the snapshot can reach a brief (a canary test plants future rows to
prove it).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import pandas as pd

from asofkit import ITEM_TITLES, AsOfStore, with_row_ids
from twobars.config import CORE, PUBLIC, SNAPSHOT_AT
from twobars.periods import FiscalCalendar, Period, as_date
from twobars.snapshot.universe import window_start


@dataclass
class CompanySnapshot:
    entity_id: str
    cik: str
    ticker: str
    name: str
    sic: str
    sic_description: str
    sector: str
    is_target: bool
    facts: pd.DataFrame  # newest known value per (attribute, period), with a Period object
    facts_all: pd.DataFrame  # every row known at the snapshot (restatements included)
    calendar: FiscalCalendar
    events: pd.DataFrame  # 8-K item rows filed in the 12-month window (briefs, anchors)
    events_all: pd.DataFrame  # every 8-K item row known at the snapshot (event checks)
    filings: pd.DataFrame  # filings known at the snapshot (core companies and fetched peers)
    officers: pd.DataFrame
    spans: pd.DataFrame
    former_names: list[str] = field(default_factory=list)

    def fact(self, attribute: str, period: Period) -> pd.Series | None:
        """The newest value known at the snapshot for (attribute, period), or None."""
        start = self.facts["period_start"]
        same_start = start.isna() if period.start is None else start == period.start
        f = self.facts[
            (self.facts["attribute"] == attribute)
            & (self.facts["period_end"] == period.end)
            & same_start
        ]
        return None if f.empty else f.iloc[-1]

    def periods(self, attribute: str, kind: str) -> list[Period]:
        f = self.facts[(self.facts["attribute"] == attribute) & (self.facts["kind"] == kind)]
        return sorted(set(f["period"]), key=lambda p: (p.end, p.start or p.end))

    def latest(self, attribute: str, kind: str) -> Period | None:
        ps = self.periods(attribute, kind)
        return ps[-1] if ps else None


@dataclass
class Snapshot:
    companies: dict[str, CompanySnapshot]
    targets: list[str]
    lookalikes: dict[str, list[str]]
    at: pd.Timestamp = SNAPSHOT_AT

    def target_snapshots(self) -> list[CompanySnapshot]:
        return [self.companies[t] for t in self.targets]


def _paths(core: Path, public: Path) -> dict[str, list[Path]]:
    out = {
        "events": [core / "edgar_events.parquet"],
        "facts": [core / "xbrl_facts.parquet"],
        "entities": [core / "entities.parquet"],
    }
    for table, name in (
        ("events", "peer_events.parquet"),
        ("facts", "peer_facts.parquet"),
        ("entities", "peer_entities.parquet"),
    ):
        p = public / name
        if p.exists() and len(pd.read_parquet(p)) > 0:
            out[table].append(p)
    return out


def enrich_facts(
    view_facts: pd.DataFrame, latest: pd.DataFrame
) -> tuple[pd.DataFrame, FiscalCalendar]:
    cal = FiscalCalendar.from_facts(view_facts)
    latest = with_row_ids("facts", latest, column="fact_id")
    latest["period_start"] = latest["period_start"].map(as_date)
    latest["period_end"] = latest["period_end"].map(as_date)
    latest["period"] = [
        cal.period(s, e) for s, e in zip(latest["period_start"], latest["period_end"], strict=True)
    ]
    latest = latest[latest["period"].notna()].copy()
    latest["kind"] = latest["period"].map(lambda p: p.kind)
    return latest.reset_index(drop=True), cal


def load_snapshot(
    core: Path = CORE, public: Path = PUBLIC, at: pd.Timestamp = SNAPSHOT_AT
) -> Snapshot:
    paths = _paths(core, public)
    store = AsOfStore.from_parquet(**paths)
    targets = pd.read_csv(public / "targets.csv", dtype=str, keep_default_na=False)
    looks = pd.read_csv(public / "lookalikes.csv", dtype=str, keep_default_na=False)
    officers = pd.read_parquet(public / "officers.parquet")
    spans = pd.read_parquet(public / "spans.parquet")
    filings = pd.read_parquet(core / "filings.parquet")
    peer_filings = public / "peer_filings.parquet"
    if peer_filings.exists():
        filings = pd.concat([filings, pd.read_parquet(peer_filings)], ignore_index=True)
    filings = filings[filings["known_at"] <= at]
    universe = pd.read_csv(core / "universe.csv", dtype=str, keep_default_na=False)
    sector_of = dict(zip("cik:" + universe["cik"], universe["sector_bucket"], strict=True))
    sicd_of = dict(zip("cik:" + universe["cik"], universe["sic_description"], strict=True))
    ticker_of = dict(zip("cik:" + universe["cik"], universe["ticker"], strict=True))
    ids = list(targets["entity_id"]) + sorted(
        set(looks["lookalike_entity_id"]) - set(targets["entity_id"])
    )
    companies = {}
    lo = window_start()
    for eid in ids:
        ent = store.entity(eid) or {}
        view = store.asof(eid, at)
        latest, cal = enrich_facts(view.facts, view.latest_facts())
        fil = filings[filings["entity_id"] == eid]
        ev_all = view.events[view.events["known_at"] <= at]
        ev_all = ev_all.merge(fil[["accession", "filing_date"]], on="accession", how="left")
        ev_all["item_title"] = ev_all["item_code"].map(ITEM_TITLES)
        ev = ev_all[ev_all["known_at"] > lo]
        former = []
        if ent.get("former_names"):
            former = [f["name"] for f in json.loads(ent["former_names"]) if f.get("name")]
        row = targets[targets["entity_id"] == eid]
        look_row = looks[looks["lookalike_entity_id"] == eid]
        companies[eid] = CompanySnapshot(
            entity_id=eid,
            cik=eid.removeprefix("cik:"),
            ticker=row["ticker"].iloc[0] if len(row) else ticker_of.get(eid, ""),
            name=ent.get("name") or (look_row["lookalike_name"].iloc[0] if len(look_row) else eid),
            sic=str(ent.get("sic") or ""),
            sic_description=sicd_of.get(eid, ""),
            sector=sector_of.get(eid, ""),
            is_target=eid in set(targets["entity_id"]),
            facts=latest,
            facts_all=view.facts,
            calendar=cal,
            events=ev.reset_index(drop=True),
            events_all=ev_all.reset_index(drop=True),
            filings=fil.reset_index(drop=True),
            officers=officers[officers["entity_id"] == eid].reset_index(drop=True),
            spans=spans[(spans["entity_id"] == eid) & (spans["known_at"] <= at)].reset_index(
                drop=True
            ),
            former_names=former,
        )
    lookalikes = {
        t: list(looks.loc[looks["target_entity_id"] == t, "lookalike_entity_id"])
        for t in targets["entity_id"]
    }
    return Snapshot(companies, list(targets["entity_id"]), lookalikes, at)


@cache
def snapshot() -> Snapshot:
    return load_snapshot()
