"""Run every deterministic Bar 1 check on a claim and give it one status.

Status:
- verified: a content check (figure, event, absence, filing date, person) passed, every other
  check passed, and the checks cover every word of the sentence that carries a claim;
- stale: correct, but older than its freshness SLA allows (or not the newest value);
- failed: a value, date, item, person, quote, caption, or citation check failed; or an
  inference with no premise from the record (no receipt);
- unchecked: no deterministic rule covers the sentence form, or part of it (a second figure,
  an appended clause, an inference mixed into a factual sentence), or its data are pending.
  The entailment judge (pending run) is the route for these.

An inference ("<premise>, so <conclusion>") takes the status of its premise; its conclusion is
asked, not checked. An inference with no premise from the record fails: a seller needs a
receipt for why they ask.
"""

from __future__ import annotations

import pandas as pd

from twobars.bar1 import absence, freshness, numeric, person, quote
from twobars.bar1.citation import check_citation
from twobars.bar1.parse import Parsed, invalid_dates, parse_claim, uncovered
from twobars.bar1.result import Check, ClaimResult, Evidence, status_from
from twobars.config import SNAPSHOT_AT
from twobars.generate.schema import Brief, Claim
from twobars.names import name_variants, short_name
from twobars.snapshot.load import CompanySnapshot, Snapshot

NO_RECEIPT = "no receipt: an inference with no premise from the record"
MIXED = "an inference mixed into a factual sentence, with no premise and conclusion split"


def company_names(company: CompanySnapshot) -> list[str]:
    return name_variants(company.name, company.ticker) + [
        short_name(n) for n in company.former_names
    ]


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
        checks, ev = absence.check_absence(company, p, at)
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


def _result(brief_id: str, claim: Claim, kind: str, checks: list[Check], **kw) -> ClaimResult:
    status, reason = status_from(checks)
    return ClaimResult(brief_id, claim.claim_id, claim.text, claim.type, kind, status, reason,
                       checks, **kw)  # fmt: skip


def check_claim(
    company: CompanySnapshot, brief_id: str, claim: Claim, at: pd.Timestamp = SNAPSHOT_AT
) -> ClaimResult:
    p = parse_claim(claim.text, claim.type)
    checks: list[Check] = [
        Check("date", False, f"not a calendar date: {d}") for d in invalid_dates(claim.text)
    ]
    target, target_text = p, claim.text
    if p.kind == "inference":
        if p.premise is None and p.mixed:
            return _result(brief_id, claim, p.kind, [*checks, Check("coverage", None, MIXED)])
        if p.premise is None:
            if not checks:
                premise = Check("premise", False, "no checkable premise in the sentence")
                return ClaimResult(brief_id, claim.claim_id, claim.text, claim.type, p.kind,
                                   "failed", NO_RECEIPT, [premise])  # fmt: skip
            return _result(brief_id, claim, p.kind, checks)
        target, target_text = p.premise, p.premise_text or ""
    content, evidence, math = _checks_for(company, target, claim, at)
    checks += content
    left = uncovered(target_text, target, company_names(company))
    if left:
        checks.append(Check("coverage", None, f"words no check covers: {' '.join(left[:10])}"))
    q, qev = quote.check_quote(company, claim.cite)
    if q is not None:
        checks.append(q)
        evidence = evidence + qev
    kind = p.kind if p.kind != "inference" else f"inference:{target.kind}"
    return _result(
        brief_id, claim, kind, checks, evidence=evidence, math=math if target.derived else None
    )


def check_brief(snapshot: Snapshot, brief: Brief) -> list[ClaimResult]:
    company = snapshot.companies[brief.entity_id]
    return [check_claim(company, brief.brief_id, c, snapshot.at) for c in brief.claims]
