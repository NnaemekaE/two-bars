"""The documented path for filing spans, end to end against a recorded fixture:

    SEC_USER_AGENT='Your Name you@example.org' make snapshot && make results

`make snapshot` runs `python -m twobars.snapshot.build` (pinned mode) and `make results` runs
the pipeline and writes the results block. These tests call the same functions on a copy of
data/public in a temporary directory, with an EdgarClient whose transport serves recorded
SYNTHETIC documents (tests/fixtures/sec_replay_SYNTHETIC) and answers like www.sec.gov does to
a User-Agent without a contact. No network, and nothing in the repository is written.
"""

from __future__ import annotations

import datetime as dt
import functools
import json
import re
import shutil

import pandas as pd
import pytest
from bs4 import BeautifulSoup

from asofkit import EdgarClient
from asofkit.ratelimit import TokenBucket
from twobars import results
from twobars.bar1.check import check_claim
from twobars.config import SNAPSHOT_COMMAND
from twobars.generate import variants
from twobars.generate.schema import Cite, Claim
from twobars.pipeline import run
from twobars.report import site
from twobars.snapshot import build
from twobars.snapshot import officers as off
from twobars.snapshot.load import load_snapshot

from fakes import SecReplay
from repo_files import REPO

FIXTURE = REPO / "tests" / "fixtures" / "sec_replay_SYNTHETIC"
PUBLIC = REPO / "data" / "public"
CONTACT = "Test Runner test-runner@example.invalid"


@pytest.fixture
def public_copy(tmp_path):
    out = tmp_path / "public"
    shutil.copytree(PUBLIC, out)
    return out


def _client(tmp_path, replay: SecReplay) -> EdgarClient:
    return EdgarClient(
        app_name="two-bars",
        cache_dir=tmp_path / "sec-cache",
        rate_limiter=TokenBucket(rate=1000.0, capacity=1000.0),
        transport=replay,
        offline=False,
    )


def test_makefile_runs_the_documented_commands() -> None:
    make = (REPO / "Makefile").read_text("utf-8")
    assert re.search(r"^snapshot:\n\t.*python -m twobars\.snapshot\.build", make, re.M)
    assert re.search(r"^results:\n(?:\t.*\n)*\t.*python -m twobars\.results", make, re.M)
    readme = (REPO / "README.md").read_text("utf-8")
    assert SNAPSHOT_COMMAND == (
        "SEC_USER_AGENT='Your Name you@example.org' make snapshot && make results"
    )
    assert SNAPSHOT_COMMAND in readme


def test_without_a_user_agent_no_request_is_sent(tmp_path, public_copy, monkeypatch) -> None:
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    monkeypatch.delenv("WIKIDATA_USER_AGENT", raising=False)
    replay = SecReplay(FIXTURE)
    m = build.build(out=public_copy, client=_client(tmp_path, replay))
    assert replay.requests == []
    assert m["documents_status"] == ["pending"]
    assert "SEC_USER_AGENT='Your Name you@example.org' make snapshot" in m["documents_note"][0]
    assert len(pd.read_parquet(public_copy / "spans.parquet")) == 0


