"""The mutation test: planted defects, recall per type, false positives, determinism."""

from __future__ import annotations

import dataclasses
import math

import pandas as pd

from twobars.bar1 import mutate


def test_wilson_interval_known_values() -> None:
    lo, hi = mutate.wilson(10, 10)
    assert math.isclose(lo, 10 / (10 + 1.959963984540054**2)) and hi == 1.0
    lo, hi = mutate.wilson(0, 10)
    assert lo == 0.0 and math.isclose(hi, 1 - 10 / (10 + 1.959963984540054**2))
    assert all(math.isnan(x) for x in mutate.wilson(0, 0))


def test_plant_is_deterministic(snap, template_briefs) -> None:
    a = mutate.as_rows(mutate.plant(snap, template_briefs))
    b = mutate.as_rows(mutate.plant(snap, template_briefs))
    assert a == b


def test_recall_table_shape(pipeline_run) -> None:
    rows = mutate.recall_table(pipeline_run.planted)
    assert [r["defect"] for r in rows] == list(mutate.DEFECTS)
    for r in rows:
        assert r["planted"] <= mutate.PER_TYPE
        if r["planted"]:
            assert r["status"] == "MEASURED"
            assert r["ci_low"] <= r["recall"] <= r["ci_high"]
        else:
            assert r["status"] == "PENDING" and r["recall"] is None
    # With no officer records committed, departed_executive cannot be planted.
    dep = next(r for r in rows if r["defect"] == "departed_executive")
    assert dep["planted"] == 0


def test_mutants_differ_from_their_hosts(pipeline_run) -> None:
    for p in pipeline_run.planted:
        if p.defect != "uncited_claim":
            assert p.mutated != p.original
        assert p.detected == (p.status != "verified")
        assert "Item" in p.mutated or p.defect != "invented_event"


def test_departed_executive_with_fixture_officers(snap, template_briefs) -> None:
    fixture = pd.DataFrame(
        [
            {
                "person": "Fixture Former Chief",
                "start": "2015-01-01",
                "end": "2024-06-30",
                "source_url": "https://example.invalid/fixture-record",
            }
        ]
    )
    companies = {
        eid: dataclasses.replace(c, officers=fixture) if c.is_target else c
        for eid, c in snap.companies.items()
    }
    fixture_snap = dataclasses.replace(snap, companies=companies)
    planted = [
        p for p in mutate.plant(fixture_snap, template_briefs) if p.defect == "departed_executive"
    ]
    assert len(planted) == mutate.PER_TYPE
    assert all(p.detected and "departed" in p.reason for p in planted)


def test_false_positive_scan_counts_factual_claims(pipeline_run, template_briefs) -> None:
    fp = pipeline_run.false_positives
    expected = sum(
        1
        for b in template_briefs
        if b.variant != "name_only"
        for c in b.claims
        if c.type in mutate.FACTUAL
    )
    assert fp["clean_claims"] == expected
    assert fp["flagged"] == len(fp["flagged_claims"])
