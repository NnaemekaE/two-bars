"""The two bars side by side on template briefs: anchor density (criterion 1), labels known by
construction (criteria 2 to 6), and the correct-by-actionable quadrant. LLM briefs stay
pending until labels or an ACCEPTED judge exist.
"""

from __future__ import annotations

import dataclasses

from twobars.bar2 import anchors
from twobars.config import ACTIONABLE_CRITERIA_BAR, ANCHOR_DENSITY_BAR
from twobars.generate.schema import Brief, Claim
from twobars.llm.client import CachedClient
from twobars.pipeline import BriefRun, _llm_bar2

from fakes import FakeProvider


def _by_variant(runs: list[BriefRun]) -> dict[str, list[BriefRun]]:
    out: dict[str, list[BriefRun]] = {}
    for br in runs:
        out.setdefault(br.brief.variant, []).append(br)
    return out


def test_quadrant_cells_on_template_briefs(pipeline_run) -> None:
    v = _by_variant(pipeline_run.template)
    assert all(not br.correct and br.actionable is False for br in v["name_only"])
    assert all(br.correct and br.actionable is False for br in v["grounded"])
    assert all(br.correct and br.actionable for br in v["grounded_specific"])
    for br in pipeline_run.template:
        assert br.criteria_met == int(br.anchors.passed) + sum(br.bar2.values())
        assert br.actionable == (br.criteria_met >= ACTIONABLE_CRITERIA_BAR)


def test_anchor_density_masks_the_company_name(snap, template_briefs) -> None:
    b = next(x for x in template_briefs if x.brief_id == "tpl-name_only-INTC-s1")
    res = anchors.anchors(snap, b)
    assert res.count == 0 and not res.passed  # the name alone is never an anchor
    g = next(x for x in template_briefs if x.brief_id == "tpl-grounded-INTC-s1")
    res = anchors.anchors(snap, g)
    assert res.density >= ANCHOR_DENSITY_BAR and res.passed


def test_lookalike_collisions_are_not_anchors(snap, template_briefs) -> None:
    host = next(x for x in template_briefs if x.brief_id == "tpl-grounded-INTC-s1")
    look = snap.companies[snap.lookalikes[host.entity_id][0]]
    row = look.facts[look.facts["attribute"] == "revenue"].iloc[-1]
    from twobars.snapshot import xbrl

    text = f"Revenue was {xbrl.money(float(row['value'])).text}."
    b = Brief.model_validate(
        host.model_dump()
        | {"claims": [Claim(claim_id="x-c01", text=text, type="figure").model_dump()]}
    )
    res = anchors.anchors(snap, b)
    assert res.count == 0  # a lookalike's own figure does not count for this company


def test_llm_bar2_needs_labels_or_an_accepted_judge(snap, template_briefs, tmp_path) -> None:
    b = template_briefs[0].model_copy(
        update={"brief_id": "llm-grounded-INTC-s1", "generator": "llm", "model_id": "m"}
    )
    br = BriefRun(b, [], anchors.anchors(snap, b))
    crits = ("c2_why_now", "c3_role", "c4_next_step", "c5_stake", "c6_would_change")
    judged = {c: {b.brief_id: 1} for c in crits}
    _llm_bar2([br], {}, judged, accepted=set())
    assert br.bar2 is None and br.actionable is None  # verdicts alone are not enough
    _llm_bar2([br], {}, judged, accepted=set(crits))
    assert br.bar2 == dict.fromkeys(crits, 1) and br.bar2_source == "accepted judge"
    br2 = dataclasses.replace(br, bar2=None, bar2_source="pending")
    human = {c: {b.brief_id: 0} for c in crits}
    _llm_bar2([br2], human, judged, accepted=set(crits))
    assert br2.bar2 == dict.fromkeys(crits, 0) and br2.bar2_source == "human labels"
    assert CachedClient(FakeProvider(), cache_dir=tmp_path).offline  # offline by default


def test_correct_is_undecided_while_unchecked_sentences_could_tip_it(snap, template_briefs) -> None:
    from twobars.bar1.result import ClaimResult

    b = template_briefs[0]

    def run_of(statuses: list[str]) -> BriefRun:
        rs = [ClaimResult(b.brief_id, f"c{i}", "x", "figure", "amount", s, "")
              for i, s in enumerate(statuses)]  # fmt: skip
        return BriefRun(b, rs, anchors.anchors(snap, b))

    assert run_of(["verified"] * 10).correct is True
    assert run_of(["verified"] * 8 + ["unchecked"] * 2).correct is None
    assert run_of(["verified"] * 8 + ["failed"] * 2).correct is False
    assert run_of(["verified"] * 5 + ["unchecked"] * 5).correct is None
    assert run_of(["verified"] * 5 + ["failed", "unchecked"] * 2 + ["failed"]).correct is False


def test_order_agreement_counts_verdicts_where_both_orders_match() -> None:
    from twobars.bar2.judges import Verdict, order_agreement

    vs = [
        Verdict("b1", "c2_why_now", "yes", "yes", 1, True, ""),
        Verdict("b2", "c2_why_now", "yes", "no", 0, False, ""),
        Verdict("b1", "c3_role", "no", "no", 0, True, ""),
    ]
    assert order_agreement(vs) == {"c2_why_now": (1, 2), "c3_role": (1, 1)}


def test_entailment_reads_an_inference_premise_only() -> None:
    from twobars.bar1.entailment import judged_text
    from twobars.bar1.result import ClaimResult

    text = "Revenue for fiscal 2024 was $53.1 billion, so budgets are likely tight."
    r = ClaimResult("b", "c1", text, "inference", "inference:amount", "verified", "")
    assert judged_text(r) == "Revenue for fiscal 2024 was $53.1 billion"
    fact = ClaimResult("b", "c2", "Revenue for fiscal 2024 was $53.1 billion.", "figure",
                       "amount", "verified", "")  # fmt: skip
    assert judged_text(fact) == fact.text
