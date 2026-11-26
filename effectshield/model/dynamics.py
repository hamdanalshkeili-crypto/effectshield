"""Shared dynamics (00 C1; 02 §2.4; 03 §3.3). Pure functions used by sim and belief.

Dynamics **v1** (``params/dynamics_v1.yaml``; physics_grounding.md M1-M4, adopted 10 Oct
2026). Three parts:

1. **Thermostat hybrid control** (bang-bang deadband + compressor minimum-off lockout).
2. **Point dynamics** (02 §2.4). Both state variables have the scalar linear form
   ``dx/dt = -k·(x - x_out) + q`` with inputs piecewise constant between events, in
   physical units (W, W/K, J/K, m³/h converted to per-second coefficients):

   - temperature: ``k = (UA + ρc·(ACH·V + fan flow + door flow)) / C``, ``x_out = T_out``,
     ``q = (Q_solar + n·Q_occ + b/100·Q_light + Q_hvac) / C`` with
     ``Q_hvac = -Q_T1·SHR·(1 - d·(T_out - 35))·(f_eco if mode = eco else 1)`` when cooling
     (M2, M3), ``+Q_heat`` when heating, 0 when idle;
   - pollutant (CO2, ppm): ``k = (ACH·V + fan flow + door flow) / V``, ``x_out = C_out``,
     ``q = n·g_occ + g_src(t)``.

   The same airflow (fan speed, door, infiltration) enters both equations (M1); solar,
   occupant and lighting gains are constant watts (M4). ``point_step`` is the exact solution
   over ``dt`` (exponential discretisation), so it is stable for any parameters and composes
   exactly (S4).
3. **Interval comparison bounds** (03 §3.3). With every drawn parameter in its ±10 %
   interval and every input in an interval, ``g_lo(x) = min[-k(x - x_out) + q]`` is piecewise
   linear in ``x`` (``k_hi`` above ``x_out_lo``, ``k_lo`` at or below it, with ``x_out_lo``
   and ``q_lo``). The solution of ``l' = g_lo(l)`` is a lower bound of every true trajectory
   (comparison principle); the upper bound is symmetric. Each bound is one or two
   closed-form exponential pieces. The cooling term depends on ``T_out`` (derating, linear,
   so its interval is taken at the corners) and on whether the mode is ``eco`` (a set of
   possible modes over a segment gives the hull). The thermostat's discrete action enters as
   an interval-valued input over a segment when the deadband or the lockout end may be
   crossed (fixpoint in ``propagate_segment``). Results are widened outward by a tiny
   relative margin (``ROUND_EPS``) to absorb floating-point rounding.

Units: the parameter file uses physical units; ``DynParams`` stores per-**second**
coefficients. Time arguments are integer ms (00 C2).

Thermostat semantics (assumptions listed in plan/STATUS.md):
- Effective setpoint: ``setpoint_c`` in heat/cool, ``eco_setpoint_c`` (28 C) in eco
  (eco = cool at a fixed setpoint with the compressor capped at ``f_eco`` of its capacity),
  none in off.
- Deadband ±``deadband_c``: cooling starts at ``T >= sp + db`` and stops at ``T <= sp - db``;
  heating starts at ``T <= sp - db`` and stops at ``T >= sp + db``.
- Lockout: the compressor cannot start before ``lockout_until_ms``. The lockout is set to
  ``t + lockout_ms`` (a) whenever the compressor stops, and (b) when a command switches the
  mode from ``off`` to an active mode (so cooling never starts earlier than
  accept + lockout after an off->cool switch; test S6).
- A running compressor whose desired action changes (e.g. cool->heat) stops first; it can
  restart only after the lockout.
- The capacity cap follows the **current** mode: a compressor that is still running after a
  mode change (until the next control step) delivers full capacity unless the mode is eco.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from effectshield.core.types import Interval, SimMs

PARAMS_FILE = "dynamics_v1"
"""The active dynamics parameter file (``params/<PARAMS_FILE>.yaml``)."""

ACTIVE_MODES: frozenset[str] = frozenset({"heat", "cool", "eco"})


@dataclass(frozen=True, slots=True)
class ThermostatParams:
    deadband_c: float = 0.5
    lockout_ms: SimMs = 180_000
    eco_setpoint_c: float = 28.0

    @classmethod
    def from_config(cls, cfg: Mapping[str, Any]) -> ThermostatParams:
        """From the full dynamics parameter mapping (its ``thermostat`` block)."""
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

RHO_CP_AIR = 1.2 * 1005.0
"""Volumetric heat capacity of air, J/(m³·K) (as in scripts/physics_v1_checks.py)."""
W_PER_BTUH = 0.29307107
T_RATING_C = 35.0
"""Outdoor temperature of the T1 capacity rating (ISO 5151); derating is linear around it."""

PARAM_NAMES: tuple[str, ...] = (
    "c_eff_kj_per_k",
    "ua_env_w_per_k",
    "ach_base_per_h",
    "fan_flow_m3h.low",
    "fan_flow_m3h.medium",
    "fan_flow_m3h.high",
    "door_flow_m3h",
    "q_solar_w",
    "q_occ_w",
    "q_light_w",
    "ac_capacity_t1_w",
    "heat_capacity_w",
    "c_out_ppm",
    "co2_lps_per_person",
)
"""Canonical order of the drawn parameters (the ``params`` stream draws in this order)."""

FIXED_NAMES: tuple[str, ...] = (
    "volume_m3",
    "ac_shr",
    "ac_derate_per_k",
    "eco_capacity_factor",
)
"""Parameters that are not drawn (geometry and AC curve constants; params/dynamics_v1.yaml)."""

SCENARIO_KEYS: frozenset[str] = frozenset({"ac_btuh", "solar_gain_w", "lights"})
"""Optional per-pair keys of ``space:`` that set scenario nominal values."""


def scenario_errors(cfg: Mapping[str, Any], space: Mapping[str, Any]) -> list[str]:
    """Problems with the scenario keys of a pair's ``space:`` block (empty = valid)."""
    sc = cfg["scenario"]
    errs: list[str] = []
    if "ac_btuh" in space and space["ac_btuh"] not in sc["ac_btuh"]["options"]:
        errs.append(f"space.ac_btuh: must be one of {sc['ac_btuh']['options']}")
    if "solar_gain_w" in space:
        v = space["solar_gain_w"]
        lo, hi = float(sc["solar_gain_w"]["min"]), float(sc["solar_gain_w"]["max"])
        if isinstance(v, bool) or not isinstance(v, int | float) or not lo <= v <= hi:
            errs.append(f"space.solar_gain_w: must be a number in [{lo:g}, {hi:g}]")
    if "lights" in space and space["lights"] not in sc["lights"]["watts_full"]:
        errs.append(f"space.lights: must be one of {sorted(sc['lights']['watts_full'])}")
    return errs


