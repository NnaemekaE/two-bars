"""The structured brief: claims with receipts, plus one recommended next step.

Generators (deterministic templates today, LLM variants once a run exists) emit this shape.
Checks read only `text` and `cite`: they re-parse the sentence instead of trusting fields a
generator filled in, so a mutated sentence is checked the same way as an original one.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ClaimType = Literal["figure", "date", "person", "event", "inference"]
Variant = Literal["name_only", "grounded", "grounded_specific"]
Generator = Literal["template", "llm"]

VARIANTS: tuple[Variant, ...] = ("name_only", "grounded", "grounded_specific")
VARIANT_TITLES = {
    "name_only": "Name only",
    "grounded": "Grounded",
    "grounded_specific": "Grounded plus specificity",
}
TEMPLATE_LABEL = "ILLUSTRATIVE: deterministic template, not a model"


class Cite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accession: str | None = None
    section: str | None = None
    span: str | None = None
    url: str | None = None


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: str
    text: str
    type: ClaimType
    cite: Cite | None = None


class NextStep(BaseModel):
    """One recommended next step. Fields map to Bar 2 criteria 2 to 6:
    why_now (2), engage (3), owner_role and timeframe (4), stake (5), what_would_change (6).
    """

    model_config = ConfigDict(extra="forbid")

    action: str
    engage: str | None = None
    owner_role: str | None = None
    timeframe: str | None = None
    why_now: str | None = None
    stake: str | None = None
    what_would_change: str | None = None

    def parts(self) -> list[str]:
        fields = (
            self.action,
            self.engage,
            self.owner_role,
            self.timeframe,
            self.why_now,
            self.stake,
            self.what_would_change,
        )
        return [p if p.endswith(".") else p + "." for p in fields if p]

    def text(self) -> str:
        return " ".join(self.parts())


class Brief(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brief_id: str
    entity_id: str
    ticker: str
    company: str
    variant: Variant
    generator: Generator
    model_id: str | None = None
    sample: int = Field(ge=1)
    as_of: str
    label: str
    claims: list[Claim]
    next_step: NextStep

    def text(self) -> str:
        return " ".join([c.text for c in self.claims] + [self.next_step.text()])
