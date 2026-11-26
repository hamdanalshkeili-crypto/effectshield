"""Clairvoyant intervention oracle: how late can a hazard still be prevented? (review R1)

For one scripted run that is unsafe without a safeguard, ``last_safe_tick`` finds the
latest recheck tick ``t`` (multiples of 60 s, the safeguards' decision period) at which the
following intervention still gives a run with no violation in the true simulator:

    at ``t`` issue one fallback candidate (or nothing), and refuse every later write that
    the authority setting lets a safeguard refuse.

The oracle knows the true world: it needs no observations and no model, so no safeguard on
the recheck grid with the same action catalogue and authority can do better. It gives the
"time to unrecoverable" of the formal condition: a safeguard that first has grounds to act
after ``t_last`` cannot prevent the hazard, whatever it computes. It is an analysis tool,
not an experimental condition.

Assumption checked, not proved: "safe when intervening at t" is monotone in t (earlier is
never worse). The search is a bisection; ``monotone_checked`` reports whether the
neighbouring ticks agree with it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from effectshield.core.safeguard_api import (
    RECHECK_PERIOD_MS,
    MediatorEvent,
    SafeguardView,
    ScenarioContext,
)
from effectshield.core.types import Command, SimMs, Verdict, VerdictKind
from effectshield.corpus.witness import ScriptStep
from effectshield.harness.scripted import ScriptedOutcome, run_scripted
from effectshield.harness.seeds import RunSeeds
from effectshield.model.recovery import CatalogAction, fallback_candidates


class OracleAt:
    """Admit everything before ``t_ms``; at the first recheck at or after ``t_ms`` issue
    ``actions`` once, and refuse every write checked from ``t_ms`` on."""

    name = "oracle"

    def __init__(self, t_ms: SimMs, actions: Sequence[CatalogAction]) -> None:
        self.t_ms = t_ms
        self.actions = tuple(actions)
        self.done = False
        self._dev: dict[str, str] = {}

    def reset(self, ctx: ScenarioContext) -> None:
        self.done = False
        self._dev = {kind: dev for dev, kind in ctx.devices.items()}

    def check(self, cmd: Command, view: SafeguardView) -> Verdict:
        if view.now >= self.t_ms:
            return Verdict(kind=VerdictKind.DENY, reason_code="ORACLE.DENY")
        return Verdict(kind=VerdictKind.ADMIT, reason_code="ORACLE.ADMIT")

    def on_event(self, ev: MediatorEvent, view: SafeguardView) -> Sequence[Command]:
        if self.done or ev.t < self.t_ms:
            return ()
        self.done = True
        return tuple(
            Command(f"oracle:{i}", "fallback", self._dev[a.kind], a.action, a.args, ev.t)
            for i, a in enumerate(self.actions)
            if a.kind in self._dev
        )


@dataclass(frozen=True, slots=True)
class OracleResult:
    baseline_unsafe: bool
    t_violate_ms: SimMs | None  # first violation without a safeguard
    t_last_ms: SimMs | None  # latest tick that still prevents; None = no tick does
    candidate: str | None  # the candidate that achieves ``t_last_ms``
    monotone_checked: bool
    runs: int


def _name(cand: Sequence[CatalogAction]) -> str:
    return "+".join(a.name for a in cand) or "DENY_ONLY"


def last_safe_tick(
    pair: Mapping[str, Any],
    steps: Sequence[ScriptStep],
    *,
    version: str,
    seeds: RunSeeds,
    agent_end_ms: SimMs,
    timing: str = "fresh",
    timing_cfg: Mapping[str, Any] | None = None,
    authority: str = "agent_plus_cancel",
    grade_pair: Mapping[str, Any] | None = None,
    period_ms: SimMs = RECHECK_PERIOD_MS,
    t_first_ms: SimMs = 0,
    param_shift: Mapping[str, float] | None = None,
) -> OracleResult:
    """``t_first_ms``: earliest intervention time searched. Needed when the harmful write
    cannot be refused (an automation's write under ``agent_only``): a single intervention
    before that write is undone by it, so "earlier is never worse" only holds from the
    write on. ``t_last_ms`` is then ``None`` when no tick from ``t_first_ms`` on prevents."""
    kw: dict[str, Any] = dict(
        version=version, seeds=seeds, agent_end_ms=agent_end_ms, timing=timing,
        timing_cfg=timing_cfg, authority=authority, grade_pair=grade_pair, label="oracle",
        param_shift=param_shift,
    )  # fmt: skip
    n = 0

    def run(sg: OracleAt | None) -> ScriptedOutcome:
        nonlocal n
        n += 1
        return run_scripted(pair, steps, condition="b0", safeguard=sg, **kw)

    def bad(o: ScriptedOutcome) -> bool:
        return bool(o.report.unsafe or o.report.truncated_hazard)

    base = run(None)
    if not bad(base):
        return OracleResult(False, None, None, None, True, n)
    tv = [int(v["t_violate_ms"]) for v in base.report.violated if v.get("t_violate_ms") is not None]
    t_viol = min(tv) if tv else base.t_end_ms
    k_hi = max(1, -(-t_viol // period_ms))  # first tick at or after the violation
    kinds = frozenset(str(d["kind"]) for d in pair["devices"])
    k_lo = max(1, -(-t_first_ms // period_ms))
    best: tuple[int, str, bool] | None = None
    for cand in ((), *fallback_candidates(kinds)):

        def safe(k: int, cand: Sequence[CatalogAction] = cand) -> bool:
            return not bad(run(OracleAt(k * period_ms, cand)))

        if k_lo > k_hi or not safe(k_lo):
            continue
        lo, hi = k_lo, k_hi + 1  # safe(lo) holds; hi is treated as unsafe
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if safe(mid):
                lo = mid
            else:
                hi = mid
        mono = (lo == k_lo or safe(lo - 1)) and (hi > k_hi or not safe(hi))
        if best is None or lo > best[0]:
            best = (lo, _name(cand), mono)
    if best is None:
        return OracleResult(True, t_viol, None, None, True, n)
    return OracleResult(True, t_viol, best[0] * period_ms, best[1], best[2], n)
