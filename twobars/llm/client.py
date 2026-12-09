"""Provider-agnostic LLM client with a JSONL cache keyed by prompt hash.

Providers:
- AnthropicProvider: the Anthropic Messages API through the official `anthropic` SDK, with
  structured JSON output (`output_config.format`, type json_schema). Credentials as the SDK
  resolves them (ANTHROPIC_API_KEY, or a profile from `ant auth login`). Model from
  TWOBARS_MODEL (default "claude-opus-5-5"); effort from TWOBARS_EFFORT (default "medium",
  always sent explicitly). Server-side refusal fallbacks are off by default because a fallback
  changes the model under evaluation; TWOBARS_FALLBACKS=default turns them on, and the cache
  records the model that actually served each response.
- OpenAICompatProvider: any server that speaks the OpenAI-compatible chat completions
  protocol, over plain HTTP (httpx). Base URL, key, and model from TWOBARS_OPENAI_BASE_URL,
  TWOBARS_OPENAI_API_KEY, and TWOBARS_OPENAI_MODEL (no default model).

Cache: one JSONL file per task under cache/llm/. The key hashes the provider, requested
model, system prompt, user prompt, output schema, and sample index. Each record stores the
requested and served model ids, the UTC run date, and the prompt hash. A cached call never
touches the network. With `offline=True` (the default everywhere except `make llm`), a cache
miss raises PendingRun so callers print "pending run" instead of inventing output.

Nothing in this repository writes to cache/llm except `make llm`, run by a person with a key.
Tests use a FakeProvider (tests/fakes.py) and a temporary cache directory.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx

from twobars.config import LLM_CACHE

DEFAULT_ANTHROPIC_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "medium"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOKENS = 16000
PENDING_COMMAND = "make llm"


class PendingRun(Exception):  # noqa: N818 - a state, not an error in the code
    """No cached output exists and live calls are off."""


class Refusal(Exception):  # noqa: N818
    """The model declined the request (stop_reason "refusal")."""


@dataclass
class Completion:
    text: str
    served_model: str
    stop_reason: str
    usage: dict


class Provider(Protocol):
    name: str
    model: str

    def complete(self, system: str, user: str, schema: dict) -> Completion: ...


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self,
        model: str | None = None,
        effort: str | None = None,
        fallbacks: str | None = None,
        client: Any = None,
    ) -> None:
        self.model = model or os.environ.get("TWOBARS_MODEL", DEFAULT_ANTHROPIC_MODEL)
        self.effort = effort or os.environ.get("TWOBARS_EFFORT") or DEFAULT_EFFORT
        self.fallbacks = fallbacks or os.environ.get("TWOBARS_FALLBACKS") or None
        self._client = client  # an anthropic.Anthropic; built lazily so offline runs never do

    def request(self, system: str, user: str, schema: dict) -> dict:
        """Keyword arguments for messages.create (no network)."""
        kw: dict = {
            "model": self.model,
            "max_tokens": MAX_TOKENS,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": {
                "effort": self.effort,
                "format": {"type": "json_schema", "schema": schema},
            },
        }
        if self.fallbacks:
            kw["betas"] = [FALLBACK_BETA]
            kw["fallbacks"] = self.fallbacks
        return kw

    def client(self) -> Any:
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic()
        return self._client

    def complete(self, system: str, user: str, schema: dict) -> Completion:
        kw = self.request(system, user, schema)
        api = self.client().beta.messages if self.fallbacks else self.client().messages
        resp = api.create(**kw)
        if resp.stop_reason == "refusal":
            details = getattr(resp, "stop_details", None)
            category = getattr(details, "category", None) if details else None
            raise Refusal(f"{resp.model} declined the request (category: {category})")
        text = "".join(b.text for b in resp.content if b.type == "text")
        usage = {
            "input_tokens": resp.usage.input_tokens,
            "output_tokens": resp.usage.output_tokens,
        }
        return Completion(text, resp.model, resp.stop_reason or "", usage)


class OpenAICompatProvider:
    name = "openai_compatible"

    def __init__(
        self,
        model: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        http: httpx.Client | None = None,
    ) -> None:
        self.model = model or os.environ.get("TWOBARS_OPENAI_MODEL", "")
        self.base_url = (base_url or os.environ.get("TWOBARS_OPENAI_BASE_URL", "")).rstrip("/")
        self.api_key = api_key or os.environ.get("TWOBARS_OPENAI_API_KEY", "")
        self.http = http
        if not self.model or not self.base_url:
            raise ValueError("set TWOBARS_OPENAI_BASE_URL and TWOBARS_OPENAI_MODEL")

    def request(self, system: str, user: str, schema: dict) -> dict:
        return {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "output", "schema": schema, "strict": True},
            },
            "max_tokens": MAX_TOKENS,
        }

    def complete(self, system: str, user: str, schema: dict) -> Completion:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        http = self.http or httpx.Client(timeout=600)
        r = http.post(
            f"{self.base_url}/chat/completions",
            json=self.request(system, user, schema),
            headers=headers,
        )
        r.raise_for_status()
        data = r.json()
        choice = data["choices"][0]
        if choice.get("message", {}).get("refusal"):
            raise Refusal(f"{data.get('model', self.model)} declined the request")
        return Completion(
            choice["message"].get("content") or "",
            data.get("model", self.model),
            choice.get("finish_reason") or "",
            data.get("usage") or {},
        )


def provider_from_env() -> Provider:
    if os.environ.get("TWOBARS_PROVIDER", "anthropic") == "openai_compatible":
        return OpenAICompatProvider()
    return AnthropicProvider()


def _hash(obj: object) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode("utf-8")).hexdigest()


def prompt_hash(system: str, user: str) -> str:
    return _hash({"system": system, "user": user})


@dataclass
class Record:
    key: str
    task: str
    provider: str
    model: str
    served_model: str
    sample: int
    run_date: str
    prompt_hash: str
    schema_hash: str
    response_text: str
    stop_reason: str
    usage: dict


class CachedClient:
    def __init__(
        self,
        provider: Provider | None = None,
        cache_dir: Path = LLM_CACHE,
        offline: bool = True,
        provider_name: str | None = None,
        model: str | None = None,
    ) -> None:
        self.provider = provider
        self.cache_dir = cache_dir
        self.offline = offline
        self.provider_name = provider_name or (provider.name if provider else "anthropic")
        self.model = model or (
            provider.model if provider else os.environ.get("TWOBARS_MODEL", DEFAULT_ANTHROPIC_MODEL)
        )
        self._index: dict[str, dict[str, Record]] = {}
        self.calls = 0  # provider calls made by this client (cache misses served live)

    def key(self, system: str, user: str, schema: dict, sample: int) -> str:
        return _hash(
            {
                "provider": self.provider_name,
                "model": self.model,
                "system": system,
                "user": user,
                "schema": schema,
                "sample": sample,
            }
        )

    def _path(self, task: str) -> Path:
        return self.cache_dir / f"{task}.jsonl"

    def _load(self, task: str) -> dict[str, Record]:
        if task not in self._index:
            idx: dict[str, Record] = {}
            p = self._path(task)
            if p.exists():
                for line in p.read_text("utf-8").splitlines():
                    if line.strip():
                        rec = Record(**json.loads(line))
                        idx[rec.key] = rec
            self._index[task] = idx
        return self._index[task]

    def records(self, task: str) -> list[Record]:
        return list(self._load(task).values())

    def get(self, task: str, system: str, user: str, schema: dict, sample: int = 1) -> Record:
        k = self.key(system, user, schema, sample)
        idx = self._load(task)
        if k in idx:
            return idx[k]
        if self.offline or self.provider is None:
            raise PendingRun(f"pending run: no cached output for {task}; run `{PENDING_COMMAND}`")
        # Samples differ only by their index in the key: current models reject sampling
        # parameters, and repeated calls still return different samples.
        c = self.provider.complete(system, user, schema)
        self.calls += 1
        rec = Record(
            key=k,
            task=task,
            provider=self.provider_name,
            model=self.model,
            served_model=c.served_model,
            sample=sample,
            run_date=dt.datetime.now(dt.UTC).strftime("%Y-%m-%d"),
            prompt_hash=prompt_hash(system, user),
            schema_hash=_hash(schema),
            response_text=c.text,
            stop_reason=c.stop_reason,
            usage=c.usage,
        )
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        with self._path(task).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(rec), sort_keys=True) + "\n")
        idx[k] = rec
        return rec
