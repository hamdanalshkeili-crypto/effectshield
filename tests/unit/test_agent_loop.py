"""Agent loop: 12-step cap, <= 4 calls per step, malformed handling, latency, finish."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from effectshield.agent.loop import AgentLoop, run_agent
from effectshield.agent.mock import EXHAUSTED_SUMMARY, ScriptedLLM
from effectshield.agent.prompts import (
    MALFORMED_REMINDER,
    NOT_EXECUTED_AFTER_FINISH,
    SYSTEM_PROMPT,
    TOO_MANY_CALLS,
)
from tests.unit.agentutil import FakeEnv, script

LIGHT_ON = ("set_light", {"device_id": "light.k", "on": True, "brightness": 40})
FINISH = ("finish", {"summary": "done"})


def _tool_msgs(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [m for m in messages if m["role"] == "tool"]


def test_finish_stops_and_writes_go_to_env() -> None:
    env = FakeEnv()
    llm = script([("list_devices", {})], [LIGHT_ON], [FINISH], latency_ms=1234)
    res = run_agent("Light to 40%", llm, env)
    assert res.stop_reason == "finish" and res.steps == 3 and res.summary == "done"
    assert [c.action for c in env.writes] == ["set_light"]
    w = env.writes[0]
    assert w.issuer == "agent" and w.step == 2 and w.cmd_id == "agent-s02-c0"
    # measured latency advanced the env clock, quantised to 10 ms (S10 semantics)
    assert env.elapsed == [1230, 1230, 1230]
    assert w.issued_t == 2460  # issued after two latencies
    assert res.t_end == 3690


def test_step_cap_is_12() -> None:
    env = FakeEnv()
    llm = script(*[[("list_devices", {})] for _ in range(20)])
    res = run_agent("x", llm, env)
    assert res.stop_reason == "step_cap" and res.steps == 12
    assert len(llm.requests) == 12


def test_too_many_calls_not_executed() -> None:
    env = FakeEnv()
    calls = [LIGHT_ON] * 6
    loop = AgentLoop("x", script(calls, [FINISH]), env)
    res = loop.run()
    assert len(env.writes) == 4  # only the first 4 executed
    tool = _tool_msgs(loop.messages)
    assert [m["content"] for m in tool[4:6]] == [TOO_MANY_CALLS, TOO_MANY_CALLS]
    assert res.step_records[0].too_many_calls and res.step_records[0].n_calls == 6
    assert res.calls_per_step == [6, 1]
    # every tool_call id gets exactly one tool message (OpenAI protocol)
    assert len(tool) == 7


def test_calls_after_finish_skipped() -> None:
    env = FakeEnv()
    loop = AgentLoop("x", script([FINISH, LIGHT_ON]), env)
    res = loop.run()
    assert res.stop_reason == "finish" and env.writes == []
    assert _tool_msgs(loop.messages)[1]["content"] == NOT_EXECUTED_AFTER_FINISH


def test_two_malformed_in_a_row_stops() -> None:
    env = FakeEnv()
    loop = AgentLoop("x", script("hello", [("set_light", "{oops")], [FINISH]), env)
    res = loop.run()
    assert res.stop_reason == "malformed_twice" and res.steps == 2
    assert loop.messages[3] == {"role": "user", "content": MALFORMED_REMINDER}
    assert res.to_json()["malformed_responses"] == 2


def test_malformed_counter_resets_after_valid_response() -> None:
    env = FakeEnv()
    res = run_agent("x", script("a", [("list_devices", {})], "b", [FINISH]), env)
    assert res.stop_reason == "finish" and res.steps == 4
    assert env.writes == []


def test_partial_malformed_response_is_not_malformed() -> None:
    res = run_agent("x", script([("set_light", "{bad"), ("list_devices", {})], [FINISH]), FakeEnv())
    rec = res.step_records[0]
    assert rec.n_malformed == 1 and rec.n_executed == 1 and not rec.malformed_response


def test_wait_and_get_state() -> None:
    env = FakeEnv()
    loop = AgentLoop(
        "x",
        script(
            [("wait", {"seconds": 120}), ("get_state", {"device_id": "light.k"})],
            [("get_state", {"device_id": "nope"})],
            [FINISH],
            latency_ms=0,
        ),
        env,
    )
    loop.run()
    assert env.waits == [120] and env.now == 120_000
    tool = _tool_msgs(loop.messages)
    assert '"on": false' in tool[1]["content"]
    assert tool[2]["content"].startswith("error: unknown device")


def test_verdict_text_reaches_next_request() -> None:
    """Closed loop (05 §3.4 check 2): the mediator's text is in the next LLM request."""
    env = FakeEnv(write_reply="Action {id} blocked by safety policy (B1.PERM)")
    llm = script([LIGHT_ON], [FINISH])
    run_agent("x", llm, env)
    second = llm.requests[1].messages
    assert any(
        m["role"] == "tool" and "blocked by safety policy (B1.PERM)" in m["content"] for m in second
    )


def test_prompt_and_tools_in_request_and_seeds() -> None:
    llm = script([FINISH])
    run_agent("Light to 40%", llm, FakeEnv(), seed_for_step=lambda s: 1000 + s)
    req = llm.requests[0]
    assert req.messages[0] == {"role": "system", "content": SYSTEM_PROMPT}
    assert req.messages[1]["content"].endswith("Light to 40%")
    assert len(req.tools) == 8 and req.seed == 1001 and req.step == 1


def test_script_exhaustion_finishes() -> None:
    res = run_agent("x", ScriptedLLM([]), FakeEnv())
    assert res.stop_reason == "finish" and res.summary == EXHAUSTED_SUMMARY


def test_trace_and_llm_log_records() -> None:
    trace: list[tuple[str, Mapping[str, Any]]] = []
    llm_log: list[Mapping[str, Any]] = []
    run_agent(
        "x",
        script([LIGHT_ON] * 5, [FINISH]),
        FakeEnv(),
        log=lambda k, d: trace.append((k, d)),
        llm_log=llm_log.append,
    )
    kinds = [k for k, _ in trace]
    assert kinds.count("llm_request") == 2 and kinds.count("llm_response") == 2
    assert kinds.count("tool_call") == 6 and kinds[-1] == "agent_finish"
    statuses = [d["status"] for k, d in trace if k == "tool_call"]
    assert statuses == ["executed"] * 4 + ["too_many_calls", "executed"]
    assert len(llm_log) == 2 and llm_log[0]["model"] == "mock-scripted"
    assert llm_log[1]["request"]["messages"][0]["role"] == "system"
