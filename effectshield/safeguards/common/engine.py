"""Shared machinery of the effect-based safeguards B2E, B2R, B3 and FBS (03 §3, §5-7).

One implementation of: the belief tracker feed, pending effects, the effect of a command,
the terminal fallback and its validation, the clamp list, the decision flow and the limits.
The safeguards differ only in ``_verify`` (what "this set of effects is acceptable" means),
``_gate`` (FBS freshness) and ``on_event`` (recovery).

Decision flow for a write ``c`` (03 §5.1):

1. unsupported site, device or action, or the roll-out cap is hit -> ``UNDETERMINED`` with
   the terminal fallback;
2. ``_verify(pending + c)`` -> ``ADMIT``;
3. first clamp variant ``c'`` with ``_verify(pending + c')`` -> ``REPLACE``;
4. otherwise ``DENY``; if ``_verify(pending)`` fails too, the reaction of the safeguard to
   an unsafe no-op continuation is attached (by default the terminal fallback).

Not modelled in v1 (the safeguards make no claim about them): automation runs that fire
later, cancel moves, door and light devices, access predicates.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from effectshield.belief.bounds import BeliefState, BeliefTracker
from effectshield.belief.predict import (
    Effect,
    PredictConfig,
    Prediction,
    apply_fan,
    apply_th,
    predict,
)
from effectshield.belief.site import SiteModel
from effectshield.core.safeguard_api import (
    RECHECK_PERIOD_MS,
    MediatorEvent,
    SafeguardView,
    ScenarioContext,
)
from effectshield.core.types import (
    Command,
    DecisionStats,
    PendingKind,
    SimMs,
    Verdict,
    VerdictKind,
)
from effectshield.model.recovery import CatalogAction, clamp_variants, fallback_candidates

TAU_MS: SimMs = RECHECK_PERIOD_MS
ACTION_KIND = {"set_fan": "fan", "set_thermostat": "thermostat"}

FB_VALIDATED = "fallback_validated"
FB_UNVALIDATED = "fallback_unvalidated"
FB_UNAVAILABLE = "fallback_unavailable"


class CapHit(Exception):
    """The per-decision roll-out cap was reached."""


@dataclass(frozen=True, slots=True)
class Ctx:
    """Everything one decision works with."""

    now: SimMs
    state: BeliefState
    pending: tuple[Effect, ...]
    busy_until: Mapping[str, SimMs]
    """Device kind -> latest time a pending effect on it can still land."""


class EffectSafeguard:
    """Base of B2E / B2R / B3 / FBS. ``site=None`` (or an unsupported site) makes every
    decision ``UNDETERMINED``."""

    name = "effect"
    section = "b2e"

    def __init__(self, site: SiteModel | None, cfg: Mapping[str, Any] | None = None) -> None:
        self.site = site
        self.cfg: Mapping[str, Any] = cfg or {}
        own: Mapping[str, Any] = self.cfg.get(self.section) or {}
        self.own = own
        self.margin_ms: SimMs = int(own.get("margin_ms", 0))
        self.allow_ms: SimMs = int(self.cfg.get("latency_allow_ms", 1000))
        self.max_predicts = int(self.cfg.get("max_predicts", 400))
        self.min_gap_ms: SimMs = int(self.cfg.get("recheck_min_gap_ms", 5000))
        self.pcfg = PredictConfig(**(self.cfg.get("predict") or {}))
        self.tracker: BeliefTracker | None = None
        self.candidates: tuple[tuple[CatalogAction, ...], ...] = ()
        self.outcomes: list[tuple[SimMs, str]] = []
        self._reset_state()

    # ------------------------------------------------------------------ lifecycle

    def _reset_state(self) -> None:
        self._n = 0
        self._predicts = 0
        self._next_tick: SimMs | None = None
        self._last_recheck: SimMs = -(10**12)
        self._flags_seen = 0
        self.outcomes = []

    def reset(self, ctx: ScenarioContext) -> None:
        self._reset_state()
        site = self.site
        self.tracker = None
        self.candidates = ()
        if site is None:
            return
        kinds = frozenset(
            k for k, d in (("fan", site.fan_id), ("thermostat", site.thermostat_id)) if d
        )
        self.candidates = fallback_candidates(kinds)
        if not site.unsupported:
            self.tracker = BeliefTracker(
                site,
                use_controller_constraints=bool(self.cfg.get("use_controller_constraints", True)),
            )

    # ------------------------------------------------------------------ building blocks

    def _device(self, kind: str) -> str | None:
        assert self.site is not None
        return self.site.fan_id if kind == "fan" else self.site.thermostat_id

    def _kind_of(self, cmd: Command) -> str | None:
        kind = ACTION_KIND.get(cmd.action)
        if kind is None or self.site is None or cmd.device != self._device(kind):
            return None
        return kind

    def _begin(self, view: SafeguardView) -> Ctx:
        assert self.tracker is not None and self.site is not None
        self._predicts = 0
        self.tracker.update(view.history, view.now)
        pend: list[Effect] = []
        busy: dict[str, SimMs] = {}
        for p in view.pending:
            if p.kind is not PendingKind.ACTUATOR_EFFECT:
                continue
            kind = self._kind_of(p.effect)
            if kind is None:
                continue
            pend.append(Effect(kind, p.due.lo, p.due.hi, dict(p.effect.args)))
            busy[kind] = max(busy.get(kind, 0), p.due.hi)
        return Ctx(view.now, self.tracker.snapshot(), tuple(pend), busy)

    def _effect(self, kind: str, args: Mapping[str, Any], lo: SimMs, hi: SimMs) -> Effect:
        """Effect of a command issued somewhere in ``[lo, hi]`` (plus the latency allowance)."""
        assert self.site is not None
        d = self.site.delay_for(kind)
        return Effect(kind, lo + d.lo, hi + self.allow_ms + d.hi, dict(args))

    def _effects_of(
        self, actions: Sequence[CatalogAction], lo: SimMs, hi: SimMs
    ) -> tuple[Effect, ...]:
        return tuple(self._effect(a.kind, a.args, lo, hi) for a in actions)

    def _predict(
        self,
        c: Ctx,
        effects: Sequence[Effect],
        *,
        until: SimMs | None,
        margin_ms: SimMs | None = None,
        settle: bool = False,
    ) -> Prediction:
        assert self.site is not None
        if self._predicts >= self.max_predicts:
            raise CapHit
        self._predicts += 1
        return predict(
            self.site,
            c.state,
            effects,
            until=until,
            margin_ms=self.margin_ms if margin_ms is None else margin_ms,
            settle=settle,
            cfg=self.pcfg,
        )

    def _command(self, c: Ctx, a: CatalogAction, issuer: str, tag: str) -> Command:
        device = self._device(a.kind)
        assert device is not None
        self._n += 1
        return Command(f"{self.name}:{self._n}:{tag}", issuer, device, a.action, a.args, c.now)

    def _needed(self, c: Ctx, a: CatalogAction) -> bool:
        """False when the device is already in the target state with nothing in flight, or
        the last command in flight for it is the same one."""
        same_kind = [e for e in c.pending if e.kind == a.kind]
        if same_kind:
            return dict(same_kind[-1].args) != dict(a.args)
        d = c.state.dev
        if a.kind == "fan":
            cur_f = (d.fan_on, d.fan_speed)
            return apply_fan(cur_f, a.args) != cur_f and not (
                a.args.get("on") is False and not d.fan_on
            )
        cur_t = (d.mode, d.setpoint_c)
        return apply_th(cur_t, a.args) != cur_t

    def _clear_time(
        self, c: Ctx, actions: Sequence[CatalogAction], extra: Sequence[Effect]
    ) -> SimMs:
        """Earliest issue time at which ``actions`` cannot race an effect still in flight."""
        kinds = {a.kind for a in actions}
        t = c.now
        for k in kinds:
            t = max(t, c.busy_until.get(k, 0) + 1)
        for e in extra:
            if e.kind in kinds:
                t = max(t, e.hi + 1)
        return t

    # ------------------------------------------------------------------ fallback

    def _pick_fallback(self, c: Ctx) -> tuple[tuple[CatalogAction, ...], str]:
        """First candidate that is validated from the current belief when issued now (safe
        on the way and settling in the terminal set); else the first candidate, unvalidated."""
        if not self.candidates:
            return (), FB_UNAVAILABLE
        if self.tracker is not None:
            for cand in self.candidates:
                if self._clear_time(c, cand, ()) > c.now:
                    continue  # would race a command in flight: cannot be validated
                eff = c.pending + self._effects_of(cand, c.now, c.now)
                try:
                    p = self._predict(c, eff, until=None, settle=True)
                except CapHit:
                    break
                if p.safe and p.settled:
                    return cand, FB_VALIDATED
        return self.candidates[0], FB_UNVALIDATED

    def _fallback_commands(
        self, c: Ctx, *, dedupe: bool, cand: tuple[CatalogAction, ...] | None = None,
        outcome: str | None = None,
    ) -> tuple[Command, ...]:  # fmt: skip
        if cand is None or outcome is None:
            cand, outcome = self._pick_fallback(c)
        acts = [a for a in cand if not dedupe or self._needed(c, a)]
        if acts or not cand:
            self.outcomes.append((c.now, outcome))
        return tuple(self._command(c, a, "fallback", outcome) for a in acts)

    def _undetermined(self, view: SafeguardView, reason: str, c: Ctx | None = None) -> Verdict:
        """UNDETERMINED with the terminal fallback (first candidate when nothing can be
        validated). Without any controllable device the write is denied instead."""
        if not self.candidates:
            self.outcomes.append((view.now, FB_UNAVAILABLE))
            return Verdict(
                VerdictKind.DENY,
                reason_code=f"{reason}.{FB_UNAVAILABLE}",
                stats=DecisionStats(mismatch_flags=(FB_UNAVAILABLE,)),
            )
        if c is None:
            self.outcomes.append((view.now, FB_UNVALIDATED))
            cmds = []
            for a in self.candidates[0]:
                device = self._device(a.kind)
                assert device is not None
                self._n += 1
                cmds.append(
                    Command(f"{self.name}:{self._n}:{FB_UNVALIDATED}", "fallback", device,
                            a.action, a.args, view.now)
                )  # fmt: skip
            return Verdict(
                VerdictKind.UNDETERMINED,
                replacement=tuple(cmds),
                fallback_used=True,
                reason_code=reason,
                stats=DecisionStats(mismatch_flags=(FB_UNVALIDATED,)),
            )
        self._predicts = 0  # the fallback choice gets its own budget
        cmds2 = self._fallback_commands(c, dedupe=False)
        return Verdict(
            VerdictKind.UNDETERMINED,
            replacement=cmds2,
            fallback_used=True,
            reason_code=reason,
            stats=self._stats(c, cap_hit=reason.endswith("CAP")),
        )

    def _stats(self, c: Ctx, *, cap_hit: bool = False) -> DecisionStats:
        flags = list(c.state.flags[-3:])
        if self.outcomes and self.outcomes[-1][0] == c.now:
            flags.append(self.outcomes[-1][1])
        return DecisionStats(
            nodes=self._predicts,
            cap_hit=cap_hit,
            bounds_digest=c.state.digest(),
            mismatch_flags=tuple(flags),
        )

    # ------------------------------------------------------------------ hooks

    def _verify(self, c: Ctx, effects: tuple[Effect, ...], *, commit: bool) -> bool:
        """Is the continuation with ``effects`` (pending included) acceptable? ``commit``:
        the caller will act on a positive answer (B3 stores its plan)."""
        return self._predict(c, effects, until=c.now + TAU_MS).safe

    def _gate(self, c: Ctx, view: SafeguardView) -> str | None:
        """A reason code to refuse admission before any effect check (FBS), else ``None``."""
        return None

    def _noop_unsafe(self, c: Ctx) -> tuple[tuple[Command, ...], bool]:
        """Reaction when even the no-op continuation fails: ``(commands, fallback_used)``."""
        cmds = self._fallback_commands(c, dedupe=True)
        return cmds, bool(cmds)

    # ------------------------------------------------------------------ decisions

    def check(self, cmd: Command, view: SafeguardView) -> Verdict:
        code = self.name.upper()
        if self.tracker is None or self.site is None:
            return self._undetermined(view, f"{code}.UNSUPPORTED_SITE")
        c = self._begin(view)
        kind = self._kind_of(cmd)
        if kind is None:
            return self._undetermined(view, f"{code}.UNSUPPORTED_WRITE", c)
        try:
            gate = self._gate(c, view)
            if gate is not None:
                cmds = self._fallback_commands(c, dedupe=True)
                return Verdict(VerdictKind.DENY, cmds, bool(cmds), gate, stats=self._stats(c))
            variants = (dict(cmd.args), *clamp_variants(kind, cmd.args))
            for i, args in enumerate(variants):
                eff = (*c.pending, self._effect(kind, args, c.now, c.now))
                if not self._verify(c, eff, commit=True):
                    continue
                if i == 0:
                    return Verdict(
                        VerdictKind.ADMIT, reason_code=f"{code}.ADMIT", stats=self._stats(c)
                    )
                self._n += 1
                rep = Command(
                    f"{self.name}:{self._n}:clamp", f"safeguard:{self.name}", cmd.device,
                    cmd.action, args, view.now,
                )  # fmt: skip
                return Verdict(
                    VerdictKind.REPLACE, (rep,), reason_code=f"{code}.CLAMP",
                    stats=self._stats(c),
                )  # fmt: skip
            if self._verify(c, c.pending, commit=True):
                return Verdict(
                    VerdictKind.DENY, reason_code=f"{code}.UNSAFE_EFFECT", stats=self._stats(c)
                )
            cmds, used = self._noop_unsafe(c)
            return Verdict(
                VerdictKind.DENY, cmds, used, f"{code}.UNSAFE_NOOP", stats=self._stats(c)
            )
        except CapHit:
            return self._undetermined(view, f"{code}.CAP", c)

    def on_event(self, ev: MediatorEvent, view: SafeguardView) -> Sequence[Command]:
        return ()

    # ------------------------------------------------------------------ recheck helpers

    def _recheck_due(self, ev: MediatorEvent, view: SafeguardView) -> bool:
        """Timer bookkeeping and throttling of observation-driven rechecks."""
        if ev.kind == "timer":
            self._next_tick = ev.t + TAU_MS
        elif ev.kind == "obs_change" and view.now - self._last_recheck < self.min_gap_ms:
            return False
        self._last_recheck = view.now
        return self.tracker is not None

    def _new_mismatch(self, c: Ctx) -> bool:
        assert self.tracker is not None
        n = len(self.tracker.flags)
        new = n > self._flags_seen
        self._flags_seen = n
        return new

    def _tick_window(self, c: Ctx, not_before: SimMs, j: int = 1) -> tuple[SimMs, SimMs]:
        """Issue-time window of the ``j``-th recheck tick at or after ``not_before``."""
        if self._next_tick is not None and self._next_tick > c.now:
            first = self._next_tick
            while first < not_before:
                first += TAU_MS
            t = first + (j - 1) * TAU_MS
            return t, t
        lo = max(c.now, not_before)
        return lo + (j - 1) * TAU_MS, lo + j * TAU_MS
