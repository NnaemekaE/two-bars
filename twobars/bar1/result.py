"""Result types shared by the Bar 1 checks."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

STATUSES = ("verified", "stale", "failed", "unchecked")


@dataclass
class Check:
    name: str  # numeric | freshness | event | absence | filing | person | citation | quote
    passed: bool | None  # None: not applicable here, or pending data
    detail: str


@dataclass
class Evidence:
    """What the brief page shows when a reader clicks a sentence's chip."""

    source: str  # "XBRL fact" | "8-K index" | "filing span" | "Wikidata"
    text: str
    highlight: str | None = None
    url: str | None = None
    accession: str | None = None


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
    """failed if any non-freshness check failed; unchecked if a check is pending its data
    (a quoted span whose filing text is not committed); stale if only freshness failed."""
    hard = [c for c in checks if c.passed is False and c.name != "freshness"]
    if hard:
        return "failed", "; ".join(f"{c.name}: {c.detail}" for c in hard)
    pending = [c for c in checks if c.passed is None]
    if pending:
        return "unchecked", "; ".join(f"{c.name}: {c.detail}" for c in pending)
    if any(c.passed is False and c.name == "freshness" for c in checks):
        fresh = next(c for c in checks if c.name == "freshness")
        return "stale", f"freshness: {fresh.detail}"
    if not any(c.passed is True and c.name != "citation" for c in checks):
        return "unchecked", "no deterministic check applies to this sentence form"
    return "verified", "every applicable check passed"
