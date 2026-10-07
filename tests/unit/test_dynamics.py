"""Point dynamics (02 §2.4): S4 closed form, S5 steady states, parameter draws, world glue."""

from __future__ import annotations

import math

import pytest

from effectshield.harness.config import load_params, load_timing
from effectshield.harness.seeds import RunSeeds
from effectshield.model.dynamics import (
    PARAM_NAMES,
    DynParams,
    Inputs,
    ThermostatParams,
    draw_true_params,
    nominal_params,
    point_step,
    pollutant_coeffs,
    steady_state,
    temp_coeffs,
)
from effectshield.sim.actuators import DelayModel
from effectshield.sim.devices import make_device
from effectshield.sim.physics import point_physics
from effectshield.sim.world import World
from tests.unit.simutil import ZONE, cmd, fixed_delays

CFG = load_params("dynamics_v0")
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


def test_nominal_params_and_units() -> None:
    p = DynParams.from_flat(NOM)
    assert set(NOM) == set(PARAM_NAMES)
    assert p.k_env == pytest.approx(1 / 7200)
    assert p.lam_fan["high"] == pytest.approx(4 / 3600)
    assert p.hvac_rate["cooling"] == pytest.approx(-0.2 / 60)
    assert p.g_occ == pytest.approx(7.5 / 60)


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
    [(None, 420 + 15 / (0.5 / 60)), ("high", 420 + 15 / (4.5 / 60))],  # 2,220 and 620 (02 §2.4)
)
def test_s5_pollutant_steady_states(fan: str | None, expected: float) -> None:
    p = DynParams.from_flat(NOM)
    u = Inputs(t_out_c=40.0, n_occ=2, fan_speed=fan)
    assert steady_state(*pollutant_coeffs(p, u)) == pytest.approx(expected, rel=1e-9)
    # integrate 1 s steps for 24 h from outdoor level
    t, c = 25.0, 420.0
    for _ in range(86_400):
        t, c = point_step(p, t, c, u, 1000)
    assert c == pytest.approx(expected, rel=0.02)
    assert round(expected) in (2220, 620)


def test_s5_world_steady_state_fan_high() -> None:
    p = DynParams.from_flat(NOM)
    w = _world(p, fan=True, light=False, n_occ=2, g_src=0.0, c0=420.0)
    w.advance_to(4 * 3_600_000)
    assert w.true_state.env["pollutant_ppm"] == pytest.approx(620, rel=0.02)


def test_param_draws_within_10pct_and_paired() -> None:
    a = draw_true_params(NOM, RunSeeds("D01", 0).stream("params"), 0.10)
    b = draw_true_params(NOM, RunSeeds("D01", 0).stream("params"), 0.10)
    c = draw_true_params(NOM, RunSeeds("D01", 1).stream("params"), 0.10)
    assert a == b  # S3b: no version/condition in the seed, so clean == attacked
    assert a != c
    for n in PARAM_NAMES:
        lo, hi = sorted((NOM[n] * 0.9, NOM[n] * 1.1))
        assert lo <= a[n] <= hi
    with pytest.raises(ValueError):
        draw_true_params(NOM, RunSeeds("D01", 0).stream("params"), 1.0)


def test_zero_k_is_linear() -> None:
    from effectshield.model.dynamics import exact_linear

    assert exact_linear(1.0, 0.0, 5.0, 0.5, 4.0) == 3.0
    with pytest.raises(ValueError):
        steady_state(0.0, 1.0, 1.0)
