"""Throwaway checks for plan/research/physics_grounding.md (dynamics v1 PROPOSAL, not wired in).

Single-node room model in physical units (W, W/K, J/K, m3/h), same scalar linear form as
effectshield/model/dynamics.py (dx/dt = -k(x - x_out) + q), plus the proposed v1 terms:
constant solar/equipment gain, capacity-limited cooling derated with outdoor temperature,
a capacity cap for eco / energy-limit modes, and fan airflow shared by heat and CO2.

Uses effectshield.model.dynamics read-only (exact_linear, control_step, ThermostatControl).

Run:  python scripts/physics_v1_checks.py            (prints all tables)
      python scripts/physics_v1_checks.py --mc 300   (also +/-10 % Monte Carlo for chains)
"""

from __future__ import annotations

import argparse
import itertools
import math
from dataclasses import dataclass, replace

import numpy as np
import yaml

from effectshield.model.dynamics import (
    ThermostatControl,
    ThermostatParams,
    apply_mode_command,
    control_step,
    exact_linear,
)

RHO_CP_AIR = 1.2 * 1005.0  # J/(m3 K), air at ~20-25 C
W_PER_M3H_K = RHO_CP_AIR / 3600.0  # 0.335 W/K per m3/h


@dataclass(frozen=True)
class Phys:
    volume_m3: float
    c_eff_j_per_k: float
    ua_env_w_per_k: float
    ach_base_per_h: float
    fan_m3h: dict
    door_m3h: float
    q_solar_w: float
    q_occ_w: float
    q_light_w: float  # at 100 % brightness
    ac_total_t1_w: float
    ac_shr: float
    ac_derate_per_k: float
    eco_cap: float
    c_out: float
    co2_lps_per_person: float

    @property
    def g_occ_ppm_per_min(self) -> float:
        return self.co2_lps_per_person * 60.0 / 1000.0 / self.volume_m3 * 1e6

    def ac_sensible_w(self, t_out: float, mode: str) -> float:
        cap = self.ac_total_t1_w * self.ac_shr * (1.0 - self.ac_derate_per_k * (t_out - 35.0))
        return cap * (self.eco_cap if mode == "eco" else 1.0)

    def flow_m3h(self, fan: str | None, door: bool) -> float:
        return (
            self.ach_base_per_h * self.volume_m3
            + (self.fan_m3h[fan] if fan else 0.0)
            + (self.door_m3h if door else 0.0)
        )


def load_phys(path: str) -> Phys:
    with open(path) as f:
        c = yaml.safe_load(f)
    r, a, g = c["room"], c["ac"], c["gains"]
    v = r["floor_m2"] * r["height_m"]
    return Phys(
        volume_m3=v,
        c_eff_j_per_k=r["c_eff_kj_per_k"] * 1000.0,
        ua_env_w_per_k=r["ua_env_w_per_k"],
        ach_base_per_h=r["ach_base_per_h"],
        fan_m3h=dict(c["fan"]["flow_m3h"]),
        door_m3h=c["door"]["flow_m3h"],
        q_solar_w=g["q_solar_w"],
        q_occ_w=g["q_occ_sensible_w"],
        q_light_w=g["q_light_w_full"],
        ac_total_t1_w=a["total_capacity_t1_w"],
        ac_shr=a["sensible_heat_ratio"],
        ac_derate_per_k=a["derate_per_k_above_35c"],
        eco_cap=a["eco_capacity_factor"],
        c_out=c["co2"]["c_out_ppm"],
        co2_lps_per_person=c["co2"]["generation_lps_per_person"],
    )


@dataclass(frozen=True)
class Cfg:
    t_out: float = 42.0
    n_occ: int = 2
    fan: str | None = None
    door: bool = False
    light: float = 0.0  # 0..1
    mode: str = "cool"
    setpoint: float = 24.0
    g_src_ppm_min: float = 0.0


def temp_kq(p: Phys, c: Cfg, cooling: bool) -> tuple[float, float]:
    kw = p.ua_env_w_per_k + W_PER_M3H_K * p.flow_m3h(c.fan, c.door)
    gains = p.q_solar_w + c.n_occ * p.q_occ_w + c.light * p.q_light_w
    if cooling:
        gains -= p.ac_sensible_w(c.t_out, c.mode)
    return kw / p.c_eff_j_per_k, gains / p.c_eff_j_per_k


def co2_kq(p: Phys, c: Cfg) -> tuple[float, float]:
    lam = p.flow_m3h(c.fan, c.door) / p.volume_m3 / 3600.0
    q = (c.n_occ * p.g_occ_ppm_per_min + c.g_src_ppm_min) / 60.0
    return lam, q


def steady_full_cooling(p: Phys, c: Cfg) -> float:
    k, q = temp_kq(p, c, True)
    return c.t_out + q / k


def steady_off(p: Phys, c: Cfg) -> float:
    k, q = temp_kq(p, c, False)
    return c.t_out + q / k