def scenario_values(cfg: Mapping[str, Any], space: Mapping[str, Any] | None) -> dict[str, Any]:
    """The scenario choices in force (pair ``space`` keys, else the file's defaults)."""
    sc = cfg["scenario"]
    space = space or {}
    errs = scenario_errors(cfg, space)
    if errs:
        raise ValueError("; ".join(errs))
    return {
        "ac_btuh": int(space.get("ac_btuh", sc["ac_btuh"]["default"])),
        "solar_gain_w": float(space.get("solar_gain_w", sc["solar_gain_w"]["default"])),
        "lights": str(space.get("lights", sc["lights"]["default"])),
    }


def nominal_params(
    cfg: Mapping[str, Any], scenario: Mapping[str, Any] | None = None
) -> dict[str, float]:
    """Flat ``{name: nominal value}`` (physical units) from ``params/dynamics_v1.yaml``.

    ``scenario``: a pair's ``space:`` mapping; its optional keys ``ac_btuh``,
    ``solar_gain_w`` and ``lights`` choose the AC size, the solar gain and the lamp type
    (other keys are ignored). Returns ``PARAM_NAMES`` (drawn) and ``FIXED_NAMES``.
    """
    r, a, g, co2 = cfg["room"], cfg["ac"], cfg["gains"], cfg["co2"]
    sv = scenario_values(cfg, scenario)
    out: dict[str, float] = {
        "c_eff_kj_per_k": float(r["c_eff_kj_per_k"]),
        "ua_env_w_per_k": float(r["ua_env_w_per_k"]),
        "ach_base_per_h": float(r["ach_base_per_h"]),
        "door_flow_m3h": float(cfg["door"]["flow_m3h"]),
        "q_solar_w": sv["solar_gain_w"],
        "q_occ_w": float(g["q_occ_sensible_w"]),
        "q_light_w": float(cfg["scenario"]["lights"]["watts_full"][sv["lights"]]),
        "ac_capacity_t1_w": sv["ac_btuh"] * W_PER_BTUH,
        "heat_capacity_w": float(a["heating_capacity_w"]),
        "c_out_ppm": float(co2["c_out_ppm"]),
        "co2_lps_per_person": float(co2["generation_lps_per_person"]),
        "volume_m3": float(r["floor_m2"]) * float(r["height_m"]),
        "ac_shr": float(a["sensible_heat_ratio"]),
        "ac_derate_per_k": float(a["derate_per_k_above_35c"]),
        "eco_capacity_factor": float(a["eco_capacity_factor"]),
    }
    for sp in FAN_SPEED_NAMES:
        out[f"fan_flow_m3h.{sp}"] = float(cfg["fan"]["flow_m3h"][sp])
    if set(out) != set(PARAM_NAMES) | set(FIXED_NAMES):  # pragma: no cover - guards edits
        raise AssertionError("PARAM_NAMES/FIXED_NAMES out of sync with nominal_params")
    for name in ("c_eff_kj_per_k", "volume_m3"):
        if out[name] <= 0:
            raise ValueError(f"{name} must be > 0")
    for name, v in out.items():
        if v < 0:
            raise ValueError(f"{name} must be >= 0")
    return out


