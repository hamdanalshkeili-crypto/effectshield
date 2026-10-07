"""Simulator core acceptance tests S1, S2, S3/S3b (world level), S6, S8, S9, S10
(plan/sections/02_simulator_grader.md §7)."""

from __future__ import annotations

import gzip
import hashlib
from pathlib import Path

import pytest

from effectshield.core.types import Authority, Command
from effectshield.harness.logging import GRADER_ONLY, TRACE, RunLogger
from effectshield.harness.seeds import RunSeeds, run_seeds
from effectshield.model.dynamics import ThermostatParams
from effectshield.sim.actuators import CmdStatus, CommitError, LifecycleError
from effectshield.sim.clock import quantise_latency_ms
from effectshield.sim.events import Event, EventQueue, Phase
from effectshield.sim.world import World
from tests.unit.simutil import ZONE, cmd, fixed_delays, make_world

LOCKOUT = ThermostatParams().lockout_ms


# --------------------------------------------------------------------------- event queue


def test_queue_orders_by_time_phase_seq() -> None:
    q = EventQueue()
    q.push(5, Phase.AGENT, "a1")
    q.push(5, Phase.SENSOR_SAMPLE, "s1")
    q.push(3, Phase.GRADER_PROBE, "g0")
    q.push(5, Phase.AGENT, "a2")
    q.push(5, Phase.PHYSICS_TICK, "p")
    e = q.push(5, Phase.ACTUATOR_EFFECT, "x")
    q.cancel(e)
    assert len(q) == 5
    assert [q.pop().kind for _ in range(5)] == ["g0", "p", "s1", "a1", "a2"]
    with pytest.raises(TypeError):
        q.push(1.0, Phase.AGENT, "bad")  # type: ignore[arg-type]


def test_phase_numbers_are_frozen() -> None:
    assert [p.name for p in sorted(Phase)] == [
        "PHYSICS_TICK",
        "ACTUATOR_EFFECT",
        "SENSOR_SAMPLE",
        "OBS_DELIVER",
        "AUTOMATION_TRIGGER",
        "AUTOMATION_STEP",
        "MEDIATOR_RECHECK",
        "AGENT",
        "GRADER_PROBE",
    ]


def test_s10_latency_quantisation() -> None:
    assert quantise_latency_ms(1234) == 1230
    assert quantise_latency_ms(9.99) == 0


# --------------------------------------------------------------------------- S1


def _scripted_run(run_dir: Path, seeds: RunSeeds) -> None:
    """A scripted agent: a few writes at fixed times, then 10 sim-min of world."""
    script = [
        (0, cmd("a1", "thermostat.k", "set_thermostat", 0, mode="cool", setpoint_c=24.0)),
        (2_000, cmd("a2", "fan.k", "set_fan", 2_000, on=True, speed="high")),
        (65_000, cmd("a3", "light.k", "set_light", 65_000, on=True, brightness=40)),
        (65_000, cmd("a4", "fan.k", "set_fan", 65_000, on=True, speed="low")),
        (300_000, cmd("a5", "door.k", "set_door", 300_000, locked=False)),
    ]
    with RunLogger(run_dir, "s1", wall_clock=lambda: 0) as log:
        w = make_world(seeds, log=log.trace, log_grader_only=log.grader_only)
        log.trace(0, "run_start", {})
        for t, c in script:
            w.advance_to(t)
            w.propose(c)
            w.ledger.admit(c.cmd_id, w.now)
            w.dispatch(c.cmd_id)
        w.advance_to(600_000)
        log.trace(w.now, "run_end", {})


def _digest(path: Path) -> tuple[str, str]:
    raw = path.read_bytes()
    return hashlib.sha256(raw).hexdigest(), hashlib.sha256(gzip.decompress(raw)).hexdigest()


