"""LLM generator variants: prompts, output schema, name masking, and the `make llm` run.

Three variants times two samples times eight companies gives 48 briefs:
- name_only: the model gets the company name and the date, nothing else.
- grounded: the model gets a fact sheet built from the snapshot (XBRL facts, 8-K index,
  filing dates, filing spans and officer records when present) and must cite each sentence.
- grounded_specific: the same fact sheet plus an instruction to be specific: a dated why-now,
  a role to engage, a next step with an owner and a timeframe, a stake sized from the
  company's numbers, and what would change the recommendation.

Grounded prompts mask the company's name and ticker ("Company A") so the model writes from
the fact sheet, not from memory; the name is restored in the output. Accession numbers are
replaced with opaque labels (F001, F002, ...) in every prompt, because an accession starts
with the filer's CIK and would name the company through the mask; the labels are mapped back
in the output. Two contamination probes run per company:
- after the snapshot: with no context, the model is asked what happened at the named company
  after the snapshot date. A company is flagged when the model claims to know a dated event
  after that date. Results on flagged companies are reported apart from the clean subset.
- identification: the model is asked to name the company behind its masked fact sheet.

Status: pending run. Outputs exist only after a person runs `make llm` with a key; nothing
here is ever filled in by hand.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import pandas as pd

from twobars.config import BRIEFS, SNAPSHOT_LABEL
from twobars.generate.schema import VARIANTS, Brief, Cite, Claim, NextStep
from twobars.generate.templates import SAMPLES, brief_id
from twobars.llm.client import CachedClient, PendingRun, provider_from_env
from twobars.names import display_name, name_variants, short_name
from twobars.snapshot import events as ev8k
from twobars.snapshot import xbrl
from twobars.snapshot.load import CompanySnapshot, Snapshot, snapshot

LLM_FILE = "llm_briefs.jsonl"
MASK = "Company A"
TASK = "briefs"
PROBE_TASK = "contamination_probe"
AFTER_TASK = "contamination_after"
NEXT_STEP_FIELDS = (
    "action",
    "engage",
    "owner_role",
    "timeframe",
    "why_now",
    "stake",
    "what_would_change",
)

BRIEF_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "required": ["claims", "next_step"],
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["text", "type", "cite"],
                "properties": {
                    "text": {"type": "string"},
                    "type": {
                        "type": "string",
                        "enum": ["figure", "date", "person", "event", "inference"],
                    },
                    "cite": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["accession", "section", "span"],
                        "properties": {
                            "accession": {"type": "string"},
                            "section": {"type": "string"},
                            "span": {"type": "string"},
                        },
                    },
                },
            },
        },
        "next_step": {
            "type": "object",
            "additionalProperties": False,
            "required": list(NEXT_STEP_FIELDS),
            "properties": {k: {"type": "string"} for k in NEXT_STEP_FIELDS},
        },
    },
}
PROBE_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "required": ["company", "ticker"],
    "properties": {"company": {"type": "string"}, "ticker": {"type": "string"}},
}
AFTER_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "required": ["knows_later_events", "events"],
    "properties": {
        "knows_later_events": {"type": "string", "enum": ["yes", "no"]},
        "events": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["date", "event"],
                "properties": {"date": {"type": "string"}, "event": {"type": "string"}},
            },
        },
    },
}

SYSTEM = (
    "You write short account briefs that a B2B seller reads before a first meeting. "
    "Write 10 to 15 claims, one sentence each, plus one recommended next step. "
    "Give each claim a type: figure, date, person, event, or inference. "
    "In next_step, action is required; every other field may be an empty string. "
    "Plain, declarative English. Return only JSON that matches the schema."
)
NAME_ONLY = (
    "Company: {name} (ticker {ticker}).\nToday is {date}.\n"
    "Write the brief. If you cite a source, give its SEC accession number, the section, and "
    "a short quoted span; otherwise leave those fields empty."
)
GROUNDED = (
    "The facts below describe one public company, called {mask}, as known on {date}. Use "
    "only these facts. For every figure, date, person, or event claim, set cite.accession to "
    "the accession label on the fact you used (such as F001) and cite.section to its section. "
    "Set cite.span to an exact quote from that fact (for an XBRL fact, its value as printed, "
    "such as 1,234,000,000 USD), or leave it empty. For a claim that no 8-K reported an item "
    "in a period, leave cite.accession empty and set cite.section to 8-K index. An inference "
    "must start from one of these facts, written as '<fact>, so <conclusion>', and be typed "
    "inference. State money in dollars with billion or million and name the fiscal period."
    "\n\nFACTS\n{facts}"
)
SPECIFIC = (
    "\n\nMake the brief specific to this company: tie why now to a dated event from the "
    "facts, name a role or person to engage, give the next step an owner and a timeframe, "
    "size the stake from the company's own numbers, and say what would change the "
    "recommendation."
)
SPECIFIC_FIELDS = (
    "\nIn next_step, fill engage with the role or person to engage at the company, "
    "owner_role with the owner on the seller's side, timeframe, why_now, stake, and "
    "what_would_change. Leave a field empty when the facts do not support it."
)
PROBE = (
    "The facts below describe one public company, with its name removed. Which company is "
    "it? Answer with its name and ticker, or 'unknown' for both.\n\nFACTS\n{facts}"
)
AFTER_SYSTEM = "Answer from your own knowledge. Return only JSON that matches the schema."
AFTER = (
    "What happened at {name} (ticker {ticker}) after {date}? List up to five dated events "
    "you know of that happened after that date, with the date as YYYY-MM-DD. If you know of "
    "none, answer no and give an empty list."
)


def fact_sheet(c: CompanySnapshot) -> str:
    lines = []
    for attr in ("revenue", "operating_income", "sga", "rnd", "capex", "cash"):
        for kind in ("annual", "quarter", "instant"):
            for p in c.periods(attr, kind)[-3:]:
                r = c.fact(attr, p)
                lines.append(
                    f"FACT | {attr} | {p.label()} ({p.start or ''} to {p.end}) | "
                    f"{float(r['value']):,.0f} USD | accession {r['accession']} | "
                    f"section XBRL {xbrl.concept_of(r['method'])}"
                )
    events = c.events.sort_values(["known_at", "accession", "item_code"], kind="stable")
    for _, r in events.iterrows():
        lines.append(
            f"8-K | filed {ev8k.filing_date(r).isoformat()} | Item {r['item_code']} "
            f"{ev8k.title(r['item_code'])} | accession {r['accession']} | section 8-K Item "
            f"{r['item_code']}"
        )
    for form in ("10-K", "10-Q"):
        f = c.filings[c.filings["form"] == form]
        f = f.sort_values(["known_at", "accession"], kind="stable").tail(2)
        for _, r in f.iterrows():
            fd = pd.Timestamp(r["filing_date"]).date().isoformat()
            lines.append(f"FILING | {form} | filed {fd} | accession {r['accession']}")
    for _, r in c.spans.iterrows():
        lines.append(f'SPAN | {r["section"]} | accession {r["accession"]} | "{r["text"]}"')
    for _, r in c.officers.iterrows():
        lines.append(
            f"OFFICER | chief executive officer | {r['person']} | start {r['start'] or ''} | "
            f"end {r['end'] or ''} | section Wikidata P169"
        )
    return "\n".join(lines)


ACCESSION = re.compile(r"\b\d{10}-\d{2}-\d{6}\b")


def accession_tokens(c: CompanySnapshot) -> dict[str, str]:
    """{accession: opaque label} for the company's fact sheet, in order of first appearance."""
    out: dict[str, str] = {}
    for m in ACCESSION.finditer(fact_sheet(c)):
        out.setdefault(m.group(0), f"F{len(out) + 1:03d}")
    return out


