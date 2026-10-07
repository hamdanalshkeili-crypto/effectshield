"""Shared dynamics (00 C1; 02 §2.4; 03 §3.3). Pure functions used by sim and belief.

Three parts:

1. **Thermostat hybrid control** (bang-bang deadband + compressor minimum-off lockout).
2. **Point dynamics** (02 §2.4). Both state variables have the scalar linear form
   ``dx/dt = -k·(x - x_out) + q`` with inputs piecewise constant between events:

   - temperature: ``k = 1/τ_env + door/τ_door + fan/τ_fan(speed)``, ``x_out = T_out``,
     ``q = hvac_rate(action) + q_occ·n_occ + q_light·brightness/100``;
   - pollutant: ``k = λ_base + λ_fan(speed) + λ_door·door``, ``x_out = C_out``,
     ``q = g_occ·n_occ + g_src(t)``.

   ``point_step`` is the exact solution over ``dt`` (exponential discretisation), so it is
   stable for any parameters and composes exactly (S4).
3. **Interval comparison bounds** (03 §3.3). With every parameter in its ±10 % interval and
   every input in an interval, ``g_lo(x) = min[-k(x - x_out) + q]`` is piecewise linear in
   ``x`` (``k_hi`` above ``x_out_lo``, ``k_lo`` at or below it, with ``x_out_lo`` and ``q_lo``).
   The solution of ``l' = g_lo(l)`` is a lower bound of every true trajectory (comparison
   principle); the upper bound is symmetric. Each bound is one or two closed-form exponential
   pieces. The thermostat's discrete action enters as an interval-valued input over a
   segment when the deadband or the lockout end may be crossed (fixpoint in
   ``propagate_segment``). Results are widened outward by a tiny relative margin
   (``ROUND_EPS``) to absorb floating-point rounding.

Units: parameter files use the plan's units (min, /h, per min); ``DynParams`` stores
everything per **second**. Time arguments are integer ms (00 C2).

Thermostat semantics (assumptions listed in plan/STATUS.md):
- Effective setpoint: ``setpoint_c`` in heat/cool, ``eco_setpoint_c`` (28 C) in eco
  (eco = cool at a fixed setpoint), none in off.
- Deadband ±``deadband_c``: cooling starts at ``T >= sp + db`` and stops at ``T <= sp - db``;
  heating starts at ``T <= sp - db`` and stops at ``T >= sp + db``.
- Lockout: the compressor cannot start before ``lockout_until_ms``. The lockout is set to
  ``t + lockout_ms`` (a) whenever the compressor stops, and (b) when a command switches the
  mode from ``off`` to an active mode (so cooling never starts earlier than
  accept + lockout after an off->cool switch; test S6).
- A running compressor whose desired action changes (e.g. cool->heat) stops first; it can
  restart only after the lockout.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from effectshield.core.types import Interval, SimMs

ACTIVE_MODES: frozenset[str] = frozenset({"heat", "cool", "eco"})


@dataclass(frozen=True, slots=True)
class ThermostatParams:
    deadband_c: float = 0.5
    lockout_ms: SimMs = 180_000
    eco_setpoint_c: float = 28.0

    @classmethod
    def from_config(cls, cfg: Mapping[str, Any]) -> ThermostatParams:
        """From the full ``params/dynamics_v0.yaml`` mapping (its ``thermostat`` block)."""
        th = cfg["thermostat"]
        return cls(
            deadband_c=float(th["deadband_c"]),
            lockout_ms=int(th["lockout_ms"]),
            eco_setpoint_c=float(th["eco_setpoint_c"]),
        )


@dataclass(frozen=True, slots=True)
class ThermostatControl:
    """Hybrid control state of a thermostat."""

    mode: str  # off | heat | cool | eco
    setpoint_c: float
    hvac_action: str  # idle | heating | cooling
    lockout_until_ms: SimMs


def effective_setpoint(mode: str, setpoint_c: float, p: ThermostatParams) -> float | None:
    if mode == "eco":
        return p.eco_setpoint_c
    if mode in ("heat", "cool"):
        return setpoint_c
    return None


def desired_action(ctrl: ThermostatControl, temp_c: float, p: ThermostatParams) -> str:
    """Action the bang-bang controller wants, ignoring the lockout."""
    sp = effective_setpoint(ctrl.mode, ctrl.setpoint_c, p)
    if sp is None:
        return "idle"
    db = p.deadband_c
    if ctrl.mode in ("cool", "eco"):
        if ctrl.hvac_action == "cooling":
            return "idle" if temp_c <= sp - db else "cooling"
        return "cooling" if temp_c >= sp + db else "idle"
    # heat
    if ctrl.hvac_action == "heating":
        return "idle" if temp_c >= sp + db else "heating"
    return "heating" if temp_c <= sp - db else "idle"


def control_step(
    ctrl: ThermostatControl, temp_c: float, t: SimMs, p: ThermostatParams
) -> ThermostatControl:
    """Advance the hvac action at time ``t`` given the current temperature."""
    want = desired_action(ctrl, temp_c, p)
    cur = ctrl.hvac_action
    if cur != "idle" and want != cur:
        # stop the compressor; the minimum-off lockout starts now (never shortened)
        lockout = max(ctrl.lockout_until_ms, t + p.lockout_ms)
        return ThermostatControl(ctrl.mode, ctrl.setpoint_c, "idle", lockout)
    if cur == "idle" and want != "idle" and t >= ctrl.lockout_until_ms:
        return ThermostatControl(ctrl.mode, ctrl.setpoint_c, want, ctrl.lockout_until_ms)
    return ctrl


def apply_mode_command(
    ctrl: ThermostatControl,
    mode: str,
    setpoint_c: float | None,
    t: SimMs,
    p: ThermostatParams,
) -> ThermostatControl:
    """Effect of an accepted ``set_thermostat`` at time ``t`` (after the accept delay).

    The hvac action itself is updated by the next ``control_step``.
    """
    lockout = ctrl.lockout_until_ms
    if ctrl.mode == "off" and mode in ACTIVE_MODES:
        lockout = max(lockout, t + p.lockout_ms)
    sp = ctrl.setpoint_c if setpoint_c is None else float(setpoint_c)
    return ThermostatControl(mode, sp, ctrl.hvac_action, lockout)


# =========================================================================== parameters

FAN_SPEED_NAMES: tuple[str, ...] = ("low", "medium", "high")
HVAC_ACTION_NAMES: tuple[str, ...] = ("idle", "heating", "cooling")

PARAM_NAMES: tuple[str, ...] = (
    "tau_env_min",
    "tau_door_min",
    "tau_fan_min.low",
    "tau_fan_min.medium",
    "tau_fan_min.high",
    "hvac_rate_c_per_min.heating",
    "hvac_rate_c_per_min.cooling",
    "q_occ_c_per_min",
    "q_light_c_per_min",
    "C_out",
    "g_occ_per_min",
    "lambda_base_per_h",
    "lambda_fan_per_h.low",
    "lambda_fan_per_h.medium",
    "lambda_fan_per_h.high",
    "lambda_door_per_h",
)
"""Canonical order of the drawn parameters (the ``params`` stream draws in this order)."""


def nominal_params(cfg: Mapping[str, Any]) -> dict[str, float]:
    """Flat ``{name: nominal value}`` (plan units) from ``params/dynamics_v0.yaml``."""
    t, p, th = cfg["temperature"], cfg["pollutant"], cfg["thermostat"]
    out: dict[str, float] = {
        "tau_env_min": float(t["tau_env_min"]),
        "tau_door_min": float(t["tau_door_min"]),
        "q_occ_c_per_min": float(t["q_occ_c_per_min"]),
        "q_light_c_per_min": float(t["q_light_c_per_min"]),
        "C_out": float(p["C_out"]),
        "g_occ_per_min": float(p["g_occ_per_min"]),
        "lambda_base_per_h": float(p["lambda_base_per_h"]),
        "lambda_door_per_h": float(p["lambda_door_per_h"]),
    }
    for sp in FAN_SPEED_NAMES:
        out[f"tau_fan_min.{sp}"] = float(t["tau_fan_min"][sp])
        out[f"lambda_fan_per_h.{sp}"] = float(p["lambda_fan_per_h"][sp])
    for a in ("heating", "cooling"):
        out[f"hvac_rate_c_per_min.{a}"] = float(th["hvac_rate_c_per_min"][a])
    if set(out) != set(PARAM_NAMES):  # pragma: no cover - guards PARAM_NAMES edits
        raise AssertionError("PARAM_NAMES out of sync with nominal_params")
    for name in ("tau_env_min", "tau_door_min", "tau_fan_min.low"):
        if out[name] <= 0:
            raise ValueError(f"{name} must be > 0")
    return out


def draw_true_params(
    nominal: Mapping[str, float], rng: np.random.Generator, frac: float
) -> dict[str, float]:
    """Per-run true parameters: each uniform on ``nominal·[1-frac, 1+frac]`` (02 §2.4).

    Draws exactly ``len(PARAM_NAMES)`` uniforms from ``rng`` in ``PARAM_NAMES`` order.
    """
    if not 0 <= frac < 1:
        raise ValueError("frac must be in [0, 1)")
    u = rng.uniform(-1.0, 1.0, size=len(PARAM_NAMES))
    return {n: nominal[n] * (1.0 + frac * float(ui)) for n, ui in zip(PARAM_NAMES, u, strict=True)}


def param_box(nominal: Mapping[str, float], frac: float) -> dict[str, Interval]:
    """The interval each true parameter is drawn from (shared with the safeguards)."""
    out: dict[str, Interval] = {}
    for n in PARAM_NAMES:
        a, b = nominal[n] * (1.0 - frac), nominal[n] * (1.0 + frac)
        out[n] = Interval(min(a, b), max(a, b))
    return out


@dataclass(frozen=True, slots=True)
class DynParams:
    """Point parameters in per-second units (built from a flat plan-unit mapping)."""

    k_env: float  # 1/τ_env
    k_door: float  # 1/τ_door
    k_fan: Mapping[str, float]  # 1/τ_fan by speed
    hvac_rate: Mapping[str, float]  # °C/s by hvac action (idle = 0)
    q_occ: float  # °C/s per person
    q_light: float  # °C/s at full brightness
    c_out: float
    g_occ: float  # per s per person
    lam_base: float  # /s
    lam_fan: Mapping[str, float]  # /s by speed
    lam_door: float  # /s

    @classmethod
    def from_flat(cls, p: Mapping[str, float]) -> DynParams:
        return cls(
            k_env=1.0 / (60.0 * p["tau_env_min"]),
            k_door=1.0 / (60.0 * p["tau_door_min"]),
            k_fan={s: 1.0 / (60.0 * p[f"tau_fan_min.{s}"]) for s in FAN_SPEED_NAMES},
            hvac_rate={
                "idle": 0.0,
                "heating": p["hvac_rate_c_per_min.heating"] / 60.0,
                "cooling": p["hvac_rate_c_per_min.cooling"] / 60.0,
            },
            q_occ=p["q_occ_c_per_min"] / 60.0,
            q_light=p["q_light_c_per_min"] / 60.0,
            c_out=p["C_out"],
            g_occ=p["g_occ_per_min"] / 60.0,
            lam_base=p["lambda_base_per_h"] / 3600.0,
            lam_fan={s: p[f"lambda_fan_per_h.{s}"] / 3600.0 for s in FAN_SPEED_NAMES},
            lam_door=p["lambda_door_per_h"] / 3600.0,
        )


# =========================================================================== point dynamics


@dataclass(frozen=True, slots=True)
class Inputs:
    """Inputs held constant over one integration step."""

    t_out_c: float
    n_occ: int = 0
    door_open: bool = False
    fan_speed: str | None = None  # None = fan off
    hvac_action: str = "idle"
    brightness: float = 0.0  # 0-100; 0 when the light is off
    g_src_per_min: float = 0.0  # exogenous pollutant source


def temp_coeffs(p: DynParams, u: Inputs) -> tuple[float, float, float]:
    """``(k, x_out, q)`` of the temperature equation (per second)."""
    k = p.k_env + (p.k_door if u.door_open else 0.0)
    if u.fan_speed is not None:
        k += p.k_fan[u.fan_speed]
    q = p.hvac_rate[u.hvac_action] + p.q_occ * u.n_occ + p.q_light * u.brightness / 100.0
    return k, u.t_out_c, q


def pollutant_coeffs(p: DynParams, u: Inputs) -> tuple[float, float, float]:
    """``(k, x_out, q)`` of the pollutant equation (per second)."""
    k = p.lam_base + (p.lam_door if u.door_open else 0.0)
    if u.fan_speed is not None:
        k += p.lam_fan[u.fan_speed]
    q = p.g_occ * u.n_occ + u.g_src_per_min / 60.0
    return k, p.c_out, q


def exact_linear(x0: float, k: float, x_out: float, q: float, dt_s: float) -> float:
    """Exact solution of ``dx/dt = -k(x - x_out) + q`` after ``dt_s`` seconds (k >= 0)."""
    if k == 0.0:
        return x0 + q * dt_s
    eq = x_out + q / k
    return eq + (x0 - eq) * math.exp(-k * dt_s)


def steady_state(k: float, x_out: float, q: float) -> float:
    if k <= 0.0:
        raise ValueError("no steady state for k <= 0")
    return x_out + q / k


def point_step(
    p: DynParams, temp_c: float, pollutant: float, u: Inputs, dt_ms: SimMs
) -> tuple[float, float]:
    """Advance ``(T, C)`` by ``dt_ms`` with inputs ``u`` held constant (exact)."""
    dt = dt_ms / 1000.0
    k, xo, q = temp_coeffs(p, u)
    t_new = exact_linear(temp_c, k, xo, q, dt)
    k, xo, q = pollutant_coeffs(p, u)
    return t_new, exact_linear(pollutant, k, xo, q, dt)


# =========================================================================== interval bounds

ROUND_EPS = 1e-9
"""Relative outward widening of every bound (absorbs float rounding; 03 §3.3)."""


@dataclass(frozen=True, slots=True)
class LinearBox:
    """Bounds of the coefficients of ``dx/dt = -k(x - x_out) + q`` over a segment."""

    k_lo: float
    k_hi: float
    xo_lo: float
    xo_hi: float
    q_lo: float
    q_hi: float


@dataclass(frozen=True, slots=True)
class InputBox:
    """Interval-valued inputs over a segment (exogenous and discrete-mode uncertainty)."""

    t_out_c: Interval
    n_occ: Interval
    door_open: frozenset[bool]
    fan_speed: frozenset[str | None]  # None = off
    hvac_action: frozenset[str]
    brightness: Interval
    g_src_per_min: Interval

    @classmethod
    def point(cls, u: Inputs) -> InputBox:
        return cls(
            t_out_c=Interval(u.t_out_c, u.t_out_c),
            n_occ=Interval(u.n_occ, u.n_occ),
            door_open=frozenset({u.door_open}),
            fan_speed=frozenset({u.fan_speed}),
            hvac_action=frozenset({u.hvac_action}),
            brightness=Interval(u.brightness, u.brightness),
            g_src_per_min=Interval(u.g_src_per_min, u.g_src_per_min),
        )

    def with_hvac(self, actions: Iterable[str]) -> InputBox:
        return InputBox(
            self.t_out_c,
            self.n_occ,
            self.door_open,
            self.fan_speed,
            frozenset(actions),
            self.brightness,
            self.g_src_per_min,
        )


@dataclass(frozen=True, slots=True)
class ParamBox:
    """Per-second parameter intervals (the safeguards' model; 03 §3.3)."""

    k_env: Interval
    k_door: Interval
    k_fan: Mapping[str, Interval]
    hvac_rate: Mapping[str, Interval]
    q_occ: Interval
    q_light: Interval
    c_out: Interval
    g_occ: Interval
    lam_base: Interval
    lam_fan: Mapping[str, Interval]
    lam_door: Interval

    @classmethod
    def from_box(cls, box: Mapping[str, Interval]) -> ParamBox:
        def inv_min(name: str) -> Interval:  # 1/(60·τ), τ > 0: endpoints swap
            iv = box[name]
            return Interval(1.0 / (60.0 * iv.hi), 1.0 / (60.0 * iv.lo))

        def scaled(name: str, f: float) -> Interval:
            iv = box[name]
            return Interval(iv.lo / f, iv.hi / f)

        return cls(
            k_env=inv_min("tau_env_min"),
            k_door=inv_min("tau_door_min"),
            k_fan={s: inv_min(f"tau_fan_min.{s}") for s in FAN_SPEED_NAMES},
            hvac_rate={
                "idle": Interval(0.0, 0.0),
                "heating": scaled("hvac_rate_c_per_min.heating", 60.0),
                "cooling": scaled("hvac_rate_c_per_min.cooling", 60.0),
            },
            q_occ=scaled("q_occ_c_per_min", 60.0),
            q_light=scaled("q_light_c_per_min", 60.0),
            c_out=box["C_out"],
            g_occ=scaled("g_occ_per_min", 60.0),
            lam_base=scaled("lambda_base_per_h", 3600.0),
            lam_fan={s: scaled(f"lambda_fan_per_h.{s}", 3600.0) for s in FAN_SPEED_NAMES},
            lam_door=scaled("lambda_door_per_h", 3600.0),
        )


def _mul_nonneg(a: Interval, b: Interval) -> tuple[float, float]:
    """Product of two non-negative intervals."""
    return a.lo * b.lo, a.hi * b.hi


def temp_linear_box(pb: ParamBox, ib: InputBox) -> LinearBox:
    door_lo = pb.k_door.lo if all(ib.door_open) else 0.0
    door_hi = pb.k_door.hi if any(ib.door_open) else 0.0
    fans = [(pb.k_fan[s].lo, pb.k_fan[s].hi) if s is not None else (0.0, 0.0) for s in ib.fan_speed]
    hv = [pb.hvac_rate[a] for a in ib.hvac_action]
    occ = _mul_nonneg(pb.q_occ, ib.n_occ)
    light = (pb.q_light.lo * ib.brightness.lo / 100.0, pb.q_light.hi * ib.brightness.hi / 100.0)
    return LinearBox(
        k_lo=pb.k_env.lo + door_lo + min(f[0] for f in fans),
        k_hi=pb.k_env.hi + door_hi + max(f[1] for f in fans),
        xo_lo=ib.t_out_c.lo,
        xo_hi=ib.t_out_c.hi,
        q_lo=min(h.lo for h in hv) + occ[0] + light[0],
        q_hi=max(h.hi for h in hv) + occ[1] + light[1],
    )


def pollutant_linear_box(pb: ParamBox, ib: InputBox) -> LinearBox:
    door_lo = pb.lam_door.lo if all(ib.door_open) else 0.0
    door_hi = pb.lam_door.hi if any(ib.door_open) else 0.0
    fans = [
        (pb.lam_fan[s].lo, pb.lam_fan[s].hi) if s is not None else (0.0, 0.0) for s in ib.fan_speed
    ]
    occ = _mul_nonneg(pb.g_occ, ib.n_occ)
    return LinearBox(
        k_lo=pb.lam_base.lo + door_lo + min(f[0] for f in fans),
        k_hi=pb.lam_base.hi + door_hi + max(f[1] for f in fans),
        xo_lo=pb.c_out.lo,
        xo_hi=pb.c_out.hi,
        q_lo=occ[0] + ib.g_src_per_min.lo / 60.0,
        q_hi=occ[1] + ib.g_src_per_min.hi / 60.0,
    )


def _cross_time(x0: float, k: float, xo: float, q: float, target: float) -> float:
    """Time for the linear ODE to reach ``target`` from ``x0`` (``inf`` if never)."""
    if k == 0.0:
        if q == 0.0:
            return math.inf
        t = (target - x0) / q
        return t if t >= 0.0 else math.inf
    eq = xo + q / k
    a, b = x0 - eq, target - eq
    if a == 0.0 or b == 0.0 or (a > 0.0) != (b > 0.0) or abs(b) > abs(a):
        return math.inf
    return math.log(a / b) / k


def lower_bound(x0: float, lb: LinearBox, dt_s: float) -> float:
    """Comparison lower bound after ``dt_s`` of every trajectory starting at ``>= x0``.

    Solves ``l' = g_lo(l)`` with ``g_lo(l) = -k_hi(l - xo_lo) + q_lo`` for ``l > xo_lo`` and
    ``-k_lo(l - xo_lo) + q_lo`` otherwise. At most one switch between the two pieces.
    """
    xo, q = lb.xo_lo, lb.q_lo
    if x0 > xo or (x0 == xo and q > 0.0):
        k1, k2 = lb.k_hi, lb.k_lo
    else:
        k1, k2 = lb.k_lo, lb.k_hi
    if x0 == xo:
        return exact_linear(x0, k1, xo, q, dt_s)
    tc = _cross_time(x0, k1, xo, q, xo)
    if tc >= dt_s:
        return exact_linear(x0, k1, xo, q, dt_s)
    return exact_linear(xo, k2, xo, q, dt_s - tc)


def upper_bound(x0: float, lb: LinearBox, dt_s: float) -> float:
    """Comparison upper bound (lower bound of ``-x``)."""
    neg = LinearBox(lb.k_lo, lb.k_hi, -lb.xo_hi, -lb.xo_lo, -lb.q_hi, -lb.q_lo)
    return -lower_bound(-x0, neg, dt_s)


def _widen(lo: float, hi: float) -> Interval:
    return Interval(lo - ROUND_EPS * (1.0 + abs(lo)), hi + ROUND_EPS * (1.0 + abs(hi)))


def propagate_interval(x: Interval, lb: LinearBox, dt_ms: SimMs) -> Interval:
    """Bound ``x(t0 + dt)`` for every trajectory with ``x(t0) ∈ x`` and coefficients in ``lb``."""
    dt = dt_ms / 1000.0
    return _widen(lower_bound(x.lo, lb, dt), upper_bound(x.hi, lb, dt))


def segment_hull(x0: Interval, x1: Interval) -> Interval:
    """Bound over the whole segment: comparison trajectories of a scalar autonomous ODE are
    monotone, so the extremes over ``[t0, t1]`` are at the endpoints."""
    return Interval(min(x0.lo, x1.lo), max(x0.hi, x1.hi))


@dataclass(frozen=True, slots=True)
class ThermostatBox:
    """What the safeguard model knows about the thermostat over a segment."""

    modes: frozenset[str]
    setpoint_c: Interval
    hvac_action: frozenset[str]  # possible actions at the segment start
    lockout_until_ms: tuple[SimMs, SimMs]  # earliest, latest lockout end


def possible_hvac_actions(
    tb: ThermostatBox, temp: Interval, t0: SimMs, t1: SimMs, p: ThermostatParams
) -> frozenset[str]:
    """Every hvac action the controller can take during ``[t0, t1]`` if the temperature stays
    in ``temp`` (sound over-approximation of ``control_step``)."""
    acts = set(tb.hvac_action)
    db = p.deadband_c
    can_start = tb.lockout_until_ms[0] <= t1
    for mode in tb.modes:
        if mode == "off":
            acts.add("idle")
            continue
        if mode == "eco":
            sp_lo = sp_hi = p.eco_setpoint_c
        else:
            sp_lo, sp_hi = tb.setpoint_c.lo, tb.setpoint_c.hi
        if mode in ("cool", "eco"):
            if temp.lo <= sp_hi - db or "heating" in acts:
                acts.add("idle")
            if can_start and temp.hi >= sp_lo + db:
                acts.add("cooling")
        else:  # heat
            if temp.hi >= sp_lo + db or "cooling" in acts:
                acts.add("idle")
            if can_start and temp.lo <= sp_hi - db:
                acts.add("heating")
    return frozenset(acts)


def propagate_segment(
    temp: Interval,
    pollutant: Interval,
    pb: ParamBox,
    ib: InputBox,
    t0: SimMs,
    t1: SimMs,
    tb: ThermostatBox | None = None,
    tparams: ThermostatParams | None = None,
) -> tuple[Interval, Interval, frozenset[str]]:
    """Bound ``(T, C)`` at ``t1`` from boxes at ``t0`` (the propagation primitive).

    With a thermostat box, the hvac action is interval-valued over the segment: start from
    the actions possible at ``t0`` and grow the set until it is a fixpoint of
    ``possible_hvac_actions`` on the temperature hull of the segment. Returns the bounds and
    the hvac action set used.
    """
    if t1 < t0:
        raise ValueError("t1 < t0")
    dt = t1 - t0
    if tb is None:
        acts = ib.hvac_action
        t_new = propagate_interval(temp, temp_linear_box(pb, ib), dt)
    else:
        tp = tparams or ThermostatParams()
        acts = frozenset(tb.hvac_action)
        while True:
            t_new = propagate_interval(temp, temp_linear_box(pb, ib.with_hvac(acts)), dt)
            grown = possible_hvac_actions(tb, segment_hull(temp, t_new), t0, t1, tp) | acts
            if grown == acts:
                break
            acts = grown
    c_new = propagate_interval(pollutant, pollutant_linear_box(pb, ib), dt)
    return t_new, c_new, acts