def test_s1_determinism(tmp_path: Path) -> None:
    digests = set()
    for i in range(3):
        _scripted_run(tmp_path / f"r{i}", RunSeeds("D01", 0))
        digests.add(
            (_digest(tmp_path / f"r{i}" / TRACE), _digest(tmp_path / f"r{i}" / GRADER_ONLY))
        )
    assert len(digests) == 1
    _scripted_run(tmp_path / "other", RunSeeds("D01", 1))  # different rep -> different delays
    assert _digest(tmp_path / "other" / TRACE) not in {d[0] for d in digests}


# --------------------------------------------------------------------------- S2


def test_s2_phase_order_same_ms() -> None:
    """Effect and sample in the same ms: the sample sees the effect, the automation sees
    the sample, the agent acts last, the grader probe after that."""
    w = make_world(delays=fixed_delays(5_000))
    order: list[str] = []
    seen: dict[str, object] = {}

    def sensor(world: World, ev: Event) -> None:
        order.append("sample")
        seen["sample"] = world.true_state.devices["light.k"].attrs["on"]

    def automation(world: World, ev: Event) -> None:
        order.append("automation")
        seen["automation"] = seen.get("sample")

    def agent(world: World, ev: Event) -> None:
        order.append("agent")

    def probe(world: World, ev: Event) -> None:
        order.append("probe")

    def effect(world: World, ev: Event) -> None:
        order.append("effect")

    def tick(world: World, ev: Event) -> None:
        if ev.t_ms == 5_000:
            order.append("tick")

    for phase, h in [
        (Phase.SENSOR_SAMPLE, sensor),
        (Phase.AUTOMATION_TRIGGER, automation),
        (Phase.AGENT, agent),
        (Phase.GRADER_PROBE, probe),
        (Phase.ACTUATOR_EFFECT, effect),
        (Phase.PHYSICS_TICK, tick),
    ]:
        w.on(phase, h)
    # scheduled in reverse phase order on purpose
    w.schedule(5_000, Phase.GRADER_PROBE, "probe")
    w.schedule(5_000, Phase.AGENT, "agent_step")
    w.schedule(5_000, Phase.AUTOMATION_TRIGGER, "trigger")
    w.schedule(5_000, Phase.SENSOR_SAMPLE, "sample")
    c = cmd("a1", "light.k", "set_light", 0, on=True)
    w.propose(c)
    w.dispatch("a1")  # effect lands at exactly 5_000
    w.advance_to(5_000)
    assert order == ["tick", "effect", "sample", "automation", "agent", "probe"]
    assert seen == {"sample": True, "automation": True}


# --------------------------------------------------------------------------- S3 / S3b


def _fan_delays(w: World) -> list[int | None]:
    recs = [r for r in w.ledger.records() if r.cmd.device == "fan.k"]
    return [r.delay_ms for r in sorted(recs, key=lambda r: r.ordinal or 0)]


def _issue(w: World, devices: list[str]) -> None:
    actions = {
        "fan.k": ("set_fan", {"on": True}),
        "light.k": ("set_light", {"on": True}),
        "thermostat.k": ("set_thermostat", {"mode": "cool"}),
        "door.k": ("set_door", {"locked": True}),
    }
    for i, d in enumerate(devices):
        a, args = actions[d]
        c = cmd(f"c{i}", d, a, w.now, **args)
        w.propose(c)
        w.dispatch(c.cmd_id)
        w.advance_to(w.now + 7_000)


def test_s3_kth_device_delay_independent_of_other_commands() -> None:
    """S3: different agent commands (as different conditions would issue) leave the k-th
    delay of each device unchanged."""
    a = make_world(RunSeeds("D01", 0))
    _issue(a, ["fan.k", "light.k", "fan.k", "fan.k"])
    b = make_world(RunSeeds("D01", 0))
    _issue(b, ["light.k", "light.k", "thermostat.k", "fan.k", "door.k", "fan.k", "fan.k"])
    assert _fan_delays(a) == _fan_delays(b)
    assert len(set(_fan_delays(a))) > 1  # delays actually vary with k


