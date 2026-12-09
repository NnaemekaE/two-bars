"""No excluded company appears in any universe, target list, lookalike set, screen, or brief."""

from __future__ import annotations

import json

import pandas as pd

from twobars.snapshot.universe import is_excluded

from repo_files import REPO


def _names() -> dict[str, list[str]]:
    core = REPO / "data" / "core"
    public = REPO / "data" / "public"
    out = {
        "core universe": list(pd.read_csv(core / "universe.csv", dtype=str)["name"]),
        "core entities": list(pd.read_parquet(core / "entities.parquet")["name"].dropna()),
        "targets": list(pd.read_csv(public / "targets.csv", dtype=str)["name"]),
        "lookalikes": list(pd.read_csv(public / "lookalikes.csv", dtype=str)["lookalike_name"]),
        "lookalike screen": list(
            pd.read_csv(public / "lookalike_walk.csv", dtype=str)["name"].dropna()
        ),
        "peer entities": list(pd.read_parquet(public / "peer_entities.parquet")["name"].dropna()),
    }
    briefs = REPO / "data" / "briefs" / "template_briefs_ILLUSTRATIVE.jsonl"
    out["briefs"] = [json.loads(line)["company"] for line in briefs.read_text("utf-8").splitlines()]
    return out


def test_no_excluded_company_in_any_list() -> None:
    bad = []
    for where, names in _names().items():
        assert names, f"{where} is empty"
        bad += [f"{where}: {n}" for n in names if is_excluded(n)]
    assert not bad, bad


def test_exclusions_come_from_a_local_file(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("TWOBARS_EXCLUDE_FILE", raising=False)
    assert not is_excluded("Fixture Excluded Holdings Inc")
    f = tmp_path / "exclude.txt"
    f.write_text("# local list, never committed\nFixture Excluded Holdings\n", "utf-8")
    monkeypatch.setenv("TWOBARS_EXCLUDE_FILE", str(f))
    assert is_excluded("FIXTURE EXCLUDED HOLDINGS INC")
    assert not is_excluded("Fixture Other Corp")


def test_the_lookalike_walk_names_only_same_sector_candidates() -> None:
    walk = pd.read_csv(REPO / "data" / "public" / "lookalike_walk.csv", dtype=str,
                       keep_default_na=False)  # fmt: skip
    other = walk[walk["sic_match_level"] == "0"]
    assert (other["name"] == "").all() and (other["cik"] == "").all()
    assert len(other) == walk["target_ticker"].nunique()  # one count row per target
    assert other["reason"].str.contains("different 2-digit SIC").all()
    named = walk[walk["sic_match_level"] != "0"]
    assert set(named["sic_match_level"]) <= {"2", "3", "4"} and len(named) > 0
