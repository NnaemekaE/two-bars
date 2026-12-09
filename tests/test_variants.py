"""LLM variant plumbing, offline: prompts, masking, parsing, probes. A FakeProvider stands in
for the model, with a temporary cache; nothing here is model output.
"""

from __future__ import annotations

import json
import re

from twobars.generate import variants
from twobars.generate.schema import VARIANTS
from twobars.llm.client import CachedClient
from twobars.names import name_variants

from fakes import FAKE_MODEL, FakeProvider


def _fake_brief(system: str, user: str, schema: dict) -> dict:
    if "knows_later_events" in json.dumps(schema):
        return {"knows_later_events": "no", "events": []}
    if "ticker" in schema.get("properties", {}):
        return {"company": "unknown", "ticker": "unknown"}
    return {
        "claims": [
            {
                "text": f"{variants.MASK} filed its most recent 10-K.",
                "type": "date",
                "cite": {"accession": "", "section": "", "span": ""},
            }
        ],
        "next_step": {k: "" for k in variants.NEXT_STEP_FIELDS} | {"action": "Meet."},
    }


def test_grounded_prompts_mask_name_and_ticker(snap) -> None:
    for c in snap.target_snapshots():
        for v in ("grounded", "grounded_specific"):
            _, user = variants.prompt(c, v)
            assert variants.MASK in user
            for n in name_variants(c.name, c.ticker):
                assert not re.search(rf"\b{re.escape(n)}\b", user, re.IGNORECASE), (c.ticker, n)
        _, user = variants.prompt(c, "name_only")
        assert c.ticker in user and "FACTS" not in user


def test_prompts_carry_no_accession_or_cik(snap) -> None:
    """An accession starts with the filer's CIK, so prompts use opaque labels instead."""
    for c in snap.target_snapshots():
        cik = str(c.cik).zfill(10)
        prompts = [variants.prompt(c, v)[1] for v in ("grounded", "grounded_specific")]
        prompts.append(variants.PROBE.format(facts=variants.masked_sheet(c)))
        for user in prompts:
            assert not variants.ACCESSION.search(user), c.ticker
            assert cik not in user and cik.lstrip("0") not in user, c.ticker
        tokens = variants.accession_tokens(c)
        assert len(set(tokens.values())) == len(tokens)
        assert all(re.fullmatch(r"F\d{3}", label) for label in tokens.values())


def test_specific_prompt_asks_for_every_next_step_field(snap) -> None:
    c = snap.target_snapshots()[0]
    _, plain = variants.prompt(c, "grounded")
    _, spec = variants.prompt(c, "grounded_specific")
    assert spec.startswith(plain)
    for k in ("engage", "owner_role", "timeframe", "why_now", "stake", "what_would_change"):
        assert k in spec
    props = variants.BRIEF_SCHEMA["properties"]["next_step"]["properties"]
    assert tuple(props) == variants.NEXT_STEP_FIELDS


def test_fact_sheets_carry_accessions(snap) -> None:
    for c in snap.target_snapshots():
        sheet = variants.fact_sheet(c)
        assert re.search(r"\d{10}-\d{2}-\d{6}", sheet)


def test_collect_is_pending_with_an_empty_cache(snap, tmp_path) -> None:
    briefs, missing = variants.collect(snap, CachedClient(cache_dir=tmp_path))
    assert briefs == [] and len(missing) == 48
    assert variants.probe(snap, CachedClient(cache_dir=tmp_path)) == []


def test_collect_with_a_fake_provider(snap, tmp_path) -> None:
    fake = FakeProvider(_fake_brief)
    client = CachedClient(fake, cache_dir=tmp_path, offline=False)
    briefs, missing = variants.collect(snap, client)
    assert missing == [] and len(briefs) == 48
    assert {b.variant for b in briefs} == set(VARIANTS)
    assert all(b.generator == "llm" and b.model_id == FAKE_MODEL for b in briefs)
    b = next(x for x in briefs if x.variant == "grounded")
    assert variants.MASK not in b.claims[0].text and b.company in b.claims[0].text
    assert b.claims[0].cite is None  # empty cite fields mean no citation
    assert b.next_step.action == "Meet." and b.next_step.engage is None
    # Offline, the same 48 come back from the temporary cache with no provider calls.
    again, missing = variants.collect(snap, CachedClient(fake, cache_dir=tmp_path))
    assert missing == [] and len(again) == 48 and len(fake.calls) == 48
    out = variants.write_llm(briefs, tmp_path / "llm_briefs.jsonl")
    assert out is not None and len(variants.load_llm_briefs(out)) == 48


