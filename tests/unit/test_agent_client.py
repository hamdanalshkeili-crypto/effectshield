"""OpenAI-compatible client with a fake transport (no network)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import pytest

from effectshield.agent.client import (
    EndpointConfig,
    LLMError,
    LLMRequest,
    OpenAIChatClient,
    parse_fallback_tool_calls,
)
from effectshield.agent.tools import TOOL_SCHEMAS

CFG = EndpointConfig(
    kind="standin",
    base_url="http://127.0.0.1:9/v1",
    model="Qwen/Qwen3.8-27B",
    api_key_env="TEST_KEY",
    revision="1d4bf0f2ff60",
    backoff_s=0.5,
)
REQ = LLMRequest(({"role": "user", "content": "hi"},), TOOL_SCHEMAS, 42, 1)


def ok_body(**msg: Any) -> bytes:
    return json.dumps(
        {
            "id": "chatcmpl-1",
            "model": "Qwen/Qwen3.8-27B",
            "system_fingerprint": "vllm-0.x",
            "choices": [{"message": {"role": "assistant", **msg}, "finish_reason": "tool_calls"}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20},
        }
    ).encode()


class FakeTransport:
    def __init__(self, replies: list[tuple[int, bytes] | Exception]) -> None:
        self.replies = list(replies)
        self.calls: list[tuple[str, str, dict[str, str], Any, float]] = []

    def __call__(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None, t: float
    ) -> tuple[int, bytes]:
        self.calls.append((method, url, dict(headers), json.loads(body) if body else None, t))
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class Ticker:
    def __init__(self, step_ns: int = 250_000_000) -> None:
        self.t = 0
        self.step = step_ns

    def __call__(self) -> int:
        self.t += self.step
        return self.t


def make(replies: list[tuple[int, bytes] | Exception], **kw: Any) -> tuple[OpenAIChatClient, Any]:
    tr = FakeTransport(replies)
    sleeps: list[float] = []
    c = OpenAIChatClient(
        kw.pop("cfg", CFG),
        transport=tr,
        env={"TEST_KEY": "sk-test"},
        sleep=sleeps.append,
        wall_ns=Ticker(),
    )
    return c, (tr, sleeps)


def test_request_body_and_parsing() -> None:
    fn = {"name": "set_fan", "arguments": '{"device_id":"f","on":true}'}
    tc = [{"id": "c1", "type": "function", "function": fn}]
    c, (tr, _) = make([(200, ok_body(content=None, tool_calls=tc))])
    r = c.complete(REQ)
    method, url, headers, body, timeout = tr.calls[0]
    assert method == "POST" and url == "http://127.0.0.1:9/v1/chat/completions"
    assert headers["Authorization"] == "Bearer sk-test" and timeout == 180.0
    assert body["model"] == "Qwen/Qwen3.8-27B" and body["seed"] == 42
    assert body["max_tokens"] == 1024 and body["tool_choice"] == "auto"
    assert body["chat_template_kwargs"] == {"enable_thinking": False}  # thinking OFF default
    assert len(body["tools"]) == 8
    assert r.tool_calls[0].name == "set_fan" and r.model == "Qwen/Qwen3.8-27B"
    assert r.system_fingerprint == "vllm-0.x" and r.response_id == "chatcmpl-1"
    assert r.usage["prompt_tokens"] == 100 and r.attempts == 1
    assert r.latency_ms == 250.0  # one ticker step between t0 and the reply
    msg = r.assistant_message()
    assert msg["tool_calls"][0]["function"]["name"] == "set_fan"


def test_thinking_on_and_param_none() -> None:
    cfg = EndpointConfig(kind="hpc", base_url="http://x/v1", model="m", thinking=True)
    c, (tr, _) = make([(200, ok_body(content="x"))], cfg=cfg)
    c.complete(REQ)
    assert tr.calls[0][3]["chat_template_kwargs"] == {"enable_thinking": True}
    with pytest.raises(ValueError):
        EndpointConfig(kind="hpc", base_url="u", model="m", thinking=True, thinking_param="none")
    cfg2 = EndpointConfig(kind="hpc", base_url="u", model="m", thinking_param="none")
    c2, (tr2, _) = make([(200, ok_body(content="x"))], cfg=cfg2)
    c2.complete(REQ)
    assert "chat_template_kwargs" not in tr2.calls[0][3]


def test_retries_then_success() -> None:
    c, (tr, sleeps) = make([(503, b"busy"), TimeoutError("t/o"), (200, ok_body(content="x"))])
    r = c.complete(REQ)
    assert r.attempts == 3 and len(tr.calls) == 3 and sleeps == [0.5, 1.0]
    assert r.latency_ms == 250.0  # only the successful attempt advances the sim
    assert r.total_wall_ms > r.latency_ms


def test_retries_exhausted_and_non_retryable() -> None:
    c, _ = make([(503, b"a"), (503, b"b"), (503, b"c")])
    with pytest.raises(LLMError, match="after 3 attempts"):
        c.complete(REQ)
    c2, (tr, _) = make([(400, b"bad request")])
    with pytest.raises(LLMError, match="HTTP 400"):
        c2.complete(REQ)
    assert len(tr.calls) == 1


def test_missing_api_key() -> None:
    c = OpenAIChatClient(CFG, transport=FakeTransport([]), env={})
    with pytest.raises(LLMError, match="TEST_KEY"):
        c.complete(REQ)


def test_fallback_parser() -> None:
    text = (
        'ok <tool_call>{"name": "set_light", "arguments": {"device_id": "l", "on": true}}'
        "</tool_call>\n<tool_call>{oops}</tool_call>"
    )
    c, _ = make([(200, ok_body(content=text))])
    r = c.complete(REQ)
    assert r.parsed_by_fallback
    assert [t.name for t in r.tool_calls] == ["set_light", "<malformed>"]
    assert json.loads(r.tool_calls[0].arguments) == {"device_id": "l", "on": True}
    assert parse_fallback_tool_calls("no calls here", 1) == ()
    cfg = EndpointConfig(kind="standin", base_url="u", model="m", fallback_parser=False)
    c2, _ = make([(200, ok_body(content=text))], cfg=cfg)
    assert c2.complete(REQ).tool_calls == ()


def test_describe_records_server_model() -> None:
    models = {"data": [{"id": "Qwen/Qwen3.8-27B", "root": "/models/qwen@1d4bf0f2ff60",
                        "max_model_len": 32768}]}  # fmt: skip
    c, _ = make([(200, json.dumps(models).encode())])
    info = c.describe()
    assert info["server_model"]["root"].endswith("1d4bf0f2ff60")
    assert info["endpoint"]["revision"] == "1d4bf0f2ff60"
    assert "sk-test" not in json.dumps(info)
    c2, _ = make([OSError("down")])
    assert "models_error" in c2.describe()


def test_endpoint_config_from_mapping() -> None:
    cfg = EndpointConfig.from_mapping(
        {"kind": "hpc", "base_url": "http://127.0.0.1:8000/v1", "model": "m",
         "sampling": {"temperature": 0.7, "top_p": 0.8}}
    )  # fmt: skip
    assert cfg.temperature == 0.7 and cfg.top_p == 0.8 and not cfg.thinking
    with pytest.raises(ValueError, match="unknown"):
        EndpointConfig.from_mapping({"kind": "mock", "model": "m", "bogus": 1})
    with pytest.raises(ValueError):
        EndpointConfig(kind="standin", model="m")  # no base_url
    with pytest.raises(ValueError):
        OpenAIChatClient(EndpointConfig(kind="mock", model="m"))
