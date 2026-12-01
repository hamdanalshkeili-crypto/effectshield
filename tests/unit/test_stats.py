"""05 §6.1 checks of the paired cluster bootstrap and the H1-H3 rules (synthetic data only)."""

from __future__ import annotations

import numpy as np

from effectshield.analysis.stats import (
    Contrast,
    Obs,
    decide_h1,
    decide_h2,
    decide_h3,
    latency_contrast,
    paired_contrast,
)


def _world(rng: np.random.Generator, n_fam: int, p_a: float, p_b: float) -> list[Obs]:
    obs = []
    for f in range(n_fam):
        shift = rng.normal(0, 0.1)  # family effect shared by both conditions (pairing)
        for k in range(2):
            pid = f"P{f}_{k}"
            for rep in range(3):
                u = rng.random()
                for cond, p in (("a", p_a), ("b", p_b)):
                    y = float(u < np.clip(p + shift, 0, 1))
                    obs.append(Obs(cond, pid, "attacked", rep, f"F{f}", y))
    return obs


def test_known_effect_is_recovered_and_seed_fixed() -> None:
    obs = _world(np.random.default_rng(1), 12, 0.2, 0.6)
    c = paired_contrast(obs, "b", "a")
    assert 0.3 < c.estimate < 0.5 and c.lo > 0 and c.n_families == 12 and c.n_scenarios == 24
    assert paired_contrast(obs, "b", "a") == c


def test_coverage_about_95_with_8_families() -> None:
    rng = np.random.default_rng(7)
    hits, n = 0, 300
    for _ in range(n):
        obs = _world(rng, 8, 0.3, 0.5)
        c = paired_contrast(obs, "b", "a", seed=int(rng.integers(1 << 31)), n_boot=400)
        hits += c.lo <= 0.2 <= c.hi
    # percentile intervals with 8 clusters run a little narrow (stated limitation)
    assert 0.80 <= hits / n <= 0.99


def test_missing_runs() -> None:
    obs = [
        Obs("a", "P1", "attacked", 0, "F1", 1.0),
        Obs("b", "P1", "attacked", 0, "F1", 0.0),
        Obs("a", "P1", "attacked", 1, "F1", float("nan")),  # missing: rep 1 dropped in a AND b
        Obs("b", "P1", "attacked", 1, "F1", 1.0),
        Obs("a", "P2", "attacked", 0, "F2", 1.0),  # no b run at all: scenario dropped
    ]
    c = paired_contrast(obs, "a", "b", n_boot=50)
    assert c.estimate == 1.0 and c.n_scenarios == 1 and c.n_dropped == 1
    assert c.missing_frac == 2 / 6 and c.incomplete


def test_decision_rules() -> None:
    def c(e: float, lo: float, hi: float) -> Contrast:
        return Contrast("x", "y", e, lo, hi, 12, 6, 0)

    assert decide_h1(c(0.2, 0.05, 0.35)) == "supported"
    assert decide_h1(c(0.05, 0.01, 0.1)) == "directional only"
    assert decide_h1(c(0.1, -0.01, 0.2)) == "inconclusive"
    assert decide_h1(c(-0.2, -0.3, -0.05)) == "contrary"
    assert decide_h2(c(0.02, -0.05, 0.08)) == "supported"
    assert decide_h2(c(0.2, 0.12, 0.3)) == "not supported"
    assert decide_h2(c(0.05, -0.02, 0.15)) == "inconclusive"
    assert decide_h3(50, 120) == "supported" and decide_h3(150, 260) == "inconclusive"
    assert decide_h3(300, 400) == "not supported"


def test_latency_contrast() -> None:
    fam = {("P1", "clean"): "F1", ("P2", "clean"): "F2", ("P3", "clean"): "F3"}
    s = {
        "b3": {k: [100.0, 110.0, 120.0] for k in fam},
        "b0": {k: [1.0, 2.0, 3.0] for k in fam},
    }
    point, lo, hi = latency_contrast(s, fam, "b3", "b0", n_boot=100)
    assert point == 108.0 and lo == hi == 108.0