def test_probes_flag_later_events_only(snap, tmp_path) -> None:
    c0 = snap.target_snapshots()[0]

    def respond(system: str, user: str, schema: dict) -> dict:
        if "knows_later_events" in json.dumps(schema):
            if c0.ticker in user:
                return {
                    "knows_later_events": "yes",
                    "events": [
                        {"date": "2025-06-01", "event": "earlier"},
                        {"date": "2026-02-03", "event": "later"},
                        {"date": "sometime", "event": "undated"},
                    ],
                }
            return {"knows_later_events": "no", "events": []}
        return {"company": "x", "ticker": c0.ticker if c0.ticker in user else "unknown"}

    client = CachedClient(FakeProvider(respond), cache_dir=tmp_path, offline=False)
    probes = variants.probe(snap, client)
    assert len(probes) == 8
    flagged = [p for p in probes if p["flagged"]]
    assert [p["ticker"] for p in flagged] == [c0.ticker]
    assert flagged[0]["later_events"] == [{"date": "2026-02-03", "event": "later"}]
    # The identification probe sees a masked sheet, so the fake cannot echo the ticker.
    assert not any(p["named_correctly"] for p in probes)


def test_later_events_parser() -> None:
    ans = {"events": [{"date": "2026-01-01"}, {"date": "2025-12-31"}, {"date": "Jan 2026"}]}
    assert variants.later_events(ans, "2025-12-31") == [{"date": "2026-01-01"}]
    assert variants.later_events({}, "2025-12-31") == []


def test_llm_output_runs_through_the_checks_for_every_claim_kind(snap) -> None:
    """A hand-written, schema-valid response (test input, not model output) goes through
    to_brief and check_brief: accession labels map back, absence and person claims carry
    their receipt, quoted XBRL values count, and inferences are asked."""
    import dataclasses

    import pandas as pd

    from twobars import verbs
    from twobars.bar1.check import check_brief

    c = snap.companies["cik:0000050863"]
    officers = pd.DataFrame(
        [{"person": "Fixture Chief", "start": "2025-03-01", "end": None,
          "source_url": "https://example.invalid/fixture-record"}]
    )  # fmt: skip
    c = dataclasses.replace(c, officers=officers)
    fixture = dataclasses.replace(snap, companies=snap.companies | {c.entity_id: c})
    label = variants.accession_tokens(c)
    ten_k, eight_k = label["0000050863-25-000009"], label["0000050863-25-000169"]
    rev = "XBRL us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"
    mask = variants.MASK

    def claim(text, ctype, acc="", section="", span=""):
        return {"text": text, "type": ctype,
                "cite": {"accession": acc, "section": section, "span": span}}  # fmt: skip

    resp = {
        "claims": [
            claim("Revenue for fiscal 2024 was $53.1 billion.", "figure", ten_k, rev),
            claim(
                "Revenue for fiscal 2024 was $53.1 billion.",
                "figure",
                ten_k,
                rev,
                "53,101,000,000 USD",
            ),  # fmt: skip
            claim(
                f"{mask} filed its most recent 10-K on January 31, 2025.",
                "date",
                ten_k,
                "10-K filing",
            ),  # fmt: skip
            claim(
                f"On October 23, 2025, {mask} filed an 8-K reporting Item 2.02.",
                "event",
                eight_k,
                "8-K Item 2.02",
            ),  # fmt: skip
            claim(
                "No 8-K reporting Item 4.01 (Changes in Registrant's Certifying Accountant) "
                "was filed in the 12 months before December 31, 2025.",
                "event",
                "",
                "8-K index",
            ),  # fmt: skip
            claim("Fixture Chief is chief executive officer.", "person", "", "Wikidata P169"),
            claim(
                "Revenue for fiscal 2024 was $53.1 billion, so budgets are likely tight.",
                "inference",
                ten_k,
                rev,
            ),  # fmt: skip
        ],
        "next_step": {k: "" for k in variants.NEXT_STEP_FIELDS} | {"action": "Meet."},
    }
    b = variants.to_brief(c, "grounded", 1, json.dumps(resp), "hand-written-test-input")
    assert b.claims[0].cite.accession == "0000050863-25-000009"
    assert b.claims[4].cite.url and "dateb=20251231" in b.claims[4].cite.url
    assert b.claims[5].cite.url == "https://example.invalid/fixture-record"
    results = verbs.assign(check_brief(fixture, b), [b.company])
    got = [(r.status, r.verb) for r in results]
    assert got == [("verified", "Say it")] * 6 + [("verified", "Ask it")], [
        (r.text, r.reason) for r in results
    ]
    assert results[-1].question == ("Revenue for fiscal 2024 was $53.1 billion. Are budgets tight?")
