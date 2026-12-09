"""The documented path for filing spans, end to end against a recorded fixture:

    SEC_USER_AGENT='Your Name you@example.org' make snapshot && make results

`make snapshot` runs `python -m twobars.snapshot.build` (pinned mode) and `make results` runs
the pipeline and writes the results block. These tests call the same functions on a copy of
data/public in a temporary directory, with an EdgarClient whose transport serves recorded
SYNTHETIC documents (tests/fixtures/sec_replay_SYNTHETIC) and answers like www.sec.gov does to
a User-Agent without a contact. No network, and nothing in the repository is written.
"""

from __future__ import annotations

import re
import shutil

import pandas as pd
import pytest

from asofkit import EdgarClient
from asofkit.ratelimit import TokenBucket
from twobars import results
from twobars.bar1.check import check_claim
from twobars.config import SNAPSHOT_COMMAND
from twobars.generate import variants
from twobars.generate.schema import Cite, Claim
from twobars.pipeline import run
from twobars.snapshot import build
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
