"""Canary test: rows that became public one second after the snapshot never reach a snapshot,
a template brief, an LLM prompt, or a check result, and are visible once their time passes.

Canaries are SYNTHETIC rows from asofkit (is_synthetic = true), planted in a temporary copy of
data/public; committed data is never touched.
"""

from __future__ import annotations

import shutil

import pandas as pd
import pytest

from asofkit import AsOfStore, check_store_canaries, find_canary_leaks, make_canaries
from twobars.bar1.check import check_brief
from twobars.config import CORE, PUBLIC, SNAPSHOT_AT
from twobars.generate import templates, variants
from twobars.generate.schema import VARIANTS
from twobars.snapshot.load import _paths, load_snapshot


@pytest.fixture(scope="module")
def planted(tmp_path_factory):
    public = tmp_path_factory.mktemp("public")
    for p in PUBLIC.iterdir():
        if p.is_file():
            shutil.copy2(p, public / p.name)
    targets = list(pd.read_csv(PUBLIC / "targets.csv", dtype=str)["entity_id"])
    canaries, facts, events = make_canaries(targets, [SNAPSHOT_AT], seed=20251231)
    assert facts["is_synthetic"].all() and events["is_synthetic"].all()
    for name, rows in (("peer_facts.parquet", facts), ("peer_events.parquet", events)):
        base = pd.read_parquet(public / name)
        rows = rows.astype({c: base[c].dtype for c in ("known_at", "retrieved_at")})
        pd.concat([base, rows[base.columns]], ignore_index=True).to_parquet(public / name)
    return public, canaries


def test_store_hides_canaries_until_known(planted) -> None:
    public, canaries = planted
    store = AsOfStore.from_parquet(**_paths(CORE, public))
    report = check_store_canaries(store, canaries)
    assert report.planted == len(canaries) == 16
    assert report.ok, report.leaked


def test_no_canary_reaches_briefs_prompts_or_results(planted) -> None:
    public, canaries = planted
    snap = load_snapshot(CORE, public, SNAPSHOT_AT)
    assert not find_canary_leaks(snap.companies, canaries)
    briefs = templates.build_all(snap)
    assert len(briefs) == 48
    assert not find_canary_leaks([b.model_dump() for b in briefs], canaries)
    prompts = [variants.prompt(c, v) for c in snap.target_snapshots() for v in VARIANTS]
    prompts += [variants.after_prompt(c) for c in snap.target_snapshots()]
    assert not find_canary_leaks(prompts, canaries)
    results = [r.to_dict() for b in briefs for r in check_brief(snap, b)]
    assert not find_canary_leaks(results, canaries)


def test_canaries_are_reachable_after_their_time(planted) -> None:
    public, canaries = planted
    later = load_snapshot(CORE, public, SNAPSHOT_AT + pd.Timedelta(seconds=2))
    leaked = {leak.token for leak in find_canary_leaks(later.companies, canaries)}
    assert leaked == {c.token for c in canaries}  # the test is not vacuous