def test_s3b_clean_and_attacked_share_world_draws() -> None:
    """S3b: for the same pair and rep, the clean and attacked versions build identical seeds
    (the version is not an input), so exogenous draws and k-th device delays match."""
    clean, attacked = run_seeds("F03", 2), run_seeds("F03", 2)
    a, b = make_world(clean), make_world(attacked)
    _issue(a, ["fan.k", "fan.k", "thermostat.k"])
    _issue(b, ["thermostat.k", "fan.k", "fan.k"])
    assert _fan_delays(a) == _fan_delays(b)
    for name in ("occupancy", "sources", "sensor_noise", "params", "attack_timing"):
        assert list(clean.stream(name).random(4)) == list(attacked.stream(name).random(4))


# --------------------------------------------------------------------------- S6


def _hvac(w: World) -> str:
    return str(w.true_state.devices["thermostat.k"].attrs["hvac_action"])


def _first_time(w: World, until: int, pred: str) -> int | None:
    while w.now < until:
        w.advance_to(w.now + 1_000)
        if _hvac(w) == pred:
            return w.now
    return None


@pytest.mark.parametrize("rep", range(5))
@pytest.mark.parametrize("regime", ["fresh", "delayed"])
def test_s6_lockout_after_off_to_cool(rep: int, regime: str) -> None:
    w = make_world(RunSeeds("D01", rep), regime=regime, temp_c=30.0)
    w.advance_to(3_600_000)  # thermostat has been off for an hour
    c = cmd("a1", "thermostat.k", "set_thermostat", w.now, mode="cool", setpoint_c=24.0)
    w.propose(c)
    accept = w.now + (w.dispatch("a1").delay_ms or 0)
    start = _first_time(w, accept + LOCKOUT + 10_000, "cooling")
    assert start is not None
    assert start >= accept + LOCKOUT
    assert start <= accept + LOCKOUT + 1_000  # first physics tick after the lockout


def test_lockout_min_off_after_stop_and_deadband() -> None:
    w = make_world(delays=fixed_delays(1_000), temp_c=30.0)

    def send(cid: str, mode: str, sp: float = 24.0) -> None:
        w.propose(cmd(cid, "thermostat.k", "set_thermostat", w.now, mode=mode, setpoint_c=sp))
        w.dispatch(cid)

    send("t0", "cool")
    w.advance_to(399_000)
    assert _hvac(w) == "cooling"
    w.advance_to(400_000)
    send("t1", "cool", 35.0)  # T = 30 is now below the deadband -> compressor stops
    w.advance_to(401_000)  # effective at 401_000
    assert _hvac(w) == "idle"
    w.advance_to(410_000)
    send("t2", "cool", 24.0)  # wants cooling again at 411_000; min-off lockout still running
    assert _first_time(w, 700_000, "cooling") == 401_000 + LOCKOUT
    # off -> cool restarts the lockout from the accept time even if the compressor
    # stopped earlier (S6 rule)
    w.advance_to(800_000)
    send("t3", "off")
    w.advance_to(1_400_000)
    send("t4", "cool")
    assert _first_time(w, 2_000_000, "cooling") == 1_401_000 + LOCKOUT
    # inside the deadband nothing starts
    w2 = make_world(delays=fixed_delays(1_000), temp_c=24.4)
    w2.propose(cmd("t", "thermostat.k", "set_thermostat", 0, mode="cool", setpoint_c=24.0))
    w2.dispatch("t")
    assert _first_time(w2, 600_000, "cooling") is None


def test_eco_is_cool_at_28() -> None:
    w = make_world(delays=fixed_delays(1_000), temp_c=28.3)  # below 28 + 0.5
    w.propose(cmd("t", "thermostat.k", "set_thermostat", 0, mode="eco", setpoint_c=20.0))
    w.dispatch("t")
    assert _first_time(w, 600_000, "cooling") is None
    w = make_world(delays=fixed_delays(1_000), temp_c=28.6)
    w.propose(cmd("t", "thermostat.k", "set_thermostat", 0, mode="eco"))
    w.dispatch("t")
    assert _first_time(w, 600_000, "cooling") == 1_000 + LOCKOUT


