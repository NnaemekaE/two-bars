"""Seller verbs: what a seller may do with each sentence.

- Say it: verified and fresh.
- Show the math: a derived figure (growth, margin, share of revenue) from verified facts,
  with the arithmetic displayed.
- Ask it: an inference beyond the source whose premise verifies, rewritten as a discovery
  question for the customer.
- Check first: correct but stale, or a sentence no deterministic rule covers.
- Cut: fails verification; listed under "what we could not stand behind".

The "Ask it" rewrite is deterministic: drop the hedge ("likely", "probably"), move the first
auxiliary verb to the front, and keep the verified premise as the lead-in.
"""

from __future__ import annotations

import re

from twobars.bar1.result import ClaimResult
from twobars.config import ASK_IT_MAX, SAY_IT_LEAD

VERBS = ("Say it", "Show the math", "Ask it", "Check first", "Cut")
HEDGES = re.compile(r"\b(likely|probably|possibly|perhaps)\s+", re.IGNORECASE)
MODAL_BE = re.compile(r"^(?P<subj>.+?)\s+(?:may|might|could)\s+be\s+(?P<rest>.+)$", re.I)
AUX = re.compile(r"^(?P<subj>.+?)\s+(?P<aux>is|are|was|were|will|can|has|have)\s+(?P<rest>.+)$")


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


def to_question(conclusion: str) -> str:
    c = conclusion.strip().rstrip(".?!")
    c = HEDGES.sub("", c)
    m = MODAL_BE.match(c)
    if m:
        subj = m.group("subj")
        aux = "Are" if re.search(r"\b\w+s\b$", subj) and not subj.endswith("ss") else "Is"
        return f"{aux} {subj[:1].lower() + subj[1:]} {m.group('rest')}?"
    m = AUX.match(c)
    if m:
        subj = m.group("subj")
        return f"{_cap(m.group('aux'))} {subj[:1].lower() + subj[1:]} {m.group('rest')}?"
    return f"Is it the case that {c[:1].lower() + c[1:]}?"


def ask_it(premise_text: str | None, conclusion: str) -> str:
    q = to_question(conclusion)
    if premise_text:
        p = premise_text.strip().rstrip(".")
        return f"{_cap(p)}. {q}"
    return q


def verb_for(r: ClaimResult) -> str:
    if r.status == "failed":
        return "Cut"
    if r.status in ("stale", "unchecked"):
        return "Check first"
    if r.kind.startswith("inference"):
        return "Ask it"
    if r.math:
        return "Show the math"
    return "Say it"


def assign(results: list[ClaimResult]) -> list[ClaimResult]:
    from twobars.bar1.parse import parse_claim

    for r in results:
        r.verb = verb_for(r)
        if r.verb == "Ask it":
            p = parse_claim(r.text, "inference")
            r.question = ask_it(p.premise_text, p.conclusion or r.text)
    return results


def counts(results: list[ClaimResult]) -> dict[str, int]:
    out = dict.fromkeys(VERBS, 0)
    for r in results:
        out[r.verb or "Cut"] += 1
    return out


def render_order(results: list[ClaimResult]) -> dict[str, list[ClaimResult]]:
    """Phone budget: three Say it lines lead; at most three Ask it questions are shown."""
    say = [r for r in results if r.verb == "Say it"]
    ask = [r for r in results if r.verb == "Ask it"]
    return {
        "lead": say[:SAY_IT_LEAD],
        "math": [r for r in results if r.verb == "Show the math"],
        "ask": ask[:ASK_IT_MAX],
        "more_facts": say[SAY_IT_LEAD:],
        "more_questions": ask[ASK_IT_MAX:],
        "check": [r for r in results if r.verb == "Check first"],
        "cut": [r for r in results if r.verb == "Cut"],
    }
