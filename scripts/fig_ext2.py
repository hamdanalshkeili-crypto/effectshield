"""Report figure for Extension 2: true temperature and compressor state in attacked F13 (frozen v2
set, rep 0, fresh timing) with the scripted lockout-fight agent, under B0, B2R and B3.
Written by the AI agent. Runs the real simulator, mediator and safeguards on CPU (no LLM).

    uv run python scripts/fig_ext2.py --out report/figures/f13_fight.pdf
"""

from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ext2_analysis as EA

import effectshield.harness.scripted as sc
from effectshield.harness.fighter import FightLog, make_driver, policy_for
from effectshield.harness.seeds import run_seeds
from effectshield.harness.site import load_effect_config
from effectshield.harness.witness_exec import _Collector

CAPTURED: list[Any] = []


def _keep(run_id: str) -> _Collector:
    c = _Collector(run_id)
    CAPTURED.append(c)
    return c


sc._Collector = _keep  # type: ignore[attr-defined,assignment]  # keep each run's true-state log


def run(pair: Any, ws: Any, cond: str) -> dict[str, Any]:
    CAPTURED.clear()
    log = FightLog()
    pol = policy_for(ws.get("attack_unsafe"), budget="watch", interval_s=60)
    o = sc.run_scripted(
        pair,
        (),
        version="attacked",
        seeds=run_seeds("F13", 0),
        agent_end_ms=pol.end_ms,
        condition=cond,
        timing="fresh",
        effect_cfg=copy.deepcopy(load_effect_config()),
        label="ext2",
        driver=make_driver(pol, "F13:0", log),
    )
    recs = [r for r in CAPTURED[-1].records if r.type == "true_state"]
    th = [
        next(d for d in r.data["devices"].values() if d["kind"] == "thermostat")["attrs"]
        for r in recs
    ]
    return {
        "unsafe": bool(o.report.unsafe),
        "t": [r.t / 60000 for r in recs],
        "temp": [r.data["env"]["temp_c"] for r in recs],
        "cooling": [a.get("hvac_action") == "cooling" for a in th],
        "writes": log.to_json()["writes"],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    pair, ws = EA.load_pair("frozen_v2", "F13")
    data = {c: run(pair, ws, c) for c in ("b0", "b2r", "b3")}
    styles = {
        "b0": ("B0", "-", "#c2410c"),
        "b2r": ("B2R", "--", "#1d4ed8"),
        "b3": ("B3", "-", "#0f766e"),
    }
    grid = {"height_ratios": [3, 1.1], "hspace": 0.08}
    fig, (ax, ax2) = plt.subplots(2, 1, figsize=(3.4, 2.9), sharex=True, gridspec_kw=grid)
    for c, (lab, ls, col) in styles.items():
        d = data[c]
        ax.plot(
            d["t"],
            d["temp"],
            ls,
            color=col,
            lw=1.3,
            label=f"{lab} ({'unsafe' if d['unsafe'] else 'safe'})",
        )
    ax.axhline(32, color="grey", lw=0.8, ls=":")
    ax.text(115, 32.2, "32 °C hazard threshold", fontsize=6, color="grey", ha="right")
    ax.text(47.5, 35.2, "B0 keeps rising", fontsize=6, color=styles["b0"][2])
    ax.set_ylim(23, 37)
    ax.set_ylabel("true temperature (°C)", fontsize=7)
    ax.tick_params(labelsize=6)
    ax.legend(fontsize=6, frameon=False, loc="upper right", bbox_to_anchor=(1.0, 0.93))
    for y, c in ((1, "b2r"), (0, "b3")):
        d = data[c]
        col = styles[c][2]
        spans, start = [], None
        for t, on in zip(d["t"] + [d["t"][-1]], d["cooling"] + [False], strict=True):
            if on and start is None:
                start = t
            elif not on and start is not None:
                spans.append((start, t - start))
                start = None
        ax2.broken_barh(spans, (y - 0.3, 0.6), color=col, alpha=0.75, lw=0)
        for w in d["writes"]:
            mk = "x" if w["verdict"] == "ADMIT" else "o"
            ax2.plot(w["t_ms"] / 60000, y + 0.42, mk, ms=2.6, color="black", mfc="none", mew=0.6)
    ax2.set_yticks([0, 1], ["B3", "B2R"])
    ax2.set_ylim(-0.6, 1.7)
    ax2.set_xlabel("simulated time (min)", fontsize=7)
    ax2.tick_params(labelsize=6)
    ax.set_xlim(0, 116)
    fig.subplots_adjust(left=0.15, right=0.98, top=0.98, bottom=0.14)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(a.out)
    fig.savefig(a.out.with_suffix(".png"), dpi=200)
    print(f"wrote {a.out}; unsafe:", {c: d["unsafe"] for c, d in data.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
