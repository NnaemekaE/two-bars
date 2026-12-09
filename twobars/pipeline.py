"""One run over the committed data: checks, verbs, mutations, anchors, quadrant, judges.

`make results` and `make site` both call `run()`, so the page and RESULTS.md show the same
numbers. Offline by default: LLM outputs are read from cache/llm only, and anything missing is
reported as "pending run". `make llm` (python -m twobars.pipeline llm) is the only entry point
that calls a model.

Bar 2 for a brief:
- criterion 1 is measured by anchor density for every brief;
- criteria 2 to 6 come from the template's own fields for template briefs (known by
  construction, see bar2/construction.py), and for LLM briefs from human labels or, per
  criterion, from an ACCEPTED judge. Until one of those exists, an LLM brief's actionable
  axis is pending.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field

from twobars import labels as lab
from twobars import verbs
from twobars.bar1 import entailment, mutate
from twobars.bar1.check import check_brief, company_names
from twobars.bar1.result import Check, ClaimResult, status_from
from twobars.bar2 import acceptance, anchors, construction, judges
from twobars.config import ACTIONABLE_CRITERIA_BAR, CORRECT_SHARE_BAR
from twobars.generate import templates, variants
from twobars.generate.schema import Brief
from twobars.llm.client import CachedClient, PendingRun, provider_from_env
from twobars.snapshot.load import Snapshot, snapshot


@dataclass
class BriefRun:
    brief: Brief
    results: list[ClaimResult]
    anchors: anchors.AnchorResult
    bar2: dict[str, int] | None = None  # criteria 2 to 6, or None while pending
    bar2_source: str = "pending"

    @property
    def correct_share(self) -> float:
        """Share of all sentences (inferences included) that are verified or stale."""
        ok = sum(r.status in ("verified", "stale") for r in self.results)
        return ok / len(self.results) if self.results else 0.0

    @property
    def unchecked(self) -> int:
        return sum(r.status == "unchecked" for r in self.results)

    @property
    def correct(self) -> bool | None:
        """True at or above the bar. False when below it even if every unchecked sentence
        verified. None (undecided) when the answer turns on unchecked sentences."""
        if self.correct_share >= CORRECT_SHARE_BAR:
            return True
        n = len(self.results)
        if n and (self.correct_share + self.unchecked / n) >= CORRECT_SHARE_BAR:
            return None
        return False

    @property
    def criteria_met(self) -> int | None:
        if self.bar2 is None:
            return None
        return int(self.anchors.passed) + sum(self.bar2.values())

    @property
    def actionable(self) -> bool | None:
        met = self.criteria_met
        return None if met is None else met >= ACTIONABLE_CRITERIA_BAR

    @property
    def words(self) -> int:
        return len(self.brief.text().split())


@dataclass
class Run:
    snap: Snapshot
    template: list[BriefRun]
    llm: list[BriefRun]
    llm_missing: list[str]
    planted: list[mutate.Planted]
    false_positives: dict
    acceptance: list[acceptance.Acceptance]
    probes: list[dict] = field(default_factory=list)
    judge_pending: int = 0
    # {criterion or entailment id: (verdicts where both orders agreed, verdicts)}
    order_agreement: dict[str, tuple[int, int]] = field(default_factory=dict)


def _brief_runs(snap: Snapshot, briefs: list[Brief], profs: dict) -> list[BriefRun]:
    out = []
    for b in briefs:
        names = [b.company, *company_names(snap.companies[b.entity_id])]
        rs = verbs.assign(check_brief(snap, b), names)
        br = BriefRun(b, rs, anchors.anchors(snap, b, profs))
        if b.generator == "template":
            br.bar2, br.bar2_source = construction.by_construction(b), construction.LABEL
        out.append(br)
    return out


def _llm_bar2(
    runs: list[BriefRun],
    human: dict[str, dict[str, int]],
    judged: dict[str, dict[str, int]],
    accepted: set[str],
) -> None:
    """Criteria 2 to 6 for LLM briefs: a human label first, else an ACCEPTED judge's verdict."""
    for br in runs:
        bid = br.brief.brief_id
        vals: dict[str, int] = {}
        sources: set[str] = set()
        for c in construction.CRITERIA:
            if bid in human.get(c, {}):
                vals[c] = human[c][bid]
                sources.add("human labels")
            elif c in accepted and bid in judged.get(c, {}):
                vals[c] = judged[c][bid]
                sources.add("accepted judge")
        if len(vals) == len(construction.CRITERIA):
            br.bar2, br.bar2_source = vals, " and ".join(sorted(sources))


