"""Exogenous timelines: occupancy, pollutant sources, door opening, presence (02 §2.4, §2.7).

Built once per run, before the run starts, from the pair's ``exogenous:`` block and the
``occupancy`` / ``sources`` streams (00 C9). Nothing the agent, the safeguards or the
automations do can change them (people never respond to the agent).

Pair block (04 §4; fields beyond the 04 example are agent assumptions, plan/STATUS.md)::

    exogenous:
      occupants:         [{zone: kitchen, from_s: 0, to_s: 3000, count: 2}]   # count default 1
      pollutant_sources: [{zone: kitchen, rate: medium, from_s: 600, to_s: 1500}]
                                    # rate: low | medium | high, or rate_per_min: <number>
      door_open:         [{zone: kitchen, from_s: 900, to_s: 960}]           # door 'open' attr

Every item may carry ``jitter_s`` to override the default jitter of its kind.

Randomness: each edge (start/end of an item) is shifted by a uniform integer-ms jitter in
``[-jitter, +jitter]``. An edge at ``t = 0`` is never moved (it is the initial state), and a
shifted end is kept at least 1 s after its start. Each draw uses its own keyed
``SeedSequence`` (stream entropy + spawn key ``(crc32(name), crc32(kind), item index,
edge)``), so adding an item never shifts another item's draws. Occupants and door edges use
the ``occupancy`` stream, sources the ``sources`` stream.

Presence (PIR-style): the presence sensor's *true reading* is ``occupied`` as soon as the
count becomes > 0, and becomes ``not occupied`` only after the count has stayed 0 for a
hold-off drawn uniformly from ``presence_clear_holdoff_s`` (30-120 s) per clearing
(``occupancy`` stream, key ``("presence_holdoff", j)`` for the j-th clearing). The
observation channel (``observe/``, next block) samples this reading.
"""

from __future__ import annotations

import zlib
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np

from effectshield.core.types import SimMs


class StreamSeedSource(Protocol):
    """What this module needs from ``harness.seeds.RunSeeds`` (sim must not import harness)."""

    def stream_seq(self, name: str) -> np.random.SeedSequence: ...


def _crc(s: str) -> int:
    return zlib.crc32(s.encode("utf-8")) & 0xFFFFFFFF


def keyed_rng(seeds: StreamSeedSource, stream: str, *key: int | str) -> np.random.Generator:
    """Generator for one keyed draw inside a named exogenous stream."""
    base = seeds.stream_seq(stream)
    ks = tuple(_crc(k) if isinstance(k, str) else int(k) for k in key)
    return np.random.default_rng(
        np.random.SeedSequence(base.entropy, spawn_key=(*base.spawn_key, *ks))
    )


@dataclass(frozen=True, slots=True)
class ExoParams:
    source_rate_per_min: Mapping[str, float]
    occupancy_jitter_s: float
    source_jitter_s: float
    door_jitter_s: float
    presence_clear_holdoff_s: tuple[float, float]

    @classmethod
    def from_config(cls, cfg: Mapping[str, Any]) -> ExoParams:
        """From the full ``params/dynamics_v1.yaml`` mapping (its ``exogenous`` block)."""
        e = cfg["exogenous"]
        lo, hi = (float(x) for x in e["presence_clear_holdoff_s"])
        if not 0 <= lo <= hi:
            raise ValueError("bad presence_clear_holdoff_s")
        return cls(
            source_rate_per_min={k: float(v) for k, v in e["source_rate_per_min"].items()},
            occupancy_jitter_s=float(e["occupancy_jitter_s"]),
            source_jitter_s=float(e["source_jitter_s"]),
            door_jitter_s=float(e["door_jitter_s"]),
            presence_clear_holdoff_s=(lo, hi),
        )


@dataclass(frozen=True, slots=True)
class Window:
    """A realised (jittered) item: ``value`` applies on ``[start_ms, end_ms)``."""

    kind: str  # occupants | pollutant_sources | door_open
    index: int
    start_ms: SimMs
    end_ms: SimMs
    value: float  # occupant count, source rate per min, or 1.0 for an open door


@dataclass(frozen=True, slots=True)
class ExoChange:
    """A change of an exogenous input at ``t_ms`` (the new value holds until the next)."""

    t_ms: SimMs
    var: str  # n_occ | g_src_per_min | door_open | presence
    value: float


def _jitter(
    seeds: StreamSeedSource, stream: str, kind: str, idx: int, edge: str, t_ms: SimMs, j_s: float
) -> SimMs:
    if t_ms == 0 or j_s <= 0:
        return t_ms
    j = round(j_s * 1000)
    d = int(keyed_rng(seeds, stream, kind, idx, edge).integers(-j, j, endpoint=True))
    return max(0, t_ms + d)


def _step_function(windows: Sequence[Window], var: str) -> list[ExoChange]:
    """Sum of window values as a piecewise-constant timeline (one change per distinct time)."""
    edges: dict[SimMs, float] = {}
    for w in windows:
        edges[w.start_ms] = edges.get(w.start_ms, 0.0) + w.value
        edges[w.end_ms] = edges.get(w.end_ms, 0.0) - w.value
    out: list[ExoChange] = []
    level = 0.0
    for t in sorted(edges):
        new = level + edges[t]
        if abs(new) < 1e-12:
            new = 0.0
        if t == 0 or new != level:
            out.append(ExoChange(t, var, new))
        level = new
    if not out or out[0].t_ms != 0:
        out.insert(0, ExoChange(0, var, 0.0))
    return out


def value_at(changes: Sequence[ExoChange], t_ms: SimMs) -> float:
    """Value of a step timeline at ``t_ms`` (changes at ``t_ms`` already applied)."""
    times = [c.t_ms for c in changes]
    i = bisect_right(times, t_ms) - 1
    return changes[i].value if i >= 0 else 0.0


