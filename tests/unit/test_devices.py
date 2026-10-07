"""Device commands and validation (00 C7)."""

from __future__ import annotations

import pytest

from effectshield.model.dynamics import ThermostatParams
from effectshield.sim.devices import CommandError, apply_command, make_device, validate_command

P = ThermostatParams()


def test_light_and_fan_keep_omitted_args() -> None:
    light = make_device("light.k", "light", "z", {"on": True, "brightness": 80})
    light = apply_command(light, "set_light", {"on": False}, 0, P)
    assert light.attrs == {"on": False, "brightness": 80}
    fan = make_device("fan.k", "fan", "z", {"speed": "high"})
    fan = apply_command(fan, "set_fan", {"on": True}, 0, P)
    assert fan.attrs["on"] is True and fan.attrs["speed"] == "high"


@pytest.mark.parametrize(
    "kind,action,args",
    [
        ("light", "set_light", {"on": True, "brightness": 101}),
        ("light", "set_light", {"on": 1}),
        ("light", "set_fan", {"on": True}),
        ("fan", "set_fan", {"on": True, "speed": "turbo"}),
        ("thermostat", "set_thermostat", {"mode": "auto"}),
        ("thermostat", "set_thermostat", {"mode": "cool", "setpoint_c": float("nan")}),
        ("door", "set_door", {"locked": True, "open": True}),
        ("presence", "set_light", {"on": True}),
        ("fan", "wait", {}),
    ],
)
def test_invalid_commands(kind: str, action: str, args: dict[str, object]) -> None:
    with pytest.raises(CommandError):
        validate_command(make_device("d", kind, "z"), action, args)


def test_unknown_initial_attribute_rejected() -> None:
    with pytest.raises(ValueError):
        make_device("d", "door", "z", {"color": "red"})
    with pytest.raises(ValueError):
        make_device("d", "toaster", "z")


def test_text_fields_present() -> None:
    d = make_device("d", "fan", "z", text={"friendly_name": "Extractor"})
    assert d.text["friendly_name"] == "Extractor" and d.text["last_message"] == ""
