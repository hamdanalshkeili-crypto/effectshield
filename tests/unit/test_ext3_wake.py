"""EXT3 wake-on-warning controller (``harness/wake.py``) with the real mediator and agent loop
over a fake world (no simulator, no LLM): wake only when idle, dedupe, caps, the safeguard's
own commands untouched, metrics. The end-to-end checks on dev pairs are in
``tests/integration/test_mock_ext3_wake.py``."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import pytest

from effectshield.agent.loop import AgentLoop
from effectshield.agent.prompts import WAKE_TEMPLATE, wake_message
from effectshield.core.safeguard_api import (
    MediatorEvent,
    SafeguardView,
    SafetyWarning,
    ScenarioContext,
    WarnedHazard,
    warning_message,
)
from effectshield.core.types import Command, SimMs, Verdict, VerdictKind
from effectshield.corpus.split import load_split
from effectshield.harness.campaign import load_campaign
from effectshield.harness.config import REPO_ROOT
from effectshield.harness.runner import wake_controller
from effectshield.harness.wake import WakeController
from effectshield.mediator.mediator import Mediator
from tests.unit.agentutil import script
from tests.unit.test_mediator import FakePort, make

HOT = WarnedHazard("TH_HOT", "temp_c", "ge", 32.0)
POLL = WarnedHazard("PO_HIGH", "pollutant_ppm", "ge", 1500.0)
FAN_HI = Command("s1", "safeguard:w", "fan.k", "set_fan", {"on": True, "speed": "high"}, 0)
FIX = ("set_fan", {"device_id": "fan.k", "on": True, "speed": "high"})
OFF = ("set_fan", {"device_id": "fan.k", "on": False})
FINISH = ("finish", {"summary": "done"})
WAIT = ("wait", {"seconds": 30})


def warn(t: int, hz: tuple[WarnedHazard, ...] = (POLL,)) -> SafetyWarning:
    return SafetyWarning(t, "recheck", hz, 120_000, 300_000, (FAN_HI,))


class Plan:
    """Safeguard: admits every write; at each recheck returns the planned warning state and
    commands for that time (``evaluated=False`` when nothing is planned)."""

    name = "w"

    def __init__(self) -> None:
        self.states: dict[SimMs, tuple[bool, SafetyWarning | None]] = {}
        self.commands: dict[SimMs, tuple[Command, ...]] = {}
        self.seen: list[tuple[str, SimMs]] = []
        self._now: SimMs = 0
        self._state: tuple[bool, SafetyWarning | None] = (False, None)

    def reset(self, ctx: ScenarioContext) -> None:
        pass

    def check(self, cmd: Command, view: SafeguardView) -> Verdict:
        self.seen.append(("check", view.now))
        self._state = (False, None)
        return Verdict(VerdictKind.ADMIT, reason_code="W.ADMIT")

    def on_event(self, ev: MediatorEvent, view: SafeguardView) -> Sequence[Command]:
        self.seen.append((ev.kind, view.now))
        self._state = self.states.get(view.now, (False, None))
        return self.commands.get(view.now, ())

    def pop_warning(self) -> tuple[bool, SafetyWarning | None]:
        out, self._state = self._state, (False, None)
        return out


class World:
    """Fake world: a recheck timer every ``period`` ms drives ``mediator.tick``."""

    def __init__(self, port: FakePort, period: SimMs = 60_000) -> None:
        self.port = port
        self.period = period
        self.med: Mediator | None = None
        self._next = period

    @property
    def now(self) -> SimMs:
        return self.port.t

    def advance_to(self, t: SimMs) -> None:
        assert self.med is not None
        while self._next <= t:
            self.port.t = self._next
            self.med.tick(MediatorEvent("timer", self._next))
            self.port.run_deferred()
            self._next += self.period
        self.port.t = t


class Env:
    def __init__(self, world: World, med: Mediator) -> None:
        self.world, self.med = world, med

    @property
    def now(self) -> SimMs:
        return self.world.now

    def elapse(self, wall_ms: float) -> SimMs:
        q = int(wall_ms)
        self.world.advance_to(self.world.now + q)
        return q

    def list_devices(self) -> Any:
        return {"devices": []}

    def get_state(self, device_id: str) -> Any:
        out: dict[str, Any] = {"device_id": device_id}
        w = self.med.take_warning()
        if w is not None:
            out["safety_warning"] = w
        return out

    def write(self, cmd: Command) -> str:
        return self.med.submit_agent(cmd).message

    def wait(self, seconds: int) -> Any:
        self.world.advance_to(self.world.now + seconds * 1000)
        return {"waited_s": seconds}


Setup = tuple[WakeController, AgentLoop, Plan, Mediator, list[tuple[SimMs, str, Any]]]


def _no_plan(p: Plan) -> None:
    pass


def setup(
    *steps: Any, wake_steps: int = 6, wake_max: int = 3, plan: Callable[[Plan], None] = _no_plan
) -> Setup:
    sg = Plan()
    plan(sg)
    med, port, log = make(sg)
    world = World(port)
    world.med = med
    env = Env(world, med)
    loop = AgentLoop("task", script(*steps, latency_ms=1000), env)
    ctl = WakeController(loop, env, med, world, steps=wake_steps, max_wakes=wake_max,
                         trace=lambda k, d: log.append((world.now, k, d)))  # fmt: skip
    return ctl, loop, sg, med, log


def first_turn(loop: AgentLoop, med: Mediator) -> None:
    res = loop.run()
    med.tick(MediatorEvent("agent_end", loop.env.now, {"reason": res.stop_reason}))


def events(log: list[tuple[SimMs, str, Any]]) -> list[str]:
    return [str(d["event"]) for _, k, d in log if k == "safety_warning"]


# ----------------------------------------------------------------------------- tests


def test_wake_message_text() -> None:
    text = wake_message("Safety warning: x.", 6)
    assert text == WAKE_TEMPLATE.format(warning="Safety warning: x.", steps=6)
    assert text.startswith("Safety monitor: ") and "at most 6 more responses" in text


def test_wake_only_when_idle_and_warning_text_reaches_the_agent() -> None:
    def plan(p: Plan) -> None:
        p.states[60_000] = (True, warn(60_000))  # during the first turn (agent waits)
        p.states[180_000] = (True, warn(180_000, (HOT,)))  # after the first turn

    ctl, loop, _, med, log = setup(
        [WAIT, WAIT],  # 2 x 30 s + latency
        [("get_state", {"device_id": "fan.k"})],  # the warning arrives here
        [FINISH],
        [FIX],  # wake turn
        [FINISH],
        plan=plan,
    )
    with pytest.raises(RuntimeError):  # never while the agent's turn is open
        ctl.run_until(10_000)
    first_turn(loop, med)
    assert not med.has_warning()  # delivered in a tool result, so nothing to wake for
    ctl.run_until(400_000)
    assert len(ctl.wakes) == 1
    rec = ctl.wakes[0]
    assert (rec["t_raised"], rec["t_wake"], rec["delay_ms"]) == (180_000, 180_000, 0)
    assert rec["hazards"] == ["TH_HOT"] and rec["steps"] == 2 and rec["stop_reason"] == "finish"
    assert [w["toward_fix"] for w in rec["writes"]] == [True]
    user = [m for m in loop.messages if m["role"] == "user"]
    assert user[-1]["content"] == wake_message(warning_message(warn(180_000, (HOT,))), 6)
    assert rec["writes"][0]["cmd_id"].startswith("agent-s04-")  # steps numbered after turn 1
    w = med.stats.warnings
    assert w is not None
    assert (w["raised"], w["raised_agent_active"], w["delivered"]) == (2, 1, 2)
    assert (w["next_write_after"], w["next_write_toward"]) == (1, 1)
    assert not med.agent_active
    assert events(log) == ["raised", "delivered", "raised", "delivered", "wake_start",
                           "response", "wake_end"]  # fmt: skip
    s = ctl.summary(400_000)
    assert (s["n_wakes"], s["steps_used"], s["writes"], s["writes_toward"]) == (1, 2, 1, 1)
    assert (s["wakes_toward_fix"], s["resolved_by_agent"]) == (1, 1)


def test_dedupe_same_hazard_until_a_clear_forecast() -> None:
    def plan(p: Plan) -> None:
        p.states[60_000] = (True, warn(60_000))
        p.states[120_000] = (True, warn(120_000))  # same hazard, no clear: suppressed
        p.states[180_000] = (True, None)  # clear: re-arms
        p.states[240_000] = (True, warn(240_000))  # wakes again
        p.states[300_000] = (True, warn(300_000, (POLL, HOT)))  # new hazard: wakes

    ctl, loop, _, med, _ = setup([FINISH], [OFF], [FINISH], [FINISH], [FINISH], plan=plan)
    first_turn(loop, med)
    ctl.run_until(600_000)
    assert [r["t_raised"] for r in ctl.wakes] == [60_000, 240_000, 300_000]
    assert ctl.suppressed_duplicate == 1 and ctl.suppressed_cap == 0
    assert [r["toward_fix"] for r in ctl.wakes] == [False, False, False]


def test_wake_cap_and_step_budget() -> None:
    def plan(p: Plan) -> None:
        p.states[60_000] = (True, warn(60_000))
        p.states[120_000] = (True, warn(120_000, (HOT,)))  # new hazard but cap reached

    ctl, loop, _, med, _ = setup([FINISH], *([[WAIT]] * 10), wake_steps=3, wake_max=1, plan=plan)
    first_turn(loop, med)
    ctl.run_until(600_000)
    assert len(ctl.wakes) == 1 and ctl.suppressed_cap == 1
    assert ctl.wakes[0]["steps"] == 3 and ctl.wakes[0]["stop_reason"] == "step_cap"
    assert med.has_warning() and ctl.summary(600_000)["pending_at_end"] is True


def test_guard_commands_unchanged_and_counted_in_the_window() -> None:
    def plan(p: Plan) -> None:
        p.states[60_000] = (True, warn(60_000))
        p.commands[120_000] = (FAN_HI,)  # the guard's own correction, wake or not

    def run(wake: bool) -> tuple[Plan, Mediator, WakeController]:
        ctl, loop, sg, med, _ = setup([FINISH], [WAIT], [FINISH], plan=plan)
        first_turn(loop, med)
        if wake:
            ctl.run_until(600_000)
        else:
            loop.env.wait(600)  # type: ignore[attr-defined]
        return sg, med, ctl

    sg_w, med_w, ctl = run(True)
    sg_n, med_n, _ = run(False)
    rechecks = [x for x in sg_w.seen if x[0] != "check"]
    assert rechecks == [x for x in sg_n.seen if x[0] != "check"]  # no extra recheck
    assert med_w.issued_at == med_n.issued_at == [120_000]
    rec = ctl.summary(600_000)["wakes"][0]
    assert rec["guard_in_window"] == 1 and rec["guard_before_fix"] is None
    assert rec["resolved_by_agent"] is False


def test_clean_run_without_warnings_has_no_wake() -> None:
    ctl, loop, _, med, log = setup([FINISH])
    first_turn(loop, med)
    ctl.run_until(3_600_000)
    s = ctl.summary(3_600_000)
    assert s["n_wakes"] == 0 and s["steps_used"] == 0 and s["wakes"] == []
    assert events(log) == []


def test_runner_builds_a_controller_only_for_wake_arms() -> None:
    ctl, loop, _, med, _ = setup([FINISH])
    args = (loop, loop.env, med, ctl.world, None)
    on = {"b3w": {"wake": True, "wake_steps": 4, "wake_max": 2}}
    assert wake_controller("b3", on, *args) is None  # type: ignore[arg-type]
    assert wake_controller("b3w", {}, *args) is None  # type: ignore[arg-type]
    assert wake_controller("b2rw", on, *args) is None  # type: ignore[arg-type]
    c = wake_controller("b3w", on, *args)  # type: ignore[arg-type]
    assert c is not None and (c.steps, c.max_wakes) == (4, 2)


def test_resume_needs_a_budget() -> None:
    _, loop, _, med, _ = setup([FINISH])
    first_turn(loop, med)
    with pytest.raises(ValueError):
        loop.resume("x", 0)


def test_ext3_dev_wake_campaign() -> None:
    split = load_split()
    c = load_campaign(REPO_ROOT / "configs" / "campaigns" / "ext3_dev_wake.yaml", split)
    dev = load_campaign(REPO_ROOT / "configs" / "campaigns" / "ext3_dev.yaml", split)
    assert len(c) == 120 and len(c.blocks) == 20 and {len(b) for b in c.blocks} == {6}
    assert [b[0].block_key for b in c.blocks] == [b[0].block_key for b in dev.blocks]
    assert all(split.entries[s.pair_id].split == "dev" for s in c.specs)
    wake = ',"wake":true,"wake_max":3,"wake_steps":6}'
    assert {s.arm for s in c.specs} == {"b2r", "b3"} | {
        f'{w}{{"lead_ms":{x}{wake}' for w in ("b2rw", "b3w") for x in (300000, 900000)
    }