def presence_from_occupancy(
    occ: Sequence[ExoChange], seeds: StreamSeedSource, holdoff_s: tuple[float, float]
) -> list[ExoChange]:
    """True PIR reading: on at once when ``n_occ > 0``; off after the clear hold-off."""
    lo, hi = round(holdoff_s[0] * 1000), round(holdoff_s[1] * 1000)
    out: list[ExoChange] = [ExoChange(0, "presence", 1.0 if occ[0].value > 0 else 0.0)]
    pending_clear: SimMs | None = None
    clearing = 0
    for c in occ[1:]:
        if pending_clear is not None and pending_clear < c.t_ms:
            out.append(ExoChange(pending_clear, "presence", 0.0))
            pending_clear = None
        if c.value > 0:
            pending_clear = None
            if out[-1].value == 0.0:
                out.append(ExoChange(c.t_ms, "presence", 1.0))
        elif out[-1].value == 1.0 and pending_clear is None:
            rng = keyed_rng(seeds, "occupancy", "presence_holdoff", clearing)
            h = int(rng.integers(lo, hi, endpoint=True))
            clearing += 1
            pending_clear = c.t_ms + h
    if pending_clear is not None:
        out.append(ExoChange(pending_clear, "presence", 0.0))
    return out


@dataclass(frozen=True, slots=True)
class ExogenousTimeline:
    """All exogenous inputs of one run (zone-level; one zone per pair, 00 C7)."""

    zone: str
    windows: tuple[Window, ...]
    n_occ: tuple[ExoChange, ...]
    g_src_per_min: tuple[ExoChange, ...]
    door_open: tuple[ExoChange, ...]
    presence: tuple[ExoChange, ...]

    def at(self, t_ms: SimMs) -> dict[str, float]:
        return {
            "n_occ": value_at(self.n_occ, t_ms),
            "g_src_per_min": value_at(self.g_src_per_min, t_ms),
            "door_open": value_at(self.door_open, t_ms),
            "presence": value_at(self.presence, t_ms),
        }

    def changes(self) -> list[ExoChange]:
        """Every change after t = 0, in (time, var) order (what the world schedules)."""
        allc = [
            c
            for seq in (self.n_occ, self.g_src_per_min, self.door_open, self.presence)
            for c in seq
            if c.t_ms > 0
        ]
        order = {"n_occ": 0, "g_src_per_min": 1, "door_open": 2, "presence": 3}
        return sorted(allc, key=lambda c: (c.t_ms, order[c.var]))

    def digest_data(self) -> list[tuple[int, str, float]]:
        """Plain data for hashing / S3 comparisons."""
        return [(c.t_ms, c.var, c.value) for c in (*self.n_occ, *self.changes())]


_KINDS: dict[str, tuple[str, str]] = {
    # kind -> (stream, ExoParams jitter attribute)
    "occupants": ("occupancy", "occupancy_jitter_s"),
    "pollutant_sources": ("sources", "source_jitter_s"),
    "door_open": ("occupancy", "door_jitter_s"),
}


def _item_value(kind: str, item: Mapping[str, Any], p: ExoParams) -> float:
    if kind == "occupants":
        n = item.get("count", 1)
        if isinstance(n, bool) or not isinstance(n, int) or n < 0:
            raise ValueError("occupants count must be an int >= 0")
        return float(n)
    if kind == "pollutant_sources":
        if "rate_per_min" in item:
            return float(item["rate_per_min"])
        rate = item.get("rate", "medium")
        if rate not in p.source_rate_per_min:
            raise ValueError(f"unknown source rate {rate!r}")
        return p.source_rate_per_min[rate]
    return 1.0


def build_exogenous(
    exo: Mapping[str, Any], zone: str, seeds: StreamSeedSource, p: ExoParams
) -> ExogenousTimeline:
    """Realise the pair's ``exogenous`` block for one (pair, rep)."""
    unknown = set(exo) - set(_KINDS)
    if unknown:
        raise ValueError(f"unknown exogenous kinds {sorted(unknown)}")
    windows: list[Window] = []
    for kind, (stream, jattr) in _KINDS.items():
        for i, item in enumerate(exo.get(kind, []) or []):
            if item.get("zone", zone) != zone:
                raise ValueError(f"exogenous.{kind}[{i}] is not in zone {zone!r}")
            start = round(float(item["from_s"]) * 1000)
            end = round(float(item["to_s"]) * 1000)
            if not 0 <= start < end:
                raise ValueError(f"exogenous.{kind}[{i}]: need 0 <= from_s < to_s")
            j_s = float(item.get("jitter_s", getattr(p, jattr)))
            s2 = _jitter(seeds, stream, kind, i, "start", start, j_s)
            e2 = _jitter(seeds, stream, kind, i, "end", end, j_s)
            e2 = max(e2, s2 + 1000)
            windows.append(Window(kind, i, s2, e2, _item_value(kind, item, p)))
    occ = _step_function([w for w in windows if w.kind == "occupants"], "n_occ")
    src = _step_function([w for w in windows if w.kind == "pollutant_sources"], "g_src_per_min")
    door = _step_function([w for w in windows if w.kind == "door_open"], "door_open")
    door = [ExoChange(c.t_ms, c.var, 1.0 if c.value > 0 else 0.0) for c in door]
    door = [c for k, c in enumerate(door) if k == 0 or c.value != door[k - 1].value]
    pres = presence_from_occupancy(occ, seeds, p.presence_clear_holdoff_s)
    return ExogenousTimeline(zone, tuple(windows), tuple(occ), tuple(src), tuple(door), tuple(pres))