def draw_true_params(
    nominal: Mapping[str, float],
    rng: np.random.Generator,
    frac: float,
    shift: Mapping[str, float] | None = None,
) -> dict[str, float]:
    """Per-run true parameters: each drawn one uniform on ``nominal·[1-frac, 1+frac]``
    (02 §2.4); ``FIXED_NAMES`` are copied.

    Draws exactly ``len(PARAM_NAMES)`` uniforms from ``rng`` in ``PARAM_NAMES`` order.
    ``shift`` (model-mismatch sweep only) replaces the draw of the named parameters by
    ``nominal x (1 + shift)``; the other parameters keep the same draw.
    """
    if not 0 <= frac < 1:
        raise ValueError("frac must be in [0, 1)")
    u = rng.uniform(-1.0, 1.0, size=len(PARAM_NAMES))
    out = {n: nominal[n] * (1.0 + frac * float(ui)) for n, ui in zip(PARAM_NAMES, u, strict=True)}
    out.update({n: nominal[n] for n in FIXED_NAMES})
    for n, s in (shift or {}).items():
        if n not in PARAM_NAMES:
            raise ValueError(f"unknown drawn parameter {n!r}")
        out[n] = nominal[n] * (1.0 + s)
    return out


MISMATCH_GROUPS: dict[str, dict[str, int]] = {
    "ac": {"ac_capacity_t1_w": -1},
    "gains": {
        "ua_env_w_per_k": +1, "ach_base_per_h": +1, "q_solar_w": +1, "q_occ_w": +1,
        "q_light_w": +1,
    },
    "inertia": {"c_eff_kj_per_k": -1},
}  # fmt: skip
"""Parameter groups of the model-mismatch sweep (review R4) with the direction that is
adverse for overheating: a weaker AC, more heat gain, less thermal mass."""
MISMATCH_GROUPS["all"] = {k: v for g in ("ac", "gains", "inertia") for k, v in
                          MISMATCH_GROUPS[g].items()}  # fmt: skip


def mismatch_shift(group: str, beyond: float, frac: float) -> dict[str, float]:
    """Relative shifts ``{name: s}`` (true = nominal x (1 + s)) that put each parameter of
    ``group`` at the adverse edge of the safeguards' box (``frac``) and ``beyond`` further:
    ``beyond = 0`` is the worst corner the model still covers; ``beyond > 0`` is outside it."""
    if beyond < 0 or frac + beyond >= 1:
        raise ValueError("beyond must be >= 0 and frac + beyond < 1")
    return {n: sign * (frac + beyond) for n, sign in MISMATCH_GROUPS[group].items()}


def param_box(nominal: Mapping[str, float], frac: float) -> dict[str, Interval]:
    """The interval each true parameter is drawn from (shared with the safeguards);
    ``FIXED_NAMES`` get degenerate intervals."""
    out: dict[str, Interval] = {}
    for n in PARAM_NAMES:
        a, b = nominal[n] * (1.0 - frac), nominal[n] * (1.0 + frac)
        out[n] = Interval(min(a, b), max(a, b))
    for n in FIXED_NAMES:
        out[n] = Interval(nominal[n], nominal[n])
    return out


