"""The one Bar 1 judge check: does the cited source entail the sentence?

The deterministic checks confirm a number, a date, or a quote. They cannot tell whether a
sentence that cites a real passage overstates it. This judge reads the cited source text (a
filing span, an 8-K item caption, an XBRL fact card) and the sentence, and answers yes or no.
It runs in both orders (source first, sentence first); the verdict is "yes" only if both say
yes. It is validated against 50 hand-labeled claims (labels/claims_50.csv) with Cohen's
kappa and a bootstrap interval, and used only if accepted.

For an inference ("<premise>, so <conclusion>") the judge reads the premise only: the
conclusion goes beyond the source by design and is asked as a question, never checked.

Status: pending run (needs `make llm`) and pending human labels.
"""

from __future__ import annotations

import json

from twobars.bar1.parse import parse_claim
from twobars.bar1.result import ClaimResult
from twobars.llm.client import CachedClient

TASK = "judge_entailment"
JUDGE_ID = "llm-judge"
SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "required": ["entailed", "rationale"],
    "properties": {
        "entailed": {"type": "string", "enum": ["yes", "no"]},
        "rationale": {"type": "string"},
    },
}
SYSTEM = (
    "You check whether a source passage supports a sentence. Answer yes only if a careful "
    "reader of the source alone would accept the sentence as stated, including its numbers, "
    "dates, and degree. Return only JSON that matches the schema, with a one-line rationale."
)


def source_text(r: ClaimResult) -> str:
    return "\n".join(e.text for e in r.evidence)


def judged_text(r: ClaimResult) -> str:
    """What the judge reads: an inference's premise, otherwise the whole sentence."""
    if r.kind.startswith("inference"):
        return parse_claim(r.text, r.type).premise_text or r.text
    return r.text


def prompts(sentence: str, source: str) -> tuple[str, str]:
    a = f"SOURCE\n{source}\n\nSENTENCE\n{sentence}"
    b = f"SENTENCE\n{sentence}\n\nSOURCE\n{source}"
    return a, b


def judge(client: CachedClient, sentence: str, source: str) -> tuple[int, bool, str]:
    a, b = prompts(sentence, source)
    ra = json.loads(client.get(TASK, SYSTEM, a, SCHEMA).response_text)
    rb = json.loads(client.get(TASK, SYSTEM, b, SCHEMA).response_text)
    both = ra["entailed"] == "yes" and rb["entailed"] == "yes"
    return int(both), ra["entailed"] == rb["entailed"], ra["rationale"]
