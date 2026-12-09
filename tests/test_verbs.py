"""Verbs: one per sentence, the deterministic Ask it rewrite, and the phone budget."""

from __future__ import annotations

from twobars import verbs
from twobars.bar1.result import ClaimResult
from twobars.config import ASK_IT_MAX, SAY_IT_LEAD


def _r(status: str, kind: str = "amount", math: str | None = None, text: str = "x") -> ClaimResult:
    return ClaimResult("b", f"c{id(text)}", text, "figure", kind, status, "", math=math)


def test_verb_for_each_status() -> None:
    assert verbs.verb_for(_r("failed")) == "Cut"
    assert verbs.verb_for(_r("stale")) == "Check first"
    assert verbs.verb_for(_r("unchecked")) == "Check first"
    assert verbs.verb_for(_r("verified", "inference:amount")) == "Ask it"
    assert verbs.verb_for(_r("verified", "growth", math="a / b - 1")) == "Show the math"
    assert verbs.verb_for(_r("verified")) == "Say it"


def test_question_rewrite() -> None:
    assert verbs.to_question("cost reduction is likely a priority this year") == (
        "Is cost reduction a priority this year?"
    )
    assert verbs.to_question("budgets for new tools are likely under review") == (
        "Are budgets for new tools under review?"
    )
    assert verbs.to_question("Intel may be open to a pilot") == "Is intel open to a pilot?"
    assert verbs.to_question("demand slows").startswith("Is it the case that")
    q = verbs.ask_it("Operating margin was negative 22.0% in fiscal 2024", "cost is a priority")
    assert q == "Operating margin was negative 22.0% in fiscal 2024. Is cost a priority?"


def test_assign_writes_questions_for_ask_it() -> None:
    text = "Revenue for fiscal 2024 was $53.1 billion, so budgets are likely under review."
    r = ClaimResult("b", "c1", text, "inference", "inference:amount", "verified", "")
    verbs.assign([r])
    assert r.verb == "Ask it"
    assert r.question == "Revenue for fiscal 2024 was $53.1 billion. Are budgets under review?"


def test_phone_budget() -> None:
    rs = [_r("verified", text=f"s{i}") for i in range(5)]
    rs += [_r("verified", "inference:amount", text=f"a{i}") for i in range(5)]
    rs += [_r("failed", text="f")]
    for r in rs:
        r.verb = verbs.verb_for(r)
    order = verbs.render_order(rs)
    assert len(order["lead"]) == SAY_IT_LEAD and len(order["ask"]) == ASK_IT_MAX
    assert len(order["more_facts"]) == 5 - SAY_IT_LEAD
    assert len(order["more_questions"]) == 5 - ASK_IT_MAX
    assert len(order["cut"]) == 1
    shown = sum(len(v) for v in order.values())
    assert shown == len(rs)
    counts = verbs.counts(rs)
    assert counts == {"Say it": 5, "Show the math": 0, "Ask it": 5, "Check first": 0, "Cut": 1}


def test_pipeline_assigns_one_verb_to_every_sentence(pipeline_run) -> None:
    for br in pipeline_run.template:
        assert all(r.verb in verbs.VERBS for r in br.results)
        name_only = br.brief.variant == "name_only"
        assert (set(verbs.counts(br.results)) == set(verbs.VERBS)) and (
            not name_only or verbs.counts(br.results)["Cut"] == len(br.results)
        )
