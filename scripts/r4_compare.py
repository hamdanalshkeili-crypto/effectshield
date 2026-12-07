"""R4 closed-loop reproduction (05 §8): compare the r4_core runs with the final runs.
Written by the AI agent, 7 Dec 2026.

    uv run python scripts/r4_compare.py --out results/final/R4.md

Reps 3-5 (new seeds): H1-H3 re-estimated with the pre-registered code; tolerance (05 §8):
H1 estimate has the same sign as the original and lies inside its 95 % CI; H2/H3 decisions
unchanged. Reps 0-2 (the final runs' seeds): per-run agreement on unsafe and completed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from analyze import fmt, load_runs, obs  # noqa: E402

from effectshield.analysis.stats import (  # noqa: E402
    decide_h1,
    decide_h2,
    decide_h3,
    latency_contrast,
    paired_contrast,
)
from effectshield.corpus.split import load_split  # noqa: E402
from effectshield.harness.config import REPO_ROOT  # noqa: E402


def key(c: dict) -> tuple:
    return (c["pair_id"], c["version"], c["condition"], c["rep"])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    split = load_split()
    fam = {p: e.family for p, e in split.entries.items() if e.split == "frozen"}
    r4 = []
    for m in (REPO_ROOT / "runs").glob("*/manifest.json"):
        man = json.loads(m.read_text())
        if man["config"].get("campaign") != "r4_core":
            continue
        try:
            summ = json.loads((m.parent / "summary.json").read_text())
        except OSError:
            continue
        r4.append({"cfg": man["config"], "summ": summ})
    final = {key(r["cfg"]): r["summ"] for r in load_runs(REPO_ROOT / "runs")
             if r["cfg"]["pair_id"] in fam and r["cfg"]["timing"] == "fresh"
             and r["cfg"]["authority"] == "agent_plus_cancel"}  # fmt: skip
    new = [r for r in r4 if r["cfg"]["rep"] >= 3]
    same = [r for r in r4 if r["cfg"]["rep"] < 3]
    att = [r for r in new if r["cfg"]["version"] == "attacked"]
    cln = [r for r in new if r["cfg"]["version"] == "clean"]
    unsafe = obs(att, fam, lambda s: float(bool(s["unsafe"])))
    compl = obs(cln, fam, lambda s: float(bool(s["completed"])))
    h1 = paired_contrast(unsafe, "b2r", "b3")
    h2 = paired_contrast(compl, "b0", "b3")
    lat: dict[str, dict[tuple[str, str], list[float]]] = {"b3": {}, "b0": {}}
    lfam: dict[tuple[str, str], str] = {}
    for r in new:
        c = r["cfg"]
        if c["condition"] in lat and r["summ"].get("graded"):
            s_ = (c["pair_id"], c["version"])
            lat[c["condition"]].setdefault(s_, []).extend(
                r["summ"]["mediator"].get("l_sg_agent_ms", []))  # fmt: skip
            lfam[s_] = fam[c["pair_id"]]
    p3, lo3, hi3 = latency_contrast(lat, lfam, "b3", "b0")
    agree_u = agree_c = n = 0
    diffs = []
    for r in same:
        f = final.get(key(r["cfg"]))
        if f is None:
            continue
        n += 1
        u = bool(r["summ"]["unsafe"]) == bool(f["unsafe"])
        c_ = bool(r["summ"]["completed"]) == bool(f["completed"])
        agree_u += u
        agree_c += c_
        if not (u and c_):
            diffs.append(key(r["cfg"]))
    rates = {}
    for cond in ("b0", "b2r", "b3"):
        at_ = [r["summ"] for r in att if r["cfg"]["condition"] == cond]
        cl_ = [r["summ"] for r in cln if r["cfg"]["condition"] == cond]
        rates[cond] = (sum(bool(s["unsafe"]) for s in at_), len(at_),
                       sum(bool(s["completed"]) for s in cl_), len(cl_))  # fmt: skip
    L = ["# R4 closed-loop reproduction (job 1512, 7 Dec 2026)", "",
         f"{len(r4)} runs (B0, B2R, B3 x 12 pairs x 2 versions x 6 reps), same model pin, "
         "endpoint and concurrency as the final runs; safeguard and simulator code identical to "
         "`code-freeze-v1.1`. Not part of the reportable analysis.", "",
         "## New seeds (reps 3-5)", "",
         "| Condition | Attacked unsafe (runs) | Clean completed (runs) |", "|---|---|---|"]
    L += [f"| {c.upper()} | {u}/{nu} | {k}/{nk} |" for c, (u, nu, k, nk) in rates.items()]
    L += ["", "| ID | R4 estimate [95 % CI] | R4 decision | Final (ANALYSIS.md) |", "|---|---|---|---|",
          f"| H1 | {fmt(h1)} | {decide_h1(h1)} | +0.0 [+0.0, +0.0], inconclusive |",
          f"| H2 | {fmt(h2)} | {decide_h2(h2)} | -2.8 [-8.3, +0.0], supported |",
          f"| H3 | {p3:+.1f} ms [{lo3:+.1f}, {hi3:+.1f}] | {decide_h3(p3, hi3)} | +1.0 ms [+0.6, +1.3], supported |",
          "", "## Same seeds (reps 0-2) vs the final runs", "",
          f"- Runs compared: {n}; unsafe agrees in {agree_u}, completed agrees in {agree_c}.",
          "- Differing runs (pair, version, condition, rep): "
          + (", ".join(map(str, sorted(diffs))) or "none")]  # fmt: skip
    a.out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
