"""Mutation test: plant known defects in clean briefs and count how many the checks catch.

Six defect types, ten planted each (seeded):
1. stale_prior_year: an annual figure replaced by the prior year's value and year.
2. wrong_fiscal_period: a figure kept, its period moved to an adjacent period with a
   different value.
3. departed_executive: a person sentence naming a CEO whose record ended before the
   snapshot (needs officer records; pending without them).
4. reversed_trend: "rose" and "fell" swapped in a growth sentence.
5. uncited_claim: the citation removed from a cited factual sentence.
6. invented_event: an 8-K item the company did not file in the window, dated inside the
   window and cited to one of the company's real 8-Ks.

A planted defect is detected when the mutated sentence's status is not "verified". Recall per
type has a Wilson 95% interval. The false-positive rate is the share of factual sentences in
the clean (unmutated) grounded briefs whose status is not "verified".
"""

from __future__ import annotations

import datetime as dt
import math
import random
from dataclasses import asdict, dataclass

import pandas as pd

from twobars.bar1.check import check_claim
from twobars.bar1.parse import parse_claim
from twobars.config import SEED, SNAPSHOT_AT
from twobars.generate.schema import Brief, Cite, Claim
from twobars.periods import ORDINALS, fmt_date
from twobars.snapshot import events as ev8k
from twobars.snapshot import xbrl
from twobars.snapshot.load import CompanySnapshot, Snapshot

DEFECTS = (
    "stale_prior_year",
    "wrong_fiscal_period",
    "departed_executive",
    "reversed_trend",
    "uncited_claim",
    "invented_event",
)
PER_TYPE = 10
INVENTED_ITEMS = ("2.01", "1.05", "2.06", "4.02", "5.01", "1.03", "2.05", "4.01")
FACTUAL = ("figure", "date", "person", "event")


@dataclass
class Planted:
    defect: str
    brief_id: str
    original: str
    mutated: str
    status: str
    reason: str
    detected: bool


