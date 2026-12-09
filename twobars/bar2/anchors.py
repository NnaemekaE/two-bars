"""Bar 2, criterion 1 ("specific to this account"), measured by anchor density.

An anchor is a token in the brief that could only have come from this company's record:
- a dollar amount or a percentage that matches one of its facts (any attribute and period
  known at the snapshot) or a derived figure (growth, operating margin, share of revenue),
  within the rounding tolerance of the number as written;
- a full date that matches one of its 8-K filing dates, 10-K or 10-Q filing dates, or fiscal
  period end dates;
- a capitalized name that appears in its officer records or committed filing spans.
An anchor counts only if it matches the target and none of its four lookalikes (same SIC
code where possible, revenue within 3x). Density is anchors per 100 words.

The company's own name and ticker are masked before counting (ASSUMPTION, DRAFT v0.1):
naming the account is not evidence of knowing it. Criterion 1 passes at a density of at
least 2.0 (one anchor every 50 words; ASSUMPTION, DRAFT v0.1).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pandas as pd

from twobars.bar1.parse import DATE, MONEY, PERCENT, Number, _number, parse_dates
from twobars.config import ANCHOR_DENSITY_BAR
from twobars.generate.schema import Brief
from twobars.names import name_variants
from twobars.periods import fmt_date
from twobars.snapshot import events as ev8k
from twobars.snapshot import xbrl
from twobars.snapshot.load import CompanySnapshot, Snapshot

PROPER = re.compile(r"\b[A-Z][a-z]+(?:[ \-][A-Z][a-z]+)+\b")
WORD = re.compile(r"[A-Za-z0-9$%][\w$%.,'\-]*")


@dataclass(frozen=True)
class Profile:
    """Everything a brief could cite about one company, for anchor matching."""

    amounts: tuple[float, ...]
    percents: tuple[float, ...]
    dates: frozenset
    names: frozenset


@dataclass
class AnchorResult:
    brief_id: str
    words: int
    anchors: list[dict] = field(default_factory=list)
    collisions: list[dict] = field(default_factory=list)
    unmatched: list[str] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.anchors)

    @property
    def density(self) -> float:
        return 100.0 * self.count / self.words if self.words else 0.0

    @property
    def passed(self) -> bool:
        return self.density >= ANCHOR_DENSITY_BAR


def profile(c: CompanySnapshot) -> Profile:
    f = c.facts
    amounts = [abs(float(v)) for v in f["value"]]
    percents: list[float] = []
    for attr in ("revenue", "operating_income", "sga", "rnd", "cash", "capex"):
        for kind in ("annual", "quarter"):
            ps = c.periods(attr, kind)
            for p in ps:
                row = c.fact(attr, p)
                prior = xbrl.prior_period(p, ps)
                prow = c.fact(attr, prior) if prior else None
                if row is not None and prow is not None:
                    g = xbrl.growth(float(row["value"]), float(prow["value"]))
                    if g is not None:
                        percents.append(abs(g))
                rev = c.fact("revenue", p)
                if row is not None and rev is not None and attr != "revenue":
                    r = xbrl.ratio(float(row["value"]), float(rev["value"]))
                    if r is not None:
                        percents.append(abs(r))
    dates = set()
    for _, r in c.events.iterrows():
        dates.add(ev8k.filing_date(r))
    for fd in c.filings["filing_date"]:
        dates.add(pd.Timestamp(fd).date())
    for p in f["period"]:
        dates.add(p.end)
    names = set()
    for n in c.officers["person"] if len(c.officers) else []:
        names.add(n)
    for t in c.spans["text"] if len(c.spans) else []:
        names.update(PROPER.findall(t))
    return Profile(tuple(amounts), tuple(percents), frozenset(dates), frozenset(names))


def _matches_amount(n: Number, prof: Profile) -> bool:
    v = abs(n.value)
    return any(abs(v - a) <= n.tolerance for a in prof.amounts)


def _matches_percent(n: Number, prof: Profile) -> bool:
    v = abs(n.value)
    return any(abs(v - a) <= n.tolerance for a in prof.percents)


def mask_names(text: str, names: list[str]) -> str:
    for n in names:
        text = re.sub(rf"\b{re.escape(n)}\b(?:'s)?", "the company", text, flags=re.IGNORECASE)
    return text


def profiles(snap: Snapshot) -> dict[str, Profile]:
    return {eid: profile(c) for eid, c in snap.companies.items()}


def anchors(snap: Snapshot, brief: Brief, profs: dict[str, Profile] | None = None) -> AnchorResult:
    profs = profs or profiles(snap)
    c = snap.companies[brief.entity_id]
    target = profs[brief.entity_id]
    looks = [profs[e] for e in snap.lookalikes[brief.entity_id] if e in profs]
    text = mask_names(brief.text(), name_variants(c.name, c.ticker) + [brief.company])
    res = AnchorResult(brief.brief_id, len(WORD.findall(text)))

    def record(kind: str, token: str, hit_t: bool, hit_l: list[bool]) -> None:
        if hit_t and not any(hit_l):
            res.anchors.append({"kind": kind, "token": token})
        elif hit_t:
            res.collisions.append({"kind": kind, "token": token, "lookalikes": sum(hit_l)})
        else:
            res.unmatched.append(token)

    for m in MONEY.finditer(text):
        n = _number(m)
        record("amount", n.text, _matches_amount(n, target), [_matches_amount(n, p) for p in looks])
    for m in PERCENT.finditer(text):
        n = _number(m, 1.0)
        record(
            "percent", n.text, _matches_percent(n, target), [_matches_percent(n, p) for p in looks]
        )
    for d in parse_dates(text):
        record("date", fmt_date(d), d in target.dates, [d in p.dates for p in looks])
    for name in set(PROPER.findall(DATE.sub("", text))):
        if name in target.names or any(name in p.names for p in looks):
            record("name", name, name in target.names, [name in p.names for p in looks])
    return res
