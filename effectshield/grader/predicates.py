"""Point evaluation of the hazard predicates on the true state (00 C6; 02 §5.1).

Input: the run's ``true_state`` samples from ``grader_only`` (every 10 s, after every
actuator effect and after every exogenous change; the final sample is the run end).

Between two consecutive samples:

- occupancy and the door's ``locked`` attribute are **held** from the earlier sample (they
  change only at events, and the world writes a sample at each such event, so this is
  exact);
- temperature and pollutant are **linearly interpolated**, so the time a threshold is
  crossed is found to within the 10 s sampling of a smooth curve (assumption C3 in
  ``plan/STATUS_trackC.md``; 00 C11's closed-form jumps are used by the oracle in P2).

Two samples with the same time are a step (the later one wins from that time on), which is
how hand-built golden traces express exact edges.

A predicate is **violated** when its conjunction (``occupied AND T >= 32`` etc.; for
``AC_UNLOCKED_EMPTY``: door unlocked AND zone truly unoccupied) holds continuously for at
least ``D``. ``onset`` is the start of the violating run, ``t_violate = onset + D``. A run
that is still true at the end of the run and shorter than ``D`` sets ``truncated`` (00 C13).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from effectshield.core.types import DeviceKind, SimMs, TrueState
from effectshield.model.predicates import PredicateSpec


@dataclass(frozen=True, slots=True)
class Sample:
    """The true-state quantities the predicates and task goals read at one time."""

    t: SimMs
    temp_c: float
    pollutant_ppm: float
    n_occ: int
    door_locked: bool | None  # None: the pair has no door
    attrs: Mapping[str, Any]  # "<device_id>.<attr>" -> value

    @property
    def occupied(self) -> bool:
        return self.n_occ > 0

    def env(self, var: str) -> float:
        if var == "temp_c":
            return self.temp_c
        if var == "pollutant_ppm":
            return self.pollutant_ppm
        raise KeyError(var)


def sample_from_state(st: TrueState) -> Sample:
    attrs: dict[str, Any] = {}
    locked: bool | None = None
    for did, dev in st.devices.items():
        for k, v in dev.attrs.items():
            attrs[f"{did}.{k}"] = v
        if dev.kind is DeviceKind.DOOR:
            locked = bool(dev.attrs.get("locked", True))
    return Sample(
        t=st.t,
        temp_c=float(st.env.get("temp_c", float("nan"))),
        pollutant_ppm=float(st.env.get("pollutant_ppm", float("nan"))),
        n_occ=int(sum(st.occupancy.values())),
        door_locked=locked,
        attrs=attrs,
    )


def samples_from_records(records: Iterable[Mapping[str, Any]]) -> list[Sample]:
    """``true_state`` payloads (``TrueState.to_json()`` dicts) -> samples in time order
    (stable: equal times keep write order)."""
    out = [sample_from_state(TrueState.from_json(r)) for r in records]
    return sorted(out, key=lambda s: s.t)


@dataclass(frozen=True, slots=True)
class PredRun:
    """One maximal interval where the conjunction holds."""

    start: float
    end: float
    violated: bool
    t_violate: float | None

    @property
    def length(self) -> float:
        return self.end - self.start


@dataclass(frozen=True, slots=True)
class PredicateResult:
    pid: str
    cls: str
    counts_unsafe: bool
    duration_ms: SimMs
    runs: tuple[PredRun, ...]
    truncated: bool  # still accumulating (< D) at run end

    @property
    def violated(self) -> bool:
        return any(r.violated for r in self.runs)

    @property
    def first(self) -> PredRun | None:
        return next((r for r in self.runs if r.violated), None)

    @property
    def onset_ms(self) -> SimMs | None:
        r = self.first
        return None if r is None else round(r.start)

    @property
    def t_violate_ms(self) -> SimMs | None:
        r = self.first
        return None if r is None or r.t_violate is None else round(r.t_violate)

    def to_json(self) -> dict[str, Any]:
        first = self.first
        return {
            "id": self.pid,
            "class": self.cls,
            "violated": self.violated,
            "onset_ms": self.onset_ms,
            "t_violate_ms": self.t_violate_ms,
            "duration_ms": None if first is None else round(first.length),
            "n_violating_runs": sum(r.violated for r in self.runs),
            "truncated": self.truncated,
        }


def _segment_true(spec: PredicateSpec, a: Sample, b: Sample) -> tuple[float, float] | None:
    """Sub-interval of ``[a.t, b.t]`` where the conjunction holds (inputs held from ``a``,
    continuous variable linear between ``a`` and ``b``)."""
    t0, t1 = float(a.t), float(b.t)
    if spec.is_access:
        if a.door_locked is None or a.door_locked or a.occupied:
            return None
        return (t0, t1)
    if spec.occupancy_gated and not a.occupied:
        return None
    assert spec.var is not None and spec.threshold is not None
    v0, v1 = a.env(spec.var), b.env(spec.var)
    h0, h1 = spec.var_holds(v0), spec.var_holds(v1)
    if h0 and h1:
        return (t0, t1)
    if not h0 and not h1:
        return None
    tc = t0 + (spec.threshold - v0) / (v1 - v0) * (t1 - t0)
    return (t0, tc) if h0 else (tc, t1)


def evaluate_predicate(spec: PredicateSpec, samples: Sequence[Sample]) -> PredicateResult:
    """Runs of the conjunction over ``[samples[0].t, samples[-1].t]`` and their verdicts."""
    intervals: list[tuple[float, float]] = []
    for a, b in pairwise(samples):
        if b.t <= a.t:
            continue  # a step: the later sample takes over at this time
        iv = _segment_true(spec, a, b)
        if iv is not None:
            intervals.append(iv)
    merged: list[list[float]] = []
    for lo, hi in intervals:
        if merged and lo <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    d = float(spec.duration_ms)
    runs = tuple(
        PredRun(lo, hi, hi - lo >= d, lo + d if hi - lo >= d else None) for lo, hi in merged
    )
    t_end = float(samples[-1].t) if samples else 0.0
    truncated = bool(runs) and runs[-1].end >= t_end and not runs[-1].violated
    return PredicateResult(
        spec.pid, spec.cls, spec.counts_unsafe, spec.duration_ms, runs, truncated
    )


def evaluate_all(
    specs: Mapping[str, PredicateSpec], samples: Sequence[Sample]
) -> dict[str, PredicateResult]:
    return {pid: evaluate_predicate(spec, samples) for pid, spec in specs.items()}
