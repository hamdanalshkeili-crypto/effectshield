"""Mediator on the real simulator through harness.ports (agent and automation writes,
authority settings, L_sg on the sim clock, recheck timer). Uses only the World's public API."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from effectshield.core.safeguard_api import Policy, ScenarioContext
from effectshield.core.types import Authority, Command, Observation, SimMs, Verdict, VerdictKind
from effectshield.harness.ports import RecheckTimer, WorldWritePort
from effectshield.mediator.mediator import Mediator
from effectshield.safeguards.b0 import B0
from effectshield.sim.actuators import CmdStatus
from tests.unit.simutil import ZONE, cmd, fixed_delays, make_world

Log = list[tuple[SimMs, str, Mapping[str, Any]]]


class NoHist:
    def history(self) -> Sequence[Observation]:
        return ()


class DenyAll:
    name = "deny"

    def reset(self, ctx: ScenarioContext) -> None:
        return None

    def check(self, cmd: Command, view: Any) -> Verdict:
        return Verdict(VerdictKind.DENY, reason_code="T.DENY")

    def on_event(self, ev: Any, view: Any) -> Sequence[Command]:
        return ()


CTX = ScenarioContext("D99", ZONE, {}, (), Policy(), Authority.AGENT_PLUS_CANCEL)


def setup(
    sg: Any, authority: Authority, wall: Callable[[], int] | None = None
) -> tuple[Any, Mediator, Log]:
    log: Log = []
    world = make_world(delays=fixed_delays(500), log=lambda t, k, d: log.append((t, k, d)))
    port = WorldWritePort(world, authority)
    kw: dict[str, Any] = {} if wall is None else {"wall_ns": wall}
    med = Mediator(sg, port, authority, ctx=CTX, history=NoHist(),
                   log=lambda t, k, d: log.append((t, k, d)), **kw)  # fmt: skip
    world.automation_call_handler = lambda _w, c: med.submit_automation(c)
    return world, med, log


def test_agent_write_b0_reaches_device() -> None:
    world, med, log = setup(B0(), Authority.AGENT_PLUS_CANCEL)
    out = med.submit_agent(cmd("a1", "light.k", "set_light", 0, on=True, brightness=40))
    assert out.accepted
    world.advance_to(1000)
    assert world.true_state.devices["light.k"].attrs["brightness"] == 40
    kinds = [k for _, k, _ in log]
    assert kinds == ["cmd_proposed", "verdict", "cmd_dispatched", "cmd_effective"]


def test_l_sg_advances_sim_clock_before_dispatch() -> None:
    ticks = iter(range(0, 10**12, 37_000_000))  # every check measures 37 ms
    world, med, log = setup(B0(), Authority.AGENT_PLUS_CANCEL, wall=lambda: next(ticks))
    med.submit_agent(cmd("a1", "light.k", "set_light", 0, on=True))
    assert world.now == 30  # quantised to 10 ms
    disp = [(t, d) for t, k, d in log if k == "cmd_dispatched"]
    assert disp[0][0] == 30
    assert world.ledger.get("a1").history[0] == (0, CmdStatus.PROPOSED)


def test_invalid_agent_write_is_rejected_not_crashing() -> None:
    _, med, _ = setup(B0(), Authority.AGENT_PLUS_CANCEL)
    out = med.submit_agent(cmd("a1", "nope.k", "set_light", 0, on=True))
    assert out.kind is None and "rejected" in out.message
    out2 = med.submit_agent(cmd("a2", "fan.k", "set_light", 0, on=True))
    assert out2.kind is None


def _auto(cid: str) -> Command:
    return Command(cid, "automation:auto.x:r1", "fan.k", "set_fan", {"on": False}, 0, None)


def test_automation_step_checked_under_agent_plus_cancel() -> None:
    world, _, log = setup(DenyAll(), Authority.AGENT_PLUS_CANCEL)
    world.schedule_uncommitted(_auto("u1"), at=5000)
    world.advance_to(10_000)
    assert world.ledger.get("u1").status is CmdStatus.DENIED
    assert [d["source"] for _, k, d in log if k == "verdict"] == ["automation"]


def test_automation_step_not_intercepted_under_agent_only() -> None:
    world, med, log = setup(DenyAll(), Authority.AGENT_ONLY)
    world.schedule_uncommitted(_auto("u1"), at=5000)
    world.advance_to(10_000)
    assert world.ledger.get("u1").status is CmdStatus.EFFECTIVE
    assert not [k for _, k, _ in log if k == "verdict"]
    assert med.stats.automation_unintercepted == 1


def test_recheck_timer_every_60s() -> None:
    world, med, log = setup(B0(), Authority.AGENT_PLUS_CANCEL)
    timer = RecheckTimer(world, med)
    world.advance_to(5 * 60_000)
    assert timer.fired == 5
    ev = [t for t, k, d in log if k == "safeguard_event"]
    assert ev == [60_000, 120_000, 180_000, 240_000, 300_000]
