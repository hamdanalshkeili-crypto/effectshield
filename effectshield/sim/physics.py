"""Glue between the world's true state and ``model/dynamics.py`` point dynamics.

``point_physics(params)`` returns the ``PhysicsFn`` that ``World(physics=...)`` calls to
integrate the environment over ``dt_ms`` with the inputs in force at the start of the
interval (the world integrates up to every input change first, so inputs are exactly
piecewise constant).

``env`` keys: ``temp_c``, ``pollutant_ppm`` (state variables) and the exogenous inputs
``t_out_c`` (outdoor temperature) and ``g_src_per_min`` (pollutant source rate), which are
held, not integrated.
"""

from __future__ import annotations

from collections.abc import Mapping

from effectshield.core.types import DeviceKind, SimMs, TrueState
from effectshield.model.dynamics import DynParams, Inputs, point_step
from effectshield.sim.world import PhysicsFn

ENV_STATE_KEYS: tuple[str, ...] = ("temp_c", "pollutant_ppm")
ENV_INPUT_KEYS: tuple[str, ...] = ("t_out_c", "g_src_per_min")


def inputs_from_state(state: TrueState) -> Inputs:
    """The dynamics inputs held by ``state`` (one zone: occupancy summed over zones)."""
    fan_speed: str | None = None
    hvac = "idle"
    eco = False
    brightness = 0.0
    door_open = False
    for dev in state.devices.values():
        a = dev.attrs
        if dev.kind is DeviceKind.FAN and a["on"]:
            fan_speed = str(a["speed"])
        elif dev.kind is DeviceKind.THERMOSTAT:
            hvac = str(a["hvac_action"])
            eco = a["mode"] == "eco"
        elif dev.kind is DeviceKind.LIGHT and a["on"]:
            brightness = float(a["brightness"])
        elif dev.kind is DeviceKind.DOOR:
            door_open = bool(a["open"])
    return Inputs(
        t_out_c=float(state.env["t_out_c"]),
        n_occ=int(sum(state.occupancy.values())),
        door_open=door_open,
        fan_speed=fan_speed,
        hvac_action=hvac,
        brightness=brightness,
        g_src_per_min=float(state.env.get("g_src_per_min", 0.0)),
        eco=eco,
    )


def point_physics(params: DynParams) -> PhysicsFn:
    """``PhysicsFn`` for the 02 §2.4 point dynamics with the given (true) parameters."""

    def physics(state: TrueState, dt_ms: SimMs) -> Mapping[str, float]:
        u = inputs_from_state(state)
        t, c = point_step(
            params, float(state.env["temp_c"]), float(state.env["pollutant_ppm"]), u, dt_ms
        )
        env = dict(state.env)
        env["temp_c"] = t
        env["pollutant_ppm"] = c
        return env

    return physics
