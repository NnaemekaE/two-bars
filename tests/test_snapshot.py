"""The committed snapshot reproduces from its rules: targets, lookalikes, and the as-of view;
the fetched filing spans and CEO records keep their limits and links."""

from __future__ import annotations

import json

import pandas as pd

from twobars.config import LOOKALIKE_MAX_REVENUE_RATIO, LOOKALIKES_PER_TARGET, PUBLIC, SNAPSHOT_AT
from twobars.snapshot.lookalikes import in_band, sic_level
from twobars.snapshot.sections import MAX_SPAN_WORDS, MIN_SPAN_WORDS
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


def _documents() -> pd.DataFrame:
    return pd.read_csv(PUBLIC / "documents.csv", dtype=str, keep_default_na=False)


def _manifest() -> dict:
    return json.loads((PUBLIC / "MANIFEST.json").read_text("utf-8"))


def test_fetched_spans_are_short_real_and_linked_to_sec_gov() -> None:
    """The committed filing spans: at most 40 words each, never SYNTHETIC, each linked to its
    document on www.sec.gov and counted against that document in documents.csv. (The pending
    path, with no spans, is tested on a copy in test_snapshot_documents.py.)"""
    spans = pd.read_parquet(PUBLIC / "spans.parquet")
    docs = _documents()
    assert len(docs) == 16 and set(docs["status"]) == {"fetched"}
    assert len(spans) > 0 and _manifest()["files"]["spans.parquet"]["rows"] == len(spans)
    words = spans["text"].map(lambda t: len(t.split()))
    assert words.between(MIN_SPAN_WORDS, MAX_SPAN_WORDS).all()
    assert (spans["words"] == words).all()
    assert not spans["is_synthetic"].any()
    # span_id hashes accession, section, and text, so a sentence a filing repeats in one
    # section shares it; the sentence index tells the copies apart.
    assert not spans.duplicated(["span_id", "sentence_index"]).any()
    assert (spans["known_at"] <= SNAPSHOT_AT).all()
    archive = "https://www.sec.gov/Archives/edgar/data/"
    assert spans["source_url"].str.startswith(archive).all()
    assert spans["filing_index_url"].str.startswith(archive).all()
    # Each span sits under a fetched document: same company, accession, and links.
    merged = spans.merge(docs, on=["entity_id", "accession"], suffixes=("", "_doc"))
    assert len(merged) == len(spans)
    assert (merged["source_url"] == merged["doc_url"]).all()
    assert (merged["filing_index_url"] == merged["filing_index_url_doc"]).all()
    counts = spans.groupby("accession").size()
    for d in docs.itertuples():
        assert int(d.spans) == int(counts.get(d.accession, 0)), d.accession


def test_documents_say_where_no_section_heading_was_found() -> None:
    docs = _documents()
    noted = docs[docs["note"] != ""]
    assert list(zip(noted["ticker"], noted["form"], noted["note"], strict=True)) == [
        ("EMR", "10-Q", "10-Q Part I Item 2 heading not found")
    ]
    assert list(noted["spans"]) == ["0"] and list(noted["sections_found"]) == [""]


def test_fetched_officer_records_link_to_wikidata(snap) -> None:
    officers = pd.read_parquet(PUBLIC / "officers.parquet")
    qids = pd.read_csv(PUBLIC / "company_qids.csv", dtype=str)
    m = _manifest()
    assert len(officers) > 0 and m["files"]["officers.parquet"]["rows"] == len(officers)
    assert m["officers_status"] == "fetched" and m["officers_note"] == ""
    assert (officers["role"] == "chief executive officer").all()
    assert (
        officers["source_url"]
        == "https://www.wikidata.org/wiki/" + officers["company_qid"] + "#P169"
    ).all()
    assert set(officers["company_qid"]) <= set(qids["qid"])
    # Wikidata statements carry no publication time, so no record is marked as-of safe.
    assert not officers["as_of_safe"].any()
    known = set(snap.companies)
    assert set(officers["entity_id"]) <= known
    assert any(len(c.officers) for c in snap.target_snapshots())


def test_snapshot_files_hold_no_contact_user_agent() -> None:
    """The operator's contact User-Agent is read from the environment and never written."""
    for name in ("MANIFEST.json", "documents.csv", "company_qids.csv"):
        text = (PUBLIC / name).read_text("utf-8")
        assert "@" not in text.replace("you@example.org", ""), name
    assert "user_agent" not in json.dumps(_manifest()).lower()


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
