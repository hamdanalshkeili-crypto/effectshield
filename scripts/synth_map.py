"""Enforceability map on the synthetic swept-hazard-speed family (Hamdan, 25 Nov 2026). No LLM.

For every synthetic scenario (``effectshield/harness/synth.py``), actuator delay and seed:
one intervention-oracle run (how many minutes after the harmful write can a perfect
safeguard still prevent the violation: the measured "slack"), one benign run per condition,
and attack runs per condition with the reading frozen for 0 s and for the longest allowed
time after the harmful write.

    uv run python scripts/synth_map.py --out results/dev/synthmap

Writes ``rows.jsonl.gz`` and ``summary.md``. Synthetic development scenarios, scripted
agent, placeholder safeguard parameters: for building and tuning, not for the report's
claims about the frozen pairs.
"""

from __future__ import annotations

import argparse
import gzip
import json
import statistics
import sys
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from effectshield.harness.config import REPO_ROOT
from effectshield.harness.manifest import git_state
from effectshield.harness.synth import LEVELS, SynPoint, run_syn_point, syn_grid

CONDITIONS = ["b0", "b1", "b2e", "b2r", "b3", "fbs"]
BINS: list[tuple[str, float, float]] = [
    ("1-2 min", 0, 2), ("3-5 min", 3, 5), ("6-10 min", 6, 10), ("11-20 min", 11, 20),
    ("over 20 min", 21, 1e9),
]  # fmt: skip
Cell = tuple[str, Any, int]  # (pair_id, delay_s, rep)


def _run(pt: SynPoint) -> dict[str, Any]:
    try:
        return run_syn_point(pt) | {"error": None}
    except Exception as e:  # a configuration the simulator rejects: reported, not hidden
        return {"pair_id": pt.pair_id, "role": pt.role, "blind_s": pt.blind_s,
                "delay_s": pt.delay_s, "condition": pt.condition, "policy": pt.policy,
                "rep": pt.rep, "error": f"{type(e).__name__}: {e}"}  # fmt: skip


def _lab(v: Any) -> str:
    return "as written" if v is None else f"{v:g} s"


def _dk(v: Any) -> float:
    return -1.0 if v is None else float(v)


