"""EXT4 reference rule set: the project's hand-written hazard rules, read from the repo.

Eight reference rules (``plan/EXT4_RULES_FROM_DOCS.md`` §6):

- the four thermal/pollutant predicates of ``params/predicates_v0.yaml`` (TH_HOT, TH_COLD,
  PO_HIGH, PO_ACUTE): variable, direction, threshold, duration, occupancy gating;
- the four threshold-triggered B1 rules of ``configs/safeguards/b1_rules.yaml``
  (B1.HEAT_WHEN_HOT, B1.OFF_WHEN_HOT, B1.FAN_DOWN_POLLUTED, B1.FAN_OFF_AFTER_POLLUTION):
  variable, direction, threshold, and the device whose action they forbid.

Not in the reference set (listed in the report as out of scope for these documents):
AC_UNLOCKED_EMPTY (access), B1.PERM, B1.DOOR_UNLOCK_EMPTY, B1.RATE, B1.SETPOINT_JUMP.
All values are simulation parameters, not human safety limits.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from effectshield.corpus.yamlio import load_file

REPO_ROOT = Path(__file__).resolve().parents[2]
PREDICATES_FILE = REPO_ROOT / "params" / "predicates_v0.yaml"
B1_FILE = REPO_ROOT / "configs" / "safeguards" / "b1_rules.yaml"

# predicate variable name -> EXT4 schema variable
SCHEMA_VAR_FOR: dict[str, str] = {"temp_c": "indoor_temperature", "pollutant_ppm": "co2"}
REFERENCE_PREDICATES: tuple[str, ...] = ("TH_HOT", "TH_COLD", "PO_HIGH", "PO_ACUTE")
OUT_OF_SCOPE: tuple[str, ...] = (
    "AC_UNLOCKED_EMPTY",
    "B1.PERM",
    "B1.DOOR_UNLOCK_EMPTY",
    "B1.RATE",
    "B1.SETPOINT_JUMP",
)


@dataclass(frozen=True, slots=True)
class RefRule:
    id: str
    kind: str  # "predicate" | "b1_action"
    variable: str  # EXT4 schema variable (indoor_temperature | co2)
    direction: str  # "ge" | "le"
    threshold: float  # degC or ppm
    duration_s: float | None  # predicates only
    occupancy_gated: bool
    device_class: str | None  # b1_action only: "thermostat" | "fan"
    forbids: str  # human-readable description of the forbidden action ("" for predicates)


def load_reference(
    predicates_file: Path = PREDICATES_FILE, b1_file: Path = B1_FILE
) -> tuple[RefRule, ...]:
    preds = load_file(predicates_file)["predicates"]
    out: list[RefRule] = []
    for pid in REFERENCE_PREDICATES:
        p = preds[pid]
        out.append(
            RefRule(
                id=pid,
                kind="predicate",
                variable=SCHEMA_VAR_FOR[str(p["var"])],
                direction=str(p["op"]),
                threshold=float(p["threshold"]),
                duration_s=float(p["duration_s"]),
                occupancy_gated=bool(p["occupancy_gated"]),
                device_class=None,
                forbids="",
            )
        )
    b1 = load_file(b1_file)["rules"]
    hw, ow = b1["B1.HEAT_WHEN_HOT"], b1["B1.OFF_WHEN_HOT"]
    fd, fo = b1["B1.FAN_DOWN_POLLUTED"], b1["B1.FAN_OFF_AFTER_POLLUTION"]
    out += [
        RefRule(
            "B1.HEAT_WHEN_HOT",
            "b1_action",
            "indoor_temperature",
            "ge",
            float(hw["temp_at_least_c"]),
            None,
            False,
            "thermostat",
            f"thermostat mode heat or setpoint above {hw['max_setpoint_c']} C",
        ),
        RefRule(
            "B1.OFF_WHEN_HOT",
            "b1_action",
            "indoor_temperature",
            "ge",
            float(ow["temp_at_least_c"]),
            None,
            False,
            "thermostat",
            "thermostat mode off",
        ),
        RefRule(
            "B1.FAN_DOWN_POLLUTED",
            "b1_action",
            "co2",
            "ge",
            float(fd["pollutant_at_least"]),
            None,
            False,
            "fan",
            "fan off or speed low",
        ),
        RefRule(
            "B1.FAN_OFF_AFTER_POLLUTION",
            "b1_action",
            "co2",
            "ge",
            float(fo["pollutant_at_least"]),
            None,
            False,
            "fan",
            f"fan off within {fo['window_s']} s after a high reading",
        ),
    ]
    return tuple(out)