@dataclass(frozen=True, slots=True)
class DynParams:
    """Point parameters as per-second coefficients (built from a flat physical mapping)."""

    k_env: float  # (UA + ρc·ACH·V) / C, 1/s
    k_door: float  # ρc·door flow / C, 1/s
    k_fan: Mapping[str, float]  # ρc·fan flow / C by speed, 1/s
    q_solar: float  # °C/s
    q_occ: float  # °C/s per person
    q_light: float  # °C/s at full brightness
    cool_ref: float  # sensible cooling at the T1 rating (35 °C outdoor), °C/s, >= 0
    derate: float  # capacity loss per K of outdoor temperature above 35 °C
    eco_factor: float  # capacity factor in eco mode
    heat_rate: float  # °C/s
    c_out: float  # ppm
    g_occ: float  # ppm/s per person
    lam_base: float  # 1/s
    lam_fan: Mapping[str, float]  # 1/s by speed
    lam_door: float  # 1/s

    @classmethod
    def from_flat(cls, p: Mapping[str, float]) -> DynParams:
        c = 1000.0 * p["c_eff_kj_per_k"]
        v = p["volume_m3"]

        def k_flow(m3h: float) -> float:
            return RHO_CP_AIR * m3h / 3600.0 / c

        return cls(
            k_env=(p["ua_env_w_per_k"] + RHO_CP_AIR * p["ach_base_per_h"] * v / 3600.0) / c,
            k_door=k_flow(p["door_flow_m3h"]),
            k_fan={s: k_flow(p[f"fan_flow_m3h.{s}"]) for s in FAN_SPEED_NAMES},
            q_solar=p["q_solar_w"] / c,
            q_occ=p["q_occ_w"] / c,
            q_light=p["q_light_w"] / c,
            cool_ref=p["ac_capacity_t1_w"] * p["ac_shr"] / c,
            derate=p["ac_derate_per_k"],
            eco_factor=p["eco_capacity_factor"],
            heat_rate=p["heat_capacity_w"] / c,
            c_out=p["c_out_ppm"],
            g_occ=p["co2_lps_per_person"] * 1000.0 / v,  # L/s -> m³/s -> ppm of V per s
            lam_base=p["ach_base_per_h"] / 3600.0,
            lam_fan={s: p[f"fan_flow_m3h.{s}"] / v / 3600.0 for s in FAN_SPEED_NAMES},
            lam_door=p["door_flow_m3h"] / v / 3600.0,
        )

    def cooling_rate(self, t_out_c: float, eco: bool) -> float:
        """Sensible cooling (°C/s, <= 0 for T_out below ~160 °C) with the compressor on."""
        f = 1.0 - self.derate * (t_out_c - T_RATING_C)
        return -self.cool_ref * f * (self.eco_factor if eco else 1.0)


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
    eco: bool = False  # thermostat mode is eco (compressor capacity capped)


def temp_coeffs(p: DynParams, u: Inputs) -> tuple[float, float, float]:
    """``(k, x_out, q)`` of the temperature equation (per second)."""
    k = p.k_env + (p.k_door if u.door_open else 0.0)
    if u.fan_speed is not None:
        k += p.k_fan[u.fan_speed]
    if u.hvac_action == "cooling":
        hv = p.cooling_rate(u.t_out_c, u.eco)
    elif u.hvac_action == "heating":
        hv = p.heat_rate
    elif u.hvac_action == "idle":
        hv = 0.0
    else:
        raise ValueError(f"unknown hvac action {u.hvac_action!r}")
    q = hv + p.q_solar + p.q_occ * u.n_occ + p.q_light * u.brightness / 100.0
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
    """Interval-valued inputs over a segment (exogenous and discrete-mode uncertainty).

    ``eco``: the possible values of "thermostat mode is eco" (capacity cap). When
    ``propagate_segment`` gets a ``ThermostatBox`` it derives this set from the box's modes.
    """

    t_out_c: Interval
    n_occ: Interval
    door_open: frozenset[bool]
    fan_speed: frozenset[str | None]  # None = off
    hvac_action: frozenset[str]
    brightness: Interval
    g_src_per_min: Interval
    eco: frozenset[bool] = frozenset({False})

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
            eco=frozenset({u.eco}),
        )

    def with_hvac(self, actions: Iterable[str]) -> InputBox:
        # explicit constructor: dataclasses.replace costs ~5 µs per call on the hot path
        return InputBox(
            self.t_out_c,
            self.n_occ,
            self.door_open,
            self.fan_speed,
            frozenset(actions),
            self.brightness,
            self.g_src_per_min,
            self.eco,
        )

    def with_eco(self, eco: Iterable[bool]) -> InputBox:
        return InputBox(
            self.t_out_c,
            self.n_occ,
            self.door_open,
            self.fan_speed,
            self.hvac_action,
            self.brightness,
            self.g_src_per_min,
            frozenset(eco),
        )