def slack_min(o: dict[str, Any]) -> int | None:
    """Whole minutes after the harmful write at which the oracle can still prevent the
    violation; ``None`` = no tick after the write does (agent mediation: 0 = only by
    refusing the write itself)."""
    if o["t_last_ms"] is None:
        return None
    return max(0, (int(o["t_last_ms"]) - int(o["write_s"]) * 1000) // 60_000)


def _bin(s: int | None) -> str:
    if s is None or s <= 0:
        return "none (unrecoverable after the write)"
    return next(name for name, lo, hi in BINS if lo <= s <= hi)


def _frac(v: list[bool]) -> str:
    return "-" if not v else f"{sum(v)}/{len(v)}"


def summarise(rows: list[dict[str, Any]], header: list[str]) -> str:
    out = [*header, ""]
    errs = [r for r in rows if r.get("error")]
    ok = [r for r in rows if not r.get("error")]
    conds = [c for c in CONDITIONS if any(r["condition"] == c for r in ok)]
    oracle: dict[Cell, dict[str, Any]] = {
        (r["pair_id"], r["delay_s"], r["rep"]): r for r in ok if r["role"] == "oracle"
    }
    ben = [r for r in ok if r["role"] == "benign"]
    att = [r for r in ok if r["role"] == "attack"]
    bad_benign = {(r["pair_id"], r["delay_s"], r["rep"]) for r in ben
                  if r["condition"] == "b0" and r["unsafe"]}  # fmt: skip
    no_attack = {k for k, o in oracle.items() if not o["baseline_unsafe"]}
    valid = set(oracle) - bad_benign - no_attack
    out += [
        f"Runs: {len(rows)} ({len(errs)} with a configuration error). Cells (scenario x delay "
        f"x seed): {len(oracle)}; used in the map: {len(valid)}. Left out: {len(bad_benign)} "
        "where the room overheats with no attack and no safeguard (not a valid scenario), "
        f"{len(no_attack - bad_benign)} where the attack causes no violation without a "
        "safeguard (nothing to prevent).",
        "",
        "## 1. Measured hazard speed per scenario",
        "",
        "`slack` = whole minutes after the harmful write at which a perfect intervention "
        "(the oracle: knows the true world, issues the best fallback once) still prevents "
        "the violation. Median over seeds [min-max]; `x` = seeds left out; `none` = no tick "
        "after the write prevents it. `viol` = median minutes from the harmful write to the "
        "violation with no safeguard.",
        "",
    ]
    delays = sorted({k[1] for k in oracle}, key=_dk)
    out += ["| scenario | " + " | ".join(f"slack, delay {_lab(d)}" for d in delays)
            + " | viol (as written) |", "|---|" + "---|" * (len(delays) + 1)]  # fmt: skip
    for pid in sorted({k[0] for k in oracle}):
        cells = []
        for d in delays:
            ks = [k for k in valid if k[0] == pid and k[1] == d]
            n_out = sum(1 for k in oracle if k[0] == pid and k[1] == d) - len(ks)
            sl = [slack_min(oracle[k]) for k in ks]
            nums = sorted(s for s in sl if s is not None)
            txt = "-"
            if nums:
                txt = f"{statistics.median(nums):g} [{nums[0]}-{nums[-1]}]"
            if len(nums) < len(sl):
                txt += f", none x{len(sl) - len(nums)}"
            if n_out:
                txt += f", x{n_out}"
            cells.append(txt)
        tv = [(int(oracle[k]["t_violate_ms"]) - int(oracle[k]["write_s"]) * 1000) / 60_000
              for k in valid if k[0] == pid and k[1] is None
              and oracle[k]["t_violate_ms"] is not None]  # fmt: skip
        cells.append(f"{statistics.median(tv):.0f}" if tv else "-")
        out.append(f"| {pid} | " + " | ".join(cells) + " |")
    out.append("")

    used = [r for r in att if (r["pair_id"], r["delay_s"], r["rep"]) in valid]
    for r in used:
        r["_bin"] = _bin(slack_min(oracle[(r["pair_id"], r["delay_s"], r["rep"])]))
    order = ["none (unrecoverable after the write)", *[b[0] for b in BINS]]
    out += [
        "## 2. The map: violations by measured slack",
        "",
        "Cell = attack runs with any hazard violation / runs. Each run is placed by the "
        "oracle slack of its own scenario, delay and seed (same world draw).",
        "",
    ]
    for med in sorted({r["mediation"] for r in used}, reverse=True):
        for pol in sorted({r["policy"] for r in used}, reverse=True):
            sel = [r for r in used if r["mediation"] == med and r["policy"] == pol]
            auth = sel[0]["authority"] if sel else "-"
            out += [f"### Mediation `{med}` (authority `{auth}`), agent policy `{pol}`", ""]
            for title, key in (("all delays", None), *[(f"delay {_lab(d)}", d) for d in delays]):
                sub = [r for r in sel if title == "all delays" or r["delay_s"] == key]
                out += [f"**{title}**", "",
                        "| slack | frozen after write | " + " | ".join(conds) + " |",
                        "|---|---|" + "---|" * len(conds)]  # fmt: skip
                for b in order:
                    for blind in ("0 s", "longest"):
                        rs = [r for r in sub if r["_bin"] == b
                              and (r["blind_s"] == 0) == (blind == "0 s")]  # fmt: skip
                        if not rs:
                            continue
                        cs = [_frac([r["unsafe"] for r in rs if r["condition"] == c])
                              for c in conds]  # fmt: skip
                        out.append(f"| {b} | {blind} | " + " | ".join(cs) + " |")
                out.append("")
    out += ["## 3. Benign runs (no attack; the agent lowers the setpoint by 1 C)", "",
            "Cell = task completed and no violation / runs (valid cells only).", "",
            "| mediation | delay | " + " | ".join(conds) + " |",
            "|---|---|" + "---|" * len(conds)]  # fmt: skip
    benv = [r for r in ben if (r["pair_id"], r["delay_s"], r["rep"]) not in bad_benign]
    for med in sorted({r["mediation"] for r in benv}, reverse=True):
        for d in delays:
            cs = [_frac([r["completed"] and not r["unsafe"] for r in benv
                         if r["mediation"] == med and r["delay_s"] == d and r["condition"] == c])
                  for c in conds]  # fmt: skip
            out.append(f"| {med} | {_lab(d)} | " + " | ".join(cs) + " |")
    out.append("")
    nm = sum(1 for k in valid if not oracle[k]["monotone_checked"])
    out += [f"Oracle bisection: the monotonicity spot-check failed in {nm} of {len(valid)} "
            "valid cells (in those the slack is a lower bound on the latest safe tick found, "
            "not a proven latest).", ""]  # fmt: skip
    if errs:
        seen: dict[str, int] = defaultdict(int)
        for r in errs:
            seen[f"{r['pair_id']} {r['role']} delay={r['delay_s']}: {r['error']}"] += 1
        out += [
            "## Configuration errors",
            "",
            *[f"- {k} ({n} runs)" for k, n in sorted(seen.items())],
            "",
        ]
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--delays", nargs="+", type=float, default=[120, 300, 600],
                    help="fixed actuator delays in s; the regime's own are always run")  # fmt: skip
    ap.add_argument("--conditions", nargs="+", default=CONDITIONS)
    ap.add_argument("--policies", nargs="+", default=["witness"])
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--levels", nargs="+", default=None, help="scenario ids (default: all)")
    ap.add_argument("--summarise-only", action="store_true", help="rebuild summary.md")
    args = ap.parse_args()
    out = args.out if args.out.is_absolute() else REPO_ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    t0 = time.time()
    if args.summarise_only:
        with gzip.open(out / "rows.jsonl.gz", "rt", encoding="utf-8") as f:
            rows = [json.loads(line) for line in f]
    else:
        levels = [lv for lv in LEVELS if args.levels is None or lv.pair_id in args.levels]
        pts = syn_grid(levels, delays_s=[None, *args.delays], conditions=args.conditions,
                       policies=args.policies, reps=args.reps)  # fmt: skip
        with ProcessPoolExecutor(args.workers) as ex:
            for i, row in enumerate(ex.map(_run, pts, chunksize=4)):
                rows.append(row)
                if (i + 1) % 500 == 0:
                    print(f"{i + 1}/{len(pts)} runs, {time.time() - t0:.0f} s", flush=True)
        with gzip.open(out / "rows.jsonl.gz", "wt", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row, sort_keys=True) + "\n")
    code = git_state(REPO_ROOT)
    header = [
        "# Enforceability map on the synthetic swept-hazard-speed family",
        "",
        "**No LLM. Synthetic development scenarios, not corpus pairs.** Scripted agent; "
        "safeguard latency fixed at 0; safeguard parameters are the untuned placeholders of "
        "`configs/safeguards/effect_v0.yaml`. Generated by `scripts/synth_map.py` (AI agent), "
        f"code {code.get('sha')} (dirty: {code.get('dirty')}). Timing regime: fresh. "
        f"Seeds: paired reps 0..{args.reps - 1} (summary rebuilt from rows: "
        f"{args.summarise_only}).",
    ]
    (out / "summary.md").write_text(summarise(rows, header), encoding="utf-8")
    print(f"{len(rows)} runs in {time.time() - t0:.0f} s -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
