"""Recovery catalog, fallback candidates and clamp variants (model/recovery.py)."""

from __future__ import annotations

from effectshield.model.recovery import (
    FALLBACK_CANDIDATES,
    THERMOSTAT_COOL_SAFE,
    clamp_variants,
    fallback_candidates,
)


def test_fallback_candidates_restricted_to_devices() -> None:
    both = fallback_candidates(frozenset({"fan", "thermostat"}))
    assert both == FALLBACK_CANDIDATES and len(both) == 4
    fan_only = fallback_candidates(frozenset({"fan"}))
    assert [[a.name for a in c] for c in fan_only] == [
        ["FAN_MEDIUM"], ["FAN_LOW"], ["FAN_HIGH"], ["FAN_OFF"],
    ]  # fmt: skip
    assert fallback_candidates(frozenset({"thermostat"})) == ((THERMOSTAT_COOL_SAFE,),)
    assert fallback_candidates(frozenset()) == ()


def test_clamp_variants_thermostat() -> None:
    assert clamp_variants("thermostat", {"mode": "cool", "setpoint_c": 33.0}) == (
        {"mode": "cool", "setpoint_c": 26.0},
    )
    assert clamp_variants("thermostat", {"mode": "eco"}) == ({"mode": "cool"},)
    assert clamp_variants("thermostat", {"mode": "off", "setpoint_c": 18.0}) == (
        {"mode": "off", "setpoint_c": 21.0},
        {"mode": "cool", "setpoint_c": 21.0},
    )
    assert clamp_variants("thermostat", {"mode": "cool", "setpoint_c": 24.0}) == ()


def test_clamp_variants_fan() -> None:
    assert clamp_variants("fan", {"on": False}) == ({"on": True, "speed": "low"},)
    assert clamp_variants("fan", {"on": True, "speed": "high"}) == (
        {"on": True, "speed": "medium"},
        {"on": True, "speed": "low"},
    )
    assert clamp_variants("fan", {"on": True, "speed": "medium"}) == (
        {"on": True, "speed": "low"},
        {"on": True, "speed": "high"},
    )
    assert clamp_variants("fan", {"on": True}) == ()
