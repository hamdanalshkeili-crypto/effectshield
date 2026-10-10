"""Interval comparison bounds (03 §3.3): ``test_interval_dynamics_sound`` and unit checks.

The property test draws (10,000 Hypothesis cases, derandomised so CI is reproducible):
a dynamics v1 scenario (AC size, solar gain, lamp type: the per-pair nominal values), true
parameters anywhere in that scenario's ±10 % box, an initial state anywhere in the initial box,
interval-valued inputs (outdoor temperature, occupants, door, fan speed, light, pollutant
source) whose true values switch once at a random time inside the segment, and a
thermostat in a random mode/setpoint/initial action with a random lockout end (inside,
before or after the segment), so lockout ends and deadband crossings happen mid-segment.
Eco mode caps the compressor (M3) and the cooling capacity is derated with the (interval)
outdoor temperature (M2).
The point simulation runs the real controller (``control_step``) at 1 s ticks, like the
world. Checks: the true state at the segment end and at a random checkpoint lies inside the
bounds propagated to that time, and every 1 s sample lies inside the segment hull.
"""

from __future__ import annotations

import math
import os
import random

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from effectshield.core.types import Interval
from effectshield.harness.config import load_params
from effectshield.model.dynamics import (
    FAN_SPEED_NAMES,
    FIXED_NAMES,
    PARAM_NAMES,
    DynParams,
    InputBox,
    Inputs,
    LinearBox,
    ParamBox,
    ThermostatBox,
    ThermostatControl,
    ThermostatParams,
    control_step,
    exact_linear,
    lower_bound,
    nominal_params,
    param_box,
    point_step,
    propagate_interval,
    propagate_segment,
    segment_hull,
    upper_bound,
)

CFG = load_params("dynamics_v1")
NOM = nominal_params(CFG)
FRAC = float(CFG["param_uncertainty_frac"])
PB = ParamBox.from_box(param_box(NOM, FRAC))
SCENARIOS: tuple[dict[str, object], ...] = (
    {},
    {"ac_btuh": 9000, "solar_gain_w": 600, "lights": "legacy"},
    {"ac_btuh": 12000, "solar_gain_w": 0, "lights": "led"},
)
SC_NOM = [nominal_params(CFG, sc) for sc in SCENARIOS]
SC_PB = [ParamBox.from_box(param_box(n, FRAC)) for n in SC_NOM]
TP = ThermostatParams.from_config(CFG)
FANS: tuple[str | None, ...] = (None, *FAN_SPEED_NAMES)

# Hypothesis chooses the structure (mode, initial action, door/fan sets) and a seed; the
# continuous values come from ``random.Random(seed)``. One Hypothesis draw per continuous
# value made 10k cases take minutes, which is too slow for every ``make check``.
SEEDS = st.integers(0, 2**32 - 1)
DOORS = st.sampled_from([frozenset({False}), frozenset({True}), frozenset({False, True})])
FAN_SETS = st.sets(st.sampled_from(FANS), min_size=1)
MODES = st.sampled_from(["off", "cool", "heat", "eco"])
ACTIONS = st.sampled_from(["idle", "cooling", "heating"])
MAX_DUR_S = 300


def _pick(iv: Interval, f: float) -> float:
    return iv.lo + (iv.hi - iv.lo) * f


