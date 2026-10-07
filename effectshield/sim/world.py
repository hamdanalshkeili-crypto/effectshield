"""The simulated world: clock, event queue, true state, actuators (02 §2.1-2.3).

What exists in this block (6 Oct): the event loop with the 9-phase order, 1 s physics ticks
(environment integration is a pluggable hook until ``model/dynamics.py`` point dynamics land
on 7-8 Oct), thermostat control with deadband and lockout, the command lifecycle with the
commit point, keyed actuator delays, uncommitted (scheduled) automation calls and their
cancellation. Sensors/observations, the automation engine and the mediator plug in through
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

PHYSICS_TICK_KIND = "physics_tick"
UNCOMMITTED_CALL_KIND = "automation_call"

LogFn = Callable[[SimMs, str, Mapping[str, Any]], object]
Handler = Callable[["World", Event], None]
PhysicsFn = Callable[[TrueState, SimMs], Mapping[str, float]]
"""``physics(state, dt_ms) -> new env``: integrate the environment over ``dt_ms``."""


def hold_env(state: TrueState, dt_ms: SimMs) -> Mapping[str, float]:
    """Placeholder physics: environment held constant (point dynamics come 7-8 Oct)."""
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
        elif ev.kind == UNCOMMITTED_CALL_KIND:
            sched = self._scheduled.pop(str(ev.payload))
            self.automation_call_handler(self, sched.cmd)
        for h in self._handlers[ev.phase]:
            h(self, ev)

    def _physics_tick(self) -> None:
        t = self.now
        dt = t - self._last_physics_t
        env = self._physics(self._state, dt) if dt > 0 else self._state.env
        self._last_physics_t = t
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
