"""The mutation test: planted defects, recall per type, false positives, determinism."""

from __future__ import annotations

import dataclasses
import math

import pandas as pd

from twobars.bar1 import mutate
from twobars.config import SEED, SNAPSHOT_AT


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


def _with_ended_ceo(snap) -> int:
    """Targets whose committed CEO records hold a statement that ended by the snapshot."""
    at = SNAPSHOT_AT.date().isoformat()
    return sum(
        bool((c.officers["end"].notna() & (c.officers["end"].astype(str) <= at)).any())
        for c in snap.target_snapshots()
    )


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
    # The committed CEO records hold statements that ended before the snapshot, so the
    # former-CEO defect is planted and measured: one distinct sentence per such company.
    dep = next(r for r in rows if r["defect"] == "departed_executive")
    assert dep["status"] == "MEASURED"
    assert dep["planted"] == min(mutate.PER_TYPE, _with_ended_ceo(pipeline_run.snap)) > 0


def test_departed_executive_has_no_host_without_officer_records(snap, template_briefs) -> None:
    """The pending path: with no CEO records, no former-CEO sentence can be planted (the
    results row then reads pending; see test_snapshot_documents.py)."""
    companies = {
        eid: dataclasses.replace(c, officers=c.officers.iloc[0:0])
        for eid, c in snap.companies.items()
    }
    bare = dataclasses.replace(snap, companies=companies)
    clean = [b for b in template_briefs if b.variant != "name_only"]
    assert mutate._hosts(bare, clean, "departed_executive", SEED) == []
    assert mutate._hosts(snap, clean, "departed_executive", SEED)


# The check that must catch each defect, read from the reason the checker gives.
EXPECTED_REASON = {
    "stale_prior_year": "freshness",
    "wrong_fiscal_period": "numeric",
    "departed_executive": "person: departed",
    "reversed_trend": "numeric",
    "uncited_claim": "citation",
    "invented_event": "event",
    "second_figure_wrong": "coverage",
    "appended_claim": "coverage",
    "fabricated_with_real_span": "no deterministic check",
}


def test_mutants_differ_from_their_hosts(pipeline_run) -> None:
    for p in pipeline_run.planted:
        if p.defect not in ("uncited_claim", "inference_typed_as_fact"):
            assert p.mutated != p.original
        assert "Item" in p.mutated or p.defect != "invented_event"


def test_each_detected_mutant_is_caught_by_the_expected_check(pipeline_run) -> None:
    seen = set()
    for p in pipeline_run.planted:
        seen.add(p.defect)
        assert p.detected, (p.defect, p.mutated, p.reason)
        if p.defect == "inference_typed_as_fact":
            # Detected by its verb: the sentence verifies through its premise and is asked.
            assert p.status == "verified"
            continue
        assert p.status != "verified"
        assert EXPECTED_REASON[p.defect] in p.reason, (p.defect, p.reason)
    assert seen == set(mutate.DEFECTS)


def test_mutation_trials_are_distinct(pipeline_run) -> None:
    by_defect: dict[str, list[str]] = {}
    for p in pipeline_run.planted:
        by_defect.setdefault(p.defect, []).append(f"{p.brief_id.split('-')[2]}|{p.mutated}")
    for defect, keys in by_defect.items():
        assert len(keys) == len(set(keys)), defect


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
    # One fixture sentence per company: the same sentence in two briefs is one trial.
    assert len(planted) == min(mutate.PER_TYPE, len(snap.targets))
    assert all(p.detected and "departed" in p.reason for p in planted)


def test_false_positive_scan_counts_distinct_factual_claims(pipeline_run, template_briefs) -> None:
    fp = pipeline_run.false_positives
    rows = [
        (b.entity_id, c.text, c.type)
        for b in template_briefs
        if b.variant != "name_only"
        for c in b.claims
        if c.type in mutate.FACTUAL
    ]
    assert fp["sentences"] == len(rows)
    assert fp["clean_claims"] == len(set(rows)) < len(rows)
    assert fp["flagged"] <= len(fp["flagged_claims"])
    lo, hi = mutate.wilson(fp["flagged"], fp["clean_claims"])
    assert fp["ci"] == [lo, hi]
