"""Deterministic template briefs (ILLUSTRATIVE, not a model): rebuild, labels, and fields."""

from __future__ import annotations

import dataclasses
import json

import pytest

from twobars.bar2 import construction
from twobars.config import BRIEFS
from twobars.generate import templates, variants
from twobars.generate.schema import VARIANTS


def test_rebuild_equals_committed_file(snap) -> None:
    fresh = templates.build_all(snap)
    committed = (BRIEFS / templates.TEMPLATE_FILE).read_text("utf-8").splitlines()
    assert [json.dumps(b.model_dump(), sort_keys=True) for b in fresh] == committed


def test_counts_and_labels(template_briefs) -> None:
    assert len(template_briefs) == 48
    assert {b.variant for b in template_briefs} == set(VARIANTS)
    assert "SYNTHETIC" not in templates.TEMPLATE_FILE and "ILLUSTRATIVE" in templates.TEMPLATE_FILE
    for b in template_briefs:
        assert b.generator == "template" and b.model_id is None
        assert b.label == "ILLUSTRATIVE: deterministic template, not a model"
        assert 10 <= len(b.claims) <= 16


def test_name_only_has_no_receipts(template_briefs) -> None:
    for b in template_briefs:
        if b.variant == "name_only":
            assert all(c.cite is None for c in b.claims)
            assert all(c.type == "inference" for c in b.claims)


def test_grounded_claims_cite_accessions(template_briefs) -> None:
    for b in template_briefs:
        if b.variant == "name_only":
            continue
        for c in b.claims:
            assert c.cite is not None and (c.cite.accession or c.cite.url), c.text


def test_inferences_state_their_premise(template_briefs) -> None:
    for b in template_briefs:
        if b.variant == "name_only":
            continue
        for c in b.claims:
            if c.type == "inference":
                assert ", so " in c.text


def test_next_step_fields_by_variant(template_briefs) -> None:
    for b in template_briefs:
        ns = b.next_step
        specific = b.variant == "grounded_specific"
        for field in ("engage", "owner_role", "timeframe", "why_now", "stake", "what_would_change"):
            assert (getattr(ns, field) is not None) == specific, (b.brief_id, field)
        if specific:
            assert ns.why_now.startswith("Why now: on ")
            assert "8-K" in ns.why_now and "Stake:" in ns.stake


def test_labels_by_construction(template_briefs) -> None:
    for b in template_briefs:
        got = construction.by_construction(b)
        assert set(got) == set(construction.CRITERIA)
        expected = 1 if b.variant == "grounded_specific" else 0
        assert set(got.values()) == {expected}


def test_construction_refuses_llm_briefs(template_briefs) -> None:
    b = template_briefs[0].model_copy(update={"generator": "llm", "model_id": "m"})
    with pytest.raises(ValueError):
        construction.by_construction(b)


def _shuffled(snap, seed: int):
    """The same snapshot with every company's rows in a different order."""
    companies = {}
    for eid, c in snap.companies.items():
        companies[eid] = dataclasses.replace(
            c,
            events=c.events.sample(frac=1.0, random_state=seed).reset_index(drop=True),
            filings=c.filings.sample(frac=1.0, random_state=seed).reset_index(drop=True),
        )
    return dataclasses.replace(snap, companies=companies)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_briefs_and_prompts_do_not_depend_on_row_order(snap, seed) -> None:
    """Ties (one 8-K reporting several items at the same instant) are broken by an explicit
    rule, so the order rows arrive in never changes a brief or a prompt."""
    shuffled = _shuffled(snap, seed)
    a = [b.model_dump() for b in templates.build_all(snap)]
    b = [b.model_dump() for b in templates.build_all(shuffled)]
    assert a == b
    for c in snap.target_snapshots():
        assert variants.fact_sheet(c) == variants.fact_sheet(shuffled.companies[c.entity_id])