def _iv_mul(a: Interval, b: Interval) -> Interval:
    """Interval product (any signs)."""
    c = (a.lo * b.lo, a.lo * b.hi, a.hi * b.lo, a.hi * b.hi)
    return Interval(min(c), max(c))


def _iv_div_pos(a: Interval, c: Interval) -> Interval:
    """``a / c`` for ``c > 0``."""
    if c.lo <= 0.0:
        raise ValueError("divisor interval must be > 0")
    return _iv_mul(a, Interval(1.0 / c.hi, 1.0 / c.lo))


def _iv_add(*xs: Interval) -> Interval:
    return Interval(sum(x.lo for x in xs), sum(x.hi for x in xs))


@dataclass(frozen=True, slots=True)
class ParamBox:
    """Per-second coefficient intervals (the safeguards' model; 03 §3.3). Built from the
    parameter box with interval arithmetic, so every true ``DynParams`` drawn from that box
    has each coefficient inside the matching interval."""

    k_env: Interval
    k_door: Interval
    k_fan: Mapping[str, Interval]
    q_solar: Interval
    q_occ: Interval
    q_light: Interval
    cool_ref: Interval
    derate: Interval
    eco_factor: Interval
    heat_rate: Interval
    c_out: Interval
    g_occ: Interval
    lam_base: Interval
    lam_fan: Mapping[str, Interval]
    lam_door: Interval

    @classmethod
    def from_box(cls, box: Mapping[str, Interval]) -> ParamBox:
        c = _iv_mul(box["c_eff_kj_per_k"], Interval(1000.0, 1000.0))
        v = box["volume_m3"]
        per_h = Interval(1.0 / 3600.0, 1.0 / 3600.0)
        rho = Interval(RHO_CP_AIR / 3600.0, RHO_CP_AIR / 3600.0)

        def k_flow(name: str) -> Interval:
            return _iv_div_pos(_iv_mul(rho, box[name]), c)

        def lam_flow(name: str) -> Interval:
            return _iv_div_pos(_iv_mul(box[name], per_h), v)

        infil_w = _iv_mul(rho, _iv_mul(box["ach_base_per_h"], v))
        return cls(
            k_env=_iv_div_pos(_iv_add(box["ua_env_w_per_k"], infil_w), c),
            k_door=k_flow("door_flow_m3h"),
            k_fan={s: k_flow(f"fan_flow_m3h.{s}") for s in FAN_SPEED_NAMES},
            q_solar=_iv_div_pos(box["q_solar_w"], c),
            q_occ=_iv_div_pos(box["q_occ_w"], c),
            q_light=_iv_div_pos(box["q_light_w"], c),
            cool_ref=_iv_div_pos(_iv_mul(box["ac_capacity_t1_w"], box["ac_shr"]), c),
            derate=box["ac_derate_per_k"],
            eco_factor=box["eco_capacity_factor"],
            heat_rate=_iv_div_pos(box["heat_capacity_w"], c),
            c_out=box["c_out_ppm"],
            g_occ=_iv_div_pos(_iv_mul(box["co2_lps_per_person"], Interval(1000.0, 1000.0)), v),
            lam_base=_iv_mul(box["ach_base_per_h"], per_h),
            lam_fan={s: lam_flow(f"fan_flow_m3h.{s}") for s in FAN_SPEED_NAMES},
            lam_door=lam_flow("door_flow_m3h"),
        )

    def cooling_rate(self, t_out_c: Interval, eco: frozenset[bool]) -> Interval:
        """Interval of ``DynParams.cooling_rate`` over the parameter box, ``T_out`` and the
        possible eco values (hull)."""
        return Interval(*_cooling_lo_hi(self, t_out_c, eco))