def test_without_filing_text_or_ceo_records_results_and_pages_say_pending(
    tmp_path, public_copy, monkeypatch
) -> None:
    """The pending path on a copy of data/public: no SEC_USER_AGENT and no WIKIDATA_USER_AGENT,
    starting from no CEO records. The committed data is not read for spans or officers."""
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    monkeypatch.delenv("WIKIDATA_USER_AGENT", raising=False)
    empty = pd.read_parquet(public_copy / "officers.parquet").iloc[0:0]
    empty.to_parquet(public_copy / "officers.parquet", index=False)
    # An empty Wikidata cache, so a response cached by an earlier fetch cannot fill the records.
    monkeypatch.setattr(off, "fetch", functools.partial(off.fetch, cache_dir=tmp_path / "wd"))
    replay = SecReplay(FIXTURE)
    m = build.build(out=public_copy, client=_client(tmp_path, replay))
    assert replay.requests == [] and not list((tmp_path / "wd").glob("*.json"))
    assert m["documents_status"] == ["pending"] and m["officers_status"] == "pending"
    assert m["files"]["spans.parquet"]["rows"] == 0 == m["files"]["officers.parquet"]["rows"]

    # make results: the snapshot table and the former-CEO row say pending.
    snap = load_snapshot(public=public_copy)
    r = run(snap=snap)
    block = results.results_block(r, public=public_copy)
    assert "| 10-K and 10-Q spans (Items 1, 1A, 7; 10-Q MD&A) | 0 (pending: " in block
    assert "| CEO records (Wikidata) | 0 (pending: " in block
    assert "| Former CEO named as current | 0 | 0 | pending | pending: needs CEO records" in block
    # A quote cited to a 10-K with no committed text is pending, not checked.
    intc = snap.companies["cik:0000050863"]
    cite = Cite(accession="0000050863-25-000009", span="any words from the annual report")
    claim = Claim(claim_id="t", text="Revenue for fiscal 2024 was $53.1 billion.", type="figure",
                  cite=cite)  # fmt: skip
    assert check_claim(intc, "t", claim, snap.at).status == "unchecked"

    # make site: the pages read that block and say the 10-K and 10-Q quotes are pending.
    repo = tmp_path / "repo"
    repo.mkdir()
    head = results.header("0" * 40, dt.datetime(2026, 1, 1, tzinfo=dt.UTC), [], "0" * 64)
    (repo / "RESULTS.md").write_text(head + "\n" + results.wrap(block) + "\n", "utf-8")
    out = tmp_path / "site"
    site.build(r, out=out, repo=repo)
    for page in [out / "index.html", *sorted((out / "brief").glob("*.html"))]:
        s = BeautifulSoup(page.read_text("utf-8"), "html.parser")
        banner = " ".join(s.select_one(".banner").get_text(" ").split())
        assert "10-K and 10-Q quotes: pending." in banner, page.name
        assert "Former CEO named as current" in s.get_text(" ")
    brief = BeautifulSoup((out / "brief" / "INTC.html").read_text("utf-8"), "html.parser")
    assert json.loads(brief.find(id="briefs-data").string)["spans_pending"] is True


def test_a_user_agent_without_a_contact_is_refused(tmp_path, public_copy, monkeypatch) -> None:
    monkeypatch.setenv("SEC_USER_AGENT", "two-bars research prototype")
    monkeypatch.delenv("WIKIDATA_USER_AGENT", raising=False)
    replay = SecReplay(FIXTURE)
    m = build.build(out=public_copy, client=_client(tmp_path, replay))
    assert len(replay.requests) == 1  # the first refusal stops further requests
    assert m["documents_status"] == ["pending"]
    assert "refused the User-Agent (HTTP 403)" in m["documents_note"][0]


def test_snapshot_then_results_with_a_contact(tmp_path, public_copy, monkeypatch) -> None:
    monkeypatch.setenv("SEC_USER_AGENT", CONTACT)
    monkeypatch.delenv("WIKIDATA_USER_AGENT", raising=False)
    replay = SecReplay(FIXTURE)
    m = build.build(out=public_copy, client=_client(tmp_path, replay))

    # make snapshot: every pending document is fetched with the operator's User-Agent, and
    # only the document files change; the pinned targets, lookalikes, and peer data do not.
    docs = pd.read_csv(public_copy / "documents.csv")
    assert m["documents_status"] == ["fetched"] and len(docs) == 16
    assert {ua for _, ua in replay.requests} == {CONTACT}
    assert len(replay.requests) == 16
    for key in build.PINNED + ("officers", "qids"):
        name = build.FILES[key]
        assert (public_copy / name).read_bytes() == (PUBLIC / name).read_bytes(), name
    spans = pd.read_parquet(public_copy / "spans.parquet")
    assert len(spans) == 16 // 2 * (7 + 2)  # 7 spans per 10-K fixture, 2 per 10-Q fixture
    assert set(spans["section"]) == {"10-K Item 1", "10-K Item 1A", "10-K Item 7",
                                     "10-Q Part I Item 2"}  # fmt: skip
    assert m["files"]["spans.parquet"]["rows"] == len(spans)

    # make results: the snapshot table counts the spans, a quoted span verifies against its
    # filing with the passage as evidence, and the LLM fact sheet carries the spans.
    snap = load_snapshot(public=public_copy)
    r = run(snap=snap)
    block = results.results_block(r, public=public_copy)
    assert f"| 10-K and 10-Q spans (Items 1, 1A, 7; 10-Q MD&A) | {len(spans)} |" in block
    intc = snap.companies["cik:0000050863"]
    cite = Cite(
        accession="0000050863-25-000009",
        section="10-K Item 7",
        span="Fixture revenue grew 4.0% in fiscal 2024",
    )
    claim = Claim(claim_id="t", text="Revenue for fiscal 2024 was $53.1 billion.", type="figure",
                  cite=cite)  # fmt: skip
    checked = check_claim(intc, "t", claim, snap.at)
    assert checked.status == "verified"
    assert any(e.source == "filing span" for e in checked.evidence)
    assert "SPAN | 10-K Item 7 |" in variants.fact_sheet(intc)
