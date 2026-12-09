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
