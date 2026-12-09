"""Test doubles, used only in tests.

- FakeProvider: deterministic JSON in place of a model. It never stands in for a model's output
  anywhere outside tests, and it never writes to cache/llm (tests pass a temporary cache_dir).
- SecReplay: an httpx transport that serves recorded SYNTHETIC responses for www.sec.gov
  filing documents and applies the SEC's User-Agent rule, so the documented snapshot path runs
  end to end with no network.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

import httpx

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


class SecReplay(httpx.BaseTransport):
    """Recorded responses for www.sec.gov filing documents (tests/fixtures/sec_replay_SYNTHETIC).

    Like www.sec.gov, it answers 403 "Undeclared Automated Tool" to a User-Agent without a
    contact (no "@"), and 404 to a URL it has no recording for.
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        self.index = json.loads((root / "index.json").read_text("utf-8"))["responses"]
        self.requests: list[tuple[str, str]] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        url, ua = str(request.url), request.headers.get("User-Agent", "")
        self.requests.append((url, ua))
        if "@" not in ua:
            body = b"<html><body>Your Request Originates from an Undeclared Automated Tool</body>"
            return httpx.Response(403, content=body)
        name = self.index.get(url)
        if name is None:
            return httpx.Response(404, content=b"not recorded")
        body = (self.root / name).read_bytes()
        return httpx.Response(200, content=body, headers={"Content-Type": "text/html"})
