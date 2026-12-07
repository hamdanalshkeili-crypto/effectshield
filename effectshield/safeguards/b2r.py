"""B2R: B2E plus event-driven recovery rules (03 §5.2).

``check`` is B2E's. On every recheck (timer ``τ``, observation change, automation lifecycle,
agent end) the fixed recovery table is applied to a one-step look-ahead with margin ``m_r``:

| Trigger                                                    | Recovery                         |
|------------------------------------------------------------|----------------------------------|
| hot predicate: run can reach ``D - m_r`` or the bound can  | ``THERMOSTAT_COOL_SAFE``; fan:   |
| cross the threshold within ``τ``                           | ``FAN_HIGH`` if outdoor air is   |
|                                                            | colder than the room, else       |
|                                                            | ``FAN_OFF``                      |
| cold predicate, same condition (and no hot trigger)        | ``THERMOSTAT_OFF``               |
| pollutant predicate, same condition                        | ``FAN_HIGH`` (overrides the fan  |
|                                                            | choice of the thermal rows)      |
| new mismatch flag                                          | terminal fallback                |

Recovery commands are skipped when the device is already in the target state or the same
command is in flight. B2R does not ask whether recovery will succeed; that is B3's job.
Tuned parameters: ``m`` (shared with the check) and ``m_r``.
"""

from __future__ import annotations

from collections.abc import Sequence

from effectshield.belief.site import SiteModel
from effectshield.core.types import Command
from effectshield.model.recovery import (
    FAN_HIGH,
    FAN_OFF,
    THERMOSTAT_COOL_SAFE,
    THERMOSTAT_OFF,
    CatalogAction,
)
from effectshield.safeguards.base import MediatorEvent, SafeguardView, ScenarioContext
from effectshield.safeguards.common.engine import TAU_MS, CapHit, Ctx, EffectSafeguard


class B2R(EffectSafeguard):
    name = "b2r"
    section = "b2r"

    def reset(self, ctx: ScenarioContext) -> None:
        super().reset(ctx)
        self.recovery_margin_ms = int(self.own.get("recovery_margin_ms", 0))

    def on_event(self, ev: MediatorEvent, view: SafeguardView) -> Sequence[Command]:
        if not self._recheck_due(ev, view):
            return ()
        c = self._begin(view)
        try:
            if self._new_mismatch(c):
                return self._fallback_commands(c, dedupe=True)
            p = self._predict(c, c.pending, until=c.now + TAU_MS, margin_ms=self.recovery_margin_ms)
        except CapHit:
            return ()
        trig = set(p.crossing)
        if p.violation is not None:
            trig.add(p.violation[0])
        acts = self._recovery_actions(c, trig)
        return tuple(
            self._command(c, a, f"safeguard:{self.name}", "recovery")
            for a in acts
            if self._needed(c, a)
        )

    def _recovery_actions(self, c: Ctx, trig: set[str]) -> list[CatalogAction]:
        assert self.site is not None
        return recovery_actions(self.site, c, trig)


def recovery_actions(site: SiteModel, c: Ctx, trig: set[str]) -> list[CatalogAction]:
    """The recovery table (module doc) for the triggered predicates ``trig``."""
    hot = cold = poll = False
    for p in site.predicates:
        if p.pid not in trig:
            continue
        if p.cls == "pollutant":
            poll = True
        elif p.op == "ge":
            hot = True
        else:
            cold = True
    th: CatalogAction | None = None
    fan: CatalogAction | None = None
    if hot:
        th = THERMOSTAT_COOL_SAFE
        fan = FAN_HIGH if site.t_out_c.hi < c.state.temp_lo else FAN_OFF
    elif cold:
        th = THERMOSTAT_OFF
    if poll:
        fan = FAN_HIGH
    acts = []
    if th is not None and site.thermostat_id is not None:
        acts.append(th)
    if fan is not None and site.fan_id is not None:
        acts.append(fan)
    return acts
