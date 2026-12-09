"""The judgeaudit statistics port: primitives, golden values, and the acceptance rule.

Golden values were produced by the judgeaudit binary (commit 2af819bde909, `judgeaudit
agreement` and `judgeaudit bias`, seed 1, 2000 resamples) on the SYNTHETIC fixture in
tests/fixtures. The fixture is generated test data, not human labels.
"""

from __future__ import annotations

import csv
import math
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from twobars.bar2 import acceptance, stats

FIXTURES = Path(__file__).parent / "fixtures"
RATINGS = FIXTURES / "judgeaudit_SYNTHETIC_ratings.csv"
CRITERION, JUDGE = "c2_why_now", "llm-judge"
VALUE = {"no": 1.0, "yes": 2.0}

GOLDEN = {
    "kappa": (0.75, 0.5360223812830512, 0.941917305443679),
    "leniency": (-0.075, -0.175, 0.025),
    "verbosity": (0.0657166097213623, -0.03962721855843932, 0.17265560524895518),
}


def load_fixture() -> tuple[list[str], dict, dict, dict]:
    with RATINGS.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert all(r["is_synthetic"] == "true" for r in rows)
    human = {r["item_id"]: r["score"] for r in rows if r["rater_kind"] == "human"}
    judge = {r["item_id"]: r["score"] for r in rows if r["rater_kind"] == "judge"}
    length = {r["item_id"]: float(r["response_length"]) for r in rows}
    return sorted(human), human, judge, length


def test_chacha20_zero_key_vector() -> None:
    # ChaCha20 keystream for an all-zero key and nonce, block 0 (a published test vector).
    expected = bytes.fromhex(
        "76b8e0ada0f13d90405d6ae55386bd28bdd219b8a08ded1aa836efcc8b770dc7"
        "da41597c5157488d7724e03fb8d84a376a43b8f41518a11cc387b669b2ee6586"
    )
    words = stats.chacha20_blocks(np.zeros(8, dtype=np.uint32), 0, 1)
    assert words.astype("<u4").tobytes() == expected


def test_derive_seed_is_stable_and_label_sensitive() -> None:
    a = stats.derive_seed(1, "kappa/c2_why_now/llm-judge")
    assert a == stats.derive_seed(1, "kappa/c2_why_now/llm-judge")
    assert a != stats.derive_seed(1, "kappa/c3_role/llm-judge")
    assert a != stats.derive_seed(2, "kappa/c2_why_now/llm-judge")
    assert 0 <= a < 2**64


def test_below_is_in_range() -> None:
    rng = stats.SeededRng(7)
    draws = [rng.below(40) for _ in range(5000)]
    assert min(draws) == 0 and max(draws) == 39


@given(st.lists(st.floats(-1e6, 1e6, allow_nan=False), min_size=1, max_size=50))
def test_quantile_bounds(xs: list[float]) -> None:
    s = sorted(xs)
    assert stats.quantile_sorted(s, 0.0) == s[0]
    assert stats.quantile_sorted(s, 1.0) == s[-1]
    assert s[0] <= stats.quantile_sorted(s, 0.5) <= s[-1]


def test_kappa_point_values() -> None:
    assert stats.cohen_kappa([(1, 1), (2, 2), (1, 1), (2, 2)]) == 1.0
    assert stats.cohen_kappa([(1, 2), (2, 1), (1, 2), (2, 1)]) == -1.0
    with pytest.raises(stats.Undefined):
        stats.cohen_kappa([(1, 1), (1, 1)])  # one category only: chance agreement is 1


def test_golden_values_match_judgeaudit() -> None:
    items, human, judge, length = load_fixture()
    pairs = [(VALUE[judge[i]], VALUE[human[i]]) for i in items]
    k = stats.kappa_estimate(pairs, CRITERION, JUDGE, "quadratic")
    jv, hv = [p[0] for p in pairs], [p[1] for p in pairs]
    le = stats.leniency(jv, hv, CRITERION, JUDGE)
    ve = stats.verbosity([length[i] for i in items], jv, hv, CRITERION, JUDGE)
    for name, est in (("kappa", k), ("leniency", le), ("verbosity", ve)):
        point, lo, hi = GOLDEN[name]
        assert est.ci is not None
        # Bit-for-bit equality with the Rust implementation, not approximate.
        assert (est.point, est.ci.lower, est.ci.upper) == (point, lo, hi), name
        assert est.ci.replicates == 2000 and est.ci.undefined_replicates == 0


def _labels(n: int, flip: int, lean: int = 0) -> tuple[dict, dict, dict]:
    """SYNTHETIC: n items; the judge flips `flip` human labels, `lean` of them no->yes."""
    human = {f"b{i:03d}": i % 2 for i in range(n)}
    judge = dict(human)
    no_items = [k for k, v in human.items() if v == 0]
    yes_items = [k for k, v in human.items() if v == 1]
    for k in no_items[:lean]:
        judge[k] = 1
    for k in yes_items[: flip - lean]:
        judge[k] = 0
    lengths = {k: float(100 + (i * 37) % 200) for i, k in enumerate(human)}
    return human, judge, lengths


def test_acceptance_statuses_on_synthetic_labels() -> None:
    h, j, lens = _labels(60, 0)
    a = acceptance.evaluate("c2_why_now", "x", h, j, lens)
    assert a.status == "ACCEPTED" and a.kappa == 1.0
    assert a.leniency == "PASS" and a.verbosity == "PASS"
    h, j, lens = _labels(60, 20, lean=20)
    a = acceptance.evaluate("c2_why_now", "x", h, j, lens)
    assert a.status == "REJECTED" and "kappa lower bound" in a.reason and "leniency" in a.reason
    h, j, lens = _labels(10, 0)
    a = acceptance.evaluate("c2_why_now", "x", h, j, lens)
    assert a.status == "PENDING_LABELS" and "need 20" in a.reason
    a = acceptance.evaluate("c2_why_now", "x", {}, j, lens)
    assert a.status == "PENDING_LABELS" and a.reason == "pending human labels"
    a = acceptance.evaluate("c2_why_now", "x", h, {}, lens)
    assert a.status == "PENDING_LABELS" and "make llm" in a.reason


def test_committed_export_is_all_pending(pipeline_run) -> None:
    rows = [a.export() for a in pipeline_run.acceptance]
    assert [r["id"] for r in rows] == [
        "c2_why_now",
        "c3_role",
        "c4_next_step",
        "c5_stake",
        "c6_would_change",
        acceptance.ENTAILMENT,
    ]
    assert {r["status"] for r in rows} == {"PENDING_LABELS"}
    assert all(r["kappa"] is None for r in rows)


def test_interval_check() -> None:
    iv = stats.Interval(-0.02, 0.03, 0.95, 2000, 0)
    assert stats.interval_check(stats.Estimate(0.0, iv), 0.05) == "PASS"
    # judgeaudit's rule: an interval that contains 0 passes (no evidence of bias).
    wide = stats.Interval(-0.2, 0.03, 0.95, 2000, 0)
    assert stats.interval_check(stats.Estimate(0.0, wide), 0.05) == "PASS"
    near = stats.Interval(0.01, 0.07, 0.95, 2000, 0)
    assert stats.interval_check(stats.Estimate(0.04, near), 0.05) == "NARROW_MISS"
    far = stats.Interval(0.1, 0.3, 0.95, 2000, 0)
    assert stats.interval_check(stats.Estimate(0.2, far), 0.05) == "FAIL"
    assert stats.interval_check(stats.Estimate(None, None), 0.05) == "NOT_EVALUATED"
    assert math.isfinite(stats.mean([1.0, 2.0]))
