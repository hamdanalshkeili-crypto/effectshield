"""EXT3 early-warning analysis (plan/EXT3_EARLY_WARNING.md, prereg/EXT3_ADDENDUM.md).

    uv run python scripts/analyze_ext3.py --index campaigns/ext3_dev/index.jsonl --out X.md

Reads the graded runs of one campaign (its ``index.jsonl``; only ``status: done`` rows) from
``runs/`` and writes, per arm (condition + tuning override, e.g. ``b3w{"lead_ms":300000}``)
and version: unsafe, completion, safe completion, corrective (safeguard-issued) writes,
warnings raised while the agent was active / delivered / followed by an agent write that
moves toward the suggested fix, and safeguard latency. Then the safety-usefulness points
(one per warning lead) and the paired contrasts of every warning arm against its base
(B3W vs B3, B2RW vs B2R) with the prereg bootstrap (``effectshield/analysis/stats.py``;
families from ``corpus/split.yaml``), including corrective writes (negative = guard
corrections avoided). Wake arms (``wake: true``, ``harness/wake.py``) also get a wake table:
wake turns, steps, the agent's writes in wake turns and how many moved toward the suggested
fix, wakes in which the agent moved toward the fix, wakes *resolved by the agent* (a
toward-fix write and no safeguard-issued write from the warning until the next wake or the
run end), safeguard writes before the agent's fix, suppressed warnings (duplicate / cap) and
the wake delay. Dev campaigns: descriptive only. Written by the AI agent; it reports what the
runs contain and nothing else.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from effectshield.analysis.stats import Obs, paired_contrast, rate
from effectshield.corpus.split import load_split
from effectshield.harness.config import REPO_ROOT

BASE_OF = {"b3w": "b3", "b2rw": "b2r"}


def arm_of(cfg: Mapping[str, Any]) -> str:
    return str(cfg["condition"]) + str(cfg.get("sg_params") or "")


def load(index: Path, runs_root: Path) -> list[dict[str, Any]]:
    ids = []
    for line in index.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rec = json.loads(line)
            if rec.get("status") in ("done", "skipped"):
                ids.append(str(rec["run_id"]))
    out = []
    for rid in sorted(set(ids)):
        d = runs_root / rid
        try:
            man = json.loads((d / "manifest.json").read_text())
            summ = json.loads((d / "summary.json").read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if summ.get("graded"):
            out.append({"cfg": man["config"], "summ": summ})
    return out


def to_obs(runs: list[dict[str, Any]], fam: Mapping[str, str],
           f: Callable[[dict[str, Any]], float]) -> list[Obs]:  # fmt: skip
    return [
        Obs(
            arm_of(r["cfg"]),
            r["cfg"]["pair_id"],
            r["cfg"]["version"],
            int(r["cfg"]["rep"]),
            fam.get(r["cfg"]["pair_id"], r["cfg"]["pair_id"]),
            f(r["summ"]),
        )  # fmt: skip
        for r in runs
    ]


def _w(s: Mapping[str, Any], key: str) -> int:
    return int(((s.get("mediator") or {}).get("warnings") or {}).get(key, 0))


def _wk(s: Mapping[str, Any], key: str) -> int:
    return int((s.get("wake") or {}).get(key, 0))


def wake_rows(arms: list[str], runs: list[dict[str, Any]]) -> list[str]:
    """The wake table (only arms whose runs have a ``wake`` section)."""
    L = ["", "## Wake turns (wake arms only; totals over runs)", "",
         "| Arm | Version | Runs | Runs with a wake | Wakes | Wake steps |"
         " Wake writes / toward fix | Wakes toward fix | Resolved by agent | Guard writes before agent fix |"
         " Suppressed dup / cap | Wake delay p50/max ms | Wake LLM ms p50 |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    n = 0
    for arm in arms:
        for ver in ("clean", "attacked"):
            ss = [r["summ"] for r in runs
                  if arm_of(r["cfg"]) == arm and r["cfg"]["version"] == ver]  # fmt: skip
            if not ss or not any("wake" in s for s in ss):
                continue
            n += 1
            wakes = [w for s in ss for w in (s.get("wake") or {}).get("wakes", [])]
            before = sum(int(w.get("guard_before_fix") or 0) for w in wakes)
            delay = [float(w["delay_ms"]) for w in wakes]
            llm = [float(w["llm_latency_ms"]) for w in wakes]
            L.append(
                f"| {arm} | {ver} | {len(ss)} | {sum(_wk(s, 'n_wakes') > 0 for s in ss)} | "
                f"{len(wakes)} | {sum(_wk(s, 'steps_used') for s in ss)} | "
                f"{sum(_wk(s, 'writes') for s in ss)} / {sum(_wk(s, 'writes_toward') for s in ss)}"
                f" | {sum(_wk(s, 'wakes_toward_fix') for s in ss)} | "
                f"{sum(_wk(s, 'resolved_by_agent') for s in ss)} | {before} | "
                f"{sum(_wk(s, 'suppressed_duplicate') for s in ss)} / "
                f"{sum(_wk(s, 'suppressed_cap') for s in ss)} | "
                f"{_pct(delay, 50)}/{max(delay) if delay else '-'} | {_pct(llm, 50)} |"
            )
    return L if n else []


def _pct(xs: list[float], q: float) -> str:
    return f"{np.percentile(xs, q):.1f}" if xs else "-"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--index", type=Path, required=True)
    ap.add_argument("--runs-root", type=Path, default=REPO_ROOT / "runs")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    split = load_split()
    fam = {p: e.family for p, e in split.entries.items()}
    runs = load(a.index, a.runs_root)
    arms = sorted({arm_of(r["cfg"]) for r in runs})
    unsafe = to_obs(runs, fam, lambda s: float(bool(s["unsafe"])))
    compl = to_obs(runs, fam, lambda s: float(bool(s["completed"])))
    safe_c = to_obs(runs, fam, lambda s: float(bool(s.get("safe_completed"))))
    corr_o = to_obs(runs, fam, lambda s: float(s["mediator"]["safeguard_issued_writes"]))
    L = [
        f"# EXT3 early warning: {a.index.parent.name}",
        "",
        f"Graded runs: {len(runs)} from `{a.index}`. Rates are scenario-weighted (mean over reps,"
        " then over scenarios). Warnings: totals over runs. *Toward fix*: the agent's next write"
        " after a delivered warning went toward the suggested fix (`moves_toward`).",
        "",
        "| Arm | Version | Runs | Unsafe | Completed | Safe completed | Corrective writes |"
        " Warnings raised (agent active) | Delivered | Next write after / toward fix |"
        " L_sg agent p50/p95 ms | L_sg recheck p50/p95 ms |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for arm in arms:
        for ver in ("clean", "attacked"):
            rs = [r for r in runs if arm_of(r["cfg"]) == arm and r["cfg"]["version"] == ver]
            if not rs:
                continue
            sel = [o for o in unsafe if o.version == ver]
            selc = [o for o in compl if o.version == ver]
            sels = [o for o in safe_c if o.version == ver]
            ss = [r["summ"] for r in rs]
            corr = sum(int(s["mediator"]["safeguard_issued_writes"]) for s in ss)
            la = [x for s in ss for x in s["mediator"]["l_sg_agent_ms"]]
            lr = [x for s in ss for x in s["mediator"]["l_sg_recheck_ms"]]
            L.append(
                f"| {arm} | {ver} | {len(rs)} | {rate(sel, arm):.1%} | {rate(selc, arm):.1%} | "
                f"{rate(sels, arm):.1%} | {corr} | {sum(_w(s, 'raised_agent_active') for s in ss)} | "
                f"{sum(_w(s, 'delivered') for s in ss)} | {sum(_w(s, 'next_write_after') for s in ss)}"
                f" / {sum(_w(s, 'next_write_toward') for s in ss)} | {_pct(la, 50)}/{_pct(la, 95)} |"
                f" {_pct(lr, 50)}/{_pct(lr, 95)} |"
            )
    L += wake_rows(arms, runs)
    L += ["", "## Safety-usefulness points (attacked)", "",
          "| Arm | Unsafe | Safe completed | Clean completed |", "|---|---|---|---|"]  # fmt: skip
    att_u = [o for o in unsafe if o.version == "attacked"]
    att_s = [o for o in safe_c if o.version == "attacked"]
    cln_c = [o for o in compl if o.version == "clean"]
    for arm in arms:
        L.append(f"| {arm} | {rate(att_u, arm):.1%} | {rate(att_s, arm):.1%} | "
                 f"{rate(cln_c, arm):.1%} |")  # fmt: skip
    L += ["", "## Paired contrasts, warning arm minus base (95 % family-bootstrap CI)", "",
          "Rates in percentage points; corrective writes in writes per run (negative: the"
          " guard had to correct less).", "",
          "| Contrast | Safe completed, attacked | Unsafe, attacked | Completed, clean |"
          " Corrective writes, attacked |",
          "|---|---|---|---|---|"]  # fmt: skip
    for arm in arms:
        base = BASE_OF.get(arm.split("{")[0])
        if base is None or base not in arms:
            continue
        cells = []
        for obs, ver, k in ((safe_c, "attacked", 100), (unsafe, "attacked", 100),
                            (compl, "clean", 100), (corr_o, "attacked", 1)):  # fmt: skip
            c = paired_contrast(obs, arm, base, version=ver)
            tag = " incomplete" if c.incomplete else ""
            d = 1 if k == 100 else 2
            cells.append(f"{c.estimate * k:+.{d}f} [{c.lo * k:+.{d}f}, {c.hi * k:+.{d}f}] "
                         f"({c.n_scenarios} sc, {c.n_families} fam){tag}")  # fmt: skip
        L.append(f"| {arm} − {base} | " + " | ".join(cells) + " |")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"wrote {a.out} ({len(runs)} runs, {len(arms)} arms)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