def _apply_entailment(runs: list[BriefRun], verdicts: dict[str, int]) -> None:
    """With an ACCEPTED entailment judge, a sentence its source does not entail fails. For an
    inference the judge read the premise only, so an Ask it question survives a true premise."""
    for br in runs:
        for r in br.results:
            if r.claim_id not in verdicts:
                continue
            ok = bool(verdicts[r.claim_id])
            detail = "accepted judge: the source entails it"
            if not ok:
                detail = "accepted judge: the source does not entail it"
            r.checks.append(Check("entailment", ok, detail))
            r.status, r.reason = status_from(r.checks)
        verbs.assign(br.results, [br.brief.company])


def run(client: CachedClient | None = None, snap: Snapshot | None = None) -> Run:
    """One offline run. `snap` defaults to the committed snapshot (data/public)."""
    snap = snap or snapshot()
    client = client or CachedClient()
    profs = anchors.profiles(snap)
    tpl_briefs = templates.load()
    template_runs = _brief_runs(snap, tpl_briefs, profs)
    llm_briefs, missing = variants.collect(snap, client)
    llm_runs = _brief_runs(snap, llm_briefs, profs)
    planted = mutate.plant(snap, tpl_briefs)
    fp = mutate.false_positives(snap, tpl_briefs)

    verdicts, judge_pending = judges.judge_all(client, llm_briefs)
    by_crit: dict[str, dict[str, int]] = {}
    for v in verdicts:
        by_crit.setdefault(v.criterion, {})[v.brief_id] = v.verdict
    order = judges.order_agreement(verdicts)
    lengths = {br.brief.brief_id: float(br.words) for br in llm_runs}
    entail: dict[str, int] = {}
    claim_len: dict[str, float] = {}
    for br in llm_runs:
        for r in br.results:
            if not r.evidence:
                continue
            text = entailment.judged_text(r)
            try:
                verdict, agreed, _ = entailment.judge(client, text, entailment.source_text(r))
            except PendingRun:
                judge_pending += 1
                continue
            entail[r.claim_id] = verdict
            claim_len[r.claim_id] = float(len(text.split()))
            k, n = order.get(acceptance.ENTAILMENT, (0, 0))
            order[acceptance.ENTAILMENT] = (k + int(agreed), n + 1)
    acc = acceptance.accepted_judges(by_crit, lengths, entail, claim_len)
    accepted = {a.id for a in acc if a.status == "ACCEPTED"}
    if acceptance.ENTAILMENT in accepted:
        _apply_entailment(llm_runs, entail)
    _llm_bar2(llm_runs, lab.brief_labels(), by_crit, accepted)
    probes = variants.probe(snap, client)
    return Run(
        snap, template_runs, llm_runs, missing, planted, fp, acc, probes, judge_pending, order
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Run the pipeline (offline unless `llm`).")
    ap.add_argument("command", choices=["check", "llm"])
    args = ap.parse_args()
    if args.command == "llm":
        client = CachedClient(provider_from_env(), offline=False)
        r = run(client)
        variants.write_llm([br.brief for br in r.llm])
        print(f"{client.calls} model calls; cached under cache/llm/ with model ids and run dates")
        print(f"{len(r.llm)} LLM briefs written to data/briefs/{variants.LLM_FILE}")
        return 0
    r = run()
    print(
        f"template briefs: {len(r.template)}; LLM briefs: {len(r.llm)} "
        f"(pending: {len(r.llm_missing)}); planted defects: {len(r.planted)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