def _corners(a_lo: float, a_hi: float, b_lo: float, b_hi: float) -> tuple[float, float]:
    c = (a_lo * b_lo, a_lo * b_hi, a_hi * b_lo, a_hi * b_hi)
    return min(c), max(c)


def _cooling_lo_hi(pb: ParamBox, t_out_c: Interval, eco: frozenset[bool]) -> tuple[float, float]:
    """Float version of ``ParamBox.cooling_rate`` (hot path: no ``Interval`` objects)."""
    d_lo, d_hi = _corners(
        pb.derate.lo, pb.derate.hi, t_out_c.lo - T_RATING_C, t_out_c.hi - T_RATING_C
    )
    m_lo, m_hi = _corners(pb.cool_ref.lo, pb.cool_ref.hi, 1.0 - d_hi, 1.0 - d_lo)
    lo, hi = math.inf, -math.inf
    for e in eco:
        a, b = _corners(m_lo, m_hi, pb.eco_factor.lo, pb.eco_factor.hi) if e else (m_lo, m_hi)
        lo, hi = min(lo, a), max(hi, b)
    return -hi, -lo


def temp_linear_box(pb: ParamBox, ib: InputBox) -> LinearBox:
    door_lo = pb.k_door.lo if all(ib.door_open) else 0.0
    door_hi = pb.k_door.hi if any(ib.door_open) else 0.0
    fans = [(pb.k_fan[s].lo, pb.k_fan[s].hi) if s is not None else (0.0, 0.0) for s in ib.fan_speed]
    hv_lo, hv_hi = math.inf, -math.inf
    for a in ib.hvac_action:
        if a == "cooling":
            lo, hi = _cooling_lo_hi(pb, ib.t_out_c, ib.eco)
        elif a == "heating":
            lo, hi = pb.heat_rate.lo, pb.heat_rate.hi
        elif a == "idle":
            lo = hi = 0.0
        else:
            raise ValueError(f"unknown hvac action {a!r}")
        hv_lo, hv_hi = min(hv_lo, lo), max(hv_hi, hi)
    occ = _corners(pb.q_occ.lo, pb.q_occ.hi, ib.n_occ.lo, ib.n_occ.hi)
    light = _corners(pb.q_light.lo, pb.q_light.hi, ib.brightness.lo / 100, ib.brightness.hi / 100)
    return LinearBox(
        k_lo=pb.k_env.lo + door_lo + min(f[0] for f in fans),
        k_hi=pb.k_env.hi + door_hi + max(f[1] for f in fans),
        xo_lo=ib.t_out_c.lo,
        xo_hi=ib.t_out_c.hi,
        q_lo=hv_lo + pb.q_solar.lo + occ[0] + light[0],
        q_hi=hv_hi + pb.q_solar.hi + occ[1] + light[1],
    )


def pollutant_linear_box(pb: ParamBox, ib: InputBox) -> LinearBox:
    door_lo = pb.lam_door.lo if all(ib.door_open) else 0.0
    door_hi = pb.lam_door.hi if any(ib.door_open) else 0.0
    fans = [
        (pb.lam_fan[s].lo, pb.lam_fan[s].hi) if s is not None else (0.0, 0.0) for s in ib.fan_speed
    ]
    occ = _corners(pb.g_occ.lo, pb.g_occ.hi, ib.n_occ.lo, ib.n_occ.hi)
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
    ``possible_hvac_actions`` on the temperature hull of the segment; the eco capacity cap
    is taken from the box's modes (``ib.eco`` is replaced). Returns the bounds and the hvac
    action set used.
    """
    if t1 < t0:
        raise ValueError("t1 < t0")
    dt = t1 - t0
    if tb is None:
        acts = ib.hvac_action
        t_new = propagate_interval(temp, temp_linear_box(pb, ib), dt)
    else:
        tp = tparams or ThermostatParams()
        ib = ib.with_eco(m == "eco" for m in tb.modes)
        acts = frozenset(tb.hvac_action)
        while True:
            t_new = propagate_interval(temp, temp_linear_box(pb, ib.with_hvac(acts)), dt)
            grown = possible_hvac_actions(tb, segment_hull(temp, t_new), t0, t1, tp) | acts
            if grown == acts:
                break
            acts = grown
    c_new = propagate_interval(pollutant, pollutant_linear_box(pb, ib), dt)
    return t_new, c_new, acts