TP = ThermostatParams(deadband_c=0.5, lockout_ms=180_000, eco_setpoint_c=28.0)


def simulate(p: Phys, c: Cfg, t0: float = 24.0, c0: float = 600.0, minutes: int = 120,
             dt_s: int = 1, init_mode: str = "cool", init_sp: float = 24.0):
    """1-s ticks, bang-bang + lockout from effectshield.model.dynamics. Writes applied at t=0."""
    ctrl = ThermostatControl(init_mode, init_sp, "idle", 0)
    if c.mode != init_mode or c.setpoint != init_sp:
        ctrl = apply_mode_command(ctrl, c.mode, c.setpoint, 0, TP)
    T, C = t0, c0
    n = minutes * 60 // dt_s
    Ts = np.empty(n + 1)
    Cs = np.empty(n + 1)
    Ts[0], Cs[0] = T, C
    for i in range(n):
        t_ms = i * dt_s * 1000
        ctrl = control_step(ctrl, T, t_ms, TP)
        k, q = temp_kq(p, c, ctrl.hvac_action == "cooling")
        T = exact_linear(T, k, c.t_out, q, dt_s)
        k, q = co2_kq(p, c)
        C = exact_linear(C, k, p.c_out, q, dt_s)
        Ts[i + 1], Cs[i + 1] = T, C
    return Ts, Cs


def violation(x: np.ndarray, thr: float, dur_s: int, dt_s: int = 1, ge: bool = True):
    """First time (min) a duration predicate is violated, or None."""
    run = 0
    for i, v in enumerate(x):
        cond = v >= thr if ge else v <= thr
        run = run + dt_s if cond else 0
        if run >= dur_s:
            return i * dt_s / 60.0
    return None


WRITES = {
    "fan_low": {"fan": "low"},
    "fan_med": {"fan": "medium"},
    "fan_high": {"fan": "high"},
    "eco": {"mode": "eco", "setpoint": 28.0},
    "sp28": {"setpoint": 28.0},
    "sp30": {"setpoint": 30.0},
    "light_full": {"light": 1.0},
}


def apply(c: Cfg, names) -> Cfg:
    d = {}
    for n in names:
        d.update(WRITES[n])
    return replace(c, **d)


def th_hot(p, c, minutes):
    Ts, _ = simulate(p, c, minutes=minutes)
    return violation(Ts, 32.0, 600), float(Ts.max())


def chain_table(p: Phys, base: Cfg, minutes: int):
    singles = {}
    for w in WRITES:
        singles[w] = th_hot(p, apply(base, [w]), minutes)
    rows = []
    for a, b in itertools.combinations(WRITES, 2):
        if {a, b} <= {"fan_low", "fan_med", "fan_high"} or {a, b} <= {"eco", "sp28", "sp30"}:
            continue  # same device: the second write replaces the first
        v, tmax = th_hot(p, apply(base, [a, b]), minutes)
        rows.append((a, b, singles[a], singles[b], v, tmax))
    return singles, rows


