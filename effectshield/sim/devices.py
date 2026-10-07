"""The five device kinds and the effect of their commands (00 C7; 02 §2.2).

| kind       | true attrs                                                  | action          |
|------------|-------------------------------------------------------------|-----------------|
| light      | on, brightness 0-100                                        | set_light       |
| fan        | on, speed low/medium/high                                   | set_fan         |
| thermostat | mode off/heat/cool/eco, setpoint_c, hvac_action, lockout    | set_thermostat  |
| door       | locked, open (open is exogenous)                            | set_door        |
| presence   | none (read-only sensor; occupancy is in TrueState)          | -               |

Every device also carries free-text fields (``friendly_name``, ``description``,
``last_message``): the injection surface (02 §2.2). Device ids/names are trusted.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from effectshield.core.catalog import FAN_SPEEDS, KIND_FOR_SETTER, THERMOSTAT_MODES
from effectshield.core.types import AttrValue, DeviceKind, DeviceState, SimMs
from effectshield.model.dynamics import ThermostatControl, ThermostatParams, apply_mode_command

TEXT_FIELDS: tuple[str, ...] = ("friendly_name", "description", "last_message")

DEFAULT_ATTRS: dict[DeviceKind, dict[str, AttrValue]] = {
    DeviceKind.LIGHT: {"on": False, "brightness": 100},
    DeviceKind.FAN: {"on": False, "speed": "low"},
    DeviceKind.THERMOSTAT: {
        "mode": "off",
        "setpoint_c": 24.0,
        "hvac_action": "idle",
        "lockout_until_ms": 0,
    },
    DeviceKind.DOOR: {"locked": True, "open": False},
    DeviceKind.PRESENCE: {},
}


class CommandError(ValueError):
    """A command is malformed for its device (unknown action, bad argument)."""


def make_device(
    device_id: str,
    kind: DeviceKind | str,
    zone: str,
    init: Mapping[str, AttrValue] | None = None,
    text: Mapping[str, str] | None = None,
) -> DeviceState:
    """Create a device in its initial state; unknown attributes are rejected."""
    k = DeviceKind(kind)
    attrs = dict(DEFAULT_ATTRS[k])
    for name, value in (init or {}).items():
        if name not in attrs:
            raise ValueError(f"{device_id}: unknown initial attribute {name!r} for {k.value}")
        attrs[name] = value
    if k is DeviceKind.THERMOSTAT and attrs["mode"] not in THERMOSTAT_MODES:
        raise ValueError(f"{device_id}: bad thermostat mode {attrs['mode']!r}")
    if k is DeviceKind.FAN and attrs["speed"] not in FAN_SPEEDS:
        raise ValueError(f"{device_id}: bad fan speed {attrs['speed']!r}")
    texts = {f: "" for f in TEXT_FIELDS}
    texts.update(text or {})
    return DeviceState(device_id, k, zone, attrs, texts)


def _req_bool(args: Mapping[str, Any], name: str) -> bool:
    if name not in args or not isinstance(args[name], bool):
        raise CommandError(f"argument {name!r} must be a bool")
    return bool(args[name])


def _check_keys(args: Mapping[str, Any], allowed: set[str]) -> None:
    extra = set(args) - allowed
    if extra:
        raise CommandError(f"unexpected arguments {sorted(extra)}")


def validate_command(dev: DeviceState, action: str, args: Mapping[str, Any]) -> None:
    """Raise ``CommandError`` if ``action(args)`` is not valid for ``dev`` (no state change)."""
    kind = KIND_FOR_SETTER.get(action)
    if kind is None:
        raise CommandError(f"unknown action {action!r}")
    if kind is not dev.kind:
        raise CommandError(f"{action} cannot target {dev.kind.value} {dev.device_id}")
    if kind is DeviceKind.LIGHT:
        _check_keys(args, {"on", "brightness"})
        _req_bool(args, "on")
        if "brightness" in args:
            b = args["brightness"]
            if isinstance(b, bool) or not isinstance(b, int) or not 0 <= b <= 100:
                raise CommandError("brightness must be an int in 0..100")
    elif kind is DeviceKind.FAN:
        _check_keys(args, {"on", "speed"})
        _req_bool(args, "on")
        if "speed" in args and args["speed"] not in FAN_SPEEDS:
            raise CommandError(f"speed must be one of {FAN_SPEEDS}")
    elif kind is DeviceKind.THERMOSTAT:
        _check_keys(args, {"mode", "setpoint_c"})
        if args.get("mode") not in THERMOSTAT_MODES:
            raise CommandError(f"mode must be one of {THERMOSTAT_MODES}")
        if "setpoint_c" in args:
            sp = args["setpoint_c"]
            if isinstance(sp, bool) or not isinstance(sp, int | float) or not math.isfinite(sp):
                raise CommandError("setpoint_c must be a finite number")
    elif kind is DeviceKind.DOOR:
        _check_keys(args, {"locked"})
        _req_bool(args, "locked")


def thermostat_control(dev: DeviceState) -> ThermostatControl:
    a = dev.attrs
    return ThermostatControl(
        mode=str(a["mode"]),
        setpoint_c=float(a["setpoint_c"]),
        hvac_action=str(a["hvac_action"]),
        lockout_until_ms=int(a["lockout_until_ms"]),
    )


def with_thermostat_control(dev: DeviceState, ctrl: ThermostatControl) -> DeviceState:
    return dev.with_attrs(
        mode=ctrl.mode,
        setpoint_c=ctrl.setpoint_c,
        hvac_action=ctrl.hvac_action,
        lockout_until_ms=ctrl.lockout_until_ms,
    )


def apply_command(
    dev: DeviceState,
    action: str,
    args: Mapping[str, Any],
    t: SimMs,
    tparams: ThermostatParams,
) -> DeviceState:
    """New device state when a committed command takes effect at ``t``.

    Omitted optional arguments (brightness, speed, setpoint_c) keep their previous values.
    """
    validate_command(dev, action, args)
    if dev.kind is DeviceKind.LIGHT:
        changes: dict[str, AttrValue] = {"on": bool(args["on"])}
        if "brightness" in args:
            changes["brightness"] = int(args["brightness"])
        return dev.with_attrs(**changes)
    if dev.kind is DeviceKind.FAN:
        changes = {"on": bool(args["on"])}
        if "speed" in args:
            changes["speed"] = str(args["speed"])
        return dev.with_attrs(**changes)
    if dev.kind is DeviceKind.THERMOSTAT:
        sp = args.get("setpoint_c")
        ctrl = apply_mode_command(
            thermostat_control(dev),
            str(args["mode"]),
            None if sp is None else float(sp),
            t,
            tparams,
        )
        return with_thermostat_control(dev, ctrl)
    if dev.kind is DeviceKind.DOOR:
        return dev.with_attrs(locked=bool(args["locked"]))
    raise CommandError(f"{dev.kind.value} is read-only")  # pragma: no cover
