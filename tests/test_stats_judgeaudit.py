"""Optional cross-check: the Python port against the judgeaudit binary on the SYNTHETIC
fixture. Skipped unless the binary is on PATH or JUDGEAUDIT_BIN points to it (CI skips it).

Run with `make judgeaudit-crosscheck`, which sets JUDGEAUDIT_REQUIRED=1 so a missing binary
fails instead of passing with nothing checked.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from twobars.bar2 import stats

FIXTURES = Path(__file__).parent / "fixtures"
BIN = os.environ.get("JUDGEAUDIT_BIN") or shutil.which("judgeaudit")

REQUIRED = os.environ.get("JUDGEAUDIT_REQUIRED") == "1"

pytestmark = pytest.mark.skipif(not BIN and not REQUIRED, reason="judgeaudit binary not found")


def _run(cmd: str) -> object:
    if not BIN:
        pytest.fail("judgeaudit binary not found: put it on PATH or set JUDGEAUDIT_BIN")
    out = subprocess.run(
        [
            str(BIN),
            cmd,
            "--config",
            str(FIXTURES / "judgeaudit_SYNTHETIC_config.toml"),
            "--ratings",
            str(FIXTURES / "judgeaudit_SYNTHETIC_ratings.csv"),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return json.loads(out)


def _triple(e: dict) -> tuple[float, float, float]:
    return (e["point"]["value"], e["ci"]["lower"], e["ci"]["upper"])


def test_port_matches_binary() -> None:
    from test_stats import CRITERION, JUDGE, VALUE, load_fixture

    items, human, judge, length = load_fixture()
    pairs = [(VALUE[judge[i]], VALUE[human[i]]) for i in items]
    jv, hv = [p[0] for p in pairs], [p[1] for p in pairs]
    k = stats.kappa_estimate(pairs, CRITERION, JUDGE, "quadratic")
    le = stats.leniency(jv, hv, CRITERION, JUDGE)
    ve = stats.verbosity([length[i] for i in items], jv, hv, CRITERION, JUDGE)
    agree = _run("agreement")
    bias = _run("bias")
    assert (k.point, k.ci.lower, k.ci.upper) == _triple(agree[0]["judges"][0]["gate_kappa"])
    assert (le.point, le.ci.lower, le.ci.upper) == _triple(bias["leniency"][0]["mean_difference"])
    assert (ve.point, ve.ci.lower, ve.ci.upper) == _triple(bias["verbosity"][0]["slope_difference"])
