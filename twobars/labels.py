"""Human label files: templates, loading, and the claim sample for the entailment judge.

labels/briefs_48.csv: one row per LLM brief (3 variants x 2 samples x 8 companies), one
yes/no column per Bar 2 criterion 2 to 6, each with a one-line rationale.
labels/claims_50.csv: 50 claims sampled (seeded) from the LLM briefs after `make llm`, each
with the cited source text, an entailed yes/no, and a rationale.

Both files ship as empty templates marked PENDING HUMAN LABELS. No label in this repository
is filled in by a script or a model. One rater, disclosed, when filled.

Human labels are the most expensive input, so no command here overwrites a file that holds
any. `--force` overwrites only after writing a timestamped backup next to the file.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import random
import shutil
from pathlib import Path

from twobars.config import LABELS, SEED
from twobars.generate.schema import VARIANTS
from twobars.generate.templates import SAMPLES, brief_id

PENDING = "PENDING HUMAN LABELS"
LABELED = "LABELED"
BRIEFS_FILE = "briefs_48.csv"
CLAIMS_FILE = "claims_50.csv"
CRITERIA_COLUMNS = ("c2_why_now", "c3_role", "c4_next_step", "c5_stake", "c6_would_change")
BRIEF_COLUMNS = (
    ["brief_id", "variant", "ticker", "sample"]
    + [x for c in CRITERIA_COLUMNS for x in (c, f"{c}_rationale")]
    + ["rater", "labeled_at", "status"]
)
CLAIM_COLUMNS = [
    "claim_id", "brief_id", "text", "source_text", "entailed", "rationale", "rater",
    "labeled_at", "status",
]  # fmt: skip
YES_NO = {"yes": 1, "no": 0, "1": 1, "0": 0}
KEY_COLUMNS = {"brief_id", "variant", "ticker", "sample", "claim_id", "text", "source_text"}


class LabelsPresent(SystemExit):
    """Raised instead of overwriting a label file that holds human work."""


def labeled_rows(path: Path) -> int:
    """Rows with any human cell filled in, or a status other than PENDING."""
    n = 0
    for row in read(path):
        filled = any((v or "").strip() for k, v in row.items() if k not in KEY_COLUMNS | {"status"})
        n += filled or (row.get("status") or "").strip() != PENDING
    return n


def guard(path: Path, force: bool = False) -> Path | None:
    """Refuse to overwrite labels; with force, back the file up first and return the backup."""
    n = labeled_rows(path) if path.exists() else 0
    if n == 0:
        return None
    if not force:
        raise LabelsPresent(
            f"{path.name} has {n} labeled rows; not overwriting human labels. Rerun with "
            "--force (FORCE=1 for make) to write a timestamped backup first and then overwrite."
        )
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    backup = path.with_name(f"{path.stem}.backup-{stamp}{path.suffix}")
    shutil.copy2(path, backup)
    return backup


def write_brief_template(tickers: list[str], path: Path | None = None, force: bool = False) -> Path:
    path = path or LABELS / BRIEFS_FILE
    guard(path, force)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=BRIEF_COLUMNS, lineterminator="\n")
        w.writeheader()
        for t in tickers:
            for v in VARIANTS:
                for s in SAMPLES:
                    w.writerow(
                        {
                            "brief_id": brief_id("llm", v, t, s),
                            "variant": v,
                            "ticker": t,
                            "sample": s,
                            "status": PENDING,
                        }
                    )
    return path


def write_claim_template(path: Path | None = None, force: bool = False) -> Path:
    path = path or LABELS / CLAIMS_FILE
    guard(path, force)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        csv.DictWriter(fh, fieldnames=CLAIM_COLUMNS, lineterminator="\n").writeheader()
    return path


def read(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def brief_labels(path: Path | None = None) -> dict[str, dict[str, int]]:
    """{criterion: {brief_id: 0 or 1}} for every filled cell."""
    out: dict[str, dict[str, int]] = {c: {} for c in CRITERIA_COLUMNS}
    for row in read(path or LABELS / BRIEFS_FILE):
        for c in CRITERIA_COLUMNS:
            v = (row.get(c) or "").strip().lower()
            if v in YES_NO:
                out[c][row["brief_id"]] = YES_NO[v]
    return out


def claim_labels(path: Path | None = None) -> dict[str, int]:
    out = {}
    for row in read(path or LABELS / CLAIMS_FILE):
        v = (row.get("entailed") or "").strip().lower()
        if v in YES_NO:
            out[row["claim_id"]] = YES_NO[v]
    return out


def sample_claims(
    results: list, k: int = 50, path: Path | None = None, force: bool = False
) -> Path:
    """Write the 50-claim sample (empty labels) from checked LLM-brief claims with sources.
    The text column holds what the entailment judge reads (an inference's premise)."""
    from twobars.bar1.entailment import judged_text

    pool = [r for r in results if r.evidence and r.brief_id.startswith("llm-")]
    if len(pool) < k:
        raise SystemExit(f"pending run: only {len(pool)} LLM claims with sources (`make llm`)")
    rng = random.Random(f"{SEED}:claims_50")
    picks = sorted(rng.sample(pool, k), key=lambda r: r.claim_id)
    path = path or LABELS / CLAIMS_FILE
    guard(path, force)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CLAIM_COLUMNS, lineterminator="\n")
        w.writeheader()
        for r in picks:
            w.writerow(
                {
                    "claim_id": r.claim_id,
                    "brief_id": r.brief_id,
                    "text": judged_text(r),
                    "source_text": "\n".join(e.text for e in r.evidence),
                    "status": PENDING,
                }
            )
    return path


def main() -> int:
    ap = argparse.ArgumentParser(description="Label file utilities.")
    ap.add_argument("command", choices=["templates", "sample-claims"])
    ap.add_argument(
        "--force", action="store_true", help="overwrite labeled files after a timestamped backup"
    )
    args = ap.parse_args()
    if args.command == "templates":
        import pandas as pd

        from twobars.config import PUBLIC

        tickers = list(pd.read_csv(PUBLIC / "targets.csv", dtype=str)["ticker"])
        print(
            write_brief_template(tickers, force=args.force),
            write_claim_template(force=args.force),
        )
        return 0
    from twobars.bar1.check import check_brief
    from twobars.generate.variants import load_llm_briefs
    from twobars.snapshot.load import snapshot

    snap = snapshot()
    results = [r for b in load_llm_briefs() for r in check_brief(snap, b)]
    print(sample_claims(results, force=args.force))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
