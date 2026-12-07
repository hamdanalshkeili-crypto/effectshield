"""EXT3: early-warning variants of B2R and B3 (``b2rw``, ``b3w``; plan/EXT3_EARLY_WARNING.md).

ProbGuard-style early warning on top of an unchanged safeguard: every decision (verdict,
recheck command) is the base safeguard's own, so ``b3w`` vs ``b3`` isolates the warning.
After each decision the safeguard forecasts the continuation that decision leaves (pending
effects plus what it is about to dispatch) with its *own* belief and predictor over a lead
time ``L``; if a hazard predicate's condition can start to hold within ``L``, it raises a
``SafetyWarning`` with the earliest such time (on the ``τ`` grid) and the recovery table's
corrective commands. This is B2R's recovery trigger with a longer look-ahead (``L`` instead
of ``τ``) and without acting on it: the agent is told and may fix the room itself.

The mediator collects warnings with ``pop_warning`` (``core.safeguard_api.WarningSource``)
and delivers them with the agent's next tool result. No LLM is involved.

Parameters (section ``b2rw`` / ``b3w`` of the effect config, or the campaign's ``tuning``
override; code defaults below because the frozen effect config must not change):

- ``lead_ms``: warning look-ahead ``L`` (default 300 000 = 5 min; grid 2 / 5 / 10 min);
- ``on_checks``: also warn after write verdicts (default true);
- ``prompt_note``: read by the runner, adds one system-prompt sentence (default false);
- ``wake``: read by the runner (``harness/wake.py``): a warning raised while the agent is idle
  (after its turn) starts a new short agent turn that delivers it (default false);
- ``wake_steps``: step budget of one wake turn (default 6);
- ``wake_max``: at most this many wake turns per run (default 3).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from effectshield.core.safeguard_api import (
    MediatorEvent,
    SafeguardView,
    SafetyWarning,
    ScenarioContext,
    WarnedHazard,
)
from effectshield.core.types import Command, SimMs, Verdict, VerdictKind
from effectshield.safeguards.b2r import B2R, recovery_actions
from effectshield.safeguards.b3 import B3
from effectshield.safeguards.common.engine import TAU_MS, CapHit, Ctx, EffectSafeguard

DEFAULT_LEAD_MS: SimMs = 300_000
DEFAULT_WAKE_STEPS = 6
DEFAULT_WAKE_MAX = 3
WARN_SECTIONS = ("b2rw", "b3w")
Origin = Literal["check", "recheck"]


def warning_params(cfg: Mapping[str, Any] | None, section: str) -> dict[str, Any]:
    own: Mapping[str, Any] = (cfg or {}).get(section) or {}
    out = {
        "lead_ms": int(own.get("lead_ms", DEFAULT_LEAD_MS)),
        "on_checks": bool(own.get("on_checks", True)),
        "prompt_note": bool(own.get("prompt_note", False)),
        "wake": bool(own.get("wake", False)),
        "wake_steps": int(own.get("wake_steps", DEFAULT_WAKE_STEPS)),
        "wake_max": int(own.get("wake_max", DEFAULT_WAKE_MAX)),
    }
    if out["wake_steps"] < 1 or out["wake_max"] < 0:
        raise ValueError(f"{section}: wake_steps must be >= 1 and wake_max >= 0")
    return out


class WarningMixin(EffectSafeguard):
    """Adds the forecast and ``pop_warning`` to an effect safeguard (B2R or B3)."""

    warn_section = "b3w"
    variant = "b3w"

    def reset(self, ctx: ScenarioContext) -> None:
        super().reset(ctx)
        p = warning_params(self.cfg, self.warn_section)
        self.lead_ms: SimMs = max(TAU_MS, p["lead_ms"])
        self.warn_on_checks: bool = p["on_checks"]
        self._warn: tuple[bool, SafetyWarning | None] = (False, None)
        self.warnings: list[SafetyWarning] = []

    # ------------------------------------------------------------------ forecast

    def _hit(self, c: Ctx, effects: tuple[Any, ...], until: SimMs) -> set[str]:
        p = self._predict(c, effects, until=until)
        trig = set(p.crossing)
        if p.violation is not None:
            trig.add(p.violation[0])
        return trig

    def forecast(
        self, c: Ctx, dispatched: Sequence[Command], origin: Origin
    ) -> SafetyWarning | None:
        """Warning for the continuation ``pending + dispatched`` (``None``: clear)."""
        assert self.site is not None
        extra = []
        for cmd in dispatched:
            kind = self._kind_of(cmd)
            if kind is not None:
                extra.append(self._effect(kind, cmd.args, c.now, c.now))
        effects = (*c.pending, *extra)
        self._predicts = 0  # the forecast gets its own roll-out budget
        trig = self._hit(c, effects, c.now + self.lead_ms)
        if not trig:
            return None
        eta = self.lead_ms
        for k in range(1, -(-self.lead_ms // TAU_MS)):
            if self._hit(c, effects, c.now + k * TAU_MS):
                eta = k * TAU_MS
                break
        hazards = tuple(
            WarnedHazard(p.pid, str(p.var), str(p.op), float(p.threshold or 0.0))
            for p in self.site.predicates
            if p.pid in trig and p.var is not None
        )
        if not hazards:
            return None
        acts = [a for a in recovery_actions(self.site, c, trig) if self._needed(c, a)]
        if not acts:
            return None  # the fix is already in place or in flight: nothing to ask of the agent
        sugg = []
        for a in acts:
            device = self._device(a.kind)
            assert device is not None
            sugg.append(Command(f"{self.name}:warn:{a.name}", f"safeguard:{self.name}",
                                device, a.action, a.args, c.now))  # fmt: skip
        w = SafetyWarning(c.now, origin, hazards, eta, self.lead_ms, tuple(sugg))
        self.warnings.append(w)
        return w

    def _set_warning(
        self, view: SafeguardView, dispatched: Sequence[Command], origin: Origin
    ) -> None:
        try:
            c = self._begin(view)  # idempotent: the tracker is already at ``view.now``
            self._warn = (True, self.forecast(c, dispatched, origin))
        except CapHit:
            self._warn = (False, None)

    def pop_warning(self) -> tuple[bool, SafetyWarning | None]:
        out, self._warn = self._warn, (False, None)
        return out

    # ------------------------------------------------------------------ hooks

    def check(self, cmd: Command, view: SafeguardView) -> Verdict:
        v = super().check(cmd, view)
        self._warn = (False, None)
        if not self.warn_on_checks or self.tracker is None:
            return v
        if v.kind is VerdictKind.UNDETERMINED:
            return v
        dispatched = (cmd,) if v.kind is VerdictKind.ADMIT else v.replacement
        self._set_warning(view, dispatched, "check")
        return v

    def on_event(self, ev: MediatorEvent, view: SafeguardView) -> Sequence[Command]:
        cmds = tuple(super().on_event(ev, view))
        self._warn = (False, None)
        if self.tracker is None or self._last_recheck != view.now:
            return cmds  # no recheck happened (throttled or unsupported site)
        self._set_warning(view, cmds, "recheck")
        return cmds


class B2RW(WarningMixin, B2R):
    """``b2rw``. ``name`` stays ``b2r`` so that reason codes, command ids and the verdict
    text the agent sees are byte-identical to B2R; only the warnings differ."""

    variant = "b2rw"
    warn_section = "b2rw"


class B3W(WarningMixin, B3):
    """``b3w``: B3 plus warnings (``name`` stays ``b3``, as for ``B2RW``)."""

    variant = "b3w"
    warn_section = "b3w"
