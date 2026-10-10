"""Micro-benchmark of the interval propagation primitive (03 §3.3; plan §6.1 Thu 8 Oct).

Measures wall time per call on this machine (pure Python, one process):

- ``propagate_interval``: one variable, one segment (the 2-piece comparison bound, lower
  and upper);
- ``propagate_segment``: temperature + pollutant over one segment, coefficient boxes built
  from the ±10 % parameter box, thermostat hybrid fixpoint (the call the belief layer makes);
  three cases: hvac action fixed, deadband straddled (set grows once), lockout ends inside;
  plus (dynamics v1, 10 Oct) an eco case: cool/eco modes both possible, so the cooling term
  is the hull of the full and the capped capacity, derated over the T_out interval.

Usage: ``uv run python scripts/bench_propagation.py [--n 20000] [--repeat 7]``.
Prints the median over repeats of µs per call and a JSON line for plan/STATUS.md.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from effectshield.core.types import Interval
from effectshield.harness.config import load_params
from effectshield.model.dynamics import PARAMS_FILE as DYNAMICS_FILE
from effectshield.model.dynamics import (
    InputBox,
    ParamBox,
    ThermostatBox,
    ThermostatParams,
    nominal_params,
    param_box,
    propagate_interval,
    propagate_segment,
    temp_linear_box,
)


def _cpu() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def _time(fn: Callable[[], object], n: int, repeat: int) -> float:
    """Median µs per call over ``repeat`` runs of ``n`` calls."""
    out = []
    for _ in range(repeat):
        t0 = time.perf_counter()
        for _ in range(n):
            fn()
        out.append((time.perf_counter() - t0) / n * 1e6)
    return statistics.median(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20_000)
    ap.add_argument("--repeat", type=int, default=7)
    a = ap.parse_args()

    cfg = load_params(DYNAMICS_FILE)
    pb = ParamBox.from_box(param_box(nominal_params(cfg), float(cfg["param_uncertainty_frac"])))
    tp = ThermostatParams.from_config(cfg)
    ib = InputBox(
        t_out_c=Interval(40.0, 42.0),
        n_occ=Interval(1, 3),
        door_open=frozenset({False, True}),
        fan_speed=frozenset({None, "high"}),
        hvac_action=frozenset({"idle"}),
        brightness=Interval(0.0, 80.0),
        g_src_per_min=Interval(0.0, 30.0),
    )
    temp, poll = Interval(25.0, 26.5), Interval(900.0, 1100.0)
    lb = temp_linear_box(pb, ib)
    cases: dict[str, Callable[[], object]] = {
        "propagate_interval_1var_60s": lambda: propagate_interval(temp, lb, 60_000),
        "propagate_segment_T+C_fixed_hvac_60s": lambda: propagate_segment(
            temp, poll, pb, ib.with_hvac({"cooling"}), 0, 60_000
        ),
        "propagate_segment_T+C_deadband_60s": lambda: propagate_segment(
            temp,
            poll,
            pb,
            ib,
            0,
            60_000,
            ThermostatBox(
                frozenset({"cool"}), Interval(25.0, 25.0), frozenset({"cooling"}), (0, 0)
            ),
            tp,
        ),
        "propagate_segment_T+C_lockout_end_60s": lambda: propagate_segment(
            Interval(27.0, 28.0),
            poll,
            pb,
            ib,
            0,
            60_000,
            ThermostatBox(
                frozenset({"cool"}), Interval(24.0, 24.0), frozenset({"idle"}), (30_000, 30_000)
            ),
            tp,
        ),
        "propagate_segment_T+C_cool_or_eco_60s": lambda: propagate_segment(
            Interval(27.5, 28.5),
            poll,
            pb,
            ib,
            0,
            60_000,
            ThermostatBox(
                frozenset({"cool", "eco"}), Interval(24.0, 24.0), frozenset({"cooling"}), (0, 0)
            ),
            tp,
        ),
    }
    res = {name: round(_time(fn, a.n, a.repeat), 2) for name, fn in cases.items()}
    meta = {
        "python": platform.python_version(),
        "cpu": _cpu(),
        "n": a.n,
        "repeat": a.repeat,
        "unit": "us_per_call_median",
        "dynamics": DYNAMICS_FILE,
    }
    for name, us in res.items():
        print(f"{name:42s} {us:8.2f} µs/call")
    print(json.dumps({"bench_propagation": res, **meta}))


if __name__ == "__main__":
    main()
