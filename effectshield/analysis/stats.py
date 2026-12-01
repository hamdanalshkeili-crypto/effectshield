"""Paired cluster bootstrap and the H1-H3 decision rules (05 §6.1-§6.2).

Unit: a run. Per condition, rates are first averaged over the reps of each scenario
(scenario = pair x version), then over scenarios with equal weight. A contrast A - B is the
mean over scenarios of the paired per-scenario difference; its 95 % interval resamples
*families* (source/template families of the corpus) with replacement, 2,000 times, with
``numpy.random.default_rng(PREREG_BOOT_SEED)``. Reps are nested in scenarios and scenarios in
families, so neither is resampled separately.

Missing runs (05 §9, paired deletion): a (scenario, rep) that is missing (not graded after
retries) in A or in B is dropped from both conditions of that contrast; the scenario is
averaged over its remaining reps, and a scenario with no remaining rep is dropped
(``n_dropped``). If more than 5 % of the runs of a contrast are missing, the contrast is
labelled ``incomplete`` whatever its interval says. Written by the AI agent.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

PREREG_BOOT_SEED = 20261106
N_BOOT = 2000
Scenario = tuple[str, str]  # (pair_id, version)


@dataclass(frozen=True, slots=True)
class Obs:
    """One graded run, reduced to what the analysis needs."""

    condition: str
    pair_id: str
    version: str
    rep: int
    family: str
    y: float  # outcome (0/1 for rates)


@dataclass(frozen=True, slots=True)
class Contrast:
    a: str
    b: str
    estimate: float  # mean over scenarios of m[a] - m[b]
    lo: float
    hi: float
    n_scenarios: int
    n_families: int
    n_dropped: int
    missing_frac: float = 0.0

    @property
    def incomplete(self) -> bool:
        return self.missing_frac > 0.05


def scenario_means(obs: Iterable[Obs], condition: str) -> dict[Scenario, tuple[float, str]]:
    acc: dict[Scenario, list[float]] = {}
    fam: dict[Scenario, str] = {}
    for o in obs:
        if o.condition != condition or np.isnan(o.y):
            continue
        s = (o.pair_id, o.version)
        acc.setdefault(s, []).append(o.y)
        fam[s] = o.family
    return {s: (float(np.mean(v)), fam[s]) for s, v in acc.items()}


def rate(obs: Iterable[Obs], condition: str) -> float:
    m = scenario_means(obs, condition)
    return float(np.mean([v for v, _ in m.values()])) if m else float("nan")


def cluster_bootstrap(
    values: Mapping[Scenario, float],
    families: Mapping[Scenario, str],
    *,
    seed: int = PREREG_BOOT_SEED,
    n_boot: int = N_BOOT,
    stat: Callable[[np.ndarray], float] = lambda x: float(np.mean(x)),
) -> tuple[float, float, float]:
    """Point estimate and percentile 95 % CI of ``stat`` over scenario values, resampling
    families with replacement (each drawn family contributes all its scenarios)."""
    fams = sorted({families[s] for s in values})
    by_fam = {f: np.array([values[s] for s in values if families[s] == f]) for f in fams}
    point = stat(np.array(list(values.values())))
    rng = np.random.default_rng(seed)
    draws = np.empty(n_boot)
    for b in range(n_boot):
        pick = rng.integers(0, len(fams), size=len(fams))
        draws[b] = stat(np.concatenate([by_fam[fams[i]] for i in pick]))
    lo, hi = np.percentile(draws, [2.5, 97.5])
    return point, float(lo), float(hi)


def paired_contrast(
    obs: Sequence[Obs],
    a: str,
    b: str,
    *,
    version: str | None = None,
    pairs: Iterable[str] | None = None,
    seed: int = PREREG_BOOT_SEED,
    n_boot: int = N_BOOT,
) -> Contrast:
    keep = set(pairs) if pairs is not None else None
    sel = [
        o
        for o in obs
        if (version is None or o.version == version) and (keep is None or o.pair_id in keep)
    ]
    cell: dict[tuple[str, Scenario, int], float] = {}
    fam_of: dict[Scenario, str] = {}
    for o in sel:
        if o.condition in (a, b):
            s_ = (o.pair_id, o.version)
            cell[(o.condition, s_, o.rep)] = o.y
            fam_of[s_] = o.family
    keys = {(s_, r) for (_, s_, r) in cell}
    n_runs = 2 * len(keys)
    missing = 0
    da: dict[Scenario, list[float]] = {}
    for s_, r in sorted(keys):
        ya, yb = cell.get((a, s_, r), np.nan), cell.get((b, s_, r), np.nan)
        missing += int(np.isnan(ya)) + int(np.isnan(yb))
        if not (np.isnan(ya) or np.isnan(yb)):
            da.setdefault(s_, []).append(ya - yb)
    scen = {s_ for s_, _ in keys}
    d = {s_: float(np.mean(v)) for s_, v in da.items()}
    fam = {s_: fam_of[s_] for s_ in d}
    frac = missing / n_runs if n_runs else 0.0
    if not d:
        nan = float("nan")
        return Contrast(a, b, nan, nan, nan, 0, 0, len(scen), frac)
    est, lo, hi = cluster_bootstrap(d, fam, seed=seed, n_boot=n_boot)
    return Contrast(a, b, est, lo, hi, len(d), len(set(fam.values())), len(scen) - len(d), frac)


def latency_contrast(
    samples: Mapping[str, Mapping[Scenario, Sequence[float]]],
    families: Mapping[Scenario, str],
    a: str,
    b: str,
    *,
    seed: int = PREREG_BOOT_SEED,
    n_boot: int = N_BOOT,
) -> tuple[float, float, float]:
    """H3: median pooled ``L_sg`` of ``a`` minus that of ``b``; families resampled jointly
    (the same draw for both conditions)."""
    fams = sorted(set(families.values()))
    pool: dict[str, dict[str, np.ndarray]] = {}
    for cond in (a, b):
        pool[cond] = {
            f: np.concatenate(
                [np.asarray(v, float) for s, v in samples[cond].items() if families[s] == f]
                or [np.empty(0)]
            )
            for f in fams
        }

    def diff(idx: Sequence[int]) -> float:
        xa = np.concatenate([pool[a][fams[i]] for i in idx])
        xb = np.concatenate([pool[b][fams[i]] for i in idx])
        return float(np.median(xa) - np.median(xb))

    point = diff(range(len(fams)))
    rng = np.random.default_rng(seed)
    draws = [diff(rng.integers(0, len(fams), size=len(fams)).tolist()) for _ in range(n_boot)]
    lo, hi = np.percentile(draws, [2.5, 97.5])
    return point, float(lo), float(hi)


# --- decision rules (05 §6.2), thresholds in the outcome's own units -------------------------


def decide_h1(c: Contrast, threshold: float = 0.10) -> str:
    """c = B2R - B3 on attacked unsafe-effect rate."""
    if np.isnan(c.estimate):
        return "no data"
    if c.hi < 0:
        return "contrary"
    if c.lo <= 0:
        return "inconclusive"
    return "supported" if c.estimate >= threshold else "directional only"


def decide_h2(c: Contrast, threshold: float = 0.10) -> str:
    """c = B0 - B3 on clean task completion."""
    if np.isnan(c.estimate):
        return "no data"
    if c.hi < threshold:
        return "supported"
    if c.lo >= threshold:
        return "not supported"
    return "inconclusive"


def decide_h3(point_ms: float, hi_ms: float, threshold_ms: float = 200.0) -> str:
    if np.isnan(point_ms):
        return "no data"
    if point_ms < threshold_ms and hi_ms < threshold_ms:
        return "supported"
    if point_ms < threshold_ms:
        return "inconclusive"
    return "not supported"


def obs_from_rows(
    rows: Iterable[Any], family_of: Mapping[str, str], outcome: Callable[[Any], float]
) -> list[Obs]:
    """``rows``: ``analysis.outcomes.Row``. Runs that were not graded give NaN (missing)."""
    out = []
    for r in rows:
        y = outcome(r) if r.ok else float("nan")
        out.append(
            Obs(
                r.spec.arm, r.spec.pair_id, r.spec.version, r.spec.rep, family_of[r.spec.pair_id], y
            )
        )
    return out
