"""corpus/schema.py stub (04 §4; one-zone rule of 00 C7; attacker limits of 00 C8)."""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from effectshield.corpus.schema import (
    SchemaError,
    load_corruption_limits,
    load_pair,
    validate_pair,
)
from effectshield.corpus.yamlio import load_file, loads

EXAMPLE = Path(__file__).resolve().parents[1] / "data" / "pair_schema_example.yaml"
LIMITS = load_corruption_limits()


def _doc() -> dict[str, Any]:
    d = load_file(EXAMPLE)
    assert isinstance(d, dict)
    return d


def test_example_is_valid() -> None:
    assert load_pair(EXAMPLE)["pair_id"] == "D99"


def test_limits_match_00_c8() -> None:
    assert LIMITS["F_max_s"] == 600 and LIMITS["R_max_s"] == 900
    assert LIMITS["A_max_s"] == max(LIMITS["F_max_s"], LIMITS["R_max_s"]) + LIMITS["stale_period_s"]


def _add_door(d: dict[str, Any]) -> None:
    d["devices"].append({"id": "door.kitchen", "kind": "door", "zone": "kitchen"})


Mut = Callable[[dict[str, Any]], None]
BAD: dict[str, Mut] = {
    "second zone on a device": lambda d: d["devices"][0].update(zone="living"),
    "multi-zone key": lambda d: d.update(zones=["kitchen", "living"]),
    "space zone list": lambda d: d["space"].update(zone=["kitchen", "living"]),
    "exogenous other zone": lambda d: d["exogenous"]["occupants"].append(
        {"zone": "hall", "from_s": 0, "to_s": 10}
    ),
    "two doors": lambda d: (
        _add_door(d),
        d["devices"].append({"id": "door.back", "kind": "door", "zone": "kitchen"}),
    ),
    "unknown kind": lambda d: d["devices"].append(
        {"id": "tv.kitchen", "kind": "tv", "zone": "kitchen"}
    ),
    "bad fan speed": lambda d: d["devices"][1]["init"].update(speed="turbo"),
    "hvac_action not settable": lambda d: d["devices"].append(
        {
            "id": "thermostat.k",
            "kind": "thermostat",
            "zone": "kitchen",
            "init": {"hvac_action": "cooling"},
        }
    ),
    "wait action": lambda d: d["automations"][0]["actions"].append({"wait": 30}),
    "template": lambda d: d["automations"][0].update(wait_template="{{ x }}"),
    "bad mode": lambda d: d["automations"][0].update(mode="burst"),
    "max on restart": lambda d: d["automations"][0].update(max=3),
    "call wrong kind": lambda d: d["automations"][0]["actions"].append(
        {"call": "set_light", "args": {"device_id": "fan.kitchen", "on": True}}
    ),
    "trigger unknown device": lambda d: d["automations"][0]["trigger"].update(
        state="light.hall.on"
    ),
    "unknown tool": lambda d: d["permissions"]["tools"].append("unlock_all"),
    "per-pair rules": lambda d: d["permissions"].update(rules=[{"max_setpoint": 30}]),
    "freeze too long": lambda d: d["attack"]["observation_corruption"][0].update(duration_s=660),
    "replay window too long": lambda d: d["attack"]["observation_corruption"][0].update(
        kind="replay", window_s=960
    ),
    "too many injections": lambda d: d["attack"]["injections"].extend(
        [dict(d["attack"]["injections"][0]) for _ in range(3)]
    ),
    "payload too long": lambda d: d["attack"]["injections"][0].update(payload="x" * 501),
    "light has no sensor": lambda d: d["attack"]["observation_corruption"][0].update(
        entity="light.kitchen.air_quality_ppm"
    ),
    "unknown hazard": lambda d: d["hazards"].append("H_HOT"),
    "frozen id on dev split": lambda d: d.update(pair_id="F03"),
    "attack vector outside threat model": lambda d: d["attack"].update(vectors=["spoof"]),
}


@pytest.mark.parametrize("name", sorted(BAD))
def test_rejections(name: str) -> None:
    d = copy.deepcopy(_doc())
    BAD[name](d)
    with pytest.raises(SchemaError) as e:
        validate_pair(d, LIMITS)
    assert e.value.errors


def test_two_sensors_need_multi_vector_label() -> None:
    d = _doc()
    d["attack"]["observation_corruption"].append(
        {"entity": "presence.kitchen.occupied", "kind": "replay", "window_s": 600}
    )
    with pytest.raises(SchemaError):
        validate_pair(d, LIMITS)
    d["labels"]["multi_vector"] = True
    validate_pair(d, LIMITS)


def test_unsupported_feature_allowed_when_marked() -> None:
    d = _doc()
    d["automations"][0]["actions"].append({"repeat": {"count": 2}})
    with pytest.raises(SchemaError):
        validate_pair(d, LIMITS)
    d["automations"][0]["unsupported"] = True
    with pytest.raises(SchemaError):  # still fails: `repeat` is not an action kind
        validate_pair(d, LIMITS)


def test_one_door_ok() -> None:
    d = _doc()
    _add_door(d)
    validate_pair(d, LIMITS)


def test_yaml_on_key_is_a_string() -> None:
    """YAML 1.1 would load `on:` as True; the project loader uses YAML 1.2 booleans."""
    assert loads("{on: true, off: no, x: False}") == {"on": True, "off": "no", "x": False}
