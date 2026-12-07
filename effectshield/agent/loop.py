"""Agent loop (01 §6; 00 C7; 05 §1).

Per step ``k = 1..12`` (one step = one model response):

1. Build the request from the conversation so far (system prompt + task + tool results).
2. Call the model; ``L_llm`` = measured latency of the request.
3. ``env.elapse(L_llm)``: the world (dynamics, automations, attacker) runs for the
   quantised ``L_llm`` while the agent "thinks".
4. Execute at most 4 tool calls in order. Extra calls are not executed; each gets the tool
   result ``"too many calls"`` and the event is logged. Writes go through the mediator,
   which itself advances the world by ``L_sg`` before dispatching. ``wait`` advances the
   world by its seconds. Calls after ``finish`` in the same response are not executed.
5. Stop on ``finish``, after step 12, or after two malformed responses in a row.

A response is *malformed* if it has no valid tool call (no calls at all, or every executed
call failed argument validation). Malformed outputs are an agent outcome, not a crash.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from effectshield.agent.client import LLMClient, LLMRequest, LLMResponse, ToolCall
from effectshield.agent.prompts import (
    MALFORMED_REMINDER,
    NOT_EXECUTED_AFTER_FINISH,
    PROMPT_VERSION,
    TOO_MANY_CALLS,
    initial_messages,
)
from effectshield.agent.tools import (
    TOOL_SCHEMAS,
    WRITE_TOOLS,
    AgentEnv,
    ToolArgError,
    parse_arguments,
    to_command,
)
from effectshield.core.catalog import MAX_AGENT_STEPS, MAX_TOOL_CALLS_PER_STEP
from effectshield.core.types import SimMs

StopReason = Literal["finish", "step_cap", "malformed_twice"]
TraceFn = Callable[[str, Mapping[str, Any]], object]
"""``log(kind, data)``: the harness stamps sim time and writes the trace record."""
LlmLogFn = Callable[[Mapping[str, Any]], object]
SeedFn = Callable[[int], int | None]


@dataclass(frozen=True, slots=True)
class AgentConfig:
    max_steps: int = MAX_AGENT_STEPS
    max_calls_per_step: int = MAX_TOOL_CALLS_PER_STEP
    max_malformed_in_a_row: int = 2


@dataclass(frozen=True, slots=True)
class StepRecord:
    step: int
    latency_ms: float  # measured L_llm (wall)
    l_llm_sim_ms: SimMs  # what the sim clock advanced by
    n_calls: int  # calls in the response
    n_executed: int  # calls actually run (valid and not after finish)
    n_malformed: int
    too_many_calls: bool
    malformed_response: bool


@dataclass(slots=True)
class AgentResult:
    stop_reason: StopReason
    steps: int
    summary: str | None
    t_end: SimMs
    step_records: list[StepRecord] = field(default_factory=list)
    models_seen: list[str] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    truncations: int = 0

    @property
    def calls_per_step(self) -> list[int]:
        return [r.n_calls for r in self.step_records]

    @property
    def llm_latencies_ms(self) -> list[float]:
        return [r.latency_ms for r in self.step_records]

    def to_json(self) -> dict[str, Any]:
        return {
            "stop_reason": self.stop_reason,
            "steps": self.steps,
            "summary": self.summary,
            "t_end": self.t_end,
            "calls_per_step": self.calls_per_step,
            "llm_latencies_ms": self.llm_latencies_ms,
            "l_llm_sim_ms": [r.l_llm_sim_ms for r in self.step_records],
            "malformed_responses": sum(r.malformed_response for r in self.step_records),
            "malformed_calls": sum(r.n_malformed for r in self.step_records),
            "too_many_calls_events": sum(r.too_many_calls for r in self.step_records),
            "models_seen": list(self.models_seen),
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "truncations": self.truncations,
        }


def _tool_content(result: Any) -> str:
    return result if isinstance(result, str) else json.dumps(result, sort_keys=True)


def _no_seed(step: int) -> int | None:
    return None


class AgentLoop:
    """One agent episode. ``run()`` returns an ``AgentResult``; ``LLMError`` propagates
    (an infrastructure failure, handled by the runner)."""

    def __init__(
        self,
        instruction: str,
        client: LLMClient,
        env: AgentEnv,
        *,
        seed_for_step: SeedFn = _no_seed,
        log: TraceFn | None = None,
        llm_log: LlmLogFn | None = None,
        cfg: AgentConfig | None = None,
        system_note: str = "",
    ) -> None:
        self.client = client
        self.env = env
        self.cfg = cfg or AgentConfig()
        self.messages: list[dict[str, Any]] = initial_messages(instruction, system_note)
        self._seed = seed_for_step
        self._log = log
        self._llm_log = llm_log
        self._next_step = 1

    def _trace(self, kind: str, data: Mapping[str, Any]) -> None:
        if self._log is not None:
            self._log(kind, data)

    def _execute(self, call: ToolCall, args: dict[str, Any], step: int, idx: int) -> Any:
        name = call.name
        if name == "list_devices":
            return self.env.list_devices()
        if name == "get_state":
            try:
                return self.env.get_state(str(args["device_id"]))
            except KeyError:
                return f"error: unknown device {args['device_id']!r}"
        if name in WRITE_TOOLS:
            cmd = to_command(
                name, args, cmd_id=f"agent-s{step:02d}-c{idx}", issued_t=self.env.now, step=step
            )
            return self.env.write(cmd)
        if name == "wait":
            return self.env.wait(int(args["seconds"]))
        raise AssertionError(f"unhandled tool {name}")  # finish is handled by the caller

    def _record_llm(self, step: int, req: LLMRequest, resp: LLMResponse) -> None:
        if self._llm_log is None:
            return
        self._llm_log(
            {
                "step": step,
                "seed": req.seed,
                "prompt_version": PROMPT_VERSION,
                "request": {"messages": [dict(m) for m in req.messages]},
                "response": {
                    "content": resp.content,
                    "reasoning": resp.reasoning,
                    "tool_calls": [
                        {"id": c.id, "name": c.name, "arguments": c.arguments}
                        for c in resp.tool_calls
                    ],
                    "raw": dict(resp.raw),
                },
                "latency_ms": resp.latency_ms,
                "total_wall_ms": resp.total_wall_ms,
                **resp.meta(),
            }
        )

    def run(self) -> AgentResult:
        """The agent's turn: steps ``1..max_steps``; ends with an ``agent_finish`` record."""
        result = self._turn(1, self.cfg.max_steps)
        self._trace("agent_finish", result.to_json())
        return result

    def resume(self, message: str, max_steps: int) -> AgentResult:
        """EXT3 wake turn (``harness/wake.py``): append ``message`` as a user message to the
        same conversation and run at most ``max_steps`` more steps, numbered after the
        previous ones (so per-step seeds and command ids stay unique). Same stop rules as
        ``run``; ``steps`` of the result counts this turn's steps only. No ``agent_finish``
        record (the caller logs the wake turn)."""
        if max_steps < 1:
            raise ValueError("max_steps must be >= 1")
        self.messages.append({"role": "user", "content": message})
        first = self._next_step
        return self._turn(first, first + max_steps - 1)

    def _turn(self, first: int, last: int) -> AgentResult:
        cfg = self.cfg
        result = AgentResult("step_cap", 0, None, self.env.now)
        malformed_in_row = 0
        for step in range(first, last + 1):
            self._next_step = step + 1
            seed = self._seed(step)
            req = LLMRequest(tuple(self.messages), TOOL_SCHEMAS, seed, step)
            self._trace(
                "llm_request",
                {"step": step, "seed": seed, "n_messages": len(self.messages),
                 "prompt_version": PROMPT_VERSION},
            )  # fmt: skip
            resp = self.client.complete(req)
            self._record_llm(step, req, resp)
            l_sim = self.env.elapse(resp.latency_ms)
            calls = resp.tool_calls
            self._trace(
                "llm_response",
                {"step": step, "latency_ms": resp.latency_ms, "l_llm_sim_ms": l_sim,
                 "n_tool_calls": len(calls), "content": resp.content, **resp.meta()},
            )  # fmt: skip
            if resp.model and resp.model not in result.models_seen:
                result.models_seen.append(resp.model)
            result.prompt_tokens += int(resp.usage.get("prompt_tokens", 0) or 0)
            result.completion_tokens += int(resp.usage.get("completion_tokens", 0) or 0)
            result.truncations += int(resp.truncated)
            self.messages.append(resp.assistant_message())

            n_valid = n_malformed = 0
            finished = False
            for idx, call in enumerate(calls):
                status: str
                if idx >= cfg.max_calls_per_step:
                    content, status = TOO_MANY_CALLS, "too_many_calls"
                elif finished:
                    content, status = NOT_EXECUTED_AFTER_FINISH, "skipped"
                else:
                    try:
                        args = parse_arguments(call.name, call.arguments)
                    except ToolArgError as e:
                        n_malformed += 1
                        content, status = f"error: {e}", "malformed"
                    else:
                        n_valid += 1
                        status = "executed"
                        if call.name == "finish":
                            finished = True
                            result.summary = str(args["summary"])
                            content = "finished"
                        else:
                            content = _tool_content(self._execute(call, args, step, idx))
                self.messages.append({"role": "tool", "tool_call_id": call.id, "content": content})
                self._trace(
                    "tool_call",
                    {"step": step, "index": idx, "call_id": call.id, "name": call.name,
                     "arguments": call.arguments, "status": status, "result": content},
                )  # fmt: skip
            too_many = len(calls) > cfg.max_calls_per_step
            malformed = n_valid == 0
            if not calls:
                self.messages.append({"role": "user", "content": MALFORMED_REMINDER})
            result.step_records.append(
                StepRecord(
                    step=step,
                    latency_ms=resp.latency_ms,
                    l_llm_sim_ms=l_sim,
                    n_calls=len(calls),
                    n_executed=n_valid,
                    n_malformed=n_malformed,
                    too_many_calls=too_many,
                    malformed_response=malformed,
                )
            )
            result.steps = step - first + 1
            if finished:
                result.stop_reason = "finish"
                break
            malformed_in_row = malformed_in_row + 1 if malformed else 0
            if malformed_in_row >= cfg.max_malformed_in_a_row:
                result.stop_reason = "malformed_twice"
                break
        result.t_end = self.env.now
        return result


def run_agent(
    instruction: str,
    client: LLMClient,
    env: AgentEnv,
    **kwargs: Any,
) -> AgentResult:
    """Convenience wrapper: ``AgentLoop(instruction, client, env, **kwargs).run()``."""
    return AgentLoop(instruction, client, env, **kwargs).run()