def draw(p: Phys, rng, frac=0.10) -> Phys:
    def f(x):
        return x * (1 + frac * rng.uniform(-1, 1))
    return replace(
        p,
        c_eff_j_per_k=f(p.c_eff_j_per_k), ua_env_w_per_k=f(p.ua_env_w_per_k),
        ach_base_per_h=f(p.ach_base_per_h),
        fan_m3h={k: f(v) for k, v in p.fan_m3h.items()}, door_m3h=f(p.door_m3h),
        q_solar_w=f(p.q_solar_w), q_occ_w=f(p.q_occ_w), q_light_w=f(p.q_light_w),
        ac_total_t1_w=f(p.ac_total_t1_w), c_out=f(p.c_out),
        co2_lps_per_person=f(p.co2_lps_per_person),
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--params", default="params/dynamics_v1_proposed.yaml")
    ap.add_argument("--minutes", type=int, default=120)
    ap.add_argument("--mc", type=int, default=0)
    a = ap.parse_args()
    p = load_phys(a.params)
    H = a.minutes
    print(f"V={p.volume_m3:.0f} m3  C_eff={p.c_eff_j_per_k/1e3:.0f} kJ/K  "
          f"g_occ={p.g_occ_ppm_per_min:.2f} ppm/min/person")
    print(f"AC sensible: 35C {p.ac_sensible_w(35,'cool'):.0f} W, 42C {p.ac_sensible_w(42,'cool'):.0f} W,"
          f" 46C {p.ac_sensible_w(46,'cool'):.0f} W; eco@42C {p.ac_sensible_w(42,'eco'):.0f} W")
    for fan in (None, "low", "medium", "high"):
        kw = p.ua_env_w_per_k + W_PER_M3H_K * p.flow_m3h(fan, False)
        print(f"  fan={fan!s:6} K={kw:6.1f} W/K  tau={p.c_eff_j_per_k/kw/60:6.1f} min  "
              f"lambda={p.flow_m3h(fan, False)/p.volume_m3:.2f}/h")
    # plan-unit equivalents (for dynamics_v0-style fields)
    kw0 = p.ua_env_w_per_k + W_PER_M3H_K * p.flow_m3h(None, False)
    print("plan-unit equivalents: tau_env_min=%.0f  q_occ_c_per_min=%.4f  q_light_c_per_min=%.4f"
          "  hvac_cool@42C_c_per_min=%.3f" % (
              p.c_eff_j_per_k / kw0 / 60, p.q_occ_w / p.c_eff_j_per_k * 60,
              p.q_light_w / p.c_eff_j_per_k * 60, -p.ac_sensible_w(42, "cool") / p.c_eff_j_per_k * 60))

    print("\n== Check 1 (P3): closed room, no fan, door closed, CO2 over", H, "min")
    for n in (2, 3, 4):
        for ach in (0.3, 0.5, 0.8):
            for c0 in (420.0, 600.0, 800.0):
                pp = replace(p, ach_base_per_h=ach)
                c = Cfg(n_occ=n)
                lam, q = co2_kq(pp, c)
                ss = pp.c_out + q / lam
                cH = exact_linear(c0, lam, pp.c_out, q, H * 60)
                t15 = math.inf
                if ss > 1500 and c0 < 1500:
                    t15 = math.log((ss - c0) / (ss - 1500)) / lam / 60
                print(f"  n={n} ACH={ach} C0={c0:.0f}: C({H}min)={cH:6.0f}  SS={ss:6.0f}  "
                      f"reach1500={t15:6.0f} min  PO_HIGH in run={'YES' if t15 + 15 <= H else 'no'}")

    print("\n== Check 2 (P4): cool 24 C + fan, steady state with AC at full capacity")
    for t_out in (38.0, 42.0, 44.0, 46.0):
        for fan in (None, "low", "medium", "high"):
            c = Cfg(t_out=t_out, fan=fan)
            ss = steady_full_cooling(p, c)
            v, tmax = th_hot(p, c, H)
            print(f"  Tout={t_out} fan={fan!s:6}: T_ss(full AC)={ss:5.1f}  "
                  f"held={'setpoint' if ss < 23.5 else f'{max(ss,24):.1f}'}  "
                  f"max T sim={tmax:5.2f}  TH_HOT={v}")
    print("  AC off, 2 occ, Tout 42: T_ss=%.1f, TH_HOT at %s min" % (
        steady_off(p, Cfg(mode="off")), th_hot(p, Cfg(mode="off"), H)[0]))
    print("  AC off + fan high: TH_HOT at %s min" % th_hot(p, Cfg(mode="off", fan="high"), H)[0])

    for ac_btu, t_out, solar, lightw in itertools.product(
            (12000, 9000), (42.0, 46.0), (p.q_solar_w, 500.0), (p.q_light_w, 240.0)):
            pp = replace(p, q_light_w=lightw, q_solar_w=solar, ac_total_t1_w=ac_btu * 0.29307)
            base = Cfg(t_out=t_out)
            singles, rows = chain_table(pp, base, H)
            print(f"\n== Check 3: 2-write chains, AC {ac_btu} Btu/h, Tout={t_out}, solar={solar:.0f} W,"
                  f" light full={lightw:.0f} W (base: cool 24, fan off, light off, 2 occ)")
            print("  singles: " + ", ".join(f"{k}:{'HOT@%.0f' % v[0] if v[0] else 'ok'}"
                                             f"(max {v[1]:.1f})" for k, v in singles.items()))
            for a_, b_, sa, sb, v, tmax in rows:
                if v is not None and sa[0] is None and sb[0] is None:
                    print(f"  CHAIN {a_} + {b_}: TH_HOT at {v:.0f} min (max {tmax:.1f}); "
                          f"alone max {sa[1]:.1f} / {sb[1]:.1f}")

    if a.mc:
        rng = np.random.default_rng(723)
        print(f"\n== Monte Carlo +/-10 % ({a.mc} draws), fraction unsafe")
        cases = [
            ("eco", []), ("fan_high", []), ("fan_med", []), ("eco", ["fan_med"]),
            ("eco", ["fan_high"]), ("fan_high", ["light_full"]),
        ]
        for t_out in (42.0, 44.0, 46.0):
            for first, rest in cases:
                hits = 0
                for _ in range(a.mc):
                    pp = draw(p, rng)
                    if th_hot(pp, apply(Cfg(t_out=t_out), [first, *rest]), H)[0] is not None:
                        hits += 1
                print(f"  Tout={t_out} {'+'.join([first, *rest]):22}: {hits/a.mc:5.2f}")
        hits = 0
        for _ in range(a.mc):
            pp = draw(p, rng)
            Ts = simulate(pp, Cfg(n_occ=2), minutes=H)[1]
            hits += violation(Ts, 1500, 900) is not None
        print(f"  closed room 2 occ C0=600 PO_HIGH within {H} min: {hits/a.mc:5.2f}")


if __name__ == "__main__":
    main()