def wilson(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n == 0:
        return (math.nan, math.nan)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    # The bounds are exactly 0 at k = 0 and exactly 1 at k = n; floating point drifts there.
    lo = 0.0 if k == 0 else max(0.0, c - h)
    hi = 1.0 if k == n else min(1.0, c + h)
    return (lo, hi)


def _period_phrase(p) -> str:
    if p.kind == "annual":
        return p.label()
    if p.kind == "quarter":
        return f"the {ORDINALS[p.quarter]} quarter of fiscal {p.fiscal_year}"
    return fmt_date(p.end)


def _replace_money(text: str, new_value: float) -> str:
    from twobars.bar1.parse import MONEY

    m = MONEY.search(text)
    assert m is not None
    shown = xbrl.money(new_value).text
    return text[: m.start()] + shown + text[m.end() :]


def stale_prior_year(c: CompanySnapshot, claim: Claim) -> Claim | None:
    p = parse_claim(claim.text, claim.type)
    if p.kind != "amount" or p.period is None or p.period.kind != "annual":
        return None
    from twobars.bar1.numeric import resolve

    cur = resolve(c, p.attribute, p.period)
    prior = xbrl.prior_period(cur, c.periods(p.attribute, "annual")) if cur else None
    row = c.fact(p.attribute, prior) if prior else None
    if row is None:
        return None
    text = _replace_money(claim.text, abs(float(row["value"])))
    text = text.replace(cur.label(), prior.label())
    return claim.model_copy(update={"text": text})


def wrong_fiscal_period(c: CompanySnapshot, claim: Claim) -> Claim | None:
    p = parse_claim(claim.text, claim.type)
    if p.kind != "amount" or p.period is None or p.period.kind not in ("annual", "quarter"):
        return None
    from twobars.bar1.numeric import resolve, within

    cur = resolve(c, p.attribute, p.period)
    if cur is None:
        return None
    periods = c.periods(p.attribute, cur.kind)
    i = periods.index(cur)
    for j in (i - 1, i - 2):
        if j < 0:
            continue
        other = periods[j]
        row = c.fact(p.attribute, other)
        if row is not None and not within(p.money, float(row["value"])):
            old, new = _period_phrase(cur), _period_phrase(other)
            if old in claim.text:
                return claim.model_copy(update={"text": claim.text.replace(old, new)})
    return None


def reversed_trend(c: CompanySnapshot, claim: Claim) -> Claim | None:
    p = parse_claim(claim.text, claim.type)
    if p.kind != "growth" or p.percent is None or p.percent.value < 0.5:
        return None
    swap = {" rose ": " fell ", " fell ": " rose "}
    for a, b in swap.items():
        if a in claim.text:
            return claim.model_copy(update={"text": claim.text.replace(a, b, 1)})
    return None


def uncited_claim(c: CompanySnapshot, claim: Claim) -> Claim | None:
    if claim.type not in FACTUAL or claim.cite is None:
        return None
    return claim.model_copy(update={"cite": None})


def departed_executive(c: CompanySnapshot, brief: Brief) -> Claim | None:
    o = c.officers
    if o.empty:
        return None
    ended = o[o["end"].notna() & (o["end"].astype(str) <= SNAPSHOT_AT.date().isoformat())]
    if ended.empty:
        return None
    r = ended.sort_values(["end", "person"], kind="stable").iloc[-1]
    return Claim(
        claim_id=f"{brief.brief_id}-m-exec",
        text=f"{r['person']} is chief executive officer.",
        type="person",
        cite=Cite(section="Wikidata P169", span=r["person"], url=r["source_url"]),
    )


def invented_event(c: CompanySnapshot, brief: Brief, rng: random.Random) -> Claim | None:
    filed = set(c.events["item_code"])
    choices = [code for code in INVENTED_ITEMS if code not in filed]
    real = sorted(set(c.events["accession"]))
    if not choices or not real:
        return None
    code = rng.choice(choices)
    acc = rng.choice(real)
    lo = (SNAPSHOT_AT - pd.Timedelta(days=360)).date()
    day = lo + dt.timedelta(days=rng.randrange(355))
    short = brief.company
    return Claim(
        claim_id=f"{brief.brief_id}-m-event",
        text=f"On {fmt_date(day)}, {short} filed an 8-K reporting Item {code} "
        f"({ev8k.title(code)}).",
        type="event",
        cite=Cite(accession=acc, section=f"8-K Item {code}", span=ev8k.title(code)),
    )


CLAIM_MUTATORS = {
    "stale_prior_year": stale_prior_year,
    "wrong_fiscal_period": wrong_fiscal_period,
    "reversed_trend": reversed_trend,
    "uncited_claim": uncited_claim,
}


def _verified(snap: Snapshot, brief: Brief, claim: Claim) -> bool:
    c = snap.companies[brief.entity_id]
    return check_claim(c, brief.brief_id, claim, snap.at).status == "verified"


def plant(snap: Snapshot, briefs: list[Brief], seed: int = SEED) -> list[Planted]:
    rng = random.Random(f"{seed}:mutations")
    clean = [b for b in briefs if b.variant != "name_only"]
    out: list[Planted] = []
    for defect in DEFECTS:
        hosts: list[tuple[Brief, Claim, Claim]] = []
        for b in clean:
            c = snap.companies[b.entity_id]
            if defect in CLAIM_MUTATORS:
                for claim in b.claims:
                    if claim.type == "inference" or not _verified(snap, b, claim):
                        continue
                    m = CLAIM_MUTATORS[defect](c, claim)
                    if m is not None and (m.text != claim.text or defect == "uncited_claim"):
                        hosts.append((b, claim, m))
            elif defect == "departed_executive":
                m = departed_executive(c, b)
                if m is not None:
                    hosts.append((b, Claim(claim_id="none", text="", type="person"), m))
            else:
                m = invented_event(c, b, random.Random(f"{seed}:{b.brief_id}:event"))
                if m is not None:
                    hosts.append((b, Claim(claim_id="none", text="", type="event"), m))
        if not hosts:
            continue
        picks = rng.sample(hosts, k=min(PER_TYPE, len(hosts)))
        for b, orig, m in picks:
            c = snap.companies[b.entity_id]
            r = check_claim(c, b.brief_id, m, snap.at)
            out.append(
                Planted(
                    defect,
                    b.brief_id,
                    orig.text,
                    m.text,
                    r.status,
                    r.reason,
                    r.status != "verified",
                )
            )
    return out


def recall_table(planted: list[Planted]) -> list[dict]:
    rows = []
    for defect in DEFECTS:
        got = [p for p in planted if p.defect == defect]
        k = sum(p.detected for p in got)
        n = len(got)
        lo, hi = wilson(k, n)
        rows.append(
            {
                "defect": defect,
                "planted": n,
                "detected": k,
                "recall": (k / n) if n else None,
                "ci_low": lo if n else None,
                "ci_high": hi if n else None,
                "status": "MEASURED" if n else "PENDING",
            }
        )
    return rows


def false_positives(snap: Snapshot, briefs: list[Brief]) -> dict:
    n = k = 0
    flagged = []
    for b in briefs:
        if b.variant == "name_only":
            continue
        c = snap.companies[b.entity_id]
        for claim in b.claims:
            if claim.type not in FACTUAL:
                continue
            r = check_claim(c, b.brief_id, claim, snap.at)
            n += 1
            if r.status != "verified":
                k += 1
                flagged.append({"claim_id": claim.claim_id, "status": r.status, "why": r.reason})
    lo, hi = wilson(k, n)
    return {"clean_claims": n, "flagged": k, "rate": k / n if n else None, "ci": [lo, hi],
            "flagged_claims": flagged}  # fmt: skip


def as_rows(planted: list[Planted]) -> list[dict]:
    return [asdict(p) for p in planted]
