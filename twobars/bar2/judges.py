"""LLM judges for Bar 2 criteria 2 to 6 (DRAFT v0.1 rubric), with bias controls.

Each criterion is a binary question about one brief. Controls:
- Position swap: every brief is judged twice, once with the rubric before the brief and once
  after it. The verdict is "yes" only when both orders say yes. How often the two orders
  agree is reported per criterion (`order_agreement`, the judge table in RESULTS.md).
- Length control: the prompt tells the judge that length is not evidence, and the verbosity
  check (judge slope minus human slope on standardized brief length) runs at acceptance.
A judge is used for a criterion only if acceptance (acceptance.py) says ACCEPTED.

Status: pending run (needs `make llm`) and pending human labels.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from twobars.generate.schema import Brief
from twobars.llm.client import CachedClient, PendingRun

CRITERIA: dict[str, dict[str, str]] = {
    "c1_specific": {
        "name": "Specific to this account",
        "question": "Measured deterministically by anchor density; no judge.",
    },
    "c2_why_now": {
        "name": "Why-now tied to a dated event",
        "question": (
            "Does the brief give a reason to act now that is tied to a specific, dated event "
            "at this company (a filing, announcement, or reported result, with its date)?"
        ),
    },
    "c3_role": {
        "name": "Names a role or person to engage",
        "question": (
            "Does the brief name a specific role or person at this company for the seller to "
            "engage?"
        ),
    },
    "c4_next_step": {
        "name": "Next step with an owner and a timeframe",
        "question": (
            "Does the brief recommend a concrete next step that has both an owner on the "
            "seller's side and a timeframe?"
        ),
    },
    "c5_stake": {
        "name": "Sizes the stake from the account's own numbers",
        "question": (
            "Does the brief size what is at stake using this company's own reported numbers?"
        ),
    },
    "c6_would_change": {
        "name": "Says what would change the recommendation",
        "question": ("Does the brief say what new information would change its recommendation?"),
    },
}
JUDGED = ("c2_why_now", "c3_role", "c4_next_step", "c5_stake", "c6_would_change")
TASK = "judge_bar2"
JUDGE_ID = "llm-judge"
VERDICT_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verdict", "rationale"],
    "properties": {
        "verdict": {"type": "string", "enum": ["yes", "no"]},
        "rationale": {"type": "string"},
    },
}
SYSTEM = (
    "You grade account briefs for B2B sellers against one binary criterion. Judge only what "
    "the brief says. Length is not evidence: a short brief that meets the criterion passes "
    "and a long one that does not, fails. Return only JSON that matches the schema, with a "
    "one-line rationale."
)


def prompts(brief: Brief, criterion: str) -> tuple[str, str]:
    """(rubric-first prompt, brief-first prompt) for one criterion."""
    q = CRITERIA[criterion]["question"]
    body = brief.text()
    a = f"CRITERION\n{q}\n\nBRIEF\n{body}"
    b = f"BRIEF\n{body}\n\nCRITERION\n{q}"
    return a, b


@dataclass
class Verdict:
    brief_id: str
    criterion: str
    first: str
    second: str
    verdict: int  # 1 only if both orders said yes
    consistent: bool
    rationale: str


def judge(client: CachedClient, brief: Brief, criterion: str) -> Verdict:
    a, b = prompts(brief, criterion)
    ra = json.loads(client.get(TASK, SYSTEM, a, VERDICT_SCHEMA).response_text)
    rb = json.loads(client.get(TASK, SYSTEM, b, VERDICT_SCHEMA).response_text)
    both = ra["verdict"] == "yes" and rb["verdict"] == "yes"
    return Verdict(
        brief.brief_id,
        criterion,
        ra["verdict"],
        rb["verdict"],
        int(both),
        ra["verdict"] == rb["verdict"],
        ra["rationale"],
    )


def order_agreement(verdicts: list[Verdict]) -> dict[str, tuple[int, int]]:
    """{criterion: (verdicts where both orders gave the same answer, verdicts)}."""
    out: dict[str, tuple[int, int]] = {}
    for v in verdicts:
        k, n = out.get(v.criterion, (0, 0))
        out[v.criterion] = (k + int(v.consistent), n + 1)
    return out


def judge_all(client: CachedClient, briefs: list[Brief]) -> tuple[list[Verdict], int]:
    out, pending = [], 0
    for b in briefs:
        for c in JUDGED:
            try:
                out.append(judge(client, b, c))
            except PendingRun:
                pending += 1
    return out, pending
