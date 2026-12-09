"""Write RESULTS.md, sync the README results block, and write the exports (`make results`).

Every number in the README and on the site comes from `pipeline.run()`. The block between
the results markers in README.md must be byte-identical to the one in RESULTS.md, and a test
recomputes the block from committed data and compares it.

Provenance in the header:
- the commit the run started from, marked "-dirty" when any input differed from it;
- a sha256 digest of every input file (code, vendored core, data, labels, LLM cache, lock).
  CI recomputes the digest, so a commit whose inputs changed after its last `make results`
  fails, and a commit that carries its own regenerated results passes.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import platform
import re
import subprocess
from collections import Counter
from importlib.metadata import version
from pathlib import Path

import pandas as pd

from twobars import verbs
from twobars.bar1 import mutate
from twobars.bar2 import acceptance, construction
from twobars.bar2.judges import CRITERIA
from twobars.config import (
    ACTIONABLE_CRITERIA_BAR,
    ANCHOR_DENSITY_BAR,
    BOOTSTRAP_SEED,
    CORRECT_SHARE_BAR,
    LLM_CACHE,
    PUBLIC,
    REPO,
    SEED,
    SNAPSHOT_AT,
)
from twobars.generate.schema import VARIANT_TITLES, VARIANTS
from twobars.llm.client import DEFAULT_ANTHROPIC_MODEL
from twobars.pipeline import BriefRun, Run, run

START, END = "<!-- results:start -->", "<!-- results:end -->"
COMMAND = "make results  (uv run python -m twobars.results)"
# Files whose content can change a number. Generated outputs (RESULTS.md, README.md, exports/,
# site/) are not inputs.
INPUT_PATHS = (
    "twobars", "vendor", "data", "labels", "cache/llm", "pyproject.toml", "uv.lock",
    ".python-version",
)  # fmt: skip
SKIP_PARTS = {"__pycache__", ".pytest_cache", ".ruff_cache", ".hypothesis"}
TOOLS = (
    "asofkit", "pandas", "pyarrow", "numpy", "pydantic", "jinja2", "beautifulsoup4", "httpx",
    "anthropic",
)  # fmt: skip
STATUS_ORDER = ("verified", "stale", "failed", "unchecked")
SPANS_PENDING = (
    "pending: www.sec.gov sends filing documents only to a program whose User-Agent names a "
    "person and a contact; run `SEC_USER_AGENT='Your Name you@example.org' make snapshot && "
    "make results`"
)
STATUS_HEAD = (
    "| Variant | Briefs | Sentences | Verified | of which inferences | Stale | Failed a check "
    "| No receipt | Unchecked |"
)
STATUS_NOTES = [
    "Templates are written from the same facts the checks read, so these rows test the "
    "checker's parsing and the rule wiring, not any generator. "
    'Verified counts an inference ("<premise>, so <conclusion>") by its premise; its '
    "conclusion is not checked and becomes a question (Ask it). No receipt: an inference with no "
    "premise from the record; nothing backs it, so it is Cut, but it is not shown to be false.",
]


def _status_counts(results: list) -> list[int]:
    c = Counter(x.status for x in results)
    inf = sum(x.status == "verified" and x.kind.startswith("inference") for x in results)
    no_receipt = sum(x.status == "failed" and x.reason.startswith("no receipt") for x in results)
    return [c["verified"], inf, c["stale"], c["failed"] - no_receipt, no_receipt, c["unchecked"]]


CRITERION_TITLES = {c: f"{c[1]}. {CRITERIA[c]['name']}" for c in CRITERIA}


def _git(repo: Path, *args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, check=True).stdout


def git_sha(repo: Path = REPO) -> str:
    """HEAD, with "-dirty" when an input differs from it (tracked or untracked, not ignored).

    Generated outputs never make the SHA dirty, so a second `make results` on the same code
    records the same SHA."""
    try:
        sha = _git(repo, "rev-parse", "HEAD").decode().strip()
        dirty = _git(repo, "status", "--porcelain", "--untracked-files=all", "--", *INPUT_PATHS)
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return sha + ("-dirty" if dirty.strip() else "")


def input_files(repo: Path = REPO) -> list[str]:
    """Input files as repository-relative POSIX paths: tracked or untracked, never ignored."""
    try:
        out = _git(repo, "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--",
                   *INPUT_PATHS)  # fmt: skip
        names = [n for n in out.decode("utf-8").split("\0") if n]
    except (OSError, subprocess.CalledProcessError):
        names = []
        for top in INPUT_PATHS:
            p = repo / top
            items = [p] if p.is_file() else sorted(p.rglob("*")) if p.exists() else []
            names += [x.relative_to(repo).as_posix() for x in items if x.is_file()]
    keep = []
    for n in sorted(set(names)):
        parts = set(Path(n).parts)
        if parts & SKIP_PARTS or n.endswith(".pyc") or not (repo / n).is_file():
            continue
        keep.append(n)
    return keep


def inputs_digest(repo: Path = REPO) -> str:
    """sha256 over (path, sha256 of the bytes) for every input file, in path order."""
    h = hashlib.sha256()
    for n in input_files(repo):
        h.update(n.encode("utf-8") + b"\0")
        h.update(hashlib.sha256((repo / n).read_bytes()).hexdigest().encode() + b"\n")
    return h.hexdigest()


def f2(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.2f}"


def _by_variant(runs: list[BriefRun]) -> dict[str, list[BriefRun]]:
    return {v: [r for r in runs if r.brief.variant == v] for v in VARIANTS}


def snapshot_lines(r: Run, public: Path = PUBLIC) -> list[str]:
    targets = pd.read_csv(public / "targets.csv", dtype=str)
    looks = pd.read_csv(public / "lookalikes.csv", dtype=str)
    manifest = json.loads((public / "MANIFEST.json").read_text("utf-8"))
    sectors = ", ".join(
        f"{s}: {', '.join(sorted(g['ticker']))}" for s, g in targets.groupby("sector_bucket")
    )
    levels = Counter(looks["sic_match_level"])
    tcos = [r.snap.companies[e] for e in r.snap.targets]
    facts = sum(len(c.facts) for c in tcos)
    events = sum(len(c.events) for c in tcos)
    spans = manifest["files"]["spans.parquet"]["rows"]
    officers = manifest["files"]["officers.parquet"]["rows"]
    span_note = f"{spans}" if spans else f"0 ({SPANS_PENDING})"
    off_note = (
        f"{officers}"
        if officers
        else "0 (pending: Wikidata needs WIKIDATA_USER_AGENT with a contact; see docs)"
    )
    return [
        "### Snapshot (MEASURED)",
        "",
        "| Item | Value |",
        "|---|---|",
        f"| Snapshot instant (ASSUMPTION: end of the core data window) | "
        f"{SNAPSHOT_AT.isoformat()} |",
        f"| Companies | {len(targets)} ({sectors}) |",
        f"| Lookalikes (4 per company) | {len(looks)}: exact SIC {levels.get('4', 0)}, "
        f"3-digit {levels.get('3', 0)}, 2-digit {levels.get('2', 0)} |",
        "| XBRL facts known at the snapshot, newest per annual, quarterly, or balance-sheet "
        f"period; six- and nine-month year-to-date rows are not used (8 companies) | {facts} |",
        f"| 8-K item rows in the 12 months before the snapshot (8 companies) | {events} |",
        f"| 10-K and 10-Q spans (Items 1, 1A, 7; 10-Q MD&A) | {span_note} |",
        f"| CEO records (Wikidata) | {off_note} |",
        "",
    ]


def bar1_lines(r: Run) -> list[str]:
    lines = [
        "### Bar 1 on template briefs (checks MEASURED; briefs ILLUSTRATIVE)",
        "",
        "Template briefs are deterministic text written from the snapshot, not model output.",
        "",
        STATUS_HEAD,
        "|---" * 9 + "|",
        *_status_rows(_by_variant(r.template)),
        "",
        *STATUS_NOTES,
    ]
    lines += [
        "",
        "### Seller verbs on template briefs (MEASURED on ILLUSTRATIVE briefs)",
        "",
        "| Variant | " + " | ".join(verbs.VERBS) + " |",
        "|---" * (len(verbs.VERBS) + 1) + "|",
    ]
    for v, runs in _by_variant(r.template).items():
        c = verbs.counts([x for br in runs for x in br.results])
        lines.append(
            f"| {VARIANT_TITLES[v]} | " + " | ".join(str(c[k]) for k in verbs.VERBS) + " |"
        )
    total = verbs.counts([x for br in r.template + r.llm for x in br.results])
    lines.append(
        "| All briefs in this run | " + " | ".join(str(total[k]) for k in verbs.VERBS) + " |"
    )
    lines.append("")
    return lines


def mutation_lines(r: Run) -> list[str]:
    lines = [
        "### Mutation test (MEASURED)",
        "",
        f"Planted errors the checker should catch: up to {mutate.PER_TYPE} distinct mutated "
        "sentences per type, in the clean template briefs of both grounded variants "
        f"(seed {SEED}). A repeated sentence counts once. Caught means the mutated sentence is "
        "not verified; an inference labeled as a fact is caught when it is asked, not said.",
        "",
        "| Planted error | Planted | Caught | Recall | 95% CI (Wilson) |",
        "|---|---|---|---|---|",
    ]
    for row in mutate.recall_table(r.planted):
        name = mutate.DEFECT_LABELS[row["defect"]]
        if row["planted"] == 0:
            lines.append(
                f"| {name} | 0 | 0 | pending | pending: needs CEO records (WIKIDATA_USER_AGENT) |"
            )
            continue
        lines.append(
            f"| {name} | {row['planted']} | {row['detected']} | {f2(row['recall'])} | "
            f"[{f2(row['ci_low'])}, {f2(row['ci_high'])}] |"
        )
    fp = r.false_positives
    lines += [
        "",
        f"False positives on clean template briefs: {fp['flagged']} of {fp['clean_claims']} "
        f"distinct factual sentences flagged ({fp['sentences']} before removing repeats; rate "
        f"{f2(fp['rate'])}, 95% CI [{f2(fp['ci'][0])}, {f2(fp['ci'][1])}]).",
        "",
    ]
    return lines


def bar2_lines(r: Run) -> list[str]:
    lines = [
        "### Bar 2, criterion 1: anchor density (MEASURED on ILLUSTRATIVE briefs)",
        "",
        f"Anchors per 100 words that match the company and none of its four lookalikes; the "
        f"company's own name is masked. Bar: {ANCHOR_DENSITY_BAR:.1f} (ASSUMPTION, DRAFT v0.1).",
        "",
        "| Variant | Mean density | Briefs at or above the bar | Anchors | Lookalike collisions |",
        "|---|---|---|---|---|",
    ]
    for v, runs in _by_variant(r.template).items():
        dens = [br.anchors.density for br in runs]
        lines.append(
            f"| {VARIANT_TITLES[v]} | {f2(sum(dens) / len(dens) if dens else None)} | "
            f"{sum(br.anchors.passed for br in runs)} of {len(runs)} | "
            f"{sum(br.anchors.count for br in runs)} | "
            f"{sum(len(br.anchors.collisions) for br in runs)} |"
        )
    lines += [
        "",
        "### Bar 2 criteria 2 to 6 on template briefs (known by construction, not hand-annotated)",
        "",
        "A template fills a next-step field only when its rule produced one, so these values "
        "are known from the generator. They are not human labels and never enter judge "
        "acceptance.",
        "",
        "| Variant | " + " | ".join(CRITERION_TITLES[c] for c in construction.CRITERIA) + " |",
        "|---" * (len(construction.CRITERIA) + 1) + "|",
    ]
    for v, runs in _by_variant(r.template).items():
        cells = [
            f"{sum((br.bar2 or {}).get(c, 0) for br in runs)} of {len(runs)}"
            for c in construction.CRITERIA
        ]
        lines.append(f"| {VARIANT_TITLES[v]} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "### Quadrant: correct by actionable (ILLUSTRATIVE briefs; Bar 1 and criterion 1 "
        "MEASURED, criteria 2 to 6 known by construction)",
        "",
        f"Correct: at least {CORRECT_SHARE_BAR:.0%} of a brief's sentences verified or stale. "
        f"Actionable: at least {ACTIONABLE_CRITERIA_BAR} of 6 criteria (criterion 1 by anchor "
        "density; criteria 2 to 6 known by construction for template briefs). Thresholds are "
        "DRAFT v0.1. The template quadrant follows from the template design: the specific "
        "template fills every next-step field and the others fill none. It shows the two bars "
        "working end to end. It is not evidence about any model.",
        "",
        QUADRANT_HEAD.format(who=""),
        "|---" * 6 + "|",
        *_quadrant_rows(_by_variant(r.template)),
        "",
    ]
    return lines


QUADRANT_HEAD = (
    "| Variant{who} | Correct and actionable | Correct, not actionable | Not correct, actionable "
    "| Neither | Correct undecided |"
)
QUADRANT_NOTE = (
    "Correct undecided: below the bar now, at or above it if its unchecked sentences verify; "
    "those briefs wait on checks, not on a verdict."
)


def _quadrant_rows(runs_by_variant: dict[str, list[BriefRun]]) -> list[str]:
    rows = []
    for v, runs in runs_by_variant.items():
        q = Counter((br.correct, br.actionable) for br in runs)
        undecided = sum(br.correct is None for br in runs)
        rows.append(
            f"| {VARIANT_TITLES[v]} | {q[(True, True)]} | {q[(True, False)]} | "
            f"{q[(False, True)]} | {q[(False, False)]} | {undecided} |"
        )
    return rows


def _status_rows(runs_by_variant: dict[str, list[BriefRun]]) -> list[str]:
    rows = []
    for v, runs in runs_by_variant.items():
        results = [x for br in runs for x in br.results]
        rows.append(
            f"| {VARIANT_TITLES[v]} | {len(runs)} | {len(results)} | "
            + " | ".join(str(n) for n in _status_counts(results))
            + " |"
        )
    return rows


def llm_lines(r: Run) -> list[str]:
    if not r.llm:
        return [
            "### LLM briefs",
            "",
            f"pending run: {len(r.llm_missing)} of 48 briefs have no cached output. Command: "
            f"`make llm` (default model id `{DEFAULT_ANTHROPIC_MODEL}`, set TWOBARS_MODEL to "
            "change it). The contamination probes, the LLM quadrant, and the Bar 1 checks on "
            "model output are pending the same run.",
            "",
        ]
    flagged = {p["entity_id"] for p in r.probes if p["flagged"]}
    clean = [br for br in r.llm if br.brief.entity_id not in flagged]
    head = STATUS_HEAD
    lines = [
        "### LLM briefs (MEASURED checks on cached model output)",
        "",
        head,
        "|---" * 9 + "|",
        *_status_rows(_by_variant(r.llm)),
        "",
    ]
    if not r.probes:
        lines += ["Contamination probes: pending run (`make llm`).", ""]
    else:
        named = sum(p["named_correctly"] for p in r.probes)
        lines += [
            f"Contamination probes: {len(flagged)} of {len(r.probes)} companies flagged (the "
            f"model listed dated events after the snapshot with no context); {named} of "
            f"{len(r.probes)} masked fact sheets named correctly. Clean subset (unflagged "
            "companies):",
            "",
            head,
            "|---" * 9 + "|",
            *_status_rows(_by_variant(clean)),
            "",
        ]
    scored = [br for br in r.llm if br.actionable is not None]
    if not scored:
        lines += [
            "LLM quadrant: pending human labels (criteria 2 to 6 need labels or an ACCEPTED "
            "judge per criterion).",
            "",
        ]
        return lines
    lines += [
        QUADRANT_HEAD.format(who=" (LLM, scored briefs)"),
        "|---" * 6 + "|",
        *_quadrant_rows(_by_variant(scored)),
        "",
        QUADRANT_NOTE,
        "",
    ]
    return lines


def judge_lines(r: Run) -> list[str]:
    lines = [
        "### Judge acceptance (DRAFT v0.1 rule)",
        "",
        "| Criterion | Status | Kappa | 95% CI | Leniency | Verbosity | Both orders agree | "
        "Reason |",
        "|---" * 8 + "|",
        "| Specific to this account | deterministic | n/a | n/a | n/a | n/a | n/a | anchor "
        "density, no judge |",
    ]
    for a in r.acceptance:
        ci = (
            f"[{f2(a.kappa_ci_low)}, {f2(a.kappa_ci_high)}]"
            if a.kappa_ci_low is not None
            else "n/a"
        )
        k, n = r.order_agreement.get(a.id, (0, 0))
        agree = f"{k} of {n}" if n else "n/a"
        lenient = a.leniency if a.leniency != "NOT_EVALUATED" else "n/a"
        verbose = a.verbosity if a.verbosity != "NOT_EVALUATED" else "n/a"
        lines.append(
            f"| {a.name} | {a.status} | {f2(a.kappa)} | {ci} | {lenient} | {verbose} | {agree} "
            f"| {a.reason} |"
        )
    lines += [
        "",
        "The table fills after `labels/briefs_48.csv` and `labels/claims_50.csv` are labeled "
        "by hand and `make llm` runs. A criterion is ACCEPTED only if the lower bound of the "
        "kappa interval is at least 0.60 and the leniency and verbosity checks pass; until "
        "then people score it.",
        "",
        "### Human audit of natural briefs",
        "",
        "pending human labels: 30 LLM briefs are to be hand-audited and reported apart from the "
        "planted defects.",
        "",
    ]
    return lines


def results_block(r: Run | None = None, public: Path = PUBLIC) -> str:
    r = r or run()
    lines = (
        snapshot_lines(r, public)
        + bar1_lines(r)
        + mutation_lines(r)
        + bar2_lines(r)
        + llm_lines(r)
        + judge_lines(r)
    )
    return "\n".join(lines)


def cached_models(cache_dir: Path = LLM_CACHE) -> list[str]:
    """Model ids and run dates recorded in the committed LLM cache (empty before a run)."""
    seen = set()
    for p in sorted(cache_dir.glob("*.jsonl")) if cache_dir.exists() else []:
        for line in p.read_text("utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                seen.add(f"{rec['model']} (served {rec['served_model']}, run {rec['run_date']})")
    return sorted(seen)


def header(sha: str, now: dt.datetime, models: list[str] | None = None, digest: str = "") -> str:
    tools = ", ".join(f"{name} {version(name)}" for name in TOOLS)
    model_line = (
        "- model ids: " + "; ".join(models)
        if models
        else (f"- model ids: none used (LLM outputs pending; default `{DEFAULT_ANTHROPIC_MODEL}`)")
    )
    return "\n".join(
        [
            "# RESULTS",
            "",
            "Generated by `make results`. Do not edit by hand.",
            "",
            f"- git SHA the run started from (-dirty: inputs had uncommitted changes): `{sha}`",
            f"- inputs sha256 ({', '.join(INPUT_PATHS)}): `{digest}`",
            f"- seed: {SEED} (templates, mutations, label sample); bootstrap seed: "
            f"{BOOTSTRAP_SEED} (kappa intervals)",
            f"- generated (UTC): {now.strftime('%Y-%m-%dT%H:%M:%SZ')}",
            f"- command: `{COMMAND}`",
            f"- tools: python {platform.python_version()}, {tools}",
            model_line,
            "",
        ]
    )


def recorded_digest(text: str) -> str | None:
    m = re.search(r"^- inputs sha256 \([^)]*\): `([0-9a-f]{64})`$", text, flags=re.M)
    return m.group(1) if m else None


def wrap(block: str) -> str:
    return f"{START}\n{block}{END}"


def extract(text: str) -> str | None:
    m = re.search(re.escape(START) + r"\n(.*?)" + re.escape(END), text, flags=re.S)
    return m.group(1) if m else None


def write(repo: Path = REPO) -> Run:
    r = run()
    block = results_block(r)
    now = dt.datetime.now(dt.UTC)
    text = header(git_sha(repo), now, cached_models(), inputs_digest(repo))
    text += "\n" + wrap(block) + "\n"
    (repo / "RESULTS.md").write_text(text, "utf-8")
    readme = repo / "README.md"
    text = readme.read_text("utf-8")
    if extract(text) is None:
        raise SystemExit(f"README.md has no {START} ... {END} block")
    new = re.sub(
        re.escape(START) + r"\n.*?" + re.escape(END), lambda _: wrap(block), text, flags=re.S
    )
    readme.write_text(new, "utf-8")
    acceptance.export(r.acceptance)
    return r


def main() -> int:
    write()
    print("wrote RESULTS.md, synced the README results block, wrote exports/accepted_judges.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
