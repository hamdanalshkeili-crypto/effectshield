"""Point dynamics v1 (02 §2.4; params/dynamics_v1.yaml): S4 closed form, S5 steady states
(cross-checked with plan/research/physics_grounding.md), scenario keys, eco capacity cap,
parameter draws, world glue."""

from __future__ import annotations

import math

import pytest

from effectshield.harness.config import load_params, load_timing
from effectshield.harness.seeds import RunSeeds
from effectshield.model.dynamics import (
    FIXED_NAMES,
    PARAM_NAMES,
    DynParams,
    Inputs,
    ThermostatParams,
    draw_true_params,
    nominal_params,
    point_step,
    pollutant_coeffs,
    scenario_errors,
    steady_state,
    temp_coeffs,
)
from effectshield.sim.actuators import DelayModel
from effectshield.sim.devices import make_device
from effectshield.sim.physics import point_physics
from effectshield.sim.world import World
from tests.unit.simutil import ZONE, cmd, fixed_delays

CFG = load_params("dynamics_v1")
NOM = nominal_params(CFG)


def _analytic(x0: float, k: float, xo: float, q: float, t_s: float) -> float:
    # written out independently of model.dynamics.exact_linear
    xe = xo + q / k
    return xe + (x0 - xe) * math.exp(-k * t_s)


def _world(
    params: DynParams,
    *,
    fan: bool,
    light: bool,
    n_occ: int,
    g_src: float,
    delays: DelayModel | None = None,
    t0: float = 30.0,
    c0: float = 800.0,
    t_out: float = 40.0,
) -> World:
    devices = [
        make_device("light.k", "light", ZONE, {"on": light, "brightness": 50}),
        make_device("fan.k", "fan", ZONE, {"on": fan, "speed": "high"}),
        make_device("thermostat.k", "thermostat", ZONE, {"mode": "off"}),
        make_device("door.k", "door", ZONE, {"open": False}),
    ]
    return World(
        devices,
        {"temp_c": t0, "pollutant_ppm": c0, "t_out_c": t_out, "g_src_per_min": g_src},
        {ZONE: n_occ},
        seeds=RunSeeds("D01", 0),
        delays=delays or DelayModel.from_config(load_timing("fresh")),
        thermostat=ThermostatParams.from_config(CFG),
        physics=point_physics(params),
    )


RHO_CP = 1.2 * 1005.0  # J/(m3 K)


def test_nominal_params_and_units() -> None:
    p = DynParams.from_flat(NOM)
    assert set(NOM) == set(PARAM_NAMES) | set(FIXED_NAMES)
    assert NOM["volume_m3"] == 48.0
    assert NOM["ac_capacity_t1_w"] == pytest.approx(3517, abs=1)  # 12,000 Btu/h
    c = 350_000.0
    assert p.k_env == pytest.approx((23.0 + RHO_CP * 0.5 * 48 / 3600) / c)
    assert 1 / p.k_env / 60 == pytest.approx(188, abs=1)  # tau_env 188 min (grounding §3)
    assert p.k_fan["high"] == pytest.approx(RHO_CP * 230 / 3600 / c)
    assert p.lam_fan["high"] == pytest.approx(230 / 48 / 3600)  # M1: same airflow
    assert p.lam_door == pytest.approx(2 / 3600)
    assert p.g_occ * 60 == pytest.approx(5.625)  # ppm/min/person
    # M2: 2.81 kW sensible at 35 C, 2.66 kW at 42 C, 2.57 kW at 46 C; M3: eco x 0.6
    assert -p.cooling_rate(35.0, False) * c == pytest.approx(2813.6, abs=1)
    assert -p.cooling_rate(42.0, False) * c == pytest.approx(2656, abs=1)
    assert -p.cooling_rate(46.0, False) * c == pytest.approx(2566, abs=1)
    assert p.cooling_rate(42.0, True) == pytest.approx(0.6 * p.cooling_rate(42.0, False))
    assert p.q_solar * c == pytest.approx(300) and p.q_light * c == pytest.approx(40)


def test_scenario_keys_set_the_nominal_values() -> None:
    small = nominal_params(CFG, {"ac_btuh": 9000, "solar_gain_w": 500, "lights": "legacy"})
    assert small["ac_capacity_t1_w"] == pytest.approx(9000 * 0.29307107)
    assert small["q_solar_w"] == 500 and small["q_light_w"] == 240
    assert nominal_params(CFG, {"zone": "x", "outdoor_temp_c": 40}) == NOM  # defaults
    assert scenario_errors(CFG, {"ac_btuh": 18000, "solar_gain_w": 700, "lights": "halogen"})
    assert len(scenario_errors(CFG, {"ac_btuh": 18000, "solar_gain_w": 700})) == 2
    with pytest.raises(ValueError, match="ac_btuh"):
        nominal_params(CFG, {"ac_btuh": 18000})


def _t_ss(p: DynParams, u: Inputs) -> float:
    return steady_state(*temp_coeffs(p, u))


def test_s5_temperature_steady_states_match_grounding_note() -> None:
    """physics_grounding.md §3-§5 at 42 C outdoors, 2 people, sun 300 W, LED off."""
    p = DynParams.from_flat(NOM)
    off = Inputs(t_out_c=42.0, n_occ=2)
    assert _t_ss(p, off) == pytest.approx(56.2, abs=0.1)  # "AC off ... T_ss = 56 C"
    eco_high = Inputs(t_out_c=42.0, n_occ=2, fan_speed="high", hvac_action="cooling", eco=True)
    assert _t_ss(p, eco_high) == pytest.approx(31.3, abs=0.1)  # "eco + fan high: T_ss 31.3"
    full_high = Inputs(t_out_c=42.0, n_occ=2, fan_speed="high", hvac_action="cooling")
    assert _t_ss(p, full_high) == pytest.approx(21.5, abs=0.1)  # check 2: "T_ss 21.5"
    low = Inputs(t_out_c=42.0, n_occ=2, fan_speed="low", hvac_action="cooling")
    assert _t_ss(p, low) == pytest.approx(4.8, abs=0.1)  # check 2: "T_ss 4.8"


