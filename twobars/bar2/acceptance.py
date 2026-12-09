"""Judge acceptance per criterion: a judge may score a criterion only where it agrees with
people.

Rule (DRAFT v0.1, adapted from judgeaudit's gate for a single rater):
- ACCEPTED when, on at least 20 items with both a human label and a judge verdict, the lower
  bound of the 95% bootstrap interval of Cohen's kappa (judge versus human) is at least 0.60,
  and the leniency and verbosity checks both PASS (judgeaudit's interval rule: the interval
  contains zero or lies within +/- 0.05 of the 0-to-1 scale).
- REJECTED otherwise; the reason names the failing check. The criterion stays human-scored
  and the page says so.
- PENDING_LABELS when the paired data do not exist yet: no human labels, or no judge run.
  The reason says which.
Statistics: the judgeaudit port in stats.py (seed 1, 2000 resamples, as judgeaudit's
defaults), so the judgeaudit binary reproduces every number. Labels enter as judgeaudit's
ordinal category values for categories ["no", "yes"]: no = 1.0, yes = 2.0. Kappa does not
depend on the coding; the slopes in the verbosity check do, in the last bits.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from twobars import labels as lab
from twobars.bar2 import stats
from twobars.bar2.judges import CRITERIA, JUDGE_ID, JUDGED
from twobars.config import (
    BOOTSTRAP_RESAMPLES,
    BOOTSTRAP_SEED,
    CONFIDENCE_LEVEL,
    EXPORTS,
    KAPPA_LOWER_BAR,
    LENIENCY_TOLERANCE,
    VERBOSITY_TOLERANCE,
)

MIN_ITEMS = 20
ENTAILMENT = "bar1_entailment"
SCALE_VALUE = {0: 1.0, 1: 2.0}  # judgeaudit's values for ordinal categories ["no", "yes"]
SCALE_RANGE = 1.0
EXPORT_FILE = "accepted_judges.json"


@dataclass
class Acceptance:
    id: str
    name: str
    status: str  # ACCEPTED | REJECTED | PENDING_LABELS
    kappa: float | None
    kappa_ci_low: float | None
    kappa_ci_high: float | None
    reason: str
    items: int = 0
    leniency: str = "NOT_EVALUATED"
    verbosity: str = "NOT_EVALUATED"

    def export(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "status": self.status,
            "kappa": self.kappa,
            "kappa_ci_low": self.kappa_ci_low,
            "kappa_ci_high": self.kappa_ci_high,
            "reason": self.reason,
        }


def evaluate(
    cid: str,
    name: str,
    human: dict[str, int],
    judge: dict[str, int],
    lengths: dict[str, float],
) -> Acceptance:
    if not human:
        return Acceptance(cid, name, "PENDING_LABELS", None, None, None, "pending human labels")
    if not judge:
        return Acceptance(
            cid, name, "PENDING_LABELS", None, None, None, "pending judge run (`make llm`)"
        )
    items = sorted(set(human) & set(judge))  # judgeaudit orders items by id
    if len(items) < MIN_ITEMS:
        return Acceptance(
            cid,
            name,
            "PENDING_LABELS",
            None,
            None,
            None,
            f"only {len(items)} items carry both a label and a verdict (need {MIN_ITEMS})",
            len(items),
        )
    pairs = [(SCALE_VALUE[judge[i]], SCALE_VALUE[human[i]]) for i in items]
    kw = {"resamples": BOOTSTRAP_RESAMPLES, "seed": BOOTSTRAP_SEED, "level": CONFIDENCE_LEVEL}
    k = stats.kappa_estimate(pairs, cid, JUDGE_ID, "quadratic", **kw)
    jv = [p[0] for p in pairs]
    hv = [p[1] for p in pairs]
    le = stats.leniency(jv, hv, cid, JUDGE_ID, **kw)
    # Verbosity uses the items that carry a length, as judgeaudit does.
    timed = [n for n, i in enumerate(items) if i in lengths]
    ve = stats.verbosity(
        [float(lengths[items[n]]) for n in timed],
        [jv[n] for n in timed],
        [hv[n] for n in timed],
        cid,
        JUDGE_ID,
        **kw,
    )
    le_s = stats.interval_check(le, LENIENCY_TOLERANCE * SCALE_RANGE)
    ve_s = stats.interval_check(ve, VERBOSITY_TOLERANCE * SCALE_RANGE)
    lo = k.ci.lower if k.ci else None
    hi = k.ci.upper if k.ci else None
    reasons = []
    if lo is None:
        reasons.append(f"kappa interval undefined ({k.ci_undefined})")
    elif lo < KAPPA_LOWER_BAR:
        reasons.append(f"kappa lower bound {lo:.3f} < {KAPPA_LOWER_BAR:.2f}")
    if le_s != "PASS":
        reasons.append(f"leniency {le_s}")
    if ve_s != "PASS":
        reasons.append(f"verbosity {ve_s}")
    status = "REJECTED" if reasons else "ACCEPTED"
    reason = (
        "; ".join(reasons)
        if reasons
        else (f"kappa lower bound {lo:.3f} >= {KAPPA_LOWER_BAR:.2f}; leniency and verbosity PASS")
    )
    return Acceptance(cid, name, status, k.point, lo, hi, reason, len(items), le_s, ve_s)


def accepted_judges(
    judge_verdicts: dict[str, dict[str, int]] | None = None,
    brief_lengths: dict[str, float] | None = None,
    entail_verdicts: dict[str, int] | None = None,
    claim_lengths: dict[str, float] | None = None,
    labels_dir: Path | None = None,
) -> list[Acceptance]:
    judge_verdicts = judge_verdicts or {}
    human = lab.brief_labels(labels_dir / lab.BRIEFS_FILE if labels_dir else None)
    rows = [
        evaluate(
            c,
            CRITERIA[c]["name"],
            human.get(c, {}),
            judge_verdicts.get(c, {}),
            brief_lengths or {},
        )
        for c in JUDGED
    ]
    claims = lab.claim_labels(labels_dir / lab.CLAIMS_FILE if labels_dir else None)
    rows.append(
        evaluate(
            ENTAILMENT,
            "Bar 1 entailment: the cited source entails the sentence",
            claims,
            entail_verdicts or {},
            claim_lengths or {},
        )
    )
    return rows


def export(rows: list[Acceptance], path: Path | None = None) -> Path:
    path = path or EXPORTS / EXPORT_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"criteria": [r.export() for r in rows]}, indent=2) + "\n", "utf-8")
    return path