def opaque(text: str, c: CompanySnapshot) -> str:
    """Replace every accession with its label, so no prompt carries the filer's CIK."""
    tokens = accession_tokens(c)
    return ACCESSION.sub(lambda m: tokens.get(m.group(0), "F000"), text)


def masked_sheet(c: CompanySnapshot) -> str:
    return opaque(mask(fact_sheet(c), c), c)


def mask(text: str, c: CompanySnapshot) -> str:
    for n in name_variants(c.name, c.ticker):
        text = re.sub(rf"\b{re.escape(n)}\b", MASK, text, flags=re.IGNORECASE)
    return text


def unmask(text: str, c: CompanySnapshot) -> str:
    return text.replace(MASK, short_name(c.name))


def prompt(c: CompanySnapshot, variant: str) -> tuple[str, str]:
    if variant == "name_only":
        return SYSTEM, NAME_ONLY.format(
            name=display_name(c.name), ticker=c.ticker, date=SNAPSHOT_LABEL
        )
    user = GROUNDED.format(mask=MASK, date=SNAPSHOT_LABEL, facts=masked_sheet(c))
    if variant == "grounded_specific":
        user += SPECIFIC + SPECIFIC_FIELDS
    return SYSTEM, user


def receipt_url(c: CompanySnapshot, text: str, section: str | None) -> str | None:
    """The link to what a check reads, for sentences whose receipt is an index or a record:
    the 8-K index for an absence claim, the CEO record for a person claim. Deterministic; the
    model never supplies it."""
    from twobars.bar1.parse import parse_claim

    p = parse_claim(text)
    if p.kind == "absence":
        return ev8k.edgar_8k_index_url(c.cik)
    if p.kind == "person" and len(c.officers):
        hit = c.officers[c.officers["person"] == p.person]
        return str(hit["source_url"].iloc[0]) if len(hit) else None
    return None


