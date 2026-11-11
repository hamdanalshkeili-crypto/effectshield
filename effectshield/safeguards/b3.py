"""B3: EffectShield, admission by a verified recovery plan (03 §6, fallback-scope version).

A write is admitted iff, with all effects in flight, the controller still has a *verified
plan*: a terminal-fallback candidate (or no action at all) that, issued at one of the next
``H`` recheck ticks after the effects in flight on its devices have landed, keeps every
hazard predicate unviolated on the way and brings the bounds into the terminal set (settled
on the safe side of every threshold for ever, under every modelled disturbance).

The safeguard keeps the last verified plan. At each recheck it first tries to verify a plan
that defers the fallback again; if there is none, it executes the stored plan at its planned
tick. So, by induction, as long as the model is sound and every write passes through
``check``, a verified plan exists at all times after the first one was found, and no
predicate is violated. When no plan was ever found (the initial state is outside the
enforceable region), the fallback is issued unvalidated and the episode is flagged.

Restrictions of this version (stated in the report): the plan family is "wait, then one of
the fixed fallback candidates" on the recheck grid, automation runs that fire later are not
predicted, and there are no cancel moves.

Knobs: ``horizon`` H (how many ticks ahead the fallback may be planned) and ``terminal_set``
(ablation: with ``false`` a plan only has to be safe over ``H × τ``). Tuned parameter: ``m``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from effectshield.belief.predict import Effect
from effectshield.core.types import Command, SimMs
from effectshield.model.recovery import CatalogAction
from effectshield.safeguards.base import MediatorEvent, SafeguardView, ScenarioContext
from effectshield.safeguards.common.engine import (
    FB_VALIDATED,
    TAU_MS,
    CapHit,
    Ctx,
    EffectSafeguard,
)


@dataclass(frozen=True, slots=True)
class Plan:
    lo: SimMs
    hi: SimMs
    actions: tuple[CatalogAction, ...]
    made_t: SimMs


class B3(EffectSafeguard):
    name = "b3"
    section = "b3"

    def reset(self, ctx: ScenarioContext) -> None:
        super().reset(ctx)
        self.horizon = max(1, int(self.own.get("horizon", 2)))
        self.terminal_set = bool(self.own.get("terminal_set", True))
        self.plan: Plan | None = None
        self.ever_planned = False

    def _wins(self, c: Ctx, effects: tuple[Effect, ...]) -> bool:
        if self.terminal_set:
            p = self._predict(c, effects, until=None, settle=True)
            return p.safe and p.settled
        return self._predict(c, effects, until=c.now + self.horizon * TAU_MS).safe

    def _verify(self, c: Ctx, effects: tuple[Effect, ...], *, commit: bool) -> bool:
        extra = effects[len(c.pending) :]
        found: Plan | None = None
        if self._wins(c, effects):
            found = Plan(c.now, c.now, (), c.now)
        else:
            for j in range(1, self.horizon + 1):
                for cand in self.candidates:
                    lo, hi = self._tick_window(c, self._clear_time(c, cand, extra), j)
                    if self._wins(c, effects + self._effects_of(cand, lo, hi)):
                        found = Plan(lo, hi, cand, c.now)
                        break
                if found is not None:
                    break
        if found is None:
            return False
        if commit:
            self.plan = found
            self.ever_planned = True
        return True

    def _noop_unsafe(self, c: Ctx) -> tuple[tuple[Command, ...], bool]:
        if self.plan is not None:
            return (), False  # the stored plan still stands; it is executed at its tick
        return super()._noop_unsafe(c)

    def on_event(self, ev: MediatorEvent, view: SafeguardView) -> Sequence[Command]:
        if not self._recheck_due(ev, view):
            return ()
        c = self._begin(view)
        self._new_mismatch(c)
        try:
            if self._verify(c, c.pending, commit=True):
                return ()
        except CapHit:
            pass
        plan = self.plan
        if plan is not None:
            if c.now < plan.lo:
                return ()
            self.plan = None
            acts = tuple(a for a in plan.actions if self._needed(c, a))
            return self._fallback_commands(c, dedupe=False, cand=acts, outcome=FB_VALIDATED)
        self._predicts = 0
        return self._fallback_commands(c, dedupe=True)
