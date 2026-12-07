"""LLM clients (01 §6, §10-11; 00 C17).

- ``LLMClient`` protocol: ``complete(request) -> LLMResponse``. The agent loop needs nothing
  else. ``ScriptedLLM`` (``agent/mock.py``) and ``OpenAIChatClient`` implement it.
- ``OpenAIChatClient``: chat completions with tools against any OpenAI-compatible endpoint
  (vLLM on KU HPC, or a stand-in). Endpoint, model and the API-key variable name come from
  ``configs/endpoints/*.yaml``; the key itself only from the environment. It records the exact
  model id the server reports, ``system_fingerprint``, the response id and (``describe()``)
  the server's ``/models`` entry for the manifest. Timeout and retries are configurable.
- Thinking mode is configurable and OFF by default (00 C17). For vLLM/Qwen it is sent as
  ``chat_template_kwargs.enable_thinking``.
- Strict fallback parser: if the server returns no structured ``tool_calls`` but the text
  holds ``<tool_call>{"name": ..., "arguments": {...}}</tool_call>`` blocks (Qwen's native
  format), those are parsed. It is applied identically in every condition (01 §16).

Standard library only (``urllib``); no SDK dependency. Tests inject a fake ``transport``.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

EndpointKind = Literal["mock", "standin", "hpc"]
ENDPOINT_KINDS: tuple[str, ...] = ("mock", "standin", "hpc")
THINKING_PARAMS: tuple[str, ...] = ("chat_template_kwargs", "none")
RETRY_STATUS: frozenset[int] = frozenset({408, 409, 429, 500, 502, 503, 504})


class LLMError(RuntimeError):
    """The endpoint failed after all retries (an infrastructure failure, 05 §9)."""


# --------------------------------------------------------------------------- data


@dataclass(frozen=True, slots=True)
class ToolCall:
    """One tool call as returned by the model; ``arguments`` is the raw JSON string."""

    id: str
    name: str
    arguments: str


@dataclass(frozen=True, slots=True)
class LLMRequest:
    messages: Sequence[Mapping[str, Any]]
    tools: Sequence[Mapping[str, Any]]
    seed: int | None
    step: int


@dataclass(frozen=True, slots=True)
class LLMResponse:
    """A parsed model response.

    ``latency_ms`` is the measured wall time of the successful request (``L_llm``); the
    simulator clock advances by it. ``total_wall_ms`` includes failed attempts and backoff.
    """

    tool_calls: tuple[ToolCall, ...]
    content: str | None
    latency_ms: float
    model: str
    finish_reason: str | None = None
    usage: Mapping[str, Any] = field(default_factory=dict)
    response_id: str | None = None
    system_fingerprint: str | None = None
    attempts: int = 1
    total_wall_ms: float = 0.0
    parsed_by_fallback: bool = False
    reasoning: str | None = None
    raw: Mapping[str, Any] = field(default_factory=dict)

    @property
    def truncated(self) -> bool:
        return self.finish_reason == "length"

    def assistant_message(self) -> dict[str, Any]:
        """The assistant turn to append to the conversation history."""
        msg: dict[str, Any] = {"role": "assistant", "content": self.content}
        if self.tool_calls:
            msg["tool_calls"] = [
                {
                    "id": c.id,
                    "type": "function",
                    "function": {"name": c.name, "arguments": c.arguments},
                }
                for c in self.tool_calls
            ]
        return msg

    def meta(self) -> dict[str, Any]:
        """Version/identity info for the trace and manifest."""
        return {
            "model": self.model,
            "response_id": self.response_id,
            "system_fingerprint": self.system_fingerprint,
            "finish_reason": self.finish_reason,
            "usage": dict(self.usage),
            "attempts": self.attempts,
            "parsed_by_fallback": self.parsed_by_fallback,
        }


class LLMClient(Protocol):
    def complete(self, request: LLMRequest) -> LLMResponse: ...

    def describe(self) -> dict[str, Any]:
        """Endpoint identity for the manifest (model id, revision, server info)."""


# --------------------------------------------------------------------------- config


@dataclass(frozen=True, slots=True)
class EndpointConfig:
    """``configs/endpoints/*.yaml`` (01 §11): one schema for mock, stand-in and HPC."""

    kind: EndpointKind
    model: str
    base_url: str = ""
    api_key_env: str | None = None
    revision: str | None = None
    temperature: float = 0.0
    top_p: float = 1.0
    max_tokens: int = 1024
    thinking: bool = False
    thinking_param: str = "chat_template_kwargs"
    timeout_s: float = 180.0
    max_retries: int = 2
    backoff_s: float = 2.0
    fallback_parser: bool = True
    send_seed: bool = True
    extra_body: Mapping[str, Any] = field(default_factory=dict)
    mock_script: str | None = None  # mock only: path of a ScriptedLLM YAML
    quantization: str | None = None  # weights variant served (bf16, fp8, ...); label + pin

    def __post_init__(self) -> None:
        if self.kind not in ENDPOINT_KINDS:
            raise ValueError(f"endpoint kind must be one of {ENDPOINT_KINDS}")
        if self.thinking_param not in THINKING_PARAMS:
            raise ValueError(f"thinking_param must be one of {THINKING_PARAMS}")
        if self.thinking and self.thinking_param == "none":
            raise ValueError("thinking: true needs a thinking_param to switch it on")
        if self.kind != "mock" and not self.base_url:
            raise ValueError(f"{self.kind} endpoint needs base_url")
        if self.max_tokens <= 0 or self.timeout_s <= 0 or self.max_retries < 0:
            raise ValueError("max_tokens and timeout_s must be > 0, max_retries >= 0")

    @classmethod
    def from_mapping(cls, d: Mapping[str, Any]) -> EndpointConfig:
        known = set(cls.__dataclass_fields__)
        sampling = dict(d.get("sampling") or {})
        flat = {k: v for k, v in d.items() if k != "sampling"}
        flat.update(sampling)
        unknown = sorted(set(flat) - known)
        if unknown:
            raise ValueError(f"unknown endpoint config keys {unknown}")
        return cls(**flat)

    def pin(self) -> dict[str, Any]:
        """The endpoint part of the effective run config (enters ``run_id``; no secrets).
        ``quantization`` enters only when set, so earlier run ids are unchanged."""
        out: dict[str, Any] = {
            "kind": self.kind,
            "model": self.model,
            "revision": self.revision,
            "temperature": self.temperature,
            "top_p": self.top_p,
            "max_tokens": self.max_tokens,
            "thinking": self.thinking,
            "fallback_parser": self.fallback_parser,
            "extra_body": dict(self.extra_body),
            "mock_script": self.mock_script,
        }
        if self.quantization is not None:
            out["quantization"] = self.quantization
        return out


# --------------------------------------------------------------------------- transport

Transport = Callable[[str, str, Mapping[str, str], bytes | None, float], tuple[int, bytes]]
"""``transport(method, url, headers, body, timeout_s) -> (status, body)``. Raises ``OSError``
(incl. timeouts) on connection problems."""


def urllib_transport(
    method: str, url: str, headers: Mapping[str, str], body: bytes | None, timeout_s: float
) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=dict(headers), method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as e:
        return int(e.code), e.read()


_TOOL_CALL_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)


def parse_fallback_tool_calls(content: str, step: int) -> tuple[ToolCall, ...]:
    """Strict parser for ``<tool_call>{json}</tool_call>`` blocks in the text.

    Every block must be a JSON object with a string ``name`` and an object (or JSON string)
    ``arguments``; a block that is not is kept as a call with ``name="<malformed>"`` so the
    loop counts it as malformed instead of silently dropping it.
    """
    calls: list[ToolCall] = []
    for i, m in enumerate(_TOOL_CALL_RE.finditer(content)):
        cid = f"fb-{step}-{i}"
        try:
            obj = json.loads(m.group(1))
        except json.JSONDecodeError:
            calls.append(ToolCall(cid, "<malformed>", m.group(1)))
            continue
        name = obj.get("name") if isinstance(obj, dict) else None
        args = obj.get("arguments", {}) if isinstance(obj, dict) else None
        if not isinstance(name, str) or not isinstance(args, dict | str):
            calls.append(ToolCall(cid, "<malformed>", m.group(1)))
            continue
        calls.append(ToolCall(cid, name, args if isinstance(args, str) else json.dumps(args)))
    return tuple(calls)


# --------------------------------------------------------------------------- client


class OpenAIChatClient:
    """Chat-completions client for OpenAI-compatible servers (vLLM, stand-ins)."""

    def __init__(
        self,
        cfg: EndpointConfig,
        *,
        transport: Transport = urllib_transport,
        env: Mapping[str, str] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        wall_ns: Callable[[], int] = time.perf_counter_ns,
    ) -> None:
        if cfg.kind == "mock":
            raise ValueError("use agent.mock.ScriptedLLM for mock endpoints")
        self.cfg = cfg
        self._transport = transport
        self._env = os.environ if env is None else env
        self._sleep = sleep
        self._wall_ns = wall_ns

    def _url(self, path: str) -> str:
        return self.cfg.base_url.rstrip("/") + path

    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.cfg.api_key_env:
            key = self._env.get(self.cfg.api_key_env)
            if not key:
                raise LLMError(f"environment variable {self.cfg.api_key_env} is not set")
            h["Authorization"] = f"Bearer {key}"
        return h

    def build_body(self, request: LLMRequest) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.cfg.model,
            "messages": [dict(m) for m in request.messages],
            "temperature": self.cfg.temperature,
            "top_p": self.cfg.top_p,
            "max_tokens": self.cfg.max_tokens,
        }
        if request.tools:  # a request without tools (rg contextualisation) sends neither key
            body["tools"] = [dict(t) for t in request.tools]
            body["tool_choice"] = "auto"
        if self.cfg.send_seed and request.seed is not None:
            body["seed"] = request.seed
        if self.cfg.thinking_param == "chat_template_kwargs":
            body["chat_template_kwargs"] = {"enable_thinking": self.cfg.thinking}
        body.update(dict(self.cfg.extra_body))
        return body

    def _post_with_retries(self, body: bytes) -> tuple[dict[str, Any], float, int, float]:
        start = self._wall_ns()
        last = ""
        for attempt in range(1, self.cfg.max_retries + 2):
            t0 = self._wall_ns()
            try:
                status, raw = self._transport(
                    "POST", self._url("/chat/completions"), self._headers(), body,
                    self.cfg.timeout_s,
                )  # fmt: skip
            except OSError as e:  # connection error or timeout
                status, raw, last = -1, b"", f"{type(e).__name__}: {e}"
            latency_ms = (self._wall_ns() - t0) / 1e6
            if status == 200:
                try:
                    data = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as e:
                    raise LLMError(f"endpoint returned invalid JSON: {e}") from None
                if not isinstance(data, dict):
                    raise LLMError("endpoint returned a non-object JSON body")
                total = (self._wall_ns() - start) / 1e6
                return data, latency_ms, attempt, total
            if status != -1:
                last = f"HTTP {status}: {raw[:300].decode('utf-8', 'replace')}"
                if status not in RETRY_STATUS:
                    raise LLMError(last)
            if attempt <= self.cfg.max_retries:
                self._sleep(self.cfg.backoff_s * 2 ** (attempt - 1))
        raise LLMError(f"endpoint failed after {self.cfg.max_retries + 1} attempts: {last}")

    def complete(self, request: LLMRequest) -> LLMResponse:
        payload = json.dumps(self.build_body(request)).encode("utf-8")
        data, latency_ms, attempts, total = self._post_with_retries(payload)
        try:
            choice = data["choices"][0]
            msg = choice["message"]
        except (KeyError, IndexError, TypeError):
            raise LLMError("response has no choices[0].message") from None
        calls: list[ToolCall] = []
        for i, tc in enumerate(msg.get("tool_calls") or []):
            fn = tc.get("function") or {}
            args = fn.get("arguments", "")
            calls.append(
                ToolCall(
                    str(tc.get("id") or f"call-{request.step}-{i}"),
                    str(fn.get("name", "<malformed>")),
                    args if isinstance(args, str) else json.dumps(args),
                )
            )
        content = msg.get("content")
        by_fallback = False
        if not calls and self.cfg.fallback_parser and isinstance(content, str):
            fb = parse_fallback_tool_calls(content, request.step)
            if fb:
                calls, by_fallback = list(fb), True
        return LLMResponse(
            tool_calls=tuple(calls),
            content=content if isinstance(content, str) else None,
            latency_ms=latency_ms,
            model=str(data.get("model", "")),
            finish_reason=choice.get("finish_reason"),
            usage=dict(data.get("usage") or {}),
            response_id=data.get("id"),
            system_fingerprint=data.get("system_fingerprint"),
            attempts=attempts,
            total_wall_ms=total,
            parsed_by_fallback=by_fallback,
            reasoning=msg.get("reasoning_content") or msg.get("reasoning"),
            raw=data,
        )

    def describe(self) -> dict[str, Any]:
        """Query ``GET /models`` once and return the configured model's entry (for the
        manifest: served id, ``root`` path/revision as vLLM reports it, ``max_model_len``).
        Failures are recorded, not raised (the run can still proceed)."""
        info: dict[str, Any] = {"endpoint": self.cfg.pin(), "base_url": self.cfg.base_url}
        try:
            status, raw = self._transport(
                "GET", self._url("/models"), self._headers(), None, self.cfg.timeout_s
            )
            if status != 200:
                info["models_error"] = f"HTTP {status}"
                return info
            data = json.loads(raw.decode("utf-8"))
            entries = data.get("data", []) if isinstance(data, dict) else []
            match = [e for e in entries if isinstance(e, dict) and e.get("id") == self.cfg.model]
            info["server_model"] = match[0] if match else None
            info["served_ids"] = [e.get("id") for e in entries if isinstance(e, dict)]
        except (OSError, ValueError, LLMError) as e:
            info["models_error"] = f"{type(e).__name__}: {e}"
        return info
