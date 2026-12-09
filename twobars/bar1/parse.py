"""Re-parse a claim sentence into something a deterministic check can test.

Checks never trust structured fields a generator filled in. They read the sentence the seller
would say, so a mutated or paraphrased sentence is checked exactly as written:
- whether a sentence is an inference is read from its words ("<premise>, so <conclusion>",
  "Given that <premise>, <conclusion>", a hedge such as "likely"), whatever type the
  generator declared;
- `uncovered()` lists the words of a sentence that no check reads (a second figure, an
  appended clause), so a sentence is verified only when its checks cover all of it.
The sentence forms this parser understands are listed in docs/METHOD.md; anything else is
"unchecked" and goes to the entailment judge (pending run).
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
NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "eighteen": 18, "twenty-four": 24,
    "thirty-six": 36,
}  # fmt: skip
WINDOW = re.compile(
    rf"\b(?:in|during|within)\s+the\s+(?:last\s+|past\s+|prior\s+)?"
    rf"(?P<n>\d{{1,3}}|{'|'.join(NUMBER_WORDS)})\s+months?\s+"
    rf"(?:before|ended|ending|through|to|up to)\s+(?P<date>(?:{MONTH})\s+\d{{1,2}},\s+\d{{4}})",
    re.IGNORECASE,
)
FILED_FORM = re.compile(
    r"\bfiled its (?:most recent|latest|last)\s+(?:annual report on\s+|quarterly report on\s+)?"
    r"(?:form\s+)?(10-K|10-Q)\b",
    re.IGNORECASE,
)
PERSON = re.compile(
    r"^\s*(?P<name>[A-Z][\w.'\-]*(?:\s+[A-Z][\w.'\-]*){0,4})\s+(?:is|serves as|has been)\s+"
    r"(?:the\s+)?(?:company's\s+)?(?:chief executive officer|CEO)\b"
)
INFERENCE_GIVEN = re.compile(r"^\s*(?:given that|because|since)\s+(?P<rest>.+)$", re.IGNORECASE)
INFERENCE_SO = re.compile(r"^(?P<p>.+?),\s+so\s+(?P<c>.+)$", re.IGNORECASE)
# Words that mark a sentence as going beyond what a filing states. "May" the month is not one.
HEDGE = re.compile(
    r"\b(?:likely|unlikely|probably|possibly|perhaps|might|could|would|should|will|"
    r"expects?|plans?|intends?|anticipates?|appears?|seems?)\b|\bmay\b(?!\s+\d)",
    re.IGNORECASE,
)
PARENS = re.compile(r"\([^)]*\)")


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
    window_months: int | None = None
    form: str | None = None
    person: str | None = None
    premise: Parsed | None = None
    premise_text: str | None = None
    conclusion: str | None = None
    mixed: bool = False  # inference words in a sentence that also states a fact, no split
    money_used: int = 0  # money tokens a check reads (the first ones in the sentence)
    percent_used: int = 0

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


def _date(month: str, day: str, year: str) -> dt.date | None:
    """A calendar date, or None for an impossible one ("February 29, 2025")."""
    try:
        return dt.date(int(year), MONTHS.index(month) + 1, int(day))
    except ValueError:
        return None


def parse_date(text: str) -> dt.date | None:
    """The first valid date in the text (an impossible date is skipped, never raised)."""
    dates = parse_dates(text)
    return dates[0] if dates else None


def parse_dates(text: str) -> list[dt.date]:
    return [d for d in (_date(*g) for g in DATE.findall(text)) if d is not None]


def invalid_dates(text: str) -> list[str]:
    """Dates written in the text that are not calendar dates, as written."""
    return [m.group(0) for m in DATE.finditer(text) if _date(*m.groups()) is None]


def _months_word(s: str) -> int:
    return int(s) if s.isdigit() else NUMBER_WORDS[s.lower()]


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
        return Parsed(
            "growth", attribute, period, percent=pct, direction=direction, from_to=ft,
            money_used=2 if ft else 0, percent_used=1,
        )  # fmt: skip
    if pct is not None and re.search(r"operating margin", text, re.I):
        return Parsed("margin", "operating_income", period, percent=pct, percent_used=1)
    if pct is not None and OF_REVENUE.search(text):
        return Parsed("ratio", attribute, period, percent=pct, percent_used=1)
    amount = parse_money(text)
    if amount is not None:
        if attribute == "operating_income" and LOSS.search(text) and amount.value > 0:
            amount = Number(-amount.value, amount.tolerance, amount.text)
        return Parsed("amount", attribute, period, money=amount, money_used=1)
    return None


def _event(text: str) -> Parsed | None:
    codes_m = ITEM_CODES.search(text)
    codes = re.findall(r"\d\.\d{2}", codes_m.group(1)) if codes_m else []
    title_m = ITEM_TITLE.search(text)
    title = title_m.group(1).strip() if title_m else None
    if ABSENCE.search(text) and codes:
        w = WINDOW.search(text)
        end = parse_date(w.group("date")) if w else None
        months = _months_word(w.group("n")) if w else None
        return Parsed(
            "absence", item_codes=codes, item_title=title, window_end=end, window_months=months
        )
    if EIGHT_K.search(text) and codes:
        return Parsed("event", date=parse_date(text), item_codes=codes, item_title=title)
    return None


def _factual(text: str) -> Parsed:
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


def _premise_split(text: str) -> tuple[str, str] | None:
    """(premise, conclusion) for "<premise>, so <conclusion>" and "Given that <premise>,
    <conclusion>". A "Given that" premise may hold commas ("on October 23, 2025, ..."), so
    every comma is tried, shortest premise first, and the first premise that parses with
    every word covered wins; failing that, the longest premise that parses; failing that, the
    first comma."""
    m = INFERENCE_SO.match(text)
    if m:
        return m.group("p").strip(), m.group("c").strip()
    m = INFERENCE_GIVEN.match(text)
    if not m:
        return None
    rest = m.group("rest")
    cuts = [i for i in range(len(rest)) if rest.startswith(", ", i)]
    parsed = []
    for i in cuts:
        premise, conclusion = rest[:i].strip(), rest[i + 2 :].strip()
        if not conclusion:
            continue
        p = _factual(premise)
        if p.kind != "unknown":
            if not uncovered(premise, p):
                return premise, conclusion
            parsed.append((premise, conclusion))
    if parsed:
        return parsed[-1]
    return (rest[: cuts[0]].strip(), rest[cuts[0] + 2 :].strip()) if cuts else None


def parse_claim(text: str, claim_type: str | None = None) -> Parsed:
    """Parse one sentence. The declared type is a hint only: a sentence is an inference when
    its words say so, whatever the generator declared."""
    split = _premise_split(text)
    hedged = bool(HEDGE.search(PARENS.sub(" ", text)))
    if split is not None:
        premise_text, conclusion = split
        premise = _factual(premise_text)
        return Parsed(
            "inference",
            premise=premise if premise.kind != "unknown" else None,
            premise_text=premise_text,
            conclusion=conclusion.rstrip("."),
        )
    if claim_type == "inference" or hedged:
        fact = _factual(text)
        return Parsed(
            "inference", conclusion=text.strip().rstrip("."), mixed=fact.kind != "unknown"
        )
    return _factual(text)


# Words a sentence may carry beyond what its checks read, without changing its claim. Negation
# ("not", "no") and direction words ("rose", "fell") change a claim, so they are filler only
# where a check reads them: "No" in an absence sentence, a direction in a growth sentence.
FILLER = frozenset(
    re.findall(
        r"\S+",
        """
        a an the of for in on at as to from by its it is was were are has have had been be and
        or than with this that which reported reports reporting report filed files furnished
        most recent latest last year years over compared prior total net company company's
        companies' companies months month before ended ending through during within past
        expense expenses spending approximately about roughly nearly some form item items chief
        executive officer ceo serves served current currently annual quarterly fiscal quarter
        period periods
        """,
    )
)
KIND_FILLER = {
    "absence": frozenset({"no"}),
    "growth": frozenset(
        {"rose", "grew", "increased", "climbed", "fell", "declined", "decreased", "dropped"}
        | {"up", "down"}
    ),
}
SUBJECTS = re.compile(r"\b(?:the company|the registrant|the firm)(?:'s)?\b", re.IGNORECASE)
WORDS = re.compile(r"[A-Za-z0-9$%][A-Za-z0-9$%.,'&\-]*")
PERIOD_PATTERNS = (QTR_WORDS, QTR_SHORT, FISCAL_YEAR, LATEST_YEAR, LATEST_QUARTER)
FORM_TOKENS = re.compile(
    r"\b(?:form\s+)?(?:8-K|10-K|10-Q)(?:/A)?\b|\bItems?\s+\d\.\d{2}(?:\s*(?:,|and|,\s*and)\s*"
    r"\d\.\d{2})*|\b(?:annual|quarterly) report on\b",
    re.IGNORECASE,
)


def _drop_first(pattern: re.Pattern[str], text: str, k: int) -> str:
    for _ in range(k):
        m = pattern.search(text)
        if not m:
            break
        text = text[: m.start()] + " " + text[m.end() :]
    return text


def uncovered(text: str, p: Parsed, names: list[str] | tuple[str, ...] = ()) -> list[str]:
    """Words of a factual sentence that none of its checks read.

    Removed before counting: the company's names, the parsed figures (only as many money and
    percent tokens as the check reads, first ones first), the attribute and period phrases,
    dates, form and item tokens, the absence window, an 8-K item title in parentheses (the
    caption check reads it), the person's name, and filler words. What is left is a claim no
    check covers: a second figure, an appended clause, another company's name.
    """
    if p.kind in ("unknown", "inference"):
        return []
    s = text
    if p.kind in ("event", "absence"):
        s = PARENS.sub(" ", s)
    for n in sorted(names, key=len, reverse=True):
        if n:
            s = re.sub(rf"\b{re.escape(n)}\b(?:'s)?", " ", s, flags=re.IGNORECASE)
    s = SUBJECTS.sub(" ", s)
    if p.person:
        s = s.replace(p.person, " ")
    s = WINDOW.sub(" ", s)
    s = AS_OF.sub(" ", s)
    s = DATE.sub(" ", s)
    s = _drop_first(MONEY, s, p.money_used)
    s = _drop_first(PERCENT, s, p.percent_used)
    if p.kind == "ratio":
        s = re.sub(r"\bof\s+(?:total\s+)?(?:revenue|net sales|sales)\b", " ", s, flags=re.I)
    if p.attribute is not None:
        for name, pat in ATTRIBUTES:
            if name == p.attribute or (p.kind == "margin" and name == "operating_income"):
                s = pat.sub(" ", s)
        if p.attribute == "cash":
            s = re.sub(r"\b(?:cash\s+)?equivalents\b|\brestricted\b", " ", s, flags=re.I)
    for pat in PERIOD_PATTERNS:
        s = pat.sub(" ", s)
    s = YOY.sub(" ", s)
    s = FORM_TOKENS.sub(" ", s)
    left = []
    for w in WORDS.findall(s):
        w = w.strip(".,'")
        if w and w.lower() not in FILLER and w.lower() not in KIND_FILLER.get(p.kind, ()):
            left.append(w)
    return left