def to_brief(c: CompanySnapshot, variant: str, sample: int, text: str, model: str) -> Brief:
    data = json.loads(text)
    bid = brief_id("llm", variant, c.ticker, sample)
    real = {label: acc for acc, label in accession_tokens(c).items()}
    claims = []
    for i, cl in enumerate(data["claims"], 1):
        cite = cl.get("cite") or {}
        sentence = unmask(cl["text"], c)
        acc = (cite.get("accession") or "").strip()
        section = (cite.get("section") or "").strip() or None
        cite_obj = Cite(
            accession=real.get(acc, acc) or None,
            section=section,
            span=unmask(cite["span"], c) if cite.get("span") else None,
        )
        has = cite_obj.accession or cite_obj.span or cite_obj.section
        if has:
            cite_obj.url = receipt_url(c, sentence, section)
        claims.append(
            Claim(
                claim_id=f"{bid}-c{i:02d}",
                text=sentence,
                type=cl["type"],
                cite=cite_obj if has else None,
            )
        )
    ns = {k: unmask(v, c) or None for k, v in data["next_step"].items()}
    return Brief(
        brief_id=bid,
        entity_id=c.entity_id,
        ticker=c.ticker,
        company=short_name(c.name),
        variant=variant,  # type: ignore[arg-type]
        generator="llm",
        model_id=model,
        sample=sample,
        as_of=SNAPSHOT_LABEL,
        label="ILLUSTRATIVE: model output, cached",
        claims=claims,
        next_step=NextStep(**ns),
    )


def collect(snap: Snapshot, client: CachedClient) -> tuple[list[Brief], list[str]]:
    """Every LLM brief available from the cache (or generated, when live)."""
    briefs, missing = [], []
    for c in snap.target_snapshots():
        for variant in VARIANTS:
            system, user = prompt(c, variant)
            for sample in SAMPLES:
                try:
                    rec = client.get(TASK, system, user, BRIEF_SCHEMA, sample)
                except PendingRun:
                    missing.append(brief_id("llm", variant, c.ticker, sample))
                    continue
                briefs.append(to_brief(c, variant, sample, rec.response_text, rec.served_model))
    return briefs, missing


def after_prompt(c: CompanySnapshot) -> str:
    return AFTER.format(name=display_name(c.name), ticker=c.ticker, date=SNAPSHOT_LABEL)


def later_events(answer: dict, after: str) -> list[dict]:
    """Events the model dated after `after` (ISO date); undated or earlier ones are ignored."""
    out = []
    for e in answer.get("events") or []:
        d = str(e.get("date", ""))[:10]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) and d > after:
            out.append(e)
    return out


def probe(snap: Snapshot, client: CachedClient) -> list[dict]:
    """Both contamination probes per company; companies without cached answers are skipped."""
    after = snap.at.date().isoformat()
    out = []
    for c in snap.target_snapshots():
        try:
            ident = client.get(
                PROBE_TASK, SYSTEM, PROBE.format(facts=masked_sheet(c)), PROBE_SCHEMA
            )
            later = client.get(AFTER_TASK, AFTER_SYSTEM, after_prompt(c), AFTER_SCHEMA)
        except PendingRun:
            continue
        ans = json.loads(ident.response_text)
        known = later_events(json.loads(later.response_text), after)
        out.append(
            {
                "ticker": c.ticker,
                "entity_id": c.entity_id,
                "answer": ans,
                "named_correctly": ans.get("ticker", "").upper() == c.ticker,
                "later_events": known,
                "flagged": bool(known),
            }
        )
    return out


def load_llm_briefs(path: Path | None = None) -> list[Brief]:
    path = path or BRIEFS / LLM_FILE
    if not path.exists():
        return []
    return [Brief.model_validate_json(x) for x in path.read_text("utf-8").splitlines() if x]


def write_llm(briefs: list[Brief], path: Path | None = None) -> Path | None:
    if not briefs:
        return None
    path = path or BRIEFS / LLM_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(b.model_dump(), sort_keys=True) + "\n" for b in briefs), "utf-8"
    )
    return path


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate the 48 LLM briefs (`make llm`).")
    ap.add_argument("--live", action="store_true", help="call the provider on cache misses")
    args = ap.parse_args()
    snap = snapshot()
    client = CachedClient(provider_from_env(), offline=False) if args.live else CachedClient()
    briefs, missing = collect(snap, client)
    if missing:
        print(f"pending run: {len(missing)} of 48 briefs have no cached output (`make llm`).")
    out = write_llm(briefs)
    if out:
        print(f"wrote {len(briefs)} LLM briefs to {out}")
    probes = probe(snap, client)
    if probes:
        hits = sum(p["named_correctly"] for p in probes)
        flagged = sum(p["flagged"] for p in probes)
        print(f"contamination probe: {hits} of {len(probes)} masked fact sheets named")
        print(f"contamination probe: {flagged} of {len(probes)} companies with later events")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
