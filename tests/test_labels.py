"""Human label files ship as empty templates. Nothing in the repository fills them, and no
command overwrites a file that holds human labels. Rows a person marks LABELED are checked
for completeness instead of emptiness, so labeling does not turn CI red.
"""

from __future__ import annotations

import csv

import pytest

from twobars import labels
from twobars.generate.schema import VARIANTS

from repo_files import REPO

LABELS = REPO / "labels"


def _rows(name: str) -> tuple[list[str], list[dict]]:
    with (LABELS / name).open(newline="", encoding="utf-8") as fh:
        r = csv.DictReader(fh)
        return list(r.fieldnames or []), list(r)


def _check_row(r: dict, label_cols: list[str], text_cols: list[str]) -> None:
    if r["status"] == labels.PENDING:
        for c in [*label_cols, *text_cols, "rater", "labeled_at"]:
            assert r[c] == "", (r, c)
    else:
        assert r["status"] == labels.LABELED, r
        assert r["rater"].strip() and r["labeled_at"].strip(), r
        for c in label_cols:
            assert r[c].strip().lower() in labels.YES_NO, (r, c)
        for c in text_cols:
            assert r[c].strip(), (r, c)


def test_brief_file_rows_are_pending_or_complete() -> None:
    cols, rows = _rows(labels.BRIEFS_FILE)
    assert cols == list(labels.BRIEF_COLUMNS)
    assert len(rows) == 48
    assert {r["variant"] for r in rows} == set(VARIANTS)
    crit = list(labels.CRITERIA_COLUMNS)
    for r in rows:
        assert r["brief_id"].startswith("llm-")
        _check_row(r, crit, [f"{c}_rationale" for c in crit])
    filled = labels.brief_labels(LABELS / labels.BRIEFS_FILE)
    done = {r["brief_id"] for r in rows if r["status"] == labels.LABELED}
    assert all(set(v) == done for v in filled.values())


def test_claim_file_is_header_only_or_the_sample() -> None:
    cols, rows = _rows(labels.CLAIMS_FILE)
    assert cols == labels.CLAIM_COLUMNS
    assert len(rows) in (0, 50)
    for r in rows:
        assert r["brief_id"].startswith("llm-") and r["text"] and r["source_text"]
        _check_row(r, ["entailed"], ["rationale"])
    done = {r["claim_id"] for r in rows if r["status"] == labels.LABELED}
    assert set(labels.claim_labels(LABELS / labels.CLAIMS_FILE)) == done


def test_templates_regenerate_the_same_keys(tmp_path) -> None:
    import pandas as pd

    from twobars.config import PUBLIC

    tickers = list(pd.read_csv(PUBLIC / "targets.csv", dtype=str)["ticker"])
    a = labels.write_brief_template(tickers, tmp_path / labels.BRIEFS_FILE)
    keys = ("brief_id", "variant", "ticker", "sample")
    fresh = [tuple(r[k] for k in keys) for r in labels.read(a)]
    assert fresh == [tuple(r[k] for k in keys) for r in _rows(labels.BRIEFS_FILE)[1]]
    b = labels.write_claim_template(tmp_path / labels.CLAIMS_FILE)
    assert b.read_text("utf-8").splitlines()[0].split(",") == labels.CLAIM_COLUMNS


def test_labeled_files_are_never_overwritten(tmp_path) -> None:
    p = labels.write_brief_template(["INTC"], tmp_path / labels.BRIEFS_FILE)
    rows = labels.read(p)
    rows[0].update(c2_why_now="yes", c2_why_now_rationale="dated 8-K", rater="r1")
    with p.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=labels.BRIEF_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    before = p.read_bytes()
    with pytest.raises(labels.LabelsPresent, match="1 labeled rows"):
        labels.write_brief_template(["INTC"], p)
    assert p.read_bytes() == before
    assert labels.labeled_rows(p) == 1

    labels.write_brief_template(["INTC"], p, force=True)
    (backup,) = tmp_path.glob("briefs_48.backup-*.csv")
    assert backup.read_bytes() == before
    assert labels.labeled_rows(p) == 0


def test_sample_claims_refuses_to_overwrite_labels(tmp_path) -> None:
    p = tmp_path / labels.CLAIMS_FILE
    with p.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=labels.CLAIM_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerow({"claim_id": "c1", "brief_id": "llm-x", "text": "t", "source_text": "s",
                    "entailed": "no", "status": labels.PENDING})  # fmt: skip
    with pytest.raises(labels.LabelsPresent):
        labels.guard(p)
    with pytest.raises(labels.LabelsPresent):
        labels.write_claim_template(p)


def test_rubric_is_marked_draft() -> None:
    rubric = (REPO / "RUBRIC_v0.1.md").read_text("utf-8")
    assert "DRAFT v0.1" in rubric
    assert labels.PENDING in (LABELS / "README.md").read_text("utf-8")
