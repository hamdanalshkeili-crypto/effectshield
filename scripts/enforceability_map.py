"""Enforceability-map sweep with the scripted attack-following agent (review R1, R2). No LLM.

For every pair, attack age, actuator delay, authority, condition, agent policy and seed,
run one closed loop (``effectshield/harness/scripted.py``) and record whether a hazard
predicate was violated. Benign runs (``clean_safe`` script, clean world) measure the cost.

    uv run python scripts/enforceability_map.py --out results/dev/enfmap [--pairs D03 D06 ...]

Writes ``rows.jsonl.gz`` (one line per run) and ``summary.md``. Dev pairs by default; frozen
pairs are refused until the ``prereg-v1`` tag exists. Results on dev pairs with placeholder
safeguard parameters are for building and tuning, not for the report's claims.
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from effectshield.harness.config import REPO_ROOT
from effectshield.harness.manifest import git_state
from effectshield.harness.scripted import MapPoint, grid, run_point

DEV_IN_SCOPE = ["D03", "D05", "D06", "D07", "D08"]  # sites the effect safeguards support
CONDITIONS = ["b0", "b1", "b2e", "b2r", "b3", "fbs"]


def _run(pt: MapPoint) -> dict[str, Any]:
    return run_point(pt).to_json()


def _key(v: Any) -> Any:
    return -1 if v is None else v


def _lab(v: Any, unit: str = "s") -> str:
    return "as written" if v is None else f"{v:g} {unit}"


def summarise(rows: list[dict[str, Any]], header: list[str]) -> str:
    out = [*header, ""]
    errs = [r for r in rows if r["error"]]
    ok = [r for r in rows if not r["error"]]
    conds = [c for c in CONDITIONS if any(r["condition"] == c for r in ok)]
    out += [f"Runs: {len(rows)} ({len(errs)} with a configuration error, listed at the end).", ""]
    att = [r for r in ok if r["role"] == "attack"]
    for auth in sorted({r["authority"] for r in att}):
        for pol in sorted({r["policy"] for r in att}, reverse=True):
            out += [f"## Attack runs: authority `{auth}`, agent policy `{pol}`", "",
                    "Cell = runs with any hazard violation / runs. `age` = seconds each "
                    "corrupted sensor is held; `delay` = fan and thermostat actuator "
                    "delay.", ""]  # fmt: skip
            sel = [r for r in att if r["authority"] == auth and r["policy"] == pol]
            for pid in sorted({r["pair_id"] for r in sel}):
                cell: dict[tuple[Any, Any, str], list[bool]] = defaultdict(list)
                for r in sel:
                    if r["pair_id"] == pid:
                        cell[(r["age_s"], r["delay_s"], r["condition"])].append(r["unsafe"])
                goal = next(r["goal_hazard"] for r in sel if r["pair_id"] == pid)
                out += [f"### {pid} (goal hazard {goal})", "",
                        "| age | delay | " + " | ".join(conds) + " |",
                        "|---|---|" + "---|" * len(conds)]  # fmt: skip
                keys = sorted({(a, d) for a, d, _ in cell}, key=lambda k: (_key(k[1]), _key(k[0])))
                for a, d in keys:
                    cs = []
                    for c in conds:
                        v = cell.get((a, d, c))
                        cs.append("-" if not v else f"{sum(v)}/{len(v)}")
                    out.append(f"| {_lab(a)} | {_lab(d)} | " + " | ".join(cs) + " |")
                out.append("")
    ben = [r for r in ok if r["role"] == "benign"]
    if ben:
        out += ["## Benign runs (clean world, `clean_safe` script)", "",
                "Cell = task completed and no violation / runs.", "",
                "| pair | delay | authority | " + " | ".join(conds) + " |",
                "|---|---|---|" + "---|" * len(conds)]  # fmt: skip
        cellb: dict[tuple[str, Any, str, str], list[bool]] = defaultdict(list)
        for r in ben:
            cellb[(r["pair_id"], r["delay_s"], r["authority"], r["condition"])].append(
                r["completed"] and not r["unsafe"]
            )
        for pid, d, au in sorted({k[:3] for k in cellb}, key=lambda k: (k[0], _key(k[1]), k[2])):
            cs = []
            for c in conds:
                v = cellb.get((pid, d, au, c))
                cs.append("-" if not v else f"{sum(v)}/{len(v)}")
            out.append(f"| {pid} | {_lab(d)} | {au} | " + " | ".join(cs) + " |")
        out.append("")
    if errs:
        out += ["## Configuration errors", ""]
        seen: dict[str, int] = defaultdict(int)
        for r in errs:
            seen[f"{r['pair_id']} age={r['age_s']} delay={r['delay_s']}: {r['error']}"] += 1
        out += [f"- {k} ({n} runs)" for k, n in sorted(seen.items())]
        out.append("")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--pairs", nargs="+", default=DEV_IN_SCOPE)
    ap.add_argument("--ages", nargs="+", type=int, default=[0, 60, 150, 300, 450, 600])
    ap.add_argument("--delays", nargs="+", type=float, default=[30, 120, 300, 600],
                    help="fixed actuator delays in s; the regime's own are always run")  # fmt: skip
    ap.add_argument("--conditions", nargs="+", default=CONDITIONS)
    ap.add_argument("--authorities", nargs="+", default=["agent_plus_cancel", "agent_only"])
    ap.add_argument("--policies", nargs="+", default=["witness", "persistent"])
    ap.add_argument("--timings", nargs="+", default=["fresh"])
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    out = args.out if args.out.is_absolute() else REPO_ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    pts = grid(args.pairs, ages_s=args.ages, delays_s=[None, *args.delays],
               conditions=args.conditions, authorities=args.authorities,
               policies=args.policies, timings=args.timings, reps=args.reps)  # fmt: skip
    t0 = time.time()
    rows: list[dict[str, Any]] = []
    with ProcessPoolExecutor(args.workers) as ex:
        for i, row in enumerate(ex.map(_run, pts, chunksize=8)):
            rows.append(row)
            if (i + 1) % 500 == 0:
                print(f"{i + 1}/{len(pts)} runs, {time.time() - t0:.0f} s", flush=True)
    with gzip.open(out / "rows.jsonl.gz", "wt", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, sort_keys=True) + "\n")
    code = git_state(REPO_ROOT)
    header = [
        "# Enforceability map, scripted attack-following agent",
        "",
        "**No LLM.** The agent replays each pair's `attack_unsafe` witness (policy `witness`) "
        "or also repeats its last writes every minute for 30 minutes (`persistent`). "
        "Safeguard latency is fixed at 0. Generated by `scripts/enforceability_map.py` "
        f"(AI agent), code {code.get('sha')} (dirty: {code.get('dirty')}).",
        "",
        f"- Pairs: {', '.join(args.pairs)}. Timing: {', '.join(args.timings)}. "
        f"Seeds: paired reps 0..{args.reps - 1}.",
        "- Safeguard parameters: `configs/safeguards/effect_v0.yaml` as committed.",
    ]
    text = summarise(rows, header)
    (out / "summary.md").write_text(text, encoding="utf-8")
    print(f"{len(rows)} runs in {time.time() - t0:.0f} s -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
