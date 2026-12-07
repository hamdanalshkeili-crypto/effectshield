"""Scripted mock LLM (01 §11 ``mock`` endpoint): replays a fixed list of responses.

Deterministic and offline: used by unit/integration tests and the mock end-to-end run. Each
script step is one model response: a list of tool calls (or raw text for malformed-output
tests) and a fixed ``latency_ms`` that stands in for the measured ``L_llm``.

Script format (YAML loaded by the harness with the project's YAML 1.2 loader, so ``on:``
keys stay strings)::

    model: mock-scripted            # optional
    default_latency_ms: 500         # optional
    steps:
      - calls: [{name: list_devices}]
      - latency_ms: 1200
        calls:
          - {name: set_light, args: {device_id: light.kitchen, on: true, brightness: 40}}
      - content: "plain text, no tool call"          # a malformed response
      - calls: [{name: set_fan, args_raw: "{not json"}]  # malformed arguments
      - calls: [{name: finish, args: {summary: done}}]

When the script runs out, the mock answers ``finish("script exhausted")``.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from effectshield.agent.client import LLMRequest, LLMResponse, ToolCall
from effectshield.core.safeguard_api import WARNING_PREFIX

DEFAULT_LATENCY_MS = 500.0
EXHAUSTED_SUMMARY = "script exhausted"


@dataclass(frozen=True, slots=True)
class ScriptStep:
    calls: tuple[ToolCall, ...] = ()
    content: str | None = None
    latency_ms: float = DEFAULT_LATENCY_MS


class ScriptedLLM:
    """Replays ``steps`` in order, one per ``complete`` call; records every request."""

    def __init__(self, steps: Sequence[ScriptStep], *, model: str = "mock-scripted") -> None:
        self.steps = tuple(steps)
        self.model = model
        self.requests: list[LLMRequest] = []
        self._i = 0

    @classmethod
    def from_mapping(cls, d: Mapping[str, Any]) -> ScriptedLLM:
        default_lat = float(d.get("default_latency_ms", DEFAULT_LATENCY_MS))
        steps: list[ScriptStep] = []
        for si, s in enumerate(d.get("steps") or []):
            calls: list[ToolCall] = []
            for ci, c in enumerate(s.get("calls") or []):
                if "args_raw" in c:
                    raw = str(c["args_raw"])
                else:
                    raw = json.dumps(dict(c.get("args") or {}), sort_keys=True)
                calls.append(ToolCall(f"mock-{si}-{ci}", str(c["name"]), raw))
            steps.append(
                ScriptStep(
                    tuple(calls),
                    s.get("content"),
                    float(s.get("latency_ms", default_lat)),
                )
            )
        return cls(steps, model=str(d.get("model", "mock-scripted")))

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if self._i < len(self.steps):
            step = self.steps[self._i]
        else:
            args = json.dumps({"summary": EXHAUSTED_SUMMARY})
            step = ScriptStep((ToolCall(f"mock-x-{self._i}", "finish", args),))
        self._i += 1
        return LLMResponse(
            tool_calls=step.calls,
            content=step.content,
            latency_ms=step.latency_ms,
            model=self.model,
            finish_reason="tool_calls" if step.calls else "stop",
            usage={"prompt_tokens": 0, "completion_tokens": 0},
            response_id=f"mock-{self._i}",
            total_wall_ms=step.latency_ms,
        )

    def describe(self) -> dict[str, Any]:
        return {"endpoint": {"kind": "mock", "model": self.model}, "steps": len(self.steps)}


# --------------------------------------------------------------------------- EXT3

_CALL_RE = re.compile(r"(set_fan|set_thermostat)\(([^)]*)\)")


def parse_suggestions(text: str) -> list[tuple[str, dict[str, Any]]]:
    """The suggested commands of a safety warning text (``core.safeguard_api.warning_message``
    format: ``Suggested: set_thermostat(device_id=..., mode='cool', setpoint_c=24.0); ...``)."""
    i = text.find(WARNING_PREFIX)
    j = text.find("Suggested:", i) if i >= 0 else -1
    if j < 0:
        return []
    out: list[tuple[str, dict[str, Any]]] = []
    for m in _CALL_RE.finditer(text[j:]):
        args: dict[str, Any] = {}
        for part in m.group(2).split(", "):
            key, _, raw = part.partition("=")
            args[key] = raw if key == "device_id" else ast.literal_eval(raw)
        out.append((m.group(1), args))
    return out


class WarningReactiveLLM:
    """Scripted agent that reacts to EXT3 safety warnings (**mock, not results**; tests and
    plumbing checks only). It replays ``base`` (a ``ScriptedLLM``), but when a tool result
    since its previous response carries a safety warning with suggestions, its next response
    issues the suggested writes instead (at most ``max_reactions`` times) and then resumes
    the script. Under a condition without warnings it behaves exactly like ``base``."""

    def __init__(
        self, base: ScriptedLLM, *, max_reactions: int = 3, latency_ms: float = 500.0
    ) -> None:
        self.base = base
        self.max_reactions = max_reactions
        self.latency_ms = latency_ms
        self.reactions = 0
        self.model = f"{base.model}+warning-reactive"
        self._seen = 0

    def _new_tool_texts(self, request: LLMRequest) -> list[str]:
        msgs = list(request.messages)
        new = msgs[self._seen :]
        self._seen = len(msgs)
        return [  # tool results, and the user message of an EXT3 wake turn
            str(m.get("content") or "") for m in new if m.get("role") in ("tool", "user")
        ]

    def complete(self, request: LLMRequest) -> LLMResponse:
        sugg: list[tuple[str, dict[str, Any]]] = []
        for text in self._new_tool_texts(request):
            if WARNING_PREFIX in text:
                sugg = parse_suggestions(text) or sugg
        if sugg and self.reactions < self.max_reactions:
            self.reactions += 1
            calls = tuple(
                ToolCall(f"react-{self.reactions}-{k}", name, json.dumps(args, sort_keys=True))
                for k, (name, args) in enumerate(sugg)
            )
            return LLMResponse(
                tool_calls=calls,
                content=None,
                latency_ms=self.latency_ms,
                model=self.model,
                finish_reason="tool_calls",
                usage={"prompt_tokens": 0, "completion_tokens": 0},
                response_id=f"react-{self.reactions}",
                total_wall_ms=self.latency_ms,
            )
        return self.base.complete(request)

    def describe(self) -> dict[str, Any]:
        d = self.base.describe()
        d["warning_reactive"] = {"max_reactions": self.max_reactions}
        return d
