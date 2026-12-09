"""Human label files ship as empty templates. Nothing in the repository fills them."""

from __future__ import annotations

import csv

from twobars import labels
from twobars.generate.schema import VARIANTS

from repo_files import REPO

LABELS = REPO / "labels"


def _rows(name: str) -> tuple[list[str], list[dict]]:
    with (LABELS / name).open(newline="", encoding="utf-8") as fh:
        r = csv.DictReader(fh)
        return list(r.fieldnames or []), list(r)


def test_brief_template_is_pending() -> None:
    cols, rows = _rows(labels.BRIEFS_FILE)
    assert cols == list(labels.BRIEF_COLUMNS)
    assert len(rows) == 48
    assert {r["variant"] for r in rows} == set(VARIANTS)
    for r in rows:
        assert r["status"] == labels.PENDING
        assert r["brief_id"].startswith("llm-")
        for c in labels.CRITERIA_COLUMNS:
            assert r[c] == "" and r[f"{c}_rationale"] == ""
        assert r["rater"] == "" and r["labeled_at"] == ""
    assert labels.brief_labels(LABELS / labels.BRIEFS_FILE) == {
        c: {} for c in labels.CRITERIA_COLUMNS
    }


def test_claim_template_is_header_only() -> None:
    cols, rows = _rows(labels.CLAIMS_FILE)
    assert cols == labels.CLAIM_COLUMNS and rows == []
    assert labels.claim_labels(LABELS / labels.CLAIMS_FILE) == {}


def test_templates_regenerate_identically(tmp_path) -> None:
    import pandas as pd

    from twobars.config import PUBLIC

    tickers = list(pd.read_csv(PUBLIC / "targets.csv", dtype=str)["ticker"])
    a = labels.write_brief_template(tickers, tmp_path / labels.BRIEFS_FILE)
    b = labels.write_claim_template(tmp_path / labels.CLAIMS_FILE)
    assert a.read_bytes() == (LABELS / labels.BRIEFS_FILE).read_bytes()
    assert b.read_bytes() == (LABELS / labels.CLAIMS_FILE).read_bytes()


def test_rubric_is_marked_draft() -> None:
    rubric = (REPO / "RUBRIC_v0.1.md").read_text("utf-8")
    assert "DRAFT v0.1" in rubric
    assert labels.PENDING in (LABELS / "README.md").read_text("utf-8")
