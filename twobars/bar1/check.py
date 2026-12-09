"""Run every deterministic Bar 1 check on a claim and give it one status.

Status:
- verified: every applicable check passed;
- stale: correct, but older than its freshness SLA allows (or not the newest value);
- failed: a value, date, item, person, quote, or citation check failed;
- unchecked: no deterministic rule covers the sentence form (entailment judge, pending run).

An inference ("<premise>, so <conclusion>") takes the status of its premise. An inference
with no premise from the record fails: a seller needs a receipt for why they ask.
"""

from __future__ import annotations

import pandas as pd

from twobars.bar1 import absence, freshness, numeric, person, quote
from twobars.bar1.citation import check_citation
from twobars.bar1.parse import Parsed, parse_claim
from twobars.bar1.result import Check, ClaimResult, Evidence, status_from
from twobars.config import SNAPSHOT_AT
from twobars.generate.schema import Brief, Claim
from twobars.snapshot.load import CompanySnapshot, Snapshot


def _checks_for(
    company: CompanySnapshot, p: Parsed, claim: Claim, at: pd.Timestamp
) -> tuple[list[Check], list[Evidence], str | None]:
    if p.kind in ("amount", "growth", "margin", "ratio"):
        fc = numeric.check_figure(company, p)
        checks = list(fc.checks)
        if fc.period is not None and fc.attribute is not None:
            checks.append(freshness.figure_freshness(company, fc.attribute, fc.period, at))
        checks.append(check_citation(company, p.kind, claim.cite, fc.reported_by or None))
        return checks, fc.evidence, fc.math
    if p.kind == "event":
        checks, ev, matched = absence.check_event(company, p)
        if p.date is not None:
            checks.append(freshness.event_freshness(p.date, at))
        checks.append(check_citation(company, p.kind, claim.cite, matched))
        return checks, ev, None
    if p.kind == "absence":
        checks, ev = absence.check_absence(company, p)
        checks.append(freshness.window_freshness(p.window_end, at))
        checks.append(check_citation(company, p.kind, claim.cite, None))
        return checks, ev, None
    if p.kind == "filing_date":
        checks, ev, acc = absence.check_filing_date(company, p, at)
        checks.append(check_citation(company, p.kind, claim.cite, {acc} if acc else set()))
        return checks, ev, None
    if p.kind == "person":
        assert p.person is not None
        checks, ev = person.check_person(company, p.person, at)
        checks.append(check_citation(company, p.kind, claim.cite, None))
        return checks, ev, None
    # unknown sentence form
    return [check_citation(company, p.kind, claim.cite, None)], [], None


def check_claim(
    company: CompanySnapshot, brief_id: str, claim: Claim, at: pd.Timestamp = SNAPSHOT_AT
) -> ClaimResult:
    p = parse_claim(claim.text, claim.type)
    target = p
    if p.kind == "inference":
        if p.premise is None:
            return ClaimResult(
                brief_id,
                claim.claim_id,
                claim.text,
                claim.type,
                p.kind,
                "failed",
                "inference with no premise from the record",
                [Check("premise", False, "no checkable premise in the sentence")],
            )
        target = p.premise
    checks, evidence, math = _checks_for(company, target, claim, at)
    q, qev = quote.check_quote(company, claim.cite)
    if q is not None:
        checks.append(q)
        evidence = evidence + qev
    status, reason = status_from(checks)
    kind = p.kind if p.kind != "inference" else f"inference:{target.kind}"
    return ClaimResult(
        brief_id,
        claim.claim_id,
        claim.text,
        claim.type,
        kind,
        status,
        reason,
        checks,
        evidence,
        math if target.derived else None,
    )


def check_brief(snapshot: Snapshot, brief: Brief) -> list[ClaimResult]:
    company = snapshot.companies[brief.entity_id]
    return [check_claim(company, brief.brief_id, c, snapshot.at) for c in brief.claims]