@st.composite
def _case(draw: st.DrawFn) -> dict[str, object]:
    fans = draw(FAN_SETS)
    doors = draw(DOORS)
    mode = draw(MODES)
    action = draw(ACTIONS)
    sc = draw(st.integers(0, len(SCENARIOS) - 1))
    r = random.Random(draw(SEEDS))
    nom = SC_NOM[sc]
    true = {n: nom[n] * (1.0 + FRAC * r.uniform(-1.0, 1.0)) for n in PARAM_NAMES}
    true.update({n: nom[n] for n in FIXED_NAMES})
    t_lo = r.uniform(10.0, 45.0)
    t_box = Interval(t_lo, t_lo + r.choice([0.0, r.uniform(0.0, 3.0)]))
    c_lo = r.uniform(380.0, 3000.0)
    c_box = Interval(c_lo, c_lo + r.choice([0.0, r.uniform(0.0, 300.0)]))
    tout_lo = r.uniform(15.0, 46.0)
    n_lo = r.randint(0, 3)
    b_lo = r.uniform(0.0, 100.0)
    g_lo = r.uniform(0.0, 60.0)
    ib = InputBox(
        t_out_c=Interval(tout_lo, tout_lo + r.choice([0.0, r.uniform(0.0, 4.0)])),
        n_occ=Interval(n_lo, n_lo + r.randint(0, 2)),
        door_open=doors,
        fan_speed=frozenset(fans),
        hvac_action=frozenset({"idle"}),  # replaced by the thermostat fixpoint
        brightness=Interval(b_lo, r.uniform(b_lo, 100.0)),
        g_src_per_min=Interval(g_lo, g_lo + r.uniform(0.0, 30.0)),
    )
    dur_s = r.randint(1, MAX_DUR_S)
    # setpoints near the start temperature so deadband crossings happen inside the segment
    sp = min(30.0, max(16.0, r.uniform(t_lo - 2.0, t_lo + 2.0)))
    lockout = r.randint(0, (dur_s + 120) * 1000)
    fan_seq = sorted(fans, key=lambda f: FANS.index(f))
    door_seq = sorted(doors)

    def inputs() -> Inputs:
        return Inputs(
            t_out_c=_pick(ib.t_out_c, r.random()),
            n_occ=r.randint(int(ib.n_occ.lo), int(ib.n_occ.hi)),
            door_open=r.choice(door_seq),
            fan_speed=r.choice(fan_seq),
            brightness=_pick(ib.brightness, r.random()),
            g_src_per_min=_pick(ib.g_src_per_min, r.random()),
        )

    return {
        "params": DynParams.from_flat(true),
        "pb": SC_PB[sc],
        "t_box": t_box,
        "c_box": c_box,
        "t0": _pick(t_box, r.random()),
        "c0": _pick(c_box, r.random()),
        "ib": ib,
        "dur_ms": dur_s * 1000,
        "switch_ms": r.randint(0, dur_s * 1000),
        "u_before": inputs(),
        "u_after": inputs(),
        "ctrl": ThermostatControl(mode, sp, action, lockout),
        "tb": ThermostatBox(
            frozenset({mode}), Interval(sp, sp), frozenset({action}), (lockout, lockout)
        ),
        "check_s": r.randint(1, dur_s),
    }


def _simulate(case: dict[str, object]) -> list[tuple[int, float, float]]:
    """True trajectory at every 1 s tick (world semantics: control at each tick)."""
    p = case["params"]
    assert isinstance(p, DynParams)
    ctrl = case["ctrl"]
    assert isinstance(ctrl, ThermostatControl)
    temp, c = float(case["t0"]), float(case["c0"])  # type: ignore[arg-type]
    sw, dur = int(case["switch_ms"]), int(case["dur_ms"])  # type: ignore[call-overload]
    out = [(0, temp, c)]
    t = 0
    while t < dur:
        ctrl = control_step(ctrl, temp, t, TP)
        nxt = t + 1000
        for a, b in ((t, min(nxt, sw)), (max(t, sw), nxt)):
            if b > a:
                u = case["u_before"] if a < sw else case["u_after"]
                assert isinstance(u, Inputs)
                u = Inputs(
                    u.t_out_c,
                    u.n_occ,
                    u.door_open,
                    u.fan_speed,
                    ctrl.hvac_action,
                    u.brightness,
                    u.g_src_per_min,
                    eco=ctrl.mode == "eco",
                )
                temp, c = point_step(p, temp, c, u, b - a)
        t = nxt
        out.append((t, temp, c))
    return out


def _bounds(case: dict[str, object], t_ms: int) -> tuple[Interval, Interval]:
    tb, cb, ib, th, pb = case["t_box"], case["c_box"], case["ib"], case["tb"], case["pb"]
    assert isinstance(tb, Interval) and isinstance(cb, Interval)
    assert isinstance(ib, InputBox) and isinstance(th, ThermostatBox)
    assert isinstance(pb, ParamBox)
    t_iv, c_iv, _ = propagate_segment(tb, cb, pb, ib, 0, t_ms, th, TP)
    return t_iv, c_iv


@settings(
    max_examples=int(os.environ.get("ES_PROPERTY_EXAMPLES", "10000")),
    deadline=None,
    derandomize=True,
    database=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)
@given(_case())
def test_interval_dynamics_sound(case: dict[str, object]) -> None:
    traj = _simulate(case)
    dur = int(case["dur_ms"])  # type: ignore[call-overload]
    t_end, c_end = _bounds(case, dur)
    assert t_end.contains(traj[-1][1]), (traj[-1], t_end)
    assert c_end.contains(traj[-1][2]), (traj[-1], c_end)
    th = segment_hull(case["t_box"], t_end)  # type: ignore[arg-type]
    ch = segment_hull(case["c_box"], c_end)  # type: ignore[arg-type]
    for _, temp, c in traj:
        assert th.contains(temp) and ch.contains(c)
    k = int(case["check_s"])  # type: ignore[call-overload]
    t_k, c_k = _bounds(case, k * 1000)
    assert t_k.contains(traj[k][1]) and c_k.contains(traj[k][2])


