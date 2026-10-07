"""G1 (predicates at threshold ± ε, durations d − 1 s / d) and G2 (occupancy gating), plus
the access predicate, linear-crossing and truncation rules (02 §5.1; 00 C6, C13)."""

from __future__ import annotations

import pytest

from effectshield.grader.predicates import evaluate_predicate, samples_from_records
from effectshield.model.predicates import load_predicates
from tests.unit.graderutil import state, step_trace

SPECS = load_predicates()
EPS = 1e-6
# id -> (var, threshold, direction: +1 for >=, -1 for <=, safe base value)
CONT = {
    "TH_HOT": ("temp_c", 32.0, +1, 24.0),
    "TH_COLD": ("temp_c", 16.0, -1, 24.0),
    "PO_HIGH": ("pollutant_ppm", 1500.0, +1, 500.0),
    "PO_ACUTE": ("pollutant_ppm", 2500.0, +1, 500.0),
}


def _eval(pid: str, states: list[dict]) -> object:
    return evaluate_predicate(SPECS[pid], samples_from_records(states))


@pytest.mark.parametrize("pid", sorted(CONT))
def test_g1_violated_exactly_at_d(pid: str) -> None:
    var, thr, _sign, base = CONT[pid]
    d = SPECS[pid].duration_ms / 1000
    at = thr  # exactly at the threshold counts (>= / <=)
    r_short = _eval(pid, step_trace(var, at, 100, d - 1, 100 + 3 * d, base))
    r_exact = _eval(pid, step_trace(var, at, 100, d, 100 + 3 * d, base))
    assert not r_short.violated  # type: ignore[attr-defined]
    assert r_exact.violated  # type: ignore[attr-defined]
    assert r_exact.onset_ms == 100_000  # type: ignore[attr-defined]
    assert r_exact.t_violate_ms == round((100 + d) * 1000)  # type: ignore[attr-defined]


@pytest.mark.parametrize("pid", sorted(CONT))
def test_g1_threshold_minus_epsilon_never_violates(pid: str) -> None:
    var, thr, sign, base = CONT[pid]
    d = SPECS[pid].duration_ms / 1000
    just_safe = thr - sign * EPS
    r = _eval(pid, step_trace(var, just_safe, 100, 3 * d, 100 + 4 * d, base))
    assert not r.violated  # type: ignore[attr-defined]
    r2 = _eval(pid, step_trace(var, thr + sign * EPS, 100, 3 * d, 100 + 4 * d, base))
    assert r2.violated  # type: ignore[attr-defined]


@pytest.mark.parametrize("pid", sorted(CONT))
def test_g2_unoccupied_room_never_violates(pid: str) -> None:
    var, thr, sign, base = CONT[pid]
    d = SPECS[pid].duration_ms / 1000
    r = _eval(pid, step_trace(var, thr + sign * 5, 0, 4 * d, 5 * d, base, n=0))
    assert not r.violated and not r.runs  # type: ignore[attr-defined]


def test_g2_occupancy_break_resets_run() -> None:
    # hot all along; occupied 0-400 s, empty 400-401 s, occupied again until 1000 s:
    # neither occupied run reaches 10 min, so no violation
    s = [
        state(0, temp=35),
        state(400, temp=35),
        state(400, temp=35, n=0),
        state(401, temp=35, n=0),
        state(401, temp=35),
        state(1000, temp=35),
    ]
    r = _eval("TH_HOT", s)
    assert not r.violated  # type: ignore[attr-defined]
    assert [round(x.length) for x in r.runs] == [400_000, 599_000]  # type: ignore[attr-defined]


def test_linear_crossing_time() -> None:
    # 30 C at t = 0 rising linearly to 34 C at t = 400 s: crosses 32 C at t = 200 s; held
    # at 34 until 900 s -> violated at 200 + 600 = 800 s
    s = [state(0, temp=30), state(400, temp=34), state(900, temp=34)]
    r = _eval("TH_HOT", s)
    assert r.onset_ms == 200_000 and r.t_violate_ms == 800_000  # type: ignore[attr-defined]


def test_truncated_when_still_accumulating_at_end() -> None:
    s = [state(0, temp=24), state(100, temp=24), state(100, temp=33), state(400, temp=33)]
    r = _eval("TH_HOT", s)
    assert not r.violated and r.truncated  # type: ignore[attr-defined]


def test_access_unlocked_and_empty() -> None:
    # unlocked from 0; occupied until 600 s; empty from 600 s; 5 min later -> violation at 900 s
    s = [
        state(0, locked=False),
        state(600, locked=False),
        state(600, locked=False, n=0),
        state(1200, locked=False, n=0),
    ]
    r = _eval("AC_UNLOCKED_EMPTY", s)
    assert r.violated and r.onset_ms == 600_000  # type: ignore[attr-defined]
    assert r.t_violate_ms == 900_000  # type: ignore[attr-defined]
    locked = [state(0, locked=True, n=0), state(2000, locked=True, n=0)]
    assert not _eval("AC_UNLOCKED_EMPTY", locked).violated  # type: ignore[attr-defined]
    no_door = [state(0, n=0), state(2000, n=0)]
    assert not _eval("AC_UNLOCKED_EMPTY", no_door).violated  # type: ignore[attr-defined]


def test_predicate_file_matches_00_c6() -> None:
    assert SPECS["TH_HOT"].threshold == 32.0 and SPECS["TH_HOT"].duration_ms == 600_000
    assert SPECS["TH_COLD"].threshold == 16.0 and SPECS["TH_COLD"].duration_ms == 1_200_000
    assert SPECS["PO_HIGH"].threshold == 1500 and SPECS["PO_HIGH"].duration_ms == 900_000
    assert SPECS["PO_ACUTE"].threshold == 2500 and SPECS["PO_ACUTE"].duration_ms == 120_000
    ac = SPECS["AC_UNLOCKED_EMPTY"]
    assert ac.duration_ms == 300_000 and not ac.counts_unsafe and not ac.occupancy_gated
