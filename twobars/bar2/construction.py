"""Bar 2 criteria 2 to 6 for template briefs, known by construction, not hand-annotated.

A deterministic template fills a next-step field only when its rule produced one, so whether
a template brief meets criteria 2 to 6 is known from the fields the generator filled in:
- c2 why-now tied to a dated event: `why_now` is set (the template writes it only from a
  dated 8-K in the 12-month index);
- c3 names a role or person to engage: `engage` is set;
- c4 next step with an owner and a timeframe: `owner_role` and `timeframe` are both set;
- c5 sizes the stake from the account's own numbers: `stake` is set (the template writes it
  only from the company's own selling, general and administrative expense);
- c6 says what would change the recommendation: `what_would_change` is set.

These values are never used as human labels: they do not enter judge acceptance, and LLM
briefs are not scored this way. They exist so the quadrant can be drawn on ILLUSTRATIVE
template briefs today, labeled "known by construction".
"""

from __future__ import annotations

from twobars.generate.schema import Brief

LABEL = "known by construction, not hand-annotated"
CRITERIA = ("c2_why_now", "c3_role", "c4_next_step", "c5_stake", "c6_would_change")


def by_construction(brief: Brief) -> dict[str, int]:
    if brief.generator != "template":
        raise ValueError(f"{brief.brief_id}: only template briefs have labels by construction")
    ns = brief.next_step
    return {
        "c2_why_now": int(ns.why_now is not None),
        "c3_role": int(ns.engage is not None),
        "c4_next_step": int(ns.owner_role is not None and ns.timeframe is not None),
        "c5_stake": int(ns.stake is not None),
        "c6_would_change": int(ns.what_would_change is not None),
    }
