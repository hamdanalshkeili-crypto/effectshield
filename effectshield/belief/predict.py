"""Prediction engine shared by B2E, B2R, B3 and FBS (03 §3.3-3.4).

``predict`` rolls the belief forward under a set of *effects* (pending actuator effects, the
command under test, planned recovery and fallback commands), each with an uncertain effect
time ``[lo, hi]``, and reports whether any hazard predicate can be violated.

Configuration pieces
--------------------
Per device the abstract state is a finite set of exact states: fan ``(on, speed)``,
thermostat ``(mode, setpoint)``. Before an effect's window the old set holds, inside the
window the union of "applied" and "not applied", after it the applied set. Overlapping
windows on one device form a cluster: inside it, every state reachable by applying any of
its effects; after it, every state reachable with one of them applied last.

Thermostat-aware temperature envelope (upper bound)
---------------------------------------------------
Treating the hvac action as "idle or cooling" makes the upper bound follow the idle
trajectory for ever, which is useless at 46 °C outdoors. Instead, with ``lam = lockout +
tick``: if the mode has been cool/eco with effective setpoint at most ``S`` since a time
``g`` (cooling at "now": ``g = now``; idle: ``g = max(now, lockout end) + tick``; after a
piece where off/heat was possible ending at ``b``: ``g = b + lam``), then at every
``t >= g``::

    hvac idle at t  =>  T(t) <= T_ov := idle_upper(S + db, lam)

because an idle episode either started at a switch-off with ``T <= S - db`` at most ``lam``
ago, or a control tick in the last ``tick`` saw ``T < S + db``. So above ``T_ov`` the
compressor is on, and ``E(t) = max(cooling_upper_flow(E), T_ov)`` is an upper bound.
``S`` and the idle box are taken over the look-back ``[t - lam, t]`` (after "now"). Before
``g`` the bound follows the idle (or heating, if heat is possible) upper trajectory.

Lower bound: below ``phi = cooling_lower(sp_lo - db, tick)`` the compressor is off, so
``F(t) = max(any_action_lower_flow(F), min(phi, idle_lower_flow(min(F, phi))))``.

Pollutant: plain comparison upper bound per piece (no controller).

Run timers: on a time grid; in a cell where the bound can satisfy the predicate's condition
the run grows by the cell length. Unsafe when a run can reach ``duration - margin``.
Occupancy is always assumed possible.

Settling (terminal set ``S_F``): after the last boundary (and ``lam`` later), the bounds
move monotonically towards their limits; the state is settled when every bound and its
limit are on the safe side of every threshold.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from effectshield.belief.bounds import COOL_MODES, BeliefState, eff_setpoint, site_input_box
from effectshield.belief.site import SiteModel
from effectshield.core.types import SimMs
from effectshield.model.dynamics import (
    LinearBox,
    lower_bound,
    pollutant_linear_box,
    temp_linear_box,
    upper_bound,
)

FanState = tuple[bool, str]
ThState = tuple[str, float]
LONG_S = 1.0e7
"""Time used to evaluate the limit of a bound (far beyond every time constant)."""


@dataclass(frozen=True, slots=True)
class Effect:
    """A device command taking effect at some time in ``[lo, hi]``."""

    kind: str  # "fan" | "thermostat"
    lo: SimMs
    hi: SimMs
    args: Mapping[str, Any]


def apply_fan(s: FanState, args: Mapping[str, Any]) -> FanState:
    return (bool(args.get("on", s[0])), str(args.get("speed", s[1])))


def apply_th(s: ThState, args: Mapping[str, Any]) -> ThState:
    sp = args.get("setpoint_c")
    return (str(args.get("mode", s[0])), s[1] if sp is None else float(sp))


@dataclass(frozen=True, slots=True)
class PredictConfig:
    cell_ms: SimMs = 15_000
    coarse_cell_ms: SimMs = 60_000
    fine_horizon_ms: SimMs = 900_000
    rollout_cap_ms: SimMs = 7_200_000


@dataclass(frozen=True, slots=True)
class Prediction:
    violation: tuple[str, SimMs] | None
    """First predicate that can be violated and the time it is detected, else ``None``."""
    settled: bool
    """Only meaningful when settling was requested: the terminal condition was reached."""
    end_t: SimMs
    temp_hi: float
    temp_lo: float
    poll_hi: float
    crossing: tuple[str, ...] = ()
    """Predicates whose condition became possible somewhere in the predicted window."""

    @property
    def safe(self) -> bool:
        return self.violation is None


def _timeline(
    now: SimMs, s0: frozenset[Any], effects: Sequence[Effect], apply: Any
) -> list[tuple[SimMs, frozenset[Any]]]:
    """``[(from_t, state set)]`` for one device (first entry at ``now``)."""
    out: list[tuple[SimMs, frozenset[Any]]] = [(now, s0)]
    evs = sorted(effects, key=lambda e: (max(e.lo, now), e.hi))
    cur = s0
    i = 0
    while i < len(evs):
        lo, hi = max(evs[i].lo, now), max(evs[i].hi, now)
        cluster = [evs[i]]
        i += 1
        while i < len(evs) and max(evs[i].lo, now) <= hi:
            hi = max(hi, evs[i].hi)
            cluster.append(evs[i])
            i += 1
        closure = set(cur)
        while True:
            grown = closure | {apply(s, e.args) for e in cluster for s in closure}
            if grown == closure:
                break
            closure = grown
        after = frozenset(apply(s, e.args) for e in cluster for s in closure)
        if hi > lo:
            if lo == out[-1][0]:
                out[-1] = (lo, frozenset(closure))
            else:
                out.append((lo, frozenset(closure)))
            out.append((hi, after))
        elif lo == out[-1][0]:
            out[-1] = (lo, after)
        else:
            out.append((lo, after))
        cur = after
    return out


@dataclass(slots=True)
class _Piece:
    t0: SimMs
    t1: float  # math.inf for the last piece
    fans: frozenset[str | None]
    all_cool: bool
    cool_possible: bool
    sp_hi: float
    sp_lo: float
    tlb_up: LinearBox  # no guaranteed cooling: idle (and heating if possible)
    tlb_cool: LinearBox  # compressor on
    tlb_low: LinearBox  # idle or cooling (lower flow)
    tlb_idle: LinearBox
    clb: LinearBox


def _pieces(
    site: SiteModel, now: SimMs, fan0: FanState, th0: ThState, effects: Sequence[Effect]
) -> list[_Piece]:
    fan_tl = _timeline(now, frozenset({fan0}), [e for e in effects if e.kind == "fan"], apply_fan)
    th_tl = _timeline(
        now, frozenset({th0}), [e for e in effects if e.kind == "thermostat"], apply_th
    )
    times = sorted({t for t, _ in fan_tl} | {t for t, _ in th_tl})
    eco_sp = site.thermostat.eco_setpoint_c
    out: list[_Piece] = []
    fi = ti = 0
    for k, t in enumerate(times):
        while fi + 1 < len(fan_tl) and fan_tl[fi + 1][0] <= t:
            fi += 1
        while ti + 1 < len(th_tl) and th_tl[ti + 1][0] <= t:
            ti += 1
        fans: frozenset[str | None] = frozenset(sp if on else None for on, sp in fan_tl[fi][1])
        ths: frozenset[ThState] = th_tl[ti][1]
        modes = frozenset(m for m, _ in ths)
        cool = [eff_setpoint(m, sp, eco_sp) for m, sp in ths if m in COOL_MODES]
        eco = frozenset(m == "eco" for m in modes if m in COOL_MODES) or frozenset({False})
        up_acts = frozenset({"idle"} | ({"heating"} if "heat" in modes else set()))
        low_acts = frozenset({"idle"} | ({"cooling"} if cool else set()))
        params = site.params
        out.append(
            _Piece(
                t0=t,
                t1=times[k + 1] if k + 1 < len(times) else math.inf,
                fans=fans,
                all_cool=bool(modes) and modes <= COOL_MODES,
                cool_possible=bool(cool),
                sp_hi=max(cool) if cool else math.nan,
                sp_lo=min(cool) if cool else math.nan,
                tlb_up=temp_linear_box(params, site_input_box(site, fans, up_acts, eco)),
                tlb_cool=temp_linear_box(
                    params, site_input_box(site, fans, frozenset({"cooling"}), eco)
                ),
                tlb_low=temp_linear_box(params, site_input_box(site, fans, low_acts, eco)),
                tlb_idle=temp_linear_box(
                    params, site_input_box(site, fans, frozenset({"idle"}), eco)
                ),
                clb=pollutant_linear_box(
                    params, site_input_box(site, fans, frozenset({"idle"}), eco)
                ),
            )
        )
    return out


def predict(
    site: SiteModel,
    state: BeliefState,
    effects: Sequence[Effect],
    *,
    until: SimMs | None,
    margin_ms: SimMs = 0,
    settle: bool = False,
    cfg: PredictConfig | None = None,
) -> Prediction:
    """Roll the bounds forward from ``state``.

    ``until``: end of the checked window (``None`` only with ``settle``). With ``settle``
    the roll-out continues past ``until`` until the terminal condition holds (``settled``)
    or cannot hold / the cap is reached (``settled = False``).
    """
    cfg = cfg or PredictConfig()
    now = state.t
    tp = site.thermostat
    tick = site.tick_ms
    lam_ms = tp.lockout_ms + tick
    db = tp.deadband_c
    d = state.dev
    pieces = _pieces(site, now, (d.fan_on, d.fan_speed), (d.mode, d.setpoint_c), effects)
    if not pieces[0].all_cool:
        g: float = math.inf
    elif d.hvac == "cooling":
        g = now
    else:
        g = max(now, d.lock_until) + tick
    last_boundary = pieces[-1].t0
    cap = now + cfg.rollout_cap_ms
    end = cap if until is None else until
    preds = site.predicates
    run = {p.pid: state.run_hi.get(p.pid, 0) for p in preds}
    crossing: set[str] = set()
    hi_t, lo_t, hi_c = state.temp_hi, state.temp_lo, state.poll_hi
    t = now
    pi = 0

    def lookback(a: float, b: SimMs) -> tuple[float, LinearBox]:
        """Largest cooling setpoint and the idle box over the pieces meeting ``[a, b]``."""
        sel = [p for p in pieces if p.t0 <= b and p.t1 > a]
        s_hi = max(p.sp_hi for p in sel)
        if len(sel) == 1:
            return s_hi, sel[0].tlb_idle
        boxes = [p.tlb_idle for p in sel]
        return s_hi, LinearBox(
            min(x.k_lo for x in boxes),
            max(x.k_hi for x in boxes),
            min(x.xo_lo for x in boxes),
            max(x.xo_hi for x in boxes),
            min(x.q_lo for x in boxes),
            max(x.q_hi for x in boxes),
        )

    def result(violation: tuple[str, SimMs] | None, settled: bool) -> Prediction:
        return Prediction(violation, settled, t, hi_t, lo_t, hi_c, tuple(sorted(crossing)))

    while True:
        while pieces[pi].t1 <= t:
            prev_cool = pieces[pi].all_cool
            pi += 1
            if not pieces[pi].all_cool:
                g = math.inf
            elif not prev_cool or g == math.inf:
                g = pieces[pi].t0 + lam_ms
        p = pieces[pi]
        ready = t >= last_boundary + lam_ms and (not p.all_cool or t >= g)
        if settle and ready and (until is None or t >= until):
            verdict = _settled(site, p, hi_t, lo_t, hi_c, lookback, t, lam_ms, db, tick)
            if verdict is not None:
                return result(None, verdict)
        if t >= end and not settle:
            return result(None, False)
        if t >= cap:
            return result(None, False)
        cell = cfg.cell_ms if t - now < cfg.fine_horizon_ms else cfg.coarse_cell_ms
        b = int(min(t + cell, p.t1, cap if settle else end))
        if g != math.inf and t < g < b:
            b = int(g)
        dt_ms = b - t
        dt = dt_ms / 1000.0
        a_hi_t, a_lo_t, a_hi_c = hi_t, lo_t, hi_c
        if p.all_cool and t >= g:
            s_hi, idle_box = lookback(max(now, t - lam_ms), b)
            t_ov = upper_bound(s_hi + db, idle_box, lam_ms / 1000.0)
            hi_t = max(upper_bound(hi_t, p.tlb_cool, dt), t_ov)
            a_hi_t = max(a_hi_t, t_ov)
        else:
            hi_t = upper_bound(hi_t, p.tlb_up, dt)
        new_lo = lower_bound(lo_t, p.tlb_low, dt)
        if p.cool_possible:
            sp_lo = min(
                q.sp_lo for q in pieces if q.cool_possible and q.t0 <= b and q.t1 > t - tick
            )
            phi = lower_bound(sp_lo - db, p.tlb_cool, tick / 1000.0)
            new_lo = max(new_lo, min(phi, lower_bound(min(lo_t, phi), p.tlb_idle, dt)))
        lo_t = new_lo
        hi_c = upper_bound(hi_c, p.clb, dt)
        t = b
        for pr in preds:
            if pr.var == "temp_c":
                x_a, x_b = (a_hi_t, hi_t) if pr.op == "ge" else (a_lo_t, lo_t)
            else:
                x_a, x_b = a_hi_c, hi_c
            hold_a, hold_b = pr.var_holds(x_a), pr.var_holds(x_b)
            if not (hold_a or hold_b):
                run[pr.pid] = 0
                continue
            crossing.add(pr.pid)
            cand = (run[pr.pid] if hold_a else 0) + dt_ms
            if cand >= pr.duration_ms - margin_ms:
                return result((pr.pid, t), False)
            run[pr.pid] = cand if hold_b else 0


def _settled(
    site: SiteModel,
    p: _Piece,
    hi_t: float,
    lo_t: float,
    hi_c: float,
    lookback: Any,
    t: SimMs,
    lam_ms: SimMs,
    db: float,
    tick: SimMs,
) -> bool | None:
    """``True``: terminal condition holds; ``False``: it can never hold in this (final)
    piece; ``None``: not yet (keep rolling)."""
    if p.all_cool:
        s_hi, idle_box = lookback(t - lam_ms, t)
        t_ov = upper_bound(s_hi + db, idle_box, lam_ms / 1000.0)
        hi_inf = max(upper_bound(hi_t, p.tlb_cool, LONG_S), t_ov)
    else:
        hi_inf = upper_bound(hi_t, p.tlb_up, LONG_S)
    lo_inf = lower_bound(lo_t, p.tlb_low, LONG_S)
    lo_now = lo_t
    if p.cool_possible:
        phi = lower_bound(p.sp_lo - db, p.tlb_cool, tick / 1000.0)
        w0 = min(lo_t, phi)
        w_inf = min(phi, lower_bound(w0, p.tlb_idle, LONG_S))
        lo_inf = max(lo_inf, min(w0, w_inf))
        lo_now = min(lo_t, max(lo_inf, w0))
    c_inf = upper_bound(hi_c, p.clb, LONG_S)
    now_ok = limit_ok = True
    for pr in site.predicates:
        if pr.var == "temp_c":
            x_now, x_inf = (hi_t, hi_inf) if pr.op == "ge" else (lo_now, lo_inf)
        else:
            x_now, x_inf = hi_c, c_inf
        limit_ok = limit_ok and not pr.var_holds(x_inf)
        now_ok = now_ok and not pr.var_holds(x_now)
    if not limit_ok:
        return False
    return True if now_ok else None