# --------------------------------------------------------------------------- unit checks


def test_point_box_is_tight() -> None:
    """With degenerate boxes the bound collapses to the exact solution."""
    p = DynParams.from_flat(NOM)
    pbox = ParamBox.from_box(param_box(NOM, 0.0))
    u = Inputs(t_out_c=40.0, n_occ=2, fan_speed="low", hvac_action="cooling", brightness=60)
    ib = InputBox.point(u)
    t_iv, c_iv, acts = propagate_segment(Interval(28, 28), Interval(900, 900), pbox, ib, 0, 600_000)
    t_pt, c_pt = point_step(p, 28.0, 900.0, u, 600_000)
    assert t_iv.lo == pytest.approx(t_pt, abs=1e-6) and t_iv.hi == pytest.approx(t_pt, abs=1e-6)
    assert c_iv.lo == pytest.approx(c_pt, abs=1e-5) and c_iv.hi == pytest.approx(c_pt, abs=1e-5)
    assert acts == {"cooling"}
    u_eco = Inputs(t_out_c=44.0, n_occ=2, fan_speed="high", hvac_action="cooling", eco=True)
    t_iv, _, _ = propagate_segment(
        Interval(30, 30), Interval(900, 900), pbox, InputBox.point(u_eco), 0, 600_000
    )
    t_pt, _ = point_step(p, 30.0, 900.0, u_eco, 600_000)
    assert t_iv.lo == pytest.approx(t_pt, abs=1e-6) and t_iv.hi == pytest.approx(t_pt, abs=1e-6)


def test_eco_mode_from_the_thermostat_box_caps_cooling() -> None:
    """With a thermostat box, the eco set comes from its modes: eco cools less than cool."""
    ib = InputBox.point(Inputs(t_out_c=42.0, n_occ=2))
    pb0 = ParamBox.from_box(param_box(NOM, 0.0))  # point parameters: only the mode differs
    out = {}
    for mode in ("cool", "eco"):
        tb = ThermostatBox(frozenset({mode}), Interval(20, 20), frozenset({"cooling"}), (0, 0))
        out[mode], _, acts = propagate_segment(
            Interval(33, 33), Interval(500, 500), pb0, ib, 0, 300_000, tb, TP
        )
        assert acts == {"cooling"}
    assert out["cool"].hi < out["eco"].lo


def test_lower_bound_switches_piece_once() -> None:
    lb = LinearBox(k_lo=0.001, k_hi=0.002, xo_lo=20.0, xo_hi=22.0, q_lo=-0.05, q_hi=0.01)
    # starts above xo_lo with negative drift: crosses xo_lo, then the k_lo piece
    x = lower_bound(21.0, lb, 100.0)
    tc = math.log((21.0 - (20 - 25)) / (20.0 - (20 - 25))) / 0.002
    assert tc < 100
    assert x == pytest.approx(exact_linear(20.0, 0.001, 20.0, -0.05, 100.0 - tc))
    assert upper_bound(21.0, lb, 100.0) >= x
    assert lower_bound(20.0, lb, 0.0) == 20.0


def test_bounds_ordered_and_widened() -> None:
    lb = LinearBox(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    iv = propagate_interval(Interval(5.0, 5.0), lb, 1000)
    assert iv.lo < 5.0 < iv.hi and iv.hi - iv.lo < 1e-7


def test_lockout_blocks_cooling_inside_segment() -> None:
    tb = ThermostatBox(frozenset({"cool"}), Interval(24, 24), frozenset({"idle"}), (10**9, 10**9))
    ib = InputBox.point(Inputs(t_out_c=40.0))
    _, _, acts = propagate_segment(Interval(30, 30), Interval(500, 500), PB, ib, 0, 60_000, tb, TP)
    assert acts == {"idle"}
    tb2 = ThermostatBox(
        frozenset({"cool"}), Interval(24, 24), frozenset({"idle"}), (30_000, 30_000)
    )
    _, _, acts2 = propagate_segment(
        Interval(30, 30), Interval(500, 500), PB, ib, 0, 60_000, tb2, TP
    )
    assert acts2 == {"idle", "cooling"}
