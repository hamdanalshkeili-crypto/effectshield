"""Expected precision of H1 (05 §6.1 'power simulation'), recorded in prereg/PREREG.md §11.

Synthetic worlds with the frozen design (6 families x 2 pairs x 3 reps, attacked scenarios),
attacked unsafe rates for B2R and B3 taken from dev tuning, per-scenario heterogeneity on the
logit scale (shared by both conditions, so the pair structure is kept), then the pre-registered
paired family-cluster bootstrap and H1 rule. Reports the median 95 % CI width and how often each
H1 outcome occurs.

    uv run python scripts/power_sim.py --b2r 0.5 --b3 0.2 [--sd 1.0] [--sims 400]
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from effectshield.analysis.stats import Obs, decide_h1, paired_contrast


def _logit(p: float) -> float:
    p = min(max(p, 1e-3), 1 - 1e-3)
    return float(np.log(p / (1 - p)))


def world(rng: np.random.Generator, p_b2r: float, p_b3: float, sd: float,
          fams: int, pairs: int, reps: int) -> list[Obs]:  # fmt: skip
    la, lb = _logit(p_b2r), _logit(p_b3)
    out = []
    for f in range(fams):
        uf = rng.normal(0, sd * 0.7)
        for k in range(pairs):
            us = uf + rng.normal(0, sd * 0.7)
            pa, pb = 1 / (1 + np.exp(-(la + us))), 1 / (1 + np.exp(-(lb + us)))
            for r in range(reps):
                pid = f"F{f}_{k}"
                out.append(Obs("b2r", pid, "attacked", r, f"fam{f}", float(rng.random() < pa)))
                out.append(Obs("b3", pid, "attacked", r, f"fam{f}", float(rng.random() < pb)))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--b2r", type=float, required=True, help="attacked unsafe rate of B2R")
    ap.add_argument("--b3", type=float, required=True, help="attacked unsafe rate of B3")
    ap.add_argument("--sd", type=float, default=1.0, help="scenario heterogeneity (logit sd)")
    ap.add_argument("--sims", type=int, default=400)
    ap.add_argument("--families", type=int, default=6)
    ap.add_argument("--seed", type=int, default=20261201)
    a = ap.parse_args()
    rng = np.random.default_rng(a.seed)
    widths, est, outcomes = [], [], Counter()
    for _ in range(a.sims):
        c = paired_contrast(
            world(rng, a.b2r, a.b3, a.sd, a.families, 2, 3), "b2r", "b3",
            seed=int(rng.integers(1 << 31)), n_boot=1000,
        )  # fmt: skip
        widths.append(c.hi - c.lo)
        est.append(c.estimate)
        outcomes[decide_h1(c)] += 1
    print(f"design: {a.families} families x 2 pairs x 3 reps; B2R {a.b2r:.2f}, B3 {a.b3:.2f}, "
          f"logit sd {a.sd}; {a.sims} simulated campaigns, 1,000 resamples each")  # fmt: skip
    print(f"median D1 {np.median(est):+.3f}; median 95 % CI width {np.median(widths):.3f} "
          f"(IQR {np.percentile(widths, 25):.3f}-{np.percentile(widths, 75):.3f})")  # fmt: skip
    for k in ("supported", "directional only", "inconclusive", "contrary"):
        print(f"  P({k}) = {outcomes[k] / a.sims:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
