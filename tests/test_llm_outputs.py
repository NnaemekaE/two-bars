"""No model output exists in the repository without a cache record that produced it.

data/briefs/llm_briefs.jsonl may exist only after `make llm`; every brief in it must match a
cache record (task, model, prompt) under cache/llm. Today neither exists, and results say
"pending run".
"""

from __future__ import annotations

import json

from twobars.config import BRIEFS, LLM_CACHE
from twobars.generate import variants
from twobars.generate.templates import SAMPLES
from twobars.llm.client import CachedClient, PendingRun

from repo_files import REPO, repo_files


def test_llm_briefs_have_cache_records(snap) -> None:
    path = BRIEFS / variants.LLM_FILE
    if not path.exists():
        assert not any(p.parent == LLM_CACHE for p in repo_files())
        return
    client = CachedClient()
    by_id = {b.brief_id: b for b in variants.load_llm_briefs(path)}
    for c in snap.target_snapshots():
        for v in ("name_only", "grounded", "grounded_specific"):
            system, user = variants.prompt(c, v)
            for s in SAMPLES:
                bid = f"llm-{v}-{c.ticker}-s{s}"
                if bid not in by_id:
                    continue
                try:
                    rec = client.get(variants.TASK, system, user, variants.BRIEF_SCHEMA, s)
                except PendingRun as e:  # pragma: no cover - fails the test
                    raise AssertionError(f"{bid} has no cache record") from e
                rebuilt = variants.to_brief(c, v, s, rec.response_text, rec.served_model)
                assert rebuilt == by_id[bid]


def test_cache_records_are_well_formed() -> None:
    for p in sorted(LLM_CACHE.glob("*.jsonl")) if LLM_CACHE.exists() else []:
        for line in p.read_text("utf-8").splitlines():
            rec = json.loads(line)
            assert rec["model"] and rec["served_model"] and rec["run_date"]
            assert len(rec["prompt_hash"]) == 64


def test_results_say_pending_while_no_output_exists() -> None:
    if (BRIEFS / variants.LLM_FILE).exists():
        return
    text = (REPO / "RESULTS.md").read_text("utf-8")
    assert "pending run" in text and "`make llm`" in text
    assert "none used" in text
