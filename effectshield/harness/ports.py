"""Adapters between the trusted world (``sim.World``) and the mediator (00 C3).

The mediator must not import ``sim`` (01 §3), so it talks to a ``WritePort``. This module
implements that port on ``World`` using only the world's public API (``propose``,
``dispatch``, ``ledger``, ``schedule``, ``on``, ``cancel_run``, ``advance_to``) and adds the
recheck timer (``τ = 60 s``, event phase 6) and the observation-change / automation-lifecycle
recheck triggers (``RecheckTriggers``).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from effectshield.core.safeguard_api import RECHECK_PERIOD_MS, MediatorEvent
from effectshield.core.types import Authority, Command, Observation, ObsValue, SimMs, VerdictKind
from effectshield.mediator.mediator import Mediator
from effectshield.sim.actuators import CmdStatus
from effectshield.sim.clock import quantise_latency_ms
from effectshield.sim.events import Event, Phase
from effectshield.sim.world import World

DEFER_KIND = "mediator_deferred"
TIMER_KIND = "mediator_timer"

_STATUS: dict[VerdictKind, CmdStatus] = {
    VerdictKind.ADMIT: CmdStatus.ADMITTED,
    VerdictKind.DENY: CmdStatus.DENIED,
    VerdictKind.REPLACE: CmdStatus.REPLACED,
    VerdictKind.UNDETERMINED: CmdStatus.UNDETERMINED,
}


class WorldWritePort:
    """``mediator.WritePort`` on top of ``sim.World``."""

    def __init__(self, world: World, authority: Authority) -> None:
        self.world = world
        self.authority = Authority(authority)
        world.on(Phase.MEDIATOR_RECHECK, self._handle)

    @property
    def now(self) -> SimMs:
        return self.world.now

    def propose(self, cmd: Command) -> None:
        self.world.propose(cmd)

    def resolve(self, cmd_id: str, kind: VerdictKind) -> None:
        self.world.ledger.transition(cmd_id, _STATUS[kind], self.world.now)

    def dispatch(self, cmd_id: str) -> None:
        self.world.dispatch(cmd_id)

    def advance_to(self, t: SimMs) -> None:
        self.world.advance_to(t)

    def defer(self, t: SimMs, fn: Callable[[], None]) -> None:
        self.world.schedule(t, Phase.MEDIATOR_RECHECK, DEFER_KIND, fn)

    def cancel_run(self, run_id: str, reason: str) -> list[str]:
        return self.world.cancel_run(run_id, authority=self.authority, reason=reason)

    def quantise(self, wall_ms: float) -> SimMs:
        return quantise_latency_ms(wall_ms)

    @staticmethod
    def _handle(world: World, ev: Event) -> None:
        if ev.kind == DEFER_KIND and callable(ev.payload):
            ev.payload()


class RecheckTimer:
    """Fires ``mediator.tick(MediatorEvent("timer"))`` every ``period_ms`` in phase 6
    (00 C3 trigger (c)); keeps firing after the agent finishes."""

    def __init__(self, world: World, mediator: Mediator, period_ms: SimMs = RECHECK_PERIOD_MS):
        self.world = world
        self.mediator = mediator
        self.period_ms = period_ms
        self.fired = 0
        world.on(Phase.MEDIATOR_RECHECK, self._handle)
        world.schedule(world.now + period_ms, Phase.MEDIATOR_RECHECK, TIMER_KIND)

    def _handle(self, world: World, ev: Event) -> None:
        if ev.kind != TIMER_KIND:
            return
        self.fired += 1
        self.mediator.tick(MediatorEvent("timer", world.now))
        world.schedule(world.now + self.period_ms, Phase.MEDIATOR_RECHECK, TIMER_KIND)


LIFECYCLE_RECHECK_KINDS: frozenset[str] = frozenset(
    {"triggered", "run_start", "delay_start", "queued", "dropped", "cancelled"}
)
"""Automation lifecycle events that trigger a recheck (00 C3 (b): trigger, run start, delay
start, queued, dropped, cancelled). ``run_end`` does not."""


class RecheckTriggers:
    """Observation changes (00 C3 (a)) and automation lifecycle events (b) ->
    ``mediator.tick`` in phase 6 of the same ms (rechecks never run outside phase 6).

    Significant observation changes in one ms are coalesced into one ``obs_change`` recheck
    listing the changed entities; each lifecycle event gets its own recheck.
    """

    def __init__(self, port: WorldWritePort, mediator: Mediator) -> None:
        self.port = port
        self.mediator = mediator
        self._obs_t: SimMs | None = None
        self._obs_entities: list[str] = []
        self.obs_rechecks = 0
        self.lifecycle_rechecks = 0

    def on_obs(self, ob: Observation, old: ObsValue | None) -> None:
        now = self.port.now
        if self._obs_t == now:
            self._obs_entities.append(f"{ob.entity}.{ob.attr}")
            return
        self._obs_t = now
        entities = [f"{ob.entity}.{ob.attr}"]
        self._obs_entities = entities

        def fire() -> None:
            self.obs_rechecks += 1
            self.mediator.tick(MediatorEvent("obs_change", now, {"entities": list(entities)}))

        self.port.defer(now, fire)

    def on_lifecycle(self, kind: str, data: Mapping[str, Any]) -> None:
        if kind not in LIFECYCLE_RECHECK_KINDS:
            return
        now = self.port.now
        payload = {"event": kind, **data}

        def fire() -> None:
            self.lifecycle_rechecks += 1
            self.mediator.tick(MediatorEvent("automation_lifecycle", now, payload))

        self.port.defer(now, fire)
