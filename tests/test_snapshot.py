"""The committed snapshot reproduces from its rules: targets, lookalikes, and the as-of view."""

from __future__ import annotations

import pandas as pd

from twobars.config import LOOKALIKE_MAX_REVENUE_RATIO, LOOKALIKES_PER_TARGET, PUBLIC
from twobars.snapshot.lookalikes import in_band, sic_level
from twobars.snapshot.universe import select_targets


def test_target_rule_reproduces_targets_csv() -> None:
    committed = pd.read_csv(PUBLIC / "targets.csv", dtype=str, keep_default_na=False)
    fresh = select_targets().astype(str)
    assert list(fresh["entity_id"]) == list(committed["entity_id"])
    assert list(fresh["ticker"]) == ["INTC", "AMD", "MU", "ADI", "HON", "EMR", "MMM", "CAT"]
    assert (fresh["coverage"].astype(int) >= 5).all()


def test_lookalike_invariants() -> None:
    looks = pd.read_csv(PUBLIC / "lookalikes.csv", dtype=str)
    targets = pd.read_csv(PUBLIC / "targets.csv", dtype=str)
    assert looks.groupby("target_entity_id").size().eq(LOOKALIKES_PER_TARGET).all()
    assert set(looks["target_entity_id"]) == set(targets["entity_id"])
    assert not (looks["target_entity_id"] == looks["lookalike_entity_id"]).any()
    assert not looks.duplicated(["target_entity_id", "lookalike_entity_id"]).any()
    for r in looks.itertuples():
        assert in_band(float(r.asof_revenue_ratio))
        assert in_band(float(r.frame_revenue_ratio))
        assert int(r.sic_match_level) == sic_level(r.lookalike_sic, r.target_sic) >= 2
    assert 1 / LOOKALIKE_MAX_REVENUE_RATIO < 1 < LOOKALIKE_MAX_REVENUE_RATIO
    # Exact SIC matches are used before broader ones, per target.
    for _, g in looks.groupby("target_entity_id"):
        levels = list(g.sort_values("rank")["sic_match_level"].astype(int))
        assert levels == sorted(levels, reverse=True)


def test_snapshot_only_holds_rows_known_at_the_snapshot(snap) -> None:
    for c in snap.companies.values():
        assert (c.facts_all["known_at"] <= snap.at).all()
        assert (c.events["known_at"] <= snap.at).all()
        assert (c.filings["known_at"] <= snap.at).all() if len(c.filings) else True
        assert len(c.facts) > 0


def test_each_target_has_four_lookalikes_loaded(snap) -> None:
    assert len(snap.targets) == 8
    for t in snap.targets:
        assert len(snap.lookalikes[t]) == LOOKALIKES_PER_TARGET
        assert all(e in snap.companies for e in snap.lookalikes[t])


def test_pending_sources_are_empty_not_invented() -> None:
    assert pd.read_parquet(PUBLIC / "officers.parquet").empty
    assert pd.read_parquet(PUBLIC / "spans.parquet").empty
    docs = pd.read_csv(PUBLIC / "documents.csv", dtype=str)
    assert len(docs) == 16 and set(docs["status"]) == {"pending"}


def test_every_lookalike_has_filing_dates_for_anchors(snap) -> None:
    """Fetched lookalikes carry their own 10-K and 10-Q filings (peer_filings.parquet), so a
    target's filing-date anchors can collide with a lookalike's as they should."""
    for t in snap.targets:
        for e in snap.lookalikes[t]:
            forms = set(snap.companies[e].filings["form"])
            assert {"10-K", "10-Q"} <= forms, e
            assert (snap.companies[e].filings["known_at"] <= snap.at).all()


def test_snapshot_errors_name_the_fix(monkeypatch, capsys) -> None:
    from asofkit.edgar import OfflineCacheMiss
    from twobars.snapshot import build

    def offline(**kw):
        raise OfflineCacheMiss("offline and not cached: https://data.sec.gov/example")

    monkeypatch.setattr(build, "build", offline)
    monkeypatch.setattr("sys.argv", ["build", "--rebuild"])
    assert build.main() == 2
    assert "unset ASOFKIT_OFFLINE" in capsys.readouterr().err
