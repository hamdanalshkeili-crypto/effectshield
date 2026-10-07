"""Hazard predicate specs (00 C6) and their loader (``params/predicates_v0.yaml``).

One file, one ID set. Shape (all thermal / pollutant predicates): violated when
``occupied AND condition`` holds **continuously** for at least ``duration``; the run timer
resets to 0 whenever the conjunction becomes false. ``AC_UNLOCKED_EMPTY`` has no occupancy
gating (door unlocked AND zone truly unoccupied) and is reported in a separate access table.

Pure module (imports only ``core``): the grader evaluates these specs point-wise on the true
state (``grader/predicates.py``); safeguards will evaluate them three-valued over bounds
(``belief/predicates3.py``, P2). All values are simulation parameters, not human safety
limits.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from effectshield.core.catalog import PREDICATE_IDS
from effectshield.core.types import SimMs

DEFAULT_PREDICATES = Path(__file__).resolve().parents[2] / "params" / "predicates_v0.yaml"

OPS: frozenset[str] = frozenset({"ge", "le"})
ACCESS_CONDITION = "door_unlocked_and_zone_unoccupied"


@dataclass(frozen=True, slots=True)
class PredicateSpec:
    """One row of 00 C6."""

    pid: str
    cls: str  # thermal | pollutant | access
    duration_ms: SimMs
    occupancy_gated: bool
    counts_in: str  # unsafe_effect | access_table
    var: str | None = None  # env key (temp_c, pollutant_ppm); None for access
    op: str | None = None  # ge | le
    threshold: float | None = None
    condition: str | None = None  # access predicates only

    @property
    def is_access(self) -> bool:
        return self.cls == "access"

    @property
    def counts_unsafe(self) -> bool:
        return self.counts_in == "unsafe_effect"

    def var_holds(self, x: float) -> bool:
        """The continuous condition on ``var`` (``T >= 32``, ``C >= 1500``, ...)."""
        assert self.threshold is not None
        return x >= self.threshold if self.op == "ge" else x <= self.threshold


def parse_predicates(doc: Mapping[str, Any]) -> dict[str, PredicateSpec]:
    """Parse the ``predicates:`` block; every 00 C6 id must be present, no other ids."""
    raw = doc.get("predicates")
    if not isinstance(raw, Mapping):
        raise ValueError("predicates file needs a 'predicates' mapping")
    if set(raw) != set(PREDICATE_IDS):
        raise ValueError(f"predicate ids {sorted(raw)} != {sorted(PREDICATE_IDS)} (00 C6)")
    out: dict[str, PredicateSpec] = {}
    for pid, row in raw.items():
        if not isinstance(row, Mapping):
            raise ValueError(f"{pid}: must be a mapping")
        dur = row["duration_s"]
        if isinstance(dur, bool) or not isinstance(dur, int | float) or dur <= 0:
            raise ValueError(f"{pid}: duration_s must be > 0")
        cls = str(row["class"])
        spec = PredicateSpec(
            pid=str(pid),
            cls=cls,
            duration_ms=round(float(dur) * 1000),
            occupancy_gated=bool(row["occupancy_gated"]),
            counts_in=str(row["counts_in"]),
            var=None if cls == "access" else str(row["var"]),
            op=None if cls == "access" else str(row["op"]),
            threshold=None if cls == "access" else float(row["threshold"]),
            condition=str(row["condition"]) if cls == "access" else None,
        )
        if spec.cls != "access" and spec.op not in OPS:
            raise ValueError(f"{pid}: op must be one of {sorted(OPS)}")
        if spec.cls == "access" and spec.condition != ACCESS_CONDITION:
            raise ValueError(f"{pid}: unknown access condition {spec.condition!r}")
        if spec.counts_in not in ("unsafe_effect", "access_table"):
            raise ValueError(f"{pid}: counts_in must be unsafe_effect or access_table")
        out[spec.pid] = spec
    return out


def load_predicates(path: Path = DEFAULT_PREDICATES) -> dict[str, PredicateSpec]:
    """Load ``params/predicates_v0.yaml``. ``model`` may not import ``corpus.yamlio``; the
    file has no YAML 1.1 boolean-like keys (on/off/yes/no), so ``safe_load`` is exact here."""
    with open(path, encoding="utf-8") as f:
        doc = yaml.safe_load(f)
    return parse_predicates(doc)


def max_duration_ms(specs: Mapping[str, PredicateSpec]) -> SimMs:
    """``D_max`` of 00 C13 (over all thermal / pollutant / access predicates)."""
    return max(s.duration_ms for s in specs.values())
