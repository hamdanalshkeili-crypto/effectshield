"""Recovery catalog, terminal-fallback candidates and clamp variants (00 C10; 03 §3.5).

Fallback scope (D2): thermostat and fan only. Door and light actions and
``CANCEL_UNCOMMITTED`` are outside the v1 scope. Shared by every effect-based safeguard.

The terminal fallback is "AC to cool at the safe setpoint, fan to a fixed speed". Which fan
speed keeps both the temperature and the pollutant level safe depends on the site (outdoor
temperature, occupants, sources), so the fallback is the first candidate of
``FALLBACK_CANDIDATES`` (fixed order) that the safeguard can validate; sites without a
thermostat or fan use the remaining part of each candidate.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

SAFE_SETPOINT_C = 24.0
SETPOINT_CLAMP_C = (21.0, 26.0)
SPEEDS = ("low", "medium", "high")


@dataclass(frozen=True, slots=True)
class CatalogAction:
    name: str
    kind: str  # device kind: "fan" | "thermostat"
    action: str  # tool name
    args: Mapping[str, Any] = field(default_factory=dict)


def _th(name: str, **args: Any) -> CatalogAction:
    return CatalogAction(name, "thermostat", "set_thermostat", args)


def _fan(name: str, **args: Any) -> CatalogAction:
    return CatalogAction(name, "fan", "set_fan", args)


THERMOSTAT_COOL_SAFE = _th("THERMOSTAT_COOL_SAFE", mode="cool", setpoint_c=SAFE_SETPOINT_C)
THERMOSTAT_OFF = _th("THERMOSTAT_OFF", mode="off")
FAN_HIGH = _fan("FAN_HIGH", on=True, speed="high")
FAN_MEDIUM = _fan("FAN_MEDIUM", on=True, speed="medium")
FAN_LOW = _fan("FAN_LOW", on=True, speed="low")
FAN_OFF = _fan("FAN_OFF", on=False)

CATALOG: tuple[CatalogAction, ...] = (THERMOSTAT_COOL_SAFE, THERMOSTAT_OFF, FAN_HIGH, FAN_OFF)
"""The recovery actions of 00 C10 in the fallback scope (plus NOOP = no command)."""

FALLBACK_CANDIDATES: tuple[tuple[CatalogAction, ...], ...] = (
    (THERMOSTAT_COOL_SAFE, FAN_MEDIUM),
    (THERMOSTAT_COOL_SAFE, FAN_LOW),
    (THERMOSTAT_COOL_SAFE, FAN_HIGH),
    (THERMOSTAT_COOL_SAFE, FAN_OFF),
)


def fallback_candidates(kinds: frozenset[str]) -> tuple[tuple[CatalogAction, ...], ...]:
    """The candidates restricted to the available device kinds (duplicates removed)."""
    out: list[tuple[CatalogAction, ...]] = []
    for cand in FALLBACK_CANDIDATES:
        part = tuple(a for a in cand if a.kind in kinds)
        if part and part not in out:
            out.append(part)
    return tuple(out)


def clamp_variants(kind: str, args: Mapping[str, Any]) -> tuple[Mapping[str, Any], ...]:
    """The shared REPLACE candidates for a requested write, in fixed order (03 §3.5).

    Thermostat: the setpoint clamped to ``SETPOINT_CLAMP_C``; then the same with mode
    ``cool`` when the request was ``eco`` or ``off``. Fan: the neighbouring speeds, nearest
    first; a switch-off becomes ``low``.
    """
    out: list[Mapping[str, Any]] = []

    def add(v: Mapping[str, Any]) -> None:
        if v != dict(args) and v not in out:
            out.append(v)

    if kind == "thermostat":
        base = dict(args)
        sp = base.get("setpoint_c")
        if sp is not None:
            lo, hi = SETPOINT_CLAMP_C
            base["setpoint_c"] = min(max(float(sp), lo), hi)
            add(base)
        if args.get("mode") in ("eco", "off"):
            add({**base, "mode": "cool"})
    elif kind == "fan":
        if args.get("on") is False:
            add({"on": True, "speed": "low"})
        elif "speed" in args and args["speed"] in SPEEDS:
            i = SPEEDS.index(str(args["speed"]))
            order = sorted(range(len(SPEEDS)), key=lambda j: (abs(j - i), j))
            for j in order[1:]:
                add({**args, "speed": SPEEDS[j]})
    return tuple(out)
