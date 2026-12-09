"""The LLM client offline: both adapters against mock HTTP transports, and the JSONL cache.

No request leaves the process: the Anthropic SDK and httpx get a MockTransport, and every
cache lives in a temporary directory, never cache/llm.
"""

from __future__ import annotations

import json

import anthropic
import httpx
import httpx2
import pytest

from twobars.llm.client import (
    DEFAULT_EFFORT,
    FALLBACK_BETA,
    AnthropicProvider,
    CachedClient,
    OpenAICompatProvider,
    PendingRun,
    Refusal,
)

from fakes import FakeProvider

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["answer"],
    "properties": {"answer": {"type": "string"}},
}


def _message(text: str, stop_reason: str = "end_turn", **extra: object) -> dict:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "served-model-id",
        "content": [{"type": "text", "text": text}] if text else [],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 11, "output_tokens": 7},
        **extra,
    }


def _anthropic(handler) -> anthropic.Anthropic:
    # The SDK (2.x) runs on httpx2; the OpenAI-compatible adapter uses httpx.
    return anthropic.Anthropic(
        api_key="test-key-not-real",
        base_url="https://api.test.invalid",
        http_client=httpx2.Client(transport=httpx2.MockTransport(handler)),
        max_retries=0,
    )


def test_anthropic_request_shape_and_parse() -> None:
    seen: list[httpx2.Request] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        seen.append(req)
        return httpx2.Response(200, json=_message('{"answer": "ok"}'))

    p = AnthropicProvider(model="model-under-test", effort=None, client=_anthropic(handler))
    c = p.complete("sys", "user text", SCHEMA)
    assert c.text == '{"answer": "ok"}' and c.served_model == "served-model-id"
    assert c.usage == {"input_tokens": 11, "output_tokens": 7}
    body = json.loads(seen[0].content)
    assert seen[0].url.path == "/v1/messages"
    assert body["model"] == "model-under-test"
    assert body["system"] == "sys"
    assert body["messages"] == [{"role": "user", "content": "user text"}]
    assert body["output_config"] == {
        "effort": DEFAULT_EFFORT,
        "format": {"type": "json_schema", "schema": SCHEMA},
    }
    assert "fallbacks" not in body and "anthropic-beta" not in seen[0].headers
    # No sampling parameters are sent; samples differ by cache key only.
    assert not {"temperature", "top_p", "top_k"} & set(body)


def test_anthropic_refusal_raises_with_category() -> None:
    def handler(req: httpx2.Request) -> httpx2.Response:
        details = {"type": "refusal", "category": "general_harms", "explanation": None}
        return httpx2.Response(200, json=_message("", "refusal", stop_details=details))

    p = AnthropicProvider(model="m", client=_anthropic(handler))
    with pytest.raises(Refusal, match="general_harms"):
        p.complete("sys", "user", SCHEMA)


def test_anthropic_fallbacks_are_opt_in_and_use_the_beta() -> None:
    seen: list[httpx2.Request] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        seen.append(req)
        return httpx2.Response(200, json=_message('{"answer": "ok"}'))

    p = AnthropicProvider(model="m", fallbacks="default", client=_anthropic(handler))
    assert p.complete("sys", "user", SCHEMA).text == '{"answer": "ok"}'
    body = json.loads(seen[0].content)
    assert body["fallbacks"] == "default"
    assert FALLBACK_BETA in seen[0].headers["anthropic-beta"]


def test_anthropic_env_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ("TWOBARS_MODEL", "TWOBARS_EFFORT", "TWOBARS_FALLBACKS"):
        monkeypatch.delenv(k, raising=False)
    p = AnthropicProvider()
    assert p.model == "claude-opus-5-5" and p.effort == "medium" and p.fallbacks is None
    monkeypatch.setenv("TWOBARS_MODEL", "other-model")
    monkeypatch.setenv("TWOBARS_EFFORT", "high")
    p = AnthropicProvider()
    assert p.model == "other-model" and p.effort == "high"
    assert p._client is None  # nothing is built until a live call


def test_openai_compatible_request_shape_and_parse() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(
            200,
            json={
                "model": "served-oa",
                "choices": [{"message": {"content": '{"answer": "yes"}'}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 3},
            },
        )

    http = httpx.Client(transport=httpx.MockTransport(handler))
    p = OpenAICompatProvider("oa-model", "https://oa.test.invalid/v1", "k", http=http)
    c = p.complete("sys", "user", SCHEMA)
    assert c.text == '{"answer": "yes"}' and c.served_model == "served-oa"
    assert str(seen[0].url) == "https://oa.test.invalid/v1/chat/completions"
    assert seen[0].headers["authorization"] == "Bearer k"
    body = json.loads(seen[0].content)
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA
    assert [m["role"] for m in body["messages"]] == ["system", "user"]


def test_openai_compatible_refusal_and_config() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"refusal": "no"}}]})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    p = OpenAICompatProvider("oa-model", "https://oa.test.invalid/v1", http=http)
    with pytest.raises(Refusal):
        p.complete("sys", "user", SCHEMA)
    with pytest.raises(ValueError):
        OpenAICompatProvider(model="", base_url="")


def test_cache_offline_miss_is_pending(tmp_path) -> None:
    client = CachedClient(cache_dir=tmp_path)
    with pytest.raises(PendingRun, match="make llm"):
        client.get("task", "sys", "user", SCHEMA)
    assert not any(tmp_path.iterdir())


def test_cache_writes_once_then_serves_offline(tmp_path) -> None:
    fake = FakeProvider(lambda s, u, sch: {"answer": u.upper()})
    live = CachedClient(fake, cache_dir=tmp_path, offline=False)
    r1 = live.get("task", "sys", "hello", SCHEMA, sample=1)
    r2 = live.get("task", "sys", "hello", SCHEMA, sample=1)
    r3 = live.get("task", "sys", "hello", SCHEMA, sample=2)
    assert len(fake.calls) == 2 and live.calls == 2
    assert r1 == r2 and r1.key != r3.key
    assert json.loads(r1.response_text) == {"answer": "HELLO"}
    lines = (tmp_path / "task.jsonl").read_text("utf-8").splitlines()
    assert len(lines) == 2
    rec = json.loads(lines[0])
    assert rec["model"] == fake.model and rec["served_model"] == fake.model
    assert rec["provider"] == "fake" and len(rec["prompt_hash"]) == 64
    assert len(rec["run_date"]) == 10
    # A new offline client reads the same records with no provider at all.
    offline = CachedClient(cache_dir=tmp_path, provider_name="fake", model=fake.model)
    assert offline.get("task", "sys", "hello", SCHEMA, sample=2).response_text == (r3.response_text)


def test_cache_key_depends_on_model_and_schema(tmp_path) -> None:
    a = CachedClient(cache_dir=tmp_path, provider_name="anthropic", model="m1")
    b = CachedClient(cache_dir=tmp_path, provider_name="anthropic", model="m2")
    assert a.key("s", "u", SCHEMA, 1) != b.key("s", "u", SCHEMA, 1)
    assert a.key("s", "u", SCHEMA, 1) != a.key("s", "u", {"type": "object"}, 1)
