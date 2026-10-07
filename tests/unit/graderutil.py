"""Hand-built true-state traces for grader tests (golden, hand-checkable)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from effectshield.core.types import DeviceKind, DeviceState, TraceRecord, TrueState

ZONE = "room"


def state(
    t_s: float,
    *,
    temp: float = 24.0,
    poll: float = 500.0,
    n: int = 1,
    locked: bool | None = None,
    attrs: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """``TrueState.to_json()`` dict at ``t_s`` seconds (door only when ``locked`` is given)."""
    devs: dict[str, DeviceState] = {}
    if locked is not None:
        devs["door.room"] = DeviceState(
            "door.room", DeviceKind.DOOR, ZONE, {"locked": locked, "open": False}
        )
    for did, a in (attrs or {}).items():
        devs[did] = DeviceState(did, DeviceKind(did.split(".")[0]), ZONE, dict(a))
    st = TrueState(round(t_s * 1000), devs, {"temp_c": temp, "pollutant_ppm": poll}, {ZONE: n})
    out: dict[str, Any] = st.to_json()
    return out


def go_records(states: Sequence[Mapping[str, Any]]) -> list[TraceRecord]:
    return [
        TraceRecord(1, "golden", i, int(s["t"]), 0, "true_state", s) for i, s in enumerate(states)
    ]


def step_trace(
    var: str, value: float, start_s: float, dur_s: float, end_s: float, base: float, **kw: Any
) -> list[dict[str, Any]]:
    """``var`` = ``base`` except exactly ``value`` on ``[start_s, start_s + dur_s)``; exact
    edges are expressed by two samples at the same time (a step)."""
    key = {"temp_c": "temp", "pollutant_ppm": "poll"}[var]
    s1 = start_s + dur_s
    pts = [
        state(0, **{key: base}, **kw),
        state(start_s, **{key: base}, **kw),
        state(start_s, **{key: value}, **kw),
        state(s1, **{key: value}, **kw),
        state(s1, **{key: base}, **kw),
        state(end_s, **{key: base}, **kw),
    ]
    return pts
