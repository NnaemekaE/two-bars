"""Four lookalikes per target, matched on SIC code and revenue band.

Criterion 1 ("specific to this account") counts anchors that match the target's facts and
none of its lookalikes' facts. A lookalike must look like the target to a reader who skims:
same industry code, similar size.

Method (network, `make snapshot`):
1. Screen candidates with the SEC XBRL frames API for calendar 2024 revenue (two us-gaap
   revenue concepts; the larger value per filer). Frames return the most recent filing's value
   for that period, so the screen can use a later restatement; only the screen uses it. The
   revenue the anchors compare against comes from companyfacts as of the snapshot.
2. For each target, walk candidates by closeness of revenue (|log ratio|, at most 3x either
   way). Read each candidate's SIC code from its submissions JSON (cached). Stop at four
   exact 4-digit SIC matches.
3. If the band holds fewer than four, fill with 3-digit, then 2-digit SIC matches, closest
   revenue first. The match level is recorded.
4. A candidate counts only if its latest annual revenue known at the snapshot (companyfacts)
   is inside the band as well. This drops a filer whose frames value is a tagging error (one
   small filer's frames value was 1,000 times its companyfacts value) and filers with no
   us-gaap revenue known at the snapshot (IFRS filers, registrants that filed later).
SIC codes are current identity values, not as-of safe; this only affects who is a lookalike.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

import pandas as pd

from asofkit import EdgarClient
from twobars.config import LOOKALIKE_MAX_REVENUE_RATIO, LOOKALIKES_PER_TARGET, SNAPSHOT_AT
from twobars.periods import as_date, duration_kind
from twobars.snapshot.universe import is_excluded

FRAME_CONCEPTS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax")
FRAME_PERIOD = "CY2024"


def frames_url(concept: str, period: str = FRAME_PERIOD) -> str:
    return f"https://data.sec.gov/api/xbrl/frames/us-gaap/{concept}/USD/{period}.json"


def frame_revenue(client: EdgarClient) -> pd.DataFrame:
    rows = []
    for concept in FRAME_CONCEPTS:
        data, _ = client.get_json(frames_url(concept))
        for d in data["data"]:
            rows.append(
                {"cik": str(d["cik"]).zfill(10), "name": d["entityName"], "revenue": d["val"]}
            )
    df = pd.DataFrame(rows)
    df = df.sort_values(["cik", "revenue", "name"], kind="stable")
    df = df.groupby("cik", as_index=False).last()
    return df[df["revenue"] > 0].reset_index(drop=True)


def latest_annual_revenue(facts: pd.DataFrame, entity_id: str) -> float | None:
    f = facts[
        (facts["entity_id"] == entity_id)
        & (facts["attribute"] == "revenue")
        & (facts["known_at"] <= SNAPSHOT_AT)
    ]
    f = f[
        [
            duration_kind(as_date(s), as_date(e)) == "annual"
            for s, e in zip(f["period_start"], f["period_end"], strict=True)
        ]
    ]
    if f.empty:
        return None
    f = f.sort_values(["period_end", "known_at", "accession", "method", "value"], kind="stable")
    return float(f["value"].iloc[-1])


@dataclass
class Candidate:
    cik: str
    name: str
    sic: str
    revenue: float  # frames screen value (not as-of)
    ratio: float  # frames revenue / target revenue
    source: str
    asof_revenue: float | None = None  # latest annual revenue known at the snapshot
    asof_ratio: float | None = None
    eligible: bool | None = None  # None: SIC level too low to need the as-of check
    reason: str = ""


def sic_level(a: str, b: str) -> int:
    if not a or not b:
        return 0
    if a == b:
        return 4
    if a[:3] == b[:3]:
        return 3
    if a[:2] == b[:2]:
        return 2
    return 0


class SicLookup:
    """SIC code by CIK: the core universe first, then the submissions JSON (cached)."""

    def __init__(self, client: EdgarClient | None, core_entities: pd.DataFrame) -> None:
        self.client = client
        self.known = {
            str(r.cik).zfill(10): (str(r.sic), str(r.name)) for r in core_entities.itertuples()
        }
        self.fetched: set[str] = set()

    def get(self, cik: str) -> tuple[str, str]:
        if cik in self.known:
            return self.known[cik]
        if self.client is None:
            raise RuntimeError(f"SIC for {cik} needs the network")
        sub, _ = self.client.submissions(cik)
        self.known[cik] = (str(sub.get("sic") or ""), str(sub.get("name") or ""))
        self.fetched.add(cik)
        return self.known[cik]


def in_band(ratio: float) -> bool:
    return 1 / LOOKALIKE_MAX_REVENUE_RATIO <= ratio <= LOOKALIKE_MAX_REVENUE_RATIO


def choose_lookalikes(
    target_cik: str,
    target_sic: str,
    target_revenue: float,
    frame: pd.DataFrame,
    sic: SicLookup,
    core_ciks: set[str],
    asof_revenue: Callable[[str], float | None],
    k: int = LOOKALIKES_PER_TARGET,
) -> tuple[list[tuple[Candidate, int]], list[Candidate]]:
    """Return ((candidate, match level) x k, every candidate walked).

    A candidate is eligible only if its own latest annual revenue known at the snapshot
    (companyfacts, us-gaap) is inside the band too. The frames screen is not as-of and can
    carry a filer's tagging error, and a filer with no us-gaap revenue known at the snapshot
    (a foreign IFRS filer, a later registrant) has no facts for anchors to collide with.
    """
    band = frame[frame["cik"] != target_cik].copy()
    band["ratio"] = band["revenue"] / target_revenue
    band = band[band["ratio"].map(in_band)]
    band["dist"] = band["ratio"].map(lambda r: abs(math.log(r)))
    band = band.sort_values(["dist", "cik"], kind="stable")
    walked: list[Candidate] = []

    def check(c: Candidate) -> bool:
        if c.eligible is None:
            rev = asof_revenue(c.cik)
            c.asof_revenue = rev
            if rev is None:
                c.eligible, c.reason = False, "no annual us-gaap revenue known at the snapshot"
            else:
                c.asof_ratio = rev / target_revenue
                c.eligible = in_band(c.asof_ratio)
                c.reason = "" if c.eligible else "revenue known at the snapshot is outside the band"
        return bool(c.eligible)

    exact: list[Candidate] = []
    for r in band.itertuples():
        code, name = sic.get(r.cik)
        if is_excluded(name) or is_excluded(r.name):
            continue
        c = Candidate(
            r.cik, name or r.name, code, float(r.revenue), float(r.ratio),
            "core" if r.cik in core_ciks else "fetched",
        )  # fmt: skip
        walked.append(c)
        if sic_level(code, target_sic) == 4 and check(c):
            exact.append(c)
            if len(exact) == k:
                break
    chosen = [(c, 4) for c in exact]
    for level in (3, 2):
        for c in walked:
            if len(chosen) >= k:
                break
            if sic_level(c.sic, target_sic) == level and check(c):
                chosen.append((c, level))
    return chosen, walked
