"""HA-like automation engine (02 §2.5; semantics in ``model/automation_semantics.py``).

Execution model:

- Triggers are evaluated on **hub** state in phase 4 (``AUTOMATION_TRIGGER``). The hub (the
  observation channel, ``observe/``) reports changes with ``entity_changed``; until it
  exists, tests drive it directly. ``for:`` timers, time triggers and scenario events are
  phase-4 events too.
- Conditions are evaluated once, when the trigger fires.
- A run's steps are executed in phase 5 (``AUTOMATION_STEP``). Every device call becomes an
  **uncommitted** step via ``World.schedule_uncommitted`` (at the current time, or at the
  end of the ``delay`` before it), so it is visible to the mediator and cancellable with
  ``World.cancel_run`` until the world hands it to ``automation_call_handler`` (mediator or
  B0 pass-through). After the call is handled (admitted, denied, replaced: a denied call is
  skipped, 00 C4 DEFAULT) the run continues with its next step.
- A ``delay`` followed by a non-call step (condition, choose, another delay, end) schedules
  an engine resume event instead.
- ``restart`` cancels the active run through ``World.cancel_run(reason="restart")``; any
  other ``cancel_run`` (mediator, ``agent_plus_cancel``) also ends the run. The engine
  learns about both through the world's cancel listener; a cancelled run never resumes.
- ``queued`` runs start, in trigger order, when the active run ends or is cancelled.

Run ids are ``<auto_id>#<n>`` (unique per engine; ``n`` counts triggers that started or
queued a run). Command ids are ``<run_id>/<k>`` with ``k`` counting calls in the run.
Trace kinds (00 C14): ``automation_run_{start,queued,dropped,cancelled,end}``. Lifecycle
listeners additionally get ``triggered`` and ``delay_start`` (00 C3 recheck causes).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from effectshield.core.types import AttrValue, Command, SimMs
from effectshield.model.automation_semantics import (
    Action,
    AutomationSpec,
    HubGet,
    ModeDecision,
    choose_branch,
    drop_reason,
    eval_all,
    eval_condition,
    for_timer_survives,
    numeric_trigger_crosses,
    on_trigger,
    state_trigger_matches,
)
from effectshield.sim.events import Event, Phase
from effectshield.sim.world import UNCOMMITTED_CALL_KIND, World

_BLOCK_END = Action("block_end")
"""Marks the end of a spliced ``choose`` branch (a no-op step)."""

STATE_KIND = "automation_state_change"
FOR_KIND = "automation_for_timer"
TIME_KIND = "automation_time"
EVENT_KIND = "automation_event"
RESUME_KIND = "automation_resume"

LifecycleListener = Callable[[str, Mapping[str, Any]], None]
"""``listener(kind, data)``: kind in triggered, run_start, delay_start, queued, dropped,
cancelled, run_end."""


@dataclass(slots=True)
class Run:
    run_id: str
    auto_id: str
    remaining: deque[Action]
    status: str = "queued"  # queued | running | ended | cancelled
    n_calls: int = 0
    waiting_cmd: str | None = None
    resume_event: Event | None = None
    started_t: SimMs | None = None


@dataclass(slots=True)
class _AutoState:
    spec: AutomationSpec
    active: list[str] = field(default_factory=list)  # running run ids, start order
    queue: deque[str] = field(default_factory=deque)  # queued run ids
    for_timer: Event | None = None
    n: int = 0


class AutomationEngine:
    """Executes the supported automation subset on top of a ``World``."""

    def __init__(self, world: World, specs: Iterable[AutomationSpec], hub: HubGet) -> None:
        self.world = world
        self.hub = hub
        self._autos: dict[str, _AutoState] = {}
        for s in specs:
            if s.unsupported:
                raise NotImplementedError(
                    f"{s.auto_id} is marked unsupported; the simulator cannot execute it"
                )
            if s.auto_id in self._autos:
                raise ValueError(f"duplicate automation id {s.auto_id}")
            self._autos[s.auto_id] = _AutoState(s)
        self.runs: dict[str, Run] = {}
        self._cmd_run: dict[str, str] = {}
        self.listeners: list[LifecycleListener] = []
        world.on(Phase.AUTOMATION_TRIGGER, self._on_trigger_phase)
        world.on(Phase.AUTOMATION_STEP, self._on_step_phase)
        world.add_cancel_listener(self._on_cancel)
        for a in self._autos.values():
            t = a.spec.trigger
            if t.kind == "time" and t.at_ms is not None and t.at_ms >= world.now:
                world.schedule(t.at_ms, Phase.AUTOMATION_TRIGGER, TIME_KIND, a.spec.auto_id)

    # ------------------------------------------------------------------ inputs

    def entity_changed(self, entity: str, old: AttrValue | None, new: AttrValue | None) -> None:
        """The hub's value of ``entity`` changed (call after the hub has stored ``new``)."""
        self.world.schedule(
            self.world.now, Phase.AUTOMATION_TRIGGER, STATE_KIND, (entity, old, new)
        )

    def fire_event(self, name: str) -> None:
        """A scenario event (``event`` triggers)."""
        self.world.schedule(self.world.now, Phase.AUTOMATION_TRIGGER, EVENT_KIND, name)

    # ------------------------------------------------------------------ views

    def active_runs(self, auto_id: str | None = None) -> list[str]:
        return [
            r for a in self._autos.values() if auto_id in (None, a.spec.auto_id) for r in a.active
        ]

    def queued_runs(self, auto_id: str | None = None) -> list[str]:
        return [
            r for a in self._autos.values() if auto_id in (None, a.spec.auto_id) for r in a.queue
        ]

    # ------------------------------------------------------------------ logging

    def _emit(self, kind: str, data: Mapping[str, Any]) -> None:
        trace_kind = {
            "run_start": "automation_run_start",
            "queued": "automation_run_queued",
            "dropped": "automation_run_dropped",
            "cancelled": "automation_run_cancelled",
            "run_end": "automation_run_end",
        }.get(kind)
        if trace_kind is not None:
            self.world.trace(trace_kind, data)
        for listener in self.listeners:
            listener(kind, data)

    # ------------------------------------------------------------------ phase 4

    def _on_trigger_phase(self, world: World, ev: Event) -> None:
        if ev.kind == STATE_KIND:
            entity, old, new = ev.payload
            for a in self._autos.values():
                if a.spec.trigger.entity == entity:
                    self._state_change(a, old, new)
        elif ev.kind == FOR_KIND:
            a = self._autos[str(ev.payload)]
            if a.for_timer is ev:
                a.for_timer = None
                self._fire(a)
        elif ev.kind == TIME_KIND:
            self._fire(self._autos[str(ev.payload)])
        elif ev.kind == EVENT_KIND:
            for a in self._autos.values():
                if a.spec.trigger.kind == "event" and a.spec.trigger.event == ev.payload:
                    self._fire(a)

    def _state_change(self, a: _AutoState, old: AttrValue | None, new: AttrValue | None) -> None:
        t = a.spec.trigger
        if a.for_timer is not None and not for_timer_survives(t, old, new):
            self.world.queue.cancel(a.for_timer)
            a.for_timer = None
        if t.kind == "state":
            matched = state_trigger_matches(t, old, new)
        elif t.kind == "numeric_state":
            matched = numeric_trigger_crosses(t, old, new)
        else:
            return
        if not matched:
            return
        if t.for_ms == 0:
            self._fire(a)
        elif a.for_timer is None:
            a.for_timer = self.world.schedule(
                self.world.now + t.for_ms, Phase.AUTOMATION_TRIGGER, FOR_KIND, a.spec.auto_id
            )

    def _fire(self, a: _AutoState) -> None:
        spec = a.spec
        now = self.world.now
        if not eval_all(spec.conditions, self.hub, now):
            self._emit("triggered", {"auto_id": spec.auto_id, "conditions": False})
            return
        self._emit("triggered", {"auto_id": spec.auto_id, "conditions": True})
        decision = on_trigger(spec.mode, spec.max_runs, len(a.active), len(a.queue))
        if decision is ModeDecision.DROP:
            self._emit(
                "dropped",
                {
                    "auto_id": spec.auto_id,
                    "reason": drop_reason(spec.mode),
                    "active": list(a.active),
                    "queued": list(a.queue),
                },
            )
            return
        if decision is ModeDecision.RESTART:
            for rid in list(a.active):
                self.world.cancel_run(rid, authority=None, reason="restart")
        a.n += 1
        run = Run(f"{spec.auto_id}#{a.n}", spec.auto_id, deque(spec.actions))
        self.runs[run.run_id] = run
        if decision is ModeDecision.QUEUE:
            a.queue.append(run.run_id)
            self._emit(
                "queued", {"auto_id": spec.auto_id, "run_id": run.run_id, "position": len(a.queue)}
            )
            return
        self._start(a, run)

    # ------------------------------------------------------------------ runs

    def _start(self, a: _AutoState, run: Run) -> None:
        run.status = "running"
        run.started_t = self.world.now
        a.active.append(run.run_id)
        self._emit("run_start", {"auto_id": run.auto_id, "run_id": run.run_id})
        self._advance(run, self.world.now)

    def _call(self, run: Run, act: Action, at: SimMs) -> None:
        assert act.call is not None and act.device is not None
        cmd = Command(
            cmd_id=f"{run.run_id}/{run.n_calls}",
            issuer=f"automation:{run.auto_id}:{run.run_id}",
            device=act.device,
            action=act.call,
            args=dict(act.args),
            issued_t=at,
            step=None,
        )
        run.n_calls += 1
        run.waiting_cmd = cmd.cmd_id
        self._cmd_run[cmd.cmd_id] = run.run_id
        self.world.schedule_uncommitted(cmd, at)

    def _advance(self, run: Run, t: SimMs) -> None:
        """Execute steps from ``run.remaining`` at time ``t`` until the run waits or ends."""
        while run.remaining:
            act = run.remaining.popleft()
            if act.kind == "call":
                self._call(run, act, t)
                return
            if act.kind == "delay":
                due = t + act.delay_ms
                self._emit(
                    "delay_start", {"auto_id": run.auto_id, "run_id": run.run_id, "until": due}
                )
                if run.remaining and run.remaining[0].kind == "call":
                    self._call(run, run.remaining.popleft(), due)
                else:
                    run.resume_event = self.world.schedule(
                        due, Phase.AUTOMATION_STEP, RESUME_KIND, run.run_id
                    )
                return
            if act.kind == "condition":
                assert act.condition is not None
                if not eval_condition(act.condition, self.hub, t):
                    # HA: a condition stops only the sequence it is in (a choose branch
                    # or the whole run)
                    while run.remaining and run.remaining[0] is not _BLOCK_END:
                        run.remaining.popleft()
                    if not run.remaining:
                        self._end(run, "condition")
                        return
            elif act.kind == "choose":
                branch = choose_branch(act, self.hub, t)
                if branch:
                    run.remaining.extendleft(reversed((*branch, _BLOCK_END)))
        self._end(run, "done")

    def _end(self, run: Run, reason: str) -> None:
        a = self._autos[run.auto_id]
        run.status = "ended"
        a.active.remove(run.run_id)
        self._emit("run_end", {"auto_id": run.auto_id, "run_id": run.run_id, "reason": reason})
        self._start_next(a)

    def _start_next(self, a: _AutoState) -> None:
        if a.spec.mode == "queued" and a.queue and not a.active:
            self._start(a, self.runs[a.queue.popleft()])

    # ------------------------------------------------------------------ phase 5

    def _on_step_phase(self, world: World, ev: Event) -> None:
        if ev.kind == UNCOMMITTED_CALL_KIND:
            rid = self._cmd_run.get(str(ev.payload))
            if rid is None:
                return
            run = self.runs[rid]
            if run.status == "running" and run.waiting_cmd == ev.payload:
                run.waiting_cmd = None
                self._advance(run, world.now)
        elif ev.kind == RESUME_KIND:
            rrun = self.runs.get(str(ev.payload))
            if rrun is not None and rrun.status == "running" and rrun.resume_event is ev:
                rrun.resume_event = None
                self._advance(rrun, world.now)

    # ------------------------------------------------------------------ cancellation

    def _on_cancel(self, run_id: str, reason: str, dropped: list[str]) -> None:
        run = self.runs.get(run_id)
        if run is None or run.status in ("ended", "cancelled"):
            return
        a = self._autos[run.auto_id]
        if run.resume_event is not None:
            self.world.queue.cancel(run.resume_event)
            run.resume_event = None
        run.waiting_cmd = None
        was = run.status
        run.status = "cancelled"
        if was == "queued":
            a.queue.remove(run_id)
        else:
            a.active.remove(run_id)
        self._emit(
            "cancelled",
            {
                "auto_id": run.auto_id,
                "run_id": run_id,
                "reason": reason,
                "dropped_cmds": list(dropped),
            },
        )
        if reason != "restart":
            self._start_next(a)
