"""Re-parse a claim sentence into something a deterministic check can test.

Checks never trust structured fields a generator filled in. They read the sentence the seller
would say, so a mutated or paraphrased sentence is checked exactly as written. The sentence
forms this parser understands are listed in docs/METHOD.md; anything else is "unchecked" and
goes to the entailment judge (pending run).
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from twobars.periods import MONTHS, ORDINAL_TO_Q

MONTH = "|".join(MONTHS)
DATE = re.compile(rf"\b({MONTH})\s+(\d{{1,2}}),\s+(\d{{4}})\b")
MONEY = re.compile(
    r"(?P<neg>-|negative\s+|minus\s+)?\$\s?(?P<num>\d[\d,]*(?:\.\d+)?)\s*"
    r"(?P<scale>trillion|billion|million|thousand)?",
    re.IGNORECASE,
)
PERCENT = re.compile(
    r"(?P<neg>-|negative\s+|minus\s+)?(?P<num>\d+(?:\.\d+)?)\s?(?:%|percent\b)", re.IGNORECASE
)
SCALE = {"trillion": 1e12, "billion": 1e9, "million": 1e6, "thousand": 1e3, None: 1.0}

QTR_WORDS = re.compile(
    r"\b(first|second|third|fourth)\s+(?:fiscal\s+)?quarter\s+(?:of\s+)?"
    r"(?:fiscal\s+(?:year\s+)?)?(\d{4})\b",
    re.IGNORECASE,
)
QTR_SHORT = re.compile(
    r"\bQ([1-4])\s*(?:of\s+)?(?:fiscal\s+(?:year\s+)?|FY\s?)?(\d{4})\b", re.IGNORECASE
)
FISCAL_YEAR = re.compile(r"\bfiscal\s+(?:year\s+)?(\d{4})\b|\bFY\s?(\d{4})\b", re.IGNORECASE)
AS_OF = re.compile(rf"\bas of\s+(?:{MONTH})\s+\d{{1,2}},\s+\d{{4}}", re.IGNORECASE)
LATEST_YEAR = re.compile(r"\b(?:most recent|latest|last)\s+fiscal\s+year\b", re.IGNORECASE)
LATEST_QUARTER = re.compile(r"\b(?:most recent|latest|last)\s+(?:fiscal\s+)?quarter\b", re.I)

# Attribute keywords; the earliest match in the sentence names the attribute.
ATTRIBUTES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("rnd", re.compile(r"research and development|\bR&D\b", re.I)),
    ("sga", re.compile(r"selling, general,? and administrative|\bSG&A\b", re.I)),
    ("capex", re.compile(r"capital expenditures?|capital spending|\bcapex\b", re.I)),
    ("operating_income", re.compile(r"operating (?:income|loss|profit|margin)", re.I)),
    ("cash", re.compile(r"\bcash\b", re.I)),
    ("revenue", re.compile(r"\brevenues?\b|\bnet sales\b|\bsales\b", re.I)),
)
LOSS = re.compile(r"operating loss", re.I)
UP = re.compile(r"\b(rose|grew|increased|climbed|was up|up)\b", re.I)
DOWN = re.compile(r"\b(fell|declined|decreased|dropped|was down|down)\b", re.I)
YOY = re.compile(r"year over year|year-over-year|from the prior year|compared with", re.I)
FROM_TO = re.compile(r"\bfrom\s+(\$[^,;]+?)\s+to\s+(\$[^,;.]+(?:\.\d+)?[^,;.]*)", re.I)
OF_REVENUE = re.compile(r"%\s+of\s+(?:total\s+)?(?:revenue|net sales|sales)\b", re.I)

ABSENCE = re.compile(
    r"^\s*(?:no\s+(?:form\s+)?8-K\b|.{0,80}?\b(?:did not|has not) file(?:d)? an?\s+8-K\b)",
    re.IGNORECASE,
)
EIGHT_K = re.compile(r"\b(?:filed|furnished)\s+an?\s+(?:form\s+)?8-K\b", re.IGNORECASE)
ITEM_CODES = re.compile(r"\bItems?\s+((?:\d\.\d{2})(?:\s*(?:,|and|,\s*and)\s*\d\.\d{2})*)", re.I)
ITEM_TITLE = re.compile(r"\bItem\s+\d\.\d{2}\s*\(([^)]*)\)", re.IGNORECASE)
LAST_MONTHS = re.compile(r"\b(\d{1,2}|twelve)\s+months\s+before\b", re.IGNORECASE)
FILED_FORM = re.compile(
    r"\bfiled its (?:most recent|latest|last)\s+(?:annual report on\s+|quarterly report on\s+)?"
    r"(?:form\s+)?(10-K|10-Q)\b",
    re.IGNORECASE,
)
PERSON = re.compile(
    r"^\s*(?P<name>[A-Z][\w.'\-]*(?:\s+[A-Z][\w.'\-]*){0,4})\s+(?:is|serves as|has been)\s+"
    r"(?:the\s+)?(?:company's\s+)?(?:chief executive officer|CEO)\b"
)
INFERENCE_GIVEN = re.compile(r"^\s*(?:given that|because|since)\s+(?P<p>.+?),\s+(?P<c>.+)$", re.I)
INFERENCE_SO = re.compile(r"^(?P<p>.+?),\s+so\s+(?P<c>.+)$", re.IGNORECASE)


@dataclass(frozen=True)
class Number:
    value: float
    tolerance: float
    text: str


@dataclass(frozen=True)
class PeriodRef:
    kind: str  # annual | quarter | instant | latest_annual | latest_quarter
    fiscal_year: int | None = None
    quarter: int | None = None
    date: dt.date | None = None

    def label(self) -> str:
        if self.kind == "annual":
            return f"fiscal {self.fiscal_year}"
        if self.kind == "quarter":
            return f"Q{self.quarter} fiscal {self.fiscal_year}"
        if self.kind == "instant" and self.date:
            return self.date.isoformat()
        return self.kind.replace("_", " ")


@dataclass
class Parsed:
    kind: str  # amount | growth | margin | ratio | event | absence | filing_date | person
    # | inference | unknown
    attribute: str | None = None
    period: PeriodRef | None = None
    money: Number | None = None
    percent: Number | None = None
    direction: int = 0
    from_to: tuple[Number, Number] | None = None
    date: dt.date | None = None
    item_codes: list[str] = field(default_factory=list)
    item_title: str | None = None
    window_end: dt.date | None = None
    form: str | None = None
    person: str | None = None
    premise: Parsed | None = None
    premise_text: str | None = None
    conclusion: str | None = None

    @property
    def derived(self) -> bool:
        return self.kind in ("growth", "margin", "ratio")


def _number(m: re.Match[str], scale: float | None = None) -> Number:
    raw = m.group("num").replace(",", "")
    decimals = len(raw.split(".")[1]) if "." in raw else 0
    s = scale if scale is not None else SCALE[(m.groupdict().get("scale") or "").lower() or None]
    sign = -1.0 if m.group("neg") else 1.0
    return Number(sign * float(raw) * s, 0.5 * 10.0 ** (-decimals) * s, m.group(0).strip())


def parse_money(text: str) -> Number | None:
    m = MONEY.search(text)
    return _number(m) if m else None


def parse_percent(text: str) -> Number | None:
    m = PERCENT.search(text)
    return _number(m, 1.0) if m else None


def parse_date(text: str) -> dt.date | None:
    m = DATE.search(text)
    if not m:
        return None
    return dt.date(int(m.group(3)), MONTHS.index(m.group(1)) + 1, int(m.group(2)))


def parse_dates(text: str) -> list[dt.date]:
    return [dt.date(int(y), MONTHS.index(mo) + 1, int(d)) for mo, d, y in DATE.findall(text)]


def parse_period(text: str) -> PeriodRef | None:
    m = QTR_WORDS.search(text)
    if m:
        return PeriodRef("quarter", int(m.group(2)), ORDINAL_TO_Q[m.group(1).lower()])
    m = QTR_SHORT.search(text)
    if m:
        return PeriodRef("quarter", int(m.group(2)), int(m.group(1)))
    m = AS_OF.search(text)
    if m:
        return PeriodRef("instant", date=parse_date(m.group(0)))
    m = FISCAL_YEAR.search(text)
    if m:
        return PeriodRef("annual", int(m.group(1) or m.group(2)))
    if LATEST_QUARTER.search(text):
        return PeriodRef("latest_quarter")
    if LATEST_YEAR.search(text):
        return PeriodRef("latest_annual")
    return None


def parse_attribute(text: str) -> str | None:
    best: tuple[int, int, str] | None = None
    for rank, (name, pat) in enumerate(ATTRIBUTES):
        m = pat.search(text)
        if m and (best is None or (m.start(), rank) < best[:2]):
            best = (m.start(), rank, name)
    return best[2] if best else None


def _figure(text: str) -> Parsed | None:
    attribute = parse_attribute(text)
    period = parse_period(text)
    if attribute is None or period is None:
        return None
    pct = parse_percent(text)
    if pct is not None and YOY.search(text) and (UP.search(text) or DOWN.search(text)):
        up, down = UP.search(text), DOWN.search(text)
        direction = 1 if up and (not down or up.start() < down.start()) else -1
        ft = None
        m = FROM_TO.search(text)
        if m:
            a, b = parse_money(m.group(1)), parse_money(m.group(2))
            if a and b:
                ft = (a, b)
        return Parsed("growth", attribute, period, percent=pct, direction=direction, from_to=ft)
    if pct is not None and re.search(r"operating margin", text, re.I):
        return Parsed("margin", "operating_income", period, percent=pct)
    if pct is not None and OF_REVENUE.search(text):
        return Parsed("ratio", attribute, period, percent=pct)
    amount = parse_money(text)
    if amount is not None:
        if attribute == "operating_income" and LOSS.search(text) and amount.value > 0:
            amount = Number(-amount.value, amount.tolerance, amount.text)
        return Parsed("amount", attribute, period, money=amount)
    return None


def _event(text: str) -> Parsed | None:
    codes_m = ITEM_CODES.search(text)
    codes = re.findall(r"\d\.\d{2}", codes_m.group(1)) if codes_m else []
    title_m = ITEM_TITLE.search(text)
    title = title_m.group(1).strip() if title_m else None
    if ABSENCE.search(text) and codes:
        dates = parse_dates(text)
        return Parsed(
            "absence", item_codes=codes, item_title=title, window_end=dates[-1] if dates else None
        )
    if EIGHT_K.search(text) and codes:
        return Parsed("event", date=parse_date(text), item_codes=codes, item_title=title)
    return None


def parse_claim(text: str, claim_type: str | None = None) -> Parsed:
    """Parse one sentence. `claim_type` only decides whether to look for an inference."""
    if claim_type == "inference":
        m = INFERENCE_GIVEN.match(text) or INFERENCE_SO.match(text)
        if m:
            premise_text = m.group("p").strip()
            premise = parse_claim(premise_text)
            return Parsed(
                "inference",
                premise=premise if premise.kind != "unknown" else None,
                premise_text=premise_text,
                conclusion=m.group("c").strip().rstrip("."),
            )
        return Parsed("inference", conclusion=text.strip().rstrip("."))
    ev = _event(text)
    if ev is not None:
        return ev
    m = FILED_FORM.search(text)
    if m:
        dates = parse_dates(text)
        return Parsed("filing_date", form=m.group(1).upper(), date=dates[-1] if dates else None)
    m = PERSON.match(text)
    if m:
        return Parsed("person", person=m.group("name").strip())
    fig = _figure(text)
    if fig is not None:
        return fig
    return Parsed("unknown")
