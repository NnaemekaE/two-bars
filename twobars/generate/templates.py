"""Deterministic template briefs: ILLUSTRATIVE, not model output.

Three templates mirror the three LLM generator variants so every check, verb, and page can
run today without model credit:
- name_only: knows only the company name and sector; writes generic sentences, no receipts.
- grounded: reads the snapshot (XBRL facts, 8-K index, filing dates) and cites each sentence.
- grounded_specific: the same facts plus more company-specific sentences and a next step with
  an owner, a timeframe, a dated why-now, a stake sized from the company's own numbers, and
  what would change the recommendation.

Two samples per template differ by a seeded choice of sentences and phrasings. Every brief is
labeled "ILLUSTRATIVE: deterministic template, not a model". Template text is the author's
own wording; it is never presented as model output.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

import pandas as pd

from twobars.bar1.freshness import SLA_DAYS
from twobars.config import BRIEFS, SEED, SNAPSHOT_AT, SNAPSHOT_LABEL
from twobars.generate.schema import TEMPLATE_LABEL, VARIANTS, Brief, Cite, Claim, NextStep
from twobars.names import short_name
from twobars.periods import ORDINALS, fmt_date
from twobars.snapshot import events as ev8k
from twobars.snapshot import xbrl
from twobars.snapshot.load import CompanySnapshot, Snapshot, snapshot

TEMPLATE_FILE = "template_briefs_ILLUSTRATIVE.jsonl"
SAMPLES = (1, 2)
SECTOR_PHRASE = {
    "semiconductors": "semiconductor",
    "industrial_machinery": "industrial",
}

GENERIC = (
    "{s} likely faces pressure to control operating costs.",
    "{s} is probably investing in digital transformation.",
    "Leaders at {s} are likely reviewing technology spending.",
    "{s} likely has a complex supply chain.",
    "Competition in the {sector} market is likely increasing for {s}.",
    "{s} may be consolidating vendors to reduce costs.",
    "Sales teams at {s} likely want better account data.",
    "{s} is likely exploring automation to improve margins.",
    "Executives at {s} probably care about revenue growth.",
    "{s} may be open to a pilot this quarter.",
    "Data quality is likely a concern for {s}.",
    "{s} likely evaluates vendors on return on investment.",
)


def brief_id(generator: str, variant: str, ticker: str, sample: int) -> str:
    prefix = "tpl" if generator == "template" else "llm"
    return f"{prefix}-{variant}-{ticker}-s{sample}"


def _rng(bid: str) -> random.Random:
    return random.Random(f"{SEED}:{bid}")


def _fact_cite(row) -> Cite:
    p = row["period"]
    return Cite(
        accession=row["accession"],
        section=f"XBRL {xbrl.concept_of(row['method'])} {p.short()}",
        span=None,
        url=row["source_url"],
    )


class Facts:
    """The figures a grounded template may state, each with its receipt."""

    def __init__(self, c: CompanySnapshot) -> None:
        self.c = c
        self.s = short_name(c.name)

    def row(self, attr: str, kind: str):
        """Newest (period, fact) of a kind, or (None, None) if missing or past its SLA.

        A clean template brief states only fresh figures, so the false-positive rate on
        clean briefs measures the checker, not the template.
        """
        p = self.c.latest(attr, kind)
        if p is None or (SNAPSHOT_AT.date() - p.end).days > SLA_DAYS[kind]:
            return None, None
        return p, self.c.fact(attr, p)

    # Sentences. Each returns (text, cite) or None when the facts are missing.
    def revenue_annual(self, alt: bool) -> tuple[str, Cite] | None:
        p, r = self.row("revenue", "annual")
        if r is None:
            return None
        m = xbrl.money(r["value"]).text
        if alt:
            return f"Revenue for {p.label()} was {m}.", _fact_cite(r)
        return f"{self.s} reported revenue of {m} for {p.label()}.", _fact_cite(r)

    def _growth(self, kind: str) -> tuple[str, str, Cite] | None:
        p, r = self.row("revenue", kind)
        if r is None:
            return None
        prior = xbrl.prior_period(p, self.c.periods("revenue", kind))
        pr = self.c.fact("revenue", prior) if prior else None
        if pr is None:
            return None
        g = xbrl.growth(r["value"], pr["value"])
        if g is None or abs(g) < 0.1:
            return None
        verb = "rose" if g > 0 else "fell"
        core = f"Revenue {verb} {xbrl.percent(g).text} year over year in {p.label()}"
        full = f"{core}, from {xbrl.money(pr['value']).text} to {xbrl.money(r['value']).text}."
        return core, full, _fact_cite(r)

    def revenue_growth(self, kind: str = "annual") -> tuple[str, Cite] | None:
        g = self._growth(kind)
        return (g[1], g[2]) if g else None

    def growth_premise(self, kind: str = "annual") -> tuple[str, Cite, float] | None:
        g = self._growth(kind)
        if not g:
            return None
        sign = 1.0 if " rose " in g[0] else -1.0
        return g[0], g[2], sign

    def margin(self) -> tuple[str, Cite, float] | None:
        p, r = self.row("operating_income", "annual")
        rev = self.c.fact("revenue", p) if p else None
        if r is None or rev is None:
            return None
        m = xbrl.ratio(r["value"], rev["value"])
        if m is None:
            return None
        pct = xbrl.percent(m).text
        word = "negative " if m < 0 else ""
        return f"Operating margin was {word}{pct} in {p.label()}", _fact_cite(r), m

    def share(self, attr: str) -> tuple[str, Cite, float] | None:
        p, r = self.row(attr, "annual")
        rev = self.c.fact("revenue", p) if p else None
        if r is None or rev is None:
            return None
        m = xbrl.ratio(r["value"], rev["value"])
        if m is None or m <= 0:
            return None
        phrase = xbrl.ATTRIBUTE_PHRASE[attr]
        text = f"{phrase[:1].upper()}{phrase[1:]} was {xbrl.percent(m).text} of revenue in "
        return text + p.label(), _fact_cite(r), m

    def amount(self, attr: str) -> tuple[str, Cite, float] | None:
        p, r = self.row(attr, "annual")
        if r is None or r["value"] <= 0:
            return None
        phrase = xbrl.ATTRIBUTE_PHRASE[attr]
        verb = "were" if attr == "capex" else "was"
        text = f"{phrase[:1].upper()}{phrase[1:]} {verb} {xbrl.money(r['value']).text} in "
        return text + p.label(), _fact_cite(r), float(r["value"])

    def operating_income(self) -> tuple[str, Cite] | None:
        p, r = self.row("operating_income", "annual")
        if r is None:
            return None
        v = float(r["value"])
        what = "an operating loss" if v < 0 else "operating income"
        return (
            f"{self.s} reported {what} of {xbrl.money(v).text} for {p.label()}.",
            _fact_cite(r),
        )

    def cash(self) -> tuple[str, Cite] | None:
        p, r = self.row("cash", "instant")
        if r is None:
            return None
        phrase = xbrl.cash_phrase(xbrl.concept_of(r["method"]))
        return (
            f"{phrase[:1].upper()}{phrase[1:]} were {xbrl.money(r['value']).text} as of "
            f"{fmt_date(p.end)}.",
            _fact_cite(r),
        )

    def quarter_revenue(self) -> tuple[str, Cite] | None:
        p, r = self.row("revenue", "quarter")
        if r is None:
            return None
        return (
            f"Revenue was {xbrl.money(r['value']).text} in the {ORDINALS[p.quarter]} quarter "
            f"of fiscal {p.fiscal_year}.",
            _fact_cite(r),
        )

    def filed(self, form: str) -> tuple[str, Cite] | None:
        f = self.c.filings[self.c.filings["form"] == form]
        f = f.sort_values(["known_at", "accession"], kind="stable")
        if f.empty:
            return None
        last = f.iloc[-1]
        d = fmt_date(pd.Timestamp(last["filing_date"]).date())
        return (
            f"{self.s} filed its most recent {form} on {d}.",
            Cite(accession=last["accession"], section=f"{form} filing", url=last["source_url"]),
        )

    def events(self) -> list[dict]:
        """Notable 8-K items, newest first: sentence, premise form, cite, item code, date.

        One sentence per 8-K. When an 8-K reports several notable items, the one earliest in
        ev8k.NOTABLE_ITEMS is used (an explicit priority, never the order rows arrive in).
        """
        e = ev8k.ordered(self.c.events[self.c.events["item_code"].isin(ev8k.NOTABLE_ITEMS)])
        out, seen = [], set()
        for _, r in e.iterrows():
            if r["accession"] in seen:
                continue
            seen.add(r["accession"])
            code = r["item_code"]
            d = fmt_date(ev8k.filing_date(r))
            title = ev8k.title(code)
            cite = Cite(
                accession=r["accession"], section=f"8-K Item {code}", span=title,
                url=r["source_url"],
            )  # fmt: skip
            out.append(
                {
                    "text": f"On {d}, {self.s} filed an 8-K reporting Item {code} ({title}).",
                    "premise": f"On {d}, {self.s} filed an 8-K reporting Item {code}",
                    "cite": cite,
                    "code": code,
                    "date": d,
                }
            )
        return out

    def absences(self) -> list[tuple[str, Cite]]:
        present = set(self.c.events["item_code"])
        out = []
        for code in ev8k.ABSENCE_ITEMS:
            if code in present:
                continue
            out.append(
                (
                    f"No 8-K reporting Item {code} ({ev8k.title(code)}) was filed in the 12 "
                    f"months before {SNAPSHOT_LABEL}.",
                    Cite(section="8-K index", url=ev8k.edgar_8k_index_url(self.c.cik)),
                )
            )
        return out


def _inferences(f: Facts) -> list[tuple[str, Cite]]:
    out: list[tuple[str, Cite]] = []
    g = f.growth_premise()
    if g:
        text, cite, sign = g
        if sign < 0:
            out.append((f"{text}, so budgets for new tools are likely under review.", cite))
        else:
            out.append(
                (f"{text}, so the company is likely adding capacity in operations and sales.", cite)
            )
    m = f.margin()
    if m and m[2] < 5:
        out.append((f"{m[0]}, so cost reduction is likely a priority this year.", m[1]))
    rnd = f.share("rnd")
    if rnd and rnd[2] >= 10:
        out.append(
            (f"{rnd[0]}, so engineering leaders are likely involved in new tool purchases.", rnd[1])
        )
    capex = f.amount("capex")
    rev = f.row("revenue", "annual")[1]
    if capex and rev is not None and capex[2] / float(rev["value"]) >= 0.08:
        out.append(
            (f"{capex[0]}, so large capital projects are likely competing for budget.", capex[1])
        )
    conclusions = {
        "5.02": "leadership priorities may be changing",
        "2.05": "a restructuring program is likely under way",
        "2.01": "integration work is likely under way",
    }
    for code, conclusion in conclusions.items():
        ev = next((e for e in f.events() if e["code"] == code), None)
        if ev:
            out.append((f"{ev['premise']}, so {conclusion}.", ev["cite"]))
    sga = f.share("sga")
    if sga and sga[2] >= 15:
        out.append((f"{sga[0]}, so overhead spending is likely under scrutiny.", sga[1]))
    return out


def _claims(items: list[tuple[str, Cite | None, str]], bid: str) -> list[Claim]:
    return [
        Claim(claim_id=f"{bid}-c{i:02d}", text=t, type=ty, cite=c)
        for i, (t, c, ty) in enumerate(items, 1)
    ]


def name_only(c: CompanySnapshot, sample: int) -> Brief:
    bid = brief_id("template", "name_only", c.ticker, sample)
    rng = _rng(bid)
    s = short_name(c.name)
    sector = SECTOR_PHRASE.get(c.sector, "industry")
    picks = rng.sample(range(len(GENERIC)), k=10 + rng.randint(0, 2))
    items = [(GENERIC[i].format(s=s, sector=sector), None, "inference") for i in picks]
    return Brief(
        brief_id=bid,
        entity_id=c.entity_id,
        ticker=c.ticker,
        company=s,
        variant="name_only",
        generator="template",
        sample=sample,
        as_of=SNAPSHOT_LABEL,
        label=TEMPLATE_LABEL,
        claims=_claims(items, bid),
        next_step=NextStep(
            action="Schedule a discovery meeting to learn about current priorities."
        ),
    )


def _fact_items(f: Facts, rng: random.Random, specific: bool) -> list[tuple[str, Cite, str]]:
    items: list[tuple[str, Cite, str]] = []

    def add(x, ty: str = "figure") -> None:
        if x:
            items.append((x[0] if x[0].endswith(".") else x[0] + ".", x[1], ty))

    alt = rng.random() < 0.5
    add(f.revenue_annual(alt))
    add(f.revenue_growth())
    m = f.margin()
    add((m[0], m[1]) if m else None)
    optional = [
        lambda: f.operating_income(),
        lambda: (lambda a: (a[0], a[1]) if a else None)(f.amount("capex")),
        lambda: f.cash(),
        lambda: f.quarter_revenue(),
        lambda: (lambda a: (a[0], a[1]) if a else None)(f.share("rnd")),
        lambda: (lambda a: (a[0], a[1]) if a else None)(f.share("sga")),
        lambda: f.revenue_growth("quarter"),
    ]
    k = 5 if specific else 3
    for fn in rng.sample(optional, k=k):
        add(fn())
    form = "10-Q" if rng.random() < 0.5 else "10-K"
    add(f.filed(form), "date")
    if specific:
        add(f.filed("10-K" if form == "10-Q" else "10-Q"), "date")
    evs = f.events()
    n_ev = 2 if specific else 1
    offset = rng.randrange(2) if len(evs) > n_ev else 0
    for ev in evs[offset : offset + n_ev]:
        items.append((ev["text"], ev["cite"], "event"))
    abs_ = f.absences()
    if abs_:
        t, cite = abs_[rng.randrange(len(abs_))]
        items.append((t, cite, "event"))
    return items


def _next_step_specific(f: Facts) -> NextStep:
    sga = f.amount("sga")
    stake = (
        f"Stake: {sga[0][0].lower() + sga[0][1:]}; a 1% saving is "
        f"{xbrl.money(0.01 * sga[2]).text} a year."
        if sga
        else None
    )
    evs = f.events()
    why = None
    priority = ("5.02", "2.05", "2.01", "1.01", "2.06", "1.05", "2.02")
    ranked = sorted(
        (e for e in evs if e["code"] in priority), key=lambda e: priority.index(e["code"])
    )
    pick = ranked[0] if ranked else (evs[0] if evs else None)
    if pick:
        why = (
            f"Why now: on {pick['date']}, {f.s} filed an 8-K reporting Item {pick['code']} "
            f"({ev8k.title(pick['code'])})."
        )
    m = f.margin()
    if m is None:
        change = "What would change this: a new 8-K reporting a leadership change."
    elif m[2] < 0:
        change = (
            "What would change this: if the next 10-Q reports an operating profit, lead with "
            "growth instead of cost."
        )
    else:
        floor = xbrl.percent(max(m[2] - 5.0, 0.0)).text
        change = (
            f"What would change this: if the next 10-Q reports operating margin below {floor}, "
            "lead with cost instead of growth."
        )
    return NextStep(
        action="Request a 30-minute working session on cost visibility",
        engage=f"Engage: {f.s}'s finance leadership (the chief financial officer's team)",
        owner_role="Owner: the account executive, with a solutions engineer",
        timeframe="Timeframe: within 10 business days",
        why_now=why,
        stake=stake,
        what_would_change=change,
    )


def grounded(c: CompanySnapshot, sample: int, specific: bool) -> Brief:
    variant = "grounded_specific" if specific else "grounded"
    bid = brief_id("template", variant, c.ticker, sample)
    rng = _rng(bid)
    f = Facts(c)
    items = _fact_items(f, rng, specific)
    inf = _inferences(f)
    n_inf = min(len(inf), 3 if specific else 2)
    for t, cite in rng.sample(inf, k=n_inf):
        items.append((t if t.endswith(".") else t + ".", cite, "inference"))
    if specific:
        ns = _next_step_specific(f)
    else:
        p = c.latest("revenue", "annual")
        ns = NextStep(action=f"Request a discovery meeting to review the {p.label()} results.")
    return Brief(
        brief_id=bid,
        entity_id=c.entity_id,
        ticker=c.ticker,
        company=f.s,
        variant=variant,
        generator="template",
        sample=sample,
        as_of=SNAPSHOT_LABEL,
        label=TEMPLATE_LABEL,
        claims=_claims(items, bid),
        next_step=ns,
    )


def build_all(snap: Snapshot | None = None) -> list[Brief]:
    snap = snap or snapshot()
    out = []
    for c in snap.target_snapshots():
        for variant in VARIANTS:
            for sample in SAMPLES:
                if variant == "name_only":
                    out.append(name_only(c, sample))
                else:
                    out.append(grounded(c, sample, specific=variant == "grounded_specific"))
    return out


def write(briefs: list[Brief], path: Path | None = None) -> Path:
    path = path or BRIEFS / TEMPLATE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for b in briefs:
            fh.write(json.dumps(b.model_dump(), ensure_ascii=False, sort_keys=True) + "\n")
    return path


def load(path: Path | None = None) -> list[Brief]:
    path = path or BRIEFS / TEMPLATE_FILE
    return [Brief.model_validate_json(line) for line in path.read_text("utf-8").splitlines()]


def main() -> int:
    briefs = build_all()
    p = write(briefs)
    print(f"wrote {len(briefs)} template briefs to {p.relative_to(p.parents[2])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
