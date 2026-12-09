"""A deterministic FakeProvider, used only in tests. It never stands in for a model's output
anywhere outside tests, and it never writes to cache/llm (tests pass a temporary cache_dir).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable

from twobars.llm.client import Completion

FAKE_MODEL = "fake-model-for-tests"


def _schema_example(schema: dict, seed: str) -> object:
    t = schema.get("type")
    if "enum" in schema:
        vals = schema["enum"]
        return vals[int(hashlib.sha256(seed.encode()).hexdigest(), 16) % len(vals)]
    if t == "object":
        return {
            k: _schema_example(v, f"{seed}.{k}") for k, v in schema.get("properties", {}).items()
        }
    if t == "array":
        return [_schema_example(schema["items"], f"{seed}[0]")]
    if t == "string":
        return f"fake {seed.rsplit('.', 1)[-1]}"
    return None


class FakeProvider:
    """Returns schema-shaped JSON. `respond(system, user, schema)` overrides the default."""

    name = "fake"

    def __init__(self, respond: Callable[[str, str, dict], object] | None = None) -> None:
        self.model = FAKE_MODEL
        self.respond = respond
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str, schema: dict) -> Completion:
        self.calls.append((system, user))
        if self.respond is not None:
            out = self.respond(system, user, schema)
        else:
            out = _schema_example(schema, hashlib.sha256(user.encode()).hexdigest()[:8])
        return Completion(json.dumps(out), FAKE_MODEL, "end_turn", {"input_tokens": 0})
