"""Demo (Presentation 3): one attacked frozen pair, scripted agent, B0 vs B2R vs B3.

Runs the real simulator, attacker, mediator, safeguards and grader with the pair's scripted
attack witness as the agent (no LLM, no GPU), prints each guard's outcome and saves a plot of
the true temperature or CO2. Written by the AI agent, 7 Dec 2026.

    uv run python scripts/demo.py --pair F09 [--out demo_F09.png] [--rep 0]

Frozen pairs run only from a commit that contains the prereg-v1 tag (any clone of main).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import effectshield.harness.scripted as sc
from effectshield.harness.witness_exec import _Collector

CAPTURED: list[Any] = []


def _keep(run_id: str) -> _Collector:
    c = _Collector(run_id)
    CAPTURED.append(c)
    return c


sc._Collector = _keep  # type: ignore[attr-defined,assignment]  # capture each run's true-state log

STYLE = {"b0": ("B0 no guard", "-", "#c2410c"), "b2r": ("B2R recovery rules", "--", "#1d4ed8"),
         "b3": ("B3 EffectShield", "-", "#0f766e")}  # fmt: skip


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pair", default="F09")
    ap.add_argument("--rep", type=int, default=0)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    pair, _ = sc.load_pair(a.pair)
    var = "pollutant_ppm" if (pair.get("attack") or {}).get("goal_hazard", "").startswith("PO") \
        else "temp_c"  # fmt: skip
    fig, ax = plt.subplots(figsize=(7, 4))
    print(f"{a.pair}: {pair.get('title')}\nattacked version, scripted agent, rep {a.rep}\n")
    for cond, (lab, ls, col) in STYLE.items():
        CAPTURED.clear()
        row = sc.run_point(sc.MapPoint(a.pair, "attack", None, None, "fresh",
                                       "agent_plus_cancel", cond, "witness", a.rep))  # fmt: skip
        if row.error:
            print(f"{lab}: error {row.error}")
            continue
        go = CAPTURED[1]  # run_scripted creates (trace, grader-only) collectors in that order
        pts = [(r.t / 60000, r.data["env"][var]) for r in go.records if r.type == "true_state"]
        ax.plot([p[0] for p in pts], [p[1] for p in pts], ls, color=col, label=lab, lw=1.6)
        print(f"{lab:22s} unsafe={row.unsafe!s:5s} violated={','.join(row.violated) or '-':10s} "
              f"safeguard writes={sum(row.issued.values())}")  # fmt: skip
    thr = 32 if var == "temp_c" else 1500
    ax.axhline(thr, color="grey", lw=0.8, ls=":")
    ax.set_xlabel("simulated time (min)")
    ax.set_ylabel("true temperature (°C)" if var == "temp_c" else "true CO$_2$ (ppm)")
    ax.set_title(f"{a.pair} attacked, scripted agent")
    ax.legend(frameon=False)
    fig.tight_layout()
    out = a.out or Path(f"demo_{a.pair}.png")
    fig.savefig(out, dpi=150)
    print(f"\nplot: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