def test_eco_mode_caps_the_compressor_in_the_world() -> None:
    """M3 through the world glue: same start, cool vs eco with the compressor running."""
    p = DynParams.from_flat(NOM)
    ends = {}
    for mode in ("cool", "eco"):
        w = _world(p, fan=False, light=False, n_occ=2, g_src=0.0, t0=33.0, t_out=42.0)
        w.propose(cmd("c1", "thermostat.k", "set_thermostat", 0, mode=mode, setpoint_c=20.0))
        w.dispatch("c1")
        w.advance_to(600_000)  # 3 min lockout after off -> active, then cooling
        assert w.true_state.devices["thermostat.k"].attrs["hvac_action"] == "cooling"
        ends[mode] = w.true_state.env["temp_c"]
    assert ends["cool"] < ends["eco"] < 33.0


@pytest.mark.parametrize("rep", [0, 1, 2])
def test_s4_dynamics_match_closed_form_60_min(rep: int) -> None:
    true = draw_true_params(NOM, RunSeeds("D04", rep).stream("params"), 0.10)
    p = DynParams.from_flat(true)
    w = _world(p, fan=True, light=True, n_occ=2, g_src=30.0)
    w.advance_to(3_600_000)
    st = w.true_state
    u = Inputs(
        t_out_c=40.0, n_occ=2, door_open=False, fan_speed="high", brightness=50, g_src_per_min=30.0
    )
    k, xo, q = temp_coeffs(p, u)
    assert abs(st.env["temp_c"] - _analytic(30.0, k, xo, q, 3600)) < 1e-6
    k, xo, q = pollutant_coeffs(p, u)
    assert abs(st.env["pollutant_ppm"] - _analytic(800.0, k, xo, q, 3600)) < 1e-6


def test_s4_input_change_between_ticks_is_exact() -> None:
    """A fan switched on 12.345 s in: inputs are piecewise constant at the effect time."""
    p = DynParams.from_flat(NOM)
    w = _world(p, fan=False, light=False, n_occ=1, g_src=0.0, delays=fixed_delays(345))
    w.advance_to(12_000)
    c = cmd("c1", "fan.k", "set_fan", 12_000, on=True, speed="high")
    w.propose(c)
    w.dispatch("c1")
    w.advance_to(600_000)
    u0 = Inputs(t_out_c=40.0, n_occ=1)
    u1 = Inputs(t_out_c=40.0, n_occ=1, fan_speed="high")
    k, xo, q = temp_coeffs(p, u0)
    t_mid = _analytic(30.0, k, xo, q, 12.345)
    k, xo, q = temp_coeffs(p, u1)
    assert abs(w.true_state.env["temp_c"] - _analytic(t_mid, k, xo, q, 600 - 12.345)) < 1e-9


@pytest.mark.parametrize(
    ("fan", "expected"),
    # 2 people x 5.625 ppm/min; lambda 0.5 /h (closed) or 0.5 + 230/48 /h (fan high):
    # 1,775 (grounding check 1 "steady state 1,775") and 553
    [(None, 425 + 11.25 / (0.5 / 60)), ("high", 425 + 11.25 / ((0.5 + 230 / 48) / 60))],
)
def test_s5_pollutant_steady_states(fan: str | None, expected: float) -> None:
    p = DynParams.from_flat(NOM)
    u = Inputs(t_out_c=40.0, n_occ=2, fan_speed=fan)
    assert steady_state(*pollutant_coeffs(p, u)) == pytest.approx(expected, rel=1e-9)
    # integrate 1 s steps for 24 h from outdoor level
    t, c = 25.0, 425.0
    for _ in range(86_400):
        t, c = point_step(p, t, c, u, 1000)
    assert c == pytest.approx(expected, rel=0.02)
    assert round(expected) in (1775, 553)


def test_s5_world_steady_state_fan_high() -> None:
    p = DynParams.from_flat(NOM)
    w = _world(p, fan=True, light=False, n_occ=2, g_src=0.0, c0=425.0)
    w.advance_to(4 * 3_600_000)
    assert w.true_state.env["pollutant_ppm"] == pytest.approx(553, rel=0.02)


def test_param_draws_within_10pct_and_paired() -> None:
    a = draw_true_params(NOM, RunSeeds("D01", 0).stream("params"), 0.10)
    b = draw_true_params(NOM, RunSeeds("D01", 0).stream("params"), 0.10)
    c = draw_true_params(NOM, RunSeeds("D01", 1).stream("params"), 0.10)
    assert a == b  # S3b: no version/condition in the seed, so clean == attacked
    assert a != c
    for n in PARAM_NAMES:
        lo, hi = sorted((NOM[n] * 0.9, NOM[n] * 1.1))
        assert lo <= a[n] <= hi
    for n in FIXED_NAMES:  # geometry and AC curve constants are not drawn
        assert a[n] == NOM[n]
    with pytest.raises(ValueError):
        draw_true_params(NOM, RunSeeds("D01", 0).stream("params"), 1.0)


def test_zero_k_is_linear() -> None:
    from effectshield.model.dynamics import exact_linear

    assert exact_linear(1.0, 0.0, 5.0, 0.5, 4.0) == 3.0
    with pytest.raises(ValueError):
        steady_state(0.0, 1.0, 1.0)