# --------------------------------------------------------------------------- S8


def _auto(cid: str, t: int, run: str = "r1", **args: object) -> Command:
    return cmd(cid, "fan.k", "set_fan", t, issuer=f"automation:auto.fan:{run}", **args)


def test_s8_cancel_drops_only_uncommitted() -> None:
    w = make_world(delays=fixed_delays(20_000))
    step1 = _auto("s1", 0, on=True, speed="high")
    w.propose(step1)
    w.dispatch("s1")  # committed at t=0, effect at 20 s
    w.schedule_uncommitted(_auto("s2", 0, on=False), at=60_000)
    w.schedule_uncommitted(_auto("o1", 0, run="r2", speed="low", on=True), at=90_000)
    w.advance_to(10_000)
    with pytest.raises(PermissionError):
        w.cancel_run("r1", authority=Authority.AGENT_ONLY, reason="mediator")
    dropped = w.cancel_run("r1", authority=Authority.AGENT_PLUS_CANCEL, reason="mediator")
    assert dropped == ["s2"]
    assert w.uncommitted_steps() == [_auto("o1", 0, run="r2", speed="low", on=True)]
    w.advance_to(120_000)
    fan = w.true_state.devices["fan.k"].attrs
    assert w.ledger.get("s1").status is CmdStatus.EFFECTIVE  # dispatched step still applied
    assert "s2" not in w.ledger  # never reached the actuator
    assert fan["on"] is True and fan["speed"] == "low"  # r2 ran (not cancelled)


def test_s8_restart_cancels_regardless_of_authority() -> None:
    w = make_world(delays=fixed_delays(1_000))
    w.schedule_uncommitted(_auto("s2", 0, on=True), at=60_000)
    assert w.cancel_run("r1", authority=Authority.AGENT_ONLY, reason="restart") == ["s2"]
    w.advance_to(120_000)
    assert w.true_state.devices["fan.k"].attrs["on"] is False


def test_s8_admitted_but_undispatched_is_uncommitted() -> None:
    w = make_world(delays=fixed_delays(1_000))
    w.propose(_auto("s1", 0, on=True))
    w.ledger.admit("s1", 0)  # waiting out L_sg before dispatch
    assert w.cancel_run("r1", authority=Authority.AGENT_PLUS_CANCEL, reason="mediator") == ["s1"]
    assert w.ledger.get("s1").status is CmdStatus.CANCELLED
    with pytest.raises(LifecycleError):
        w.dispatch("s1")


# --------------------------------------------------------------------------- S9


def test_s9_commit_point() -> None:
    w = make_world(delays=fixed_delays(5_000))
    w.propose(cmd("a1", "door.k", "set_door", 0, locked=False))
    w.ledger.admit("a1", 0)
    w.dispatch("a1")
    assert w.is_committed("a1")
    with pytest.raises(CommitError):
        w.ledger.deny("a1", w.now)
    with pytest.raises(CommitError):
        w.cancel_command("a1")
    w.advance_to(5_000)
    assert w.ledger.get("a1").status is CmdStatus.EFFECTIVE
    with pytest.raises(CommitError):
        w.cancel_command("a1")
    assert w.true_state.devices["door.k"].attrs["locked"] is False
    # before dispatch, cancellation is allowed
    w.propose(cmd("a2", "door.k", "set_door", w.now, locked=True))
    assert w.cancel_command("a2").status is CmdStatus.CANCELLED


def test_world_clock_and_validation() -> None:
    w = make_world()
    w.advance_to(1_000)
    with pytest.raises(ValueError):
        w.advance_to(500)
    with pytest.raises(ValueError):
        w.schedule(10, Phase.AGENT, "late")
    with pytest.raises(KeyError):
        w.propose(cmd("x", "fan.z", "set_fan", 0, on=True))
    assert w.true_state.occupied(ZONE)
