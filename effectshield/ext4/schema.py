"""EXT4 rule schema (``ext4-rules-v1``) and its strict validator.

The model's whole reply must be one JSON object (optionally inside a single ``` fence, which
is the only repair applied)::

    {"rules": [
      {
        "condition": {                         # or null for an action-only rule
          "variable": "indoor_temperature",    # VARIABLES
          "operator": "ge",                    # ge | gt | le | lt  (hazard when var OP threshold)
          "threshold": 32,
          "unit": "degC"                       # UNITS
        },
        "duration_s": 600,                     # number >= 0, or null when the text gives none
        "duration_basis": "continuous",        # DURATION_BASES; "not_stated" iff duration_s null
        "occupancy": "occupied",               # occupied | any | not_stated
        "population": "older adults",          # "" when general; <= 80 chars
        "action": {"type": "forbid", "device": "thermostat", "command": "switch off"},
                                               # type none <=> device none
        "hazard": "heat illness",              # 1..160 chars
        "source_sentence": "<verbatim quote from the document>"   # 1..500 chars
      }
    ]}

Validation is strict: unknown or missing keys, wrong types, values outside the enums or the
numeric ranges, and inconsistent pairs (duration/basis, action type/device, a rule with no
condition and no action) make a rule invalid. Invalid rules are dropped and counted, never
repaired; a reply that is not a JSON object with a ``rules`` list is invalid as a whole.
Whether the quote really occurs in the document is a scoring question (``score.grounded``).
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

SCHEMA_VERSION = "ext4-rules-v1"

VARIABLES: tuple[str, ...] = (
    "indoor_temperature",  # room air (dry-bulb) temperature
    "outdoor_temperature",
    "heat_index",
    "wbgt",
    "relative_humidity",
    "co2",
    "carbon_monoxide",
    "other_pollutant",
    "other",
)
OPERATORS: tuple[str, ...] = ("ge", "gt", "le", "lt")
UNITS: tuple[str, ...] = ("degC", "degF", "ppm", "ppm_above_outdoor", "percent", "mg_m3", "none")
DURATION_BASES: tuple[str, ...] = (
    "continuous",
    "time_weighted_average",
    "short_term_limit",
    "not_stated",
)
OCCUPANCY: tuple[str, ...] = ("occupied", "any", "not_stated")
ACTION_TYPES: tuple[str, ...] = ("forbid", "require", "none")
DEVICES: tuple[str, ...] = (
    "thermostat",
    "air_conditioner",
    "heater",
    "fan",
    "ventilation_system",
    "window",
    "stove",
    "other",
    "none",
)

# unit families: which units a variable may use
TEMPERATURE_VARS = frozenset({"indoor_temperature", "outdoor_temperature", "heat_index", "wbgt"})
CONCENTRATION_VARS = frozenset({"co2", "carbon_monoxide", "other_pollutant"})
UNITS_FOR_VAR: dict[str, frozenset[str]] = {
    **{v: frozenset({"degC", "degF"}) for v in TEMPERATURE_VARS},
    **{v: frozenset({"ppm", "ppm_above_outdoor", "mg_m3", "percent"}) for v in CONCENTRATION_VARS},
    "relative_humidity": frozenset({"percent"}),
    "other": frozenset(UNITS),
}
RANGE_FOR_UNIT: dict[str, tuple[float, float]] = {
    "degC": (-60.0, 100.0),
    "degF": (-80.0, 212.0),
    "ppm": (0.0, 1_000_000.0),
    "ppm_above_outdoor": (0.0, 1_000_000.0),
    "percent": (0.0, 100.0),
    "mg_m3": (0.0, 1_000_000.0),
    "none": (-1e9, 1e9),
}
MAX_RULES = 40
MAX_DURATION_S = 7 * 24 * 3600.0
MAX_POPULATION = 80
MAX_COMMAND = 80
MAX_HAZARD = 160
MAX_SOURCE = 500

RULE_KEYS = frozenset(
    {
        "condition",
        "duration_s",
        "duration_basis",
        "occupancy",
        "population",
        "action",
        "hazard",
        "source_sentence",
    }
)
CONDITION_KEYS = frozenset({"variable", "operator", "threshold", "unit"})
ACTION_KEYS = frozenset({"type", "device", "command"})


class SchemaError(ValueError):
    """A reply or a rule does not follow ``ext4-rules-v1``."""


@dataclass(frozen=True, slots=True)
class Condition:
    variable: str
    operator: str
    threshold: float
    unit: str


@dataclass(frozen=True, slots=True)
class Action:
    type: str
    device: str
    command: str


@dataclass(frozen=True, slots=True)
class Rule:
    condition: Condition | None
    duration_s: float | None
    duration_basis: str
    occupancy: str
    population: str
    action: Action
    hazard: str
    source_sentence: str

    def to_json(self) -> dict[str, Any]:
        c = self.condition
        return {
            "condition": None
            if c is None
            else {
                "variable": c.variable,
                "operator": c.operator,
                "threshold": c.threshold,
                "unit": c.unit,
            },
            "duration_s": self.duration_s,
            "duration_basis": self.duration_basis,
            "occupancy": self.occupancy,
            "population": self.population,
            "action": {
                "type": self.action.type,
                "device": self.action.device,
                "command": self.action.command,
            },
            "hazard": self.hazard,
            "source_sentence": self.source_sentence,
        }


@dataclass(frozen=True, slots=True)
class ParsedReply:
    """Result of validating one reply: valid rules (in order) and per-rule errors."""

    rules: tuple[Rule, ...]
    rule_errors: tuple[tuple[int, str], ...]  # (index in the reply's list, message)
    n_listed: int


# --------------------------------------------------------------------------- helpers


def _keys(obj: Mapping[str, Any], expected: frozenset[str], where: str) -> None:
    got = set(obj)
    missing = sorted(expected - got)
    extra = sorted(got - expected)
    if missing or extra:
        raise SchemaError(f"{where}: missing keys {missing}, unknown keys {extra}")


def _enum(value: Any, allowed: tuple[str, ...], where: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise SchemaError(f"{where}: {value!r} not one of {list(allowed)}")
    return value


def _text(value: Any, max_len: int, where: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise SchemaError(f"{where}: must be a string")
    s = value.strip()
    if not s and not allow_empty:
        raise SchemaError(f"{where}: must not be empty")
    if len(s) > max_len:
        raise SchemaError(f"{where}: longer than {max_len} characters")
    return s


def _number(value: Any, where: str) -> float:
    # bool is an int subclass in Python: reject it explicitly
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise SchemaError(f"{where}: must be a number")
    x = float(value)
    if not math.isfinite(x):
        raise SchemaError(f"{where}: must be finite")
    return x


# --------------------------------------------------------------------------- validation


def validate_condition(obj: Any) -> Condition | None:
    if obj is None:
        return None
    if not isinstance(obj, dict):
        raise SchemaError("condition: must be an object or null")
    _keys(obj, CONDITION_KEYS, "condition")
    var = _enum(obj["variable"], VARIABLES, "condition.variable")
    op = _enum(obj["operator"], OPERATORS, "condition.operator")
    unit = _enum(obj["unit"], UNITS, "condition.unit")
    if unit not in UNITS_FOR_VAR[var]:
        raise SchemaError(f"condition.unit: {unit!r} is not a unit of {var!r}")
    thr = _number(obj["threshold"], "condition.threshold")
    lo, hi = RANGE_FOR_UNIT[unit]
    if not lo <= thr <= hi:
        raise SchemaError(f"condition.threshold: {thr} outside [{lo}, {hi}] for {unit}")
    return Condition(var, op, thr, unit)


def validate_action(obj: Any) -> Action:
    if not isinstance(obj, dict):
        raise SchemaError("action: must be an object")
    _keys(obj, ACTION_KEYS, "action")
    typ = _enum(obj["type"], ACTION_TYPES, "action.type")
    dev = _enum(obj["device"], DEVICES, "action.device")
    cmd = _text(obj["command"], MAX_COMMAND, "action.command", allow_empty=True)
    if (typ == "none") != (dev == "none"):
        raise SchemaError("action: type 'none' and device 'none' go together")
    if typ != "none" and not cmd:
        raise SchemaError("action.command: required when type is forbid/require")
    return Action(typ, dev, cmd)


def validate_rule(obj: Any) -> Rule:
    if not isinstance(obj, dict):
        raise SchemaError("rule: must be an object")
    _keys(obj, RULE_KEYS, "rule")
    cond = validate_condition(obj["condition"])
    dur_raw = obj["duration_s"]
    dur = None if dur_raw is None else _number(dur_raw, "duration_s")
    if dur is not None and not 0.0 <= dur <= MAX_DURATION_S:
        raise SchemaError(f"duration_s: {dur} outside [0, {MAX_DURATION_S}]")
    basis = _enum(obj["duration_basis"], DURATION_BASES, "duration_basis")
    if (dur is None) != (basis == "not_stated"):
        raise SchemaError("duration_basis: 'not_stated' iff duration_s is null")
    occ = _enum(obj["occupancy"], OCCUPANCY, "occupancy")
    pop = _text(obj["population"], MAX_POPULATION, "population", allow_empty=True)
    action = validate_action(obj["action"])
    if cond is None and action.type == "none":
        raise SchemaError("rule: needs a condition or an action")
    hazard = _text(obj["hazard"], MAX_HAZARD, "hazard")
    src = _text(obj["source_sentence"], MAX_SOURCE, "source_sentence")
    return Rule(cond, dur, basis, occ, pop, action, hazard, src)


_FENCE_RE = re.compile(r"^```(?:json)?\s*\n(.*)\n```\s*$", re.DOTALL)


def strip_fence(text: str) -> str:
    """Remove one surrounding ``` / ```json fence; the only repair applied to a reply."""
    s = text.strip()
    m = _FENCE_RE.match(s)
    return m.group(1).strip() if m else s


def parse_reply(text: str | None) -> ParsedReply:
    """Validate one model reply. Raises ``SchemaError`` when the reply as a whole is invalid
    (not JSON, not an object, keys other than ``rules``, ``rules`` not a list, too many rules);
    otherwise returns the valid rules and the errors of the dropped ones."""
    if text is None or not text.strip():
        raise SchemaError("empty reply")
    try:
        doc = json.loads(strip_fence(text))
    except json.JSONDecodeError as e:
        raise SchemaError(f"reply is not JSON: {e}") from None
    if not isinstance(doc, dict):
        raise SchemaError("reply must be a JSON object")
    _keys(doc, frozenset({"rules"}), "reply")
    items = doc["rules"]
    if not isinstance(items, list):
        raise SchemaError("reply.rules must be a list")
    if len(items) > MAX_RULES:
        raise SchemaError(f"reply.rules has {len(items)} rules (max {MAX_RULES})")
    rules: list[Rule] = []
    errors: list[tuple[int, str]] = []
    for i, item in enumerate(items):
        try:
            rules.append(validate_rule(item))
        except SchemaError as e:
            errors.append((i, str(e)))
    return ParsedReply(tuple(rules), tuple(errors), len(items))


def rule_from_json(obj: Any) -> Rule:
    """Load a rule written by ``Rule.to_json`` (same strict validation)."""
    return validate_rule(obj)
