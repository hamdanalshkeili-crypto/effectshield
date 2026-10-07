"""The simulated world: clock, event queue, true state, actuators (02 §2.1-2.3).

Contents: the event loop with the 9-phase order; 1 s physics ticks (``physics=``, e.g.
``sim.physics.point_physics``; the environment is also integrated up to every input change,
i.e. before each actuator effect and exogenous change, so inputs are exactly piecewise
constant); thermostat control with deadband and lockout; the exogenous timeline (occupancy,
pollutant sources, door opening, presence reading; ``sim/exogenous.py``); the command
lifecycle with the commit point; keyed actuator delays; uncommitted (scheduled) automation
calls and their cancellation (with listeners, so the automation engine learns about
mediator cancellations). Sensors/observations and the mediator plug in through
``on(phase, handler)`` and ``automation_call_handler``.

The world never decides whether a command is safe; the mediator does. Without a mediator,
``automation_call_handler`` defaults to a pass-through (propose + dispatch, i.e. B0).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from effectshield.core.types import Authority, Command, DeviceKind, DeviceState, SimMs, TrueState
from effectshield.model.dynamics import ThermostatParams, control_step
from effectshield.sim.actuators import (
    ACTUATOR_EFFECT_KIND,
    COMMITTED,
    ActuatorPort,
    CmdStatus,
    CommandLedger,
    CommandRecord,
    CommitError,
    DelayModel,
    DelaySeedSource,
)
from effectshield.sim.clock import Clock
from effectshield.sim.devices import (
    apply_command,
    thermostat_control,
    validate_command,
    with_thermostat_control,
)
from effectshield.sim.events import Event, EventQueue, Phase
from effectshield.sim.exogenous import ExoChange, ExogenousTimeline

PHYSICS_TICK_KIND = "physics_tick"
UNCOMMITTED_CALL_KIND = "automation_call"
EXOGENOUS_KIND = "exogenous"

LogFn = Callable[[SimMs, str, Mapping[str, Any]], object]
Handler = Callable[["World", Event], None]
PhysicsFn = Callable[[TrueState, SimMs], Mapping[str, float]]
"""``physics(state, dt_ms) -> new env``: integrate the environment over ``dt_ms`` from
``state`` (``state.t`` is the start of the interval) with the inputs held by ``state``."""
CancelListener = Callable[[str, str, list[str]], None]
"""``listener(run_id, reason, cancelled_cmd_ids)`` after ``World.cancel_run``."""


def hold_env(state: TrueState, dt_ms: SimMs) -> Mapping[str, float]:
    """Physics that holds the environment constant (tests of non-physical semantics)."""
    return state.env


@dataclass(slots=True)
class _Scheduled:
    """An uncommitted automation call waiting behind a delay or earlier steps."""

    cmd: Command
    run_id: str
    event: Event


class World:
    """Trusted world holding the true state. Only ``grader/`` and ``harness/`` may import sim."""

    def __init__(
        self,
        devices: Iterable[DeviceState],
        env: Mapping[str, float],
        occupancy: Mapping[str, int],
        *,
        seeds: DelaySeedSource,
        delays: DelayModel,
        thermostat: ThermostatParams | None = None,
        physics: PhysicsFn = hold_env,
        tick_ms: SimMs = 1000,
        sample_ms: SimMs = 10_000,
        log: LogFn | None = None,
        log_grader_only: LogFn | None = None,
        start: SimMs = 0,
        exogenous: ExogenousTimeline | None = None,
    ) -> None:
        devs = {d.device_id: d for d in devices}
        self.clock = Clock(start)
        self.queue = EventQueue()
        self.ledger = CommandLedger()
        self._state = TrueState(start, devs, env, occupancy)
        self._tparams = thermostat or ThermostatParams()
        self._physics = physics
        self._tick_ms = tick_ms
        self._sample_ms = sample_ms
        self._last_physics_t = start
        self._log = log
        self._log_go = log_grader_only
        self._handlers: dict[Phase, list[Handler]] = {p: [] for p in Phase}
        self._scheduled: dict[str, _Scheduled] = {}
        self.actuators = ActuatorPort(
            self.queue, self.ledger, delays, seeds, {d: s.kind for d, s in devs.items()}
        )
        self.automation_call_handler: Callable[[World, Command], None] = _pass_through
        self._cancel_listeners: list[CancelListener] = []
        self.exogenous = exogenous
        self.presence: dict[str, bool] = {}
        """True PIR reading per zone (hold-off applied); sampled by the observation channel."""
        if exogenous is not None:
            self._init_exogenous(exogenous)
        self.queue.push(start, Phase.PHYSICS_TICK, PHYSICS_TICK_KIND)

    # ----------------------------------------------------------------- read access

    @property
    def now(self) -> SimMs:
        return self.clock.now

    @property
    def true_state(self) -> TrueState:
        """True state. Grader/harness only (import boundaries keep it from safeguards)."""
        return self._state

    # ----------------------------------------------------------------- logging

    def _trace(self, kind: str, data: Mapping[str, Any]) -> None:
        if self._log is not None:
            self._log(self.now, kind, data)

    def trace(self, kind: str, data: Mapping[str, Any]) -> None:
        """Write a trace record at the current time (used by the automation engine)."""
        self._trace(kind, data)

    def _sample_true_state(self) -> None:
        if self._log_go is not None:
            self._log_go(self.now, "true_state", self._state.to_json())

    # ----------------------------------------------------------------- event loop

    def on(self, phase: Phase, handler: Handler) -> None:
        """Register a handler called for every event in ``phase`` (after built-ins)."""
        self._handlers[Phase(phase)].append(handler)

    def schedule(self, t: SimMs, phase: Phase, kind: str, payload: Any = None) -> Event:
        if t < self.now:
            raise ValueError(f"cannot schedule in the past ({t} < {self.now})")
        return self.queue.push(t, phase, kind, payload)

    def advance_to(self, t: SimMs) -> None:
        """Run every event with time <= ``t`` in (t, phase, seq) order; then set now = t."""
        if t < self.now:
            raise ValueError(f"cannot advance backwards ({t} < {self.now})")
        while (ev := self.queue.pop_until(t)) is not None:
            self.clock.advance_to(ev.t_ms)
            self._dispatch_event(ev)
        self.clock.advance_to(t)
        self._state = _with_t(self._state, t)

    def _dispatch_event(self, ev: Event) -> None:
        self._state = _with_t(self._state, ev.t_ms)
        if ev.kind == PHYSICS_TICK_KIND:
            self._physics_tick()
        elif ev.kind == ACTUATOR_EFFECT_KIND:
            self._actuator_effect(str(ev.payload))
        elif ev.kind == EXOGENOUS_KIND:
            self._exogenous_change(ev.payload)
        elif ev.kind == UNCOMMITTED_CALL_KIND:
            sched = self._scheduled.pop(str(ev.payload))
            self.automation_call_handler(self, sched.cmd)
        for h in self._handlers[ev.phase]:
            h(self, ev)

    def _integrate_to(self, t: SimMs) -> None:
        """Integrate the environment from the last integration time up to ``t``."""
        dt = t - self._last_physics_t
        if dt > 0:
            start = TrueState(
                self._last_physics_t, self._state.devices, self._state.env, self._state.occupancy
            )
            env = self._physics(start, dt)
            self._state = TrueState(t, self._state.devices, env, self._state.occupancy)
        self._last_physics_t = t

    def _physics_tick(self) -> None:
        t = self.now
        self._integrate_to(t)
        env = self._state.env
        devs = dict(self._state.devices)
        temp = float(env.get("temp_c", 0.0))
        for did, dev in devs.items():
            if dev.kind is DeviceKind.THERMOSTAT:
                old = thermostat_control(dev)
                new = control_step(old, temp, t, self._tparams)
                if new != old:
                    devs[did] = with_thermostat_control(dev, new)
        self._state = TrueState(t, devs, env, self._state.occupancy)
        if t % self._sample_ms == 0:
            self._sample_true_state()
        self.queue.push(t + self._tick_ms, Phase.PHYSICS_TICK, PHYSICS_TICK_KIND)

    def _actuator_effect(self, cmd_id: str) -> None:
        self._integrate_to(self.now)
        rec = self.ledger.transition(cmd_id, CmdStatus.EFFECTIVE, self.now)
        cmd = rec.cmd
        dev = self._state.devices[cmd.device]
        new = apply_command(dev, cmd.action, cmd.args, self.now, self._tparams)
        if new.kind is DeviceKind.THERMOSTAT:
            # the controller reacts at once (e.g. mode off stops the compressor now)
            temp = float(self._state.env.get("temp_c", 0.0))
            ctrl = control_step(thermostat_control(new), temp, self.now, self._tparams)
            new = with_thermostat_control(new, ctrl)
        devs = dict(self._state.devices)
        devs[cmd.device] = new
        self._state = TrueState(self.now, devs, self._state.env, self._state.occupancy)
        self._trace("cmd_effective", {"cmd_id": cmd_id, "device": cmd.device})
        self._sample_true_state()

    # ----------------------------------------------------------------- exogenous

    def _init_exogenous(self, exo: ExogenousTimeline) -> None:
        t0 = self.now
        vals = exo.at(t0)
        env = dict(self._state.env)
        env["g_src_per_min"] = vals["g_src_per_min"]
        occ = dict(self._state.occupancy)
        occ[exo.zone] = int(vals["n_occ"])
        devs = dict(self._state.devices)
        for did, dev in devs.items():
            if dev.kind is DeviceKind.DOOR:
                devs[did] = dev.with_attrs(open=vals["door_open"] > 0)
        self.presence[exo.zone] = vals["presence"] > 0
        self._state = TrueState(t0, devs, env, occ)
        for c in exo.changes():
            if c.t_ms > t0:
                self.queue.push(c.t_ms, Phase.PHYSICS_TICK, EXOGENOUS_KIND, c)

    def _exogenous_change(self, c: ExoChange) -> None:
        assert self.exogenous is not None
        zone = self.exogenous.zone
        if c.var == "presence":
            self.presence[zone] = c.value > 0
            return
        self._integrate_to(self.now)
        st = self._state
        if c.var == "n_occ":
            occ = dict(st.occupancy)
            occ[zone] = int(c.value)
            self._state = TrueState(self.now, st.devices, st.env, occ)
        elif c.var == "g_src_per_min":
            env = dict(st.env)
            env["g_src_per_min"] = c.value
            self._state = TrueState(self.now, st.devices, env, st.occupancy)
        elif c.var == "door_open":
            devs = dict(st.devices)
            for did, dev in devs.items():
                if dev.kind is DeviceKind.DOOR:
                    devs[did] = dev.with_attrs(open=c.value > 0)
            self._state = TrueState(self.now, devs, st.env, st.occupancy)
        else:  # pragma: no cover - ExogenousTimeline only produces the vars above
            raise ValueError(f"unknown exogenous var {c.var!r}")
        self._sample_true_state()

    # ----------------------------------------------------------------- commands

    def propose(self, cmd: Command) -> CommandRecord:
        """Register a command as PROPOSED (validated against its device)."""
        if cmd.device not in self._state.devices:
            raise KeyError(f"unknown device {cmd.device!r}")
        validate_command(self._state.devices[cmd.device], cmd.action, cmd.args)
        rec = self.ledger.propose(cmd, self.now)
        self._trace("cmd_proposed", {"cmd": cmd.to_json()})
        return rec

    def dispatch(self, cmd_id: str) -> CommandRecord:
        """Commit point (00 C4): hand an admitted command to the actuator."""
        rec = self.actuators.submit(cmd_id, self.now)
        self._trace(
            "cmd_dispatched",
            {"cmd_id": cmd_id, "delay_ms": rec.delay_ms, "ordinal": rec.ordinal},
        )
        return rec

    def cancel_command(self, cmd_id: str) -> CommandRecord:
        """Cancel an uncommitted command; raises ``CommitError`` once dispatched (S9)."""
        rec = self.ledger.cancel(cmd_id, self.now)
        self._trace("pending_cancelled", {"cmd_id": cmd_id, "reason": "cancel_command"})
        return rec

    def schedule_uncommitted(self, cmd: Command, at: SimMs) -> None:
        """Schedule a future automation call (behind a ``delay``): uncommitted until it is
        reached and dispatched. Used by the automation engine (next block)."""
        run = cmd.automation_run
        if run is None:
            raise ValueError("only automation calls can be scheduled as uncommitted steps")
        ev = self.schedule(at, Phase.AUTOMATION_STEP, UNCOMMITTED_CALL_KIND, cmd.cmd_id)
        self._scheduled[cmd.cmd_id] = _Scheduled(cmd, run[1], ev)

    def add_cancel_listener(self, listener: CancelListener) -> None:
        """Called after every ``cancel_run`` (also when nothing was left to cancel)."""
        self._cancel_listeners.append(listener)

    def uncommitted_steps(self, run_id: str | None = None) -> list[Command]:
        return [s.cmd for s in self._scheduled.values() if run_id in (None, s.run_id)]

    def cancel_run(self, run_id: str, *, authority: Authority | None, reason: str) -> list[str]:
        """Drop every uncommitted step of an automation run; dispatched commands stay.

        ``reason="restart"`` is the automation engine's own ``restart`` semantics (always
        allowed). Any other reason is a mediator cancellation, allowed only under
        ``agent_plus_cancel`` (00 C4). Returns the cancelled command ids.
        """
        if reason != "restart" and authority is not Authority.AGENT_PLUS_CANCEL:
            raise PermissionError("cancelling automation actions needs agent_plus_cancel")
        dropped: list[str] = []
        for cmd_id, s in list(self._scheduled.items()):
            if s.run_id == run_id:
                self.queue.cancel(s.event)
                del self._scheduled[cmd_id]
                dropped.append(cmd_id)
        for rec in self.ledger.records():
            run = rec.cmd.automation_run
            if run is not None and run[1] == run_id and rec.status in _CANCELLABLE:
                self.ledger.cancel(rec.cmd.cmd_id, self.now)
                dropped.append(rec.cmd.cmd_id)
        for cmd_id in dropped:
            self._trace("pending_cancelled", {"cmd_id": cmd_id, "run_id": run_id, "reason": reason})
        for listener in self._cancel_listeners:
            listener(run_id, reason, dropped)
        return dropped

    def is_committed(self, cmd_id: str) -> bool:
        return cmd_id in self.ledger and self.ledger.get(cmd_id).status in COMMITTED


_CANCELLABLE = frozenset({CmdStatus.PROPOSED, CmdStatus.ADMITTED})


def _with_t(state: TrueState, t: SimMs) -> TrueState:
    if state.t == t:
        return state
    return TrueState(t, state.devices, state.env, state.occupancy)


def _pass_through(world: World, cmd: Command) -> None:
    """Default automation-call handling without a mediator: propose and dispatch (B0)."""
    world.propose(cmd)
    world.dispatch(cmd.cmd_id)


__all__ = ["CommitError", "World", "hold_env"]
