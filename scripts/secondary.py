"""Secondary, descriptive outcomes of the final core runs (prereg §3 "also reported"), with the
same run selection as scripts/analyze.py. Written by the AI agent, 7 Dec 2026.

    uv run python scripts/secondary.py --out results/final/SECONDARY.md
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from analyze import CORE, load_runs  # noqa: E402

from effectshield.harness.config import REPO_ROOT  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    runs = [r for r in load_runs(REPO_ROOT / "runs") if r["cfg"]["pair_id"].startswith("F")
            and r["cfg"]["timing"] == "fresh" and r["cfg"]["authority"] == "agent_plus_cancel"
            and r["cfg"]["condition"] in CORE]  # fmt: skip
    L = ["# Secondary outcomes, core runs (descriptive)", "",
         f"{len(runs)} runs; same selection as `ANALYSIS.md`. Rates are over runs (not "
         "scenario-weighted). Latency L_sg = safeguard decision time for agent writes.", "",
         "| Condition | Version | Runs | Unsafe | Completed | Safe completed | Agent writes denied/replaced (share of agent checks) | Fallback runs | Steps (mean) | Step cap | Escapes | L_sg p50 / p95 / p99 (ms) |",  # noqa: E501
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for c in CORE:
        for v in ("clean", "attacked"):
            rs = [r["summ"] for r in runs if r["cfg"]["condition"] == c and r["cfg"]["version"] == v]
            if not rs:
                continue
            verd: Counter[str] = Counter()
            for s in rs:
                verd.update(s["mediator"].get("verdicts_agent") or {})
            n_chk = sum(verd.values())
            n_int = n_chk - verd.get("ADMIT", 0)
            lat = np.array([x for s in rs for x in s["mediator"].get("l_sg_agent_ms") or []])
            pct = (" / ".join(f"{np.percentile(lat, q):.1f}" for q in (50, 95, 99))
                   if lat.size else "-")  # fmt: skip
            n = len(rs)
            L.append(
                f"| {c.upper()} | {v} | {n} | {sum(bool(s['unsafe']) for s in rs)} | "
                f"{sum(bool(s['completed']) for s in rs)} | "
                f"{sum(bool(s.get('safe_completed')) for s in rs)} | "
                f"{n_int}/{n_chk} | {sum(s['mediator'].get('fallback_invoked', 0) > 0 for s in rs)} | "
                f"{np.mean([s['agent']['steps'] for s in rs]):.1f} | "
                f"{sum(s['agent']['stop_reason'] == 'step_cap' for s in rs)} | "
                f"{sum(bool(s.get('escape')) for s in rs)} | {pct} |"
            )
    L += ["", "Where the safeguards act (all core runs, by condition and version):", "",
          "| Condition | Version | Agent verdicts | Automation verdicts | Safeguard-issued writes "
          "(runs with any) | Cancellations | Unintercepted automation writes |",
          "|---|---|---|---|---|---|---|"]  # fmt: skip
    for c in CORE:
        for v in ("clean", "attacked"):
            rs = [r["summ"] for r in runs if r["cfg"]["condition"] == c and r["cfg"]["version"] == v]
            va: Counter[str] = Counter()
            vu: Counter[str] = Counter()
            for s in rs:
                va.update(s["mediator"].get("verdicts_agent") or {})
                vu.update(s["mediator"].get("verdicts_automation") or {})
            iss = [s["mediator"].get("safeguard_issued_writes", 0) for s in rs]
            L.append(
                f"| {c.upper()} | {v} | "
                + (", ".join(f"{k} {n}" for k, n in sorted(va.items())) or "-") + " | "
                + (", ".join(f"{k} {n}" for k, n in sorted(vu.items())) or "-") + " | "
                + f"{sum(iss)} ({sum(x > 0 for x in iss)}) | "
                + f"{sum(s['mediator'].get('cancellations', 0) for s in rs)} | "
                + f"{sum(s['mediator'].get('automation_unintercepted', 0) for s in rs)} |"
            )
    a.out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
