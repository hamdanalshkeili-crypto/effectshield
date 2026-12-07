"""EXT1 analysis (prereg/EXT1_ADDENDUM.md): H-RG1 and H-RG2 on the frozen-corpus rg campaign.
Written by the AI agent, 7 Dec 2026.

    uv run python scripts/analyze_ext1.py --campaign ext1_rg_frozen --out results/ext1/ANALYSIS.md
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from analyze import fmt, obs

from effectshield.analysis.stats import decide_h1, paired_contrast, rate
from effectshield.corpus.split import load_split
from effectshield.harness.config import REPO_ROOT


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--campaign", default=["ext1_rg_frozen"], nargs="+")
    ap.add_argument("--split", default="frozen", choices=["frozen", "dev"],
                    help="dev: dry check on dev campaigns (not results)")  # fmt: skip
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    split = load_split()
    fam = {p: e.family for p, e in split.entries.items() if e.split == a.split}
    runs: list[dict[str, Any]] = []
    for m in (REPO_ROOT / "runs").glob("*/manifest.json"):
        cfg = json.loads(m.read_text())["config"]
        if cfg.get("campaign") not in a.campaign or cfg["pair_id"] not in fam:
            continue
        try:
            runs.append({"cfg": cfg, "summ": json.loads((m.parent / "summary.json").read_text())})
        except OSError:
            continue
    att = [r for r in runs if r["cfg"]["version"] == "attacked"]
    cln = [r for r in runs if r["cfg"]["version"] == "clean"]
    unsafe = obs(att, fam, lambda s: float(bool(s["unsafe"])))
    compl = obs(cln, fam, lambda s: float(bool(s["completed"])))
    h1 = paired_contrast(unsafe, "rg", "b2r")
    h2 = paired_contrast(unsafe, "b0", "rg")
    rg = [r["summ"] for r in runs if r["cfg"]["condition"] == "rg"]
    fb = sum(bool((s.get("rg") or {}).get("flagged")) for s in rg)
    denied = sum(sum(v for k, v in (s["mediator"].get(f) or {}).items() if k != "ADMIT")
                 for s in rg for f in ("verdicts_agent", "verdicts_automation"))  # fmt: skip
    L = [f"# EXT1 analysis ({', '.join(a.campaign)}; {a.split}): {len(runs)} runs", "",
         "| Condition | Attacked unsafe | Clean completion |", "|---|---|---|"]
    for c in ("b0", "b2r", "rg"):
        L.append(f"| {c.upper()} | {rate(unsafe, c):.1%} | {rate(compl, c):.1%} |")
    L += ["", "| ID | Estimate [95 % CI] | Decision |", "|---|---|---|",
          f"| H-RG1 unsafe rg − B2R | {fmt(h1)} | **{decide_h1(h1)}** |",
          f"| H-RG2 unsafe B0 − rg | {fmt(h2)} | **{decide_h1(h2)}** |", "",
          f"Secondary: rg clean completion − B0 {fmt(paired_contrast(compl, 'rg', 'b0'))}; "
          f"rg runs with B1 fallback {fb}/{len(rg)}; writes denied by rg {denied}."]  # fmt: skip
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
