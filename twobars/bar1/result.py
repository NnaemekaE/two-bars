"""Result types shared by the Bar 1 checks."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

STATUSES = ("verified", "stale", "failed", "unchecked")


# Checks that test what a sentence claims. Citation, quote, caption, and freshness checks
# corroborate a claim; they can never verify one on their own.
CONTENT_CHECKS = ("numeric", "event", "absence", "filing", "person", "entailment")


@dataclass
class Check:
    # numeric | event | absence | filing | person | entailment (content checks);
    # freshness | citation | quote | caption | date | coverage | premise
    name: str
    passed: bool | None  # None: pending data, or part of the sentence no check covers
    detail: str


@dataclass
class Evidence:
    """What the brief page shows when a reader clicks a sentence's chip."""

    source: str  # "XBRL fact" | "8-K index" | "filing span" | "Wikidata"
    text: str
    highlight: str | None = None
    url: str | None = None
    accession: str | None = None
    data_url: str | None = None  # the XBRL concept's data on data.sec.gov, for a fact


@dataclass
class ClaimResult:
    brief_id: str
    claim_id: str
    text: str
    type: str
    kind: str
    status: str  # one of STATUSES
    reason: str
    checks: list[Check] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    math: str | None = None
    verb: str | None = None
    question: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def status_from(checks: list[Check]) -> tuple[str, str]:
    """In order: failed if any non-freshness check failed; unchecked if a check is pending (a
    quoted span whose filing text is not committed, words no check covers); unchecked if no
    content check passed (a citation or a quote alone verifies nothing); stale if only
    freshness failed; otherwise verified."""
    hard = [c for c in checks if c.passed is False and c.name != "freshness"]
    if hard:
        return "failed", "; ".join(f"{c.name}: {c.detail}" for c in hard)
    pending = [c for c in checks if c.passed is None]
    if pending:
        return "unchecked", "; ".join(f"{c.name}: {c.detail}" for c in pending)
    if not any(c.passed is True and c.name in CONTENT_CHECKS for c in checks):
        return "unchecked", "no deterministic check applies to this sentence form"
    if any(c.passed is False and c.name == "freshness" for c in checks):
        fresh = next(c for c in checks if c.name == "freshness" and c.passed is False)
        return "stale", f"freshness: {fresh.detail}"
    return "verified", "every applicable check passed"
