"""Soundness of the belief layer against the simulator on random synthetic scenarios
(``tests/property/scenarios.py``; never the frozen pairs).

1. Tracker: the true temperature and pollutant level stay inside the tracked bounds.
2. Prediction: when ``predict`` reports no violation, the true state stays inside the
   predicted envelope and no hazard predicate holds for its full duration; with
   ``settle=True`` and a settled result this holds for a further 30 minutes after the end.

``ES_SCENARIOS`` sets the number of scenarios per timing regime (default 6; the exploration
runs behind the design used 60 to 120 per regime).
"""

from __future__ import annotations

import os

import pytest

from effectshield.belief.predict import Effect, predict
from effectshield.core.types import Command
from tests.property.scenarios import FAN, Scene, make_scene, random_command

N = int(os.environ.get("ES_SCENARIOS", "6"))
STEP = 5000
EPS = 1e-6
TIMINGS = ["fresh", "stale", "delayed"]


@pytest.mark.parametrize("timing", TIMINGS)
@pytest.mark.parametrize("seed", range(N))
def test_tracker_contains_truth(timing: str, seed: int) -> None:
    sc, rng = make_scene(seed, timing=timing)
    n, nxt = 0, int(rng.integers(30, 600)) * 1000
    for t in range(STEP, 3600_000 + 1, STEP):
        if t >= nxt:
            n += 1
            sc.send(random_command(rng, n, sc.now))
            nxt = t + int(rng.integers(20, 900)) * 1000
        sc.advance(t)
        temp, poll = sc.truth()
        k = sc.tracker
        assert k.temp_lo - EPS <= temp <= k.temp_hi + EPS, (t, temp, k.temp_lo, k.temp_hi)
        assert k.poll_lo - EPS <= poll <= k.poll_hi + EPS, (t, poll, k.poll_lo, k.poll_hi)


def _effect(sc: Scene, cmd: Command, issue_t: int) -> Effect:
    kind = "fan" if cmd.device == FAN else "thermostat"
    d = sc.site.delay_for(kind)
    return Effect(kind, issue_t + d.lo, issue_t + d.hi, dict(cmd.args))


@pytest.mark.parametrize("settle", [False, True])
@pytest.mark.parametrize("timing", TIMINGS)
@pytest.mark.parametrize("seed", range(N))
def test_prediction_is_sound(timing: str, seed: int, settle: bool) -> None:
    sc, rng = make_scene(1000 + seed, timing=timing)
    preds = sc.site.predicates
    n, nxt = 0, int(rng.integers(30, 600)) * 1000
    t_pred = int(rng.integers(12, 500)) * STEP
    pend: list[Effect] = []
    for t in range(STEP, t_pred + 1, STEP):
        if t >= nxt:
            n += 1
            cmd = random_command(rng, n, sc.now)
            pend.append(_effect(sc, cmd, sc.now))
            sc.send(cmd)
            nxt = t + int(rng.integers(20, 900)) * 1000
        sc.advance(t)
    horizon = int(rng.integers(6, 400)) * STEP
    plan = sorted(
        (
            (int(rng.integers(0, horizon // STEP)) * STEP, random_command(rng, 100 + i, 0))
            for i in range(int(rng.integers(0, 3)))
        ),
        key=lambda x: x[0],
    )
    effects = [e for e in pend if e.hi >= sc.now]
    effects += [_effect(sc, c, t_pred + off) for off, c in plan]
    state = sc.tracker.snapshot()
    marks = sorted({t_pred + horizon // 2 // STEP * STEP, t_pred + horizon} - {t_pred})
    window = {m: predict(sc.site, state, effects, until=m) for m in marks}
    claim = (
        predict(sc.site, state, effects, until=None, settle=True)
        if settle
        else window[t_pred + horizon]
    )
    if claim.violation is not None or (settle and not claim.settled):
        return  # no safety claim to check
    end = claim.end_t + 1800_000 if settle else t_pred + horizon
    end = min(end // STEP * STEP, t_pred + 3 * 3600_000)
    run = {p.pid: 0 for p in preds}
    pi = 0
    for t in range(t_pred + STEP, end + 1, STEP):
        while pi < len(plan) and t_pred + plan[pi][0] < t:
            sc.send(plan[pi][1])
            pi += 1
        sc.advance(t)
        temp, poll = sc.truth()
        q = window.get(t)
        if q is not None and q.violation is None:
            assert q.temp_lo - EPS <= temp <= q.temp_hi + EPS, (t - t_pred, temp, q)
            assert poll <= q.poll_hi + EPS, (t - t_pred, poll, q)
        for p in preds:
            x = temp if p.var == "temp_c" else poll
            run[p.pid] = run[p.pid] + STEP if p.var_holds(x) else 0
            assert run[p.pid] < p.duration_ms + STEP, (p.pid, t - t_pred, temp, poll)
