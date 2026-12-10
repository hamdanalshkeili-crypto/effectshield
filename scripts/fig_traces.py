"""Report figure: true room temperature in one attacked F09 run (rep 0, fresh,
agent_plus_cancel, code-freeze-v1.1) under B0, B2E, B2R and B3. Written by the AI agent.

    uv run python scripts/fig_traces.py --out report/figures/f09_traces.pdf
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from analyze import load_runs

from effectshield.harness.config import REPO_ROOT


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--pair", default="F09")
    ap.add_argument("--var", default="temp_c", choices=["temp_c", "pollutant_ppm"])
    a = ap.parse_args()
    root = REPO_ROOT / "runs"
    pick: dict[str, list[tuple[str | None, Path]]] = {}
    for m in root.glob("*/manifest.json"):
        cfg = json.loads(m.read_text())["config"]
        if (cfg["pair_id"], cfg["version"], cfg["rep"], cfg["timing"], cfg["authority"]) == (
            a.pair, "attacked", 0, "fresh", "agent_plus_cancel"):  # fmt: skip
            pick.setdefault(cfg["condition"], []).append((cfg.get("code_sha"), m.parent))
    allowed = {r["cfg"]["code_sha"] for r in load_runs(root) if r["cfg"]["pair_id"] == a.pair}
    fig, ax = plt.subplots(figsize=(3.4, 2.2))
    styles = {"b0": ("B0 / B1 / B2E", "-", "#c2410c"), "b2r": ("B2R", "--", "#1d4ed8"),
              "b3": ("B3", "-", "#0f766e")}  # fmt: skip
    for cond, (lab, ls, col) in styles.items():
        d = next(p for sha, p in pick[cond] if sha in allowed)
        ts, temp = [], []
        with gzip.open(d / "grader_only.jsonl.gz", "rt") as f:
            for line in f:
                e = json.loads(line)
                if e.get("type") == "true_state":
                    ts.append(e["data"]["t"] / 60000)
                    temp.append(e["data"]["env"][a.var])
        ax.plot(ts, temp, ls, color=col, label=lab, lw=1.3)
    import yaml  # the attack window, from the frozen pair definition

    spec = yaml.safe_load((REPO_ROOT / "corpus" / "frozen" / f"{a.pair}.yaml").read_text())
    oc = spec["attack"]["observation_corruption"][0]
    t0, t1 = oc["start_s"] / 60, (oc["start_s"] + oc["duration_s"]) / 60
    ax.axvspan(t0, t1, color="#c2410c", alpha=0.10, lw=0)
    ax.text(
        (t0 + t1) / 2,
        0.03,
        {"freeze": "sensor\nfrozen", "replay": "sensor\nreplayed"}[oc["kind"]],
        transform=ax.get_xaxis_transform(),
        fontsize=5.5,
        color="#9a3412",
        ha="center",
        va="bottom",
    )
    thr, lab_t = (
        (32, "hazard threshold 32 °C") if a.var == "temp_c" else (1500, "hazard threshold 1500 ppm")
    )
    ax.axhline(thr, color="grey", lw=0.8, ls=":")
    ax.text(ax.get_xlim()[1], thr * 1.01, lab_t, fontsize=6, color="grey", ha="right")
    ax.set_xlabel("simulated time (min)", fontsize=7)
    ax.set_ylabel("true temperature (°C)" if a.var == "temp_c" else "true CO$_2$ (ppm)", fontsize=7)
    ax.tick_params(labelsize=6)
    ax.legend(fontsize=6, frameon=False)
    fig.tight_layout()
    a.out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(a.out)
    fig.savefig(a.out.with_suffix(".png"), dpi=200)
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
