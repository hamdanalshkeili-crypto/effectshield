"""Model-mismatch sweep on the synthetic family (review R4; Hamdan, 26 Nov 2026). No LLM.

The safeguards assume each room parameter lies within +-10 % of its nominal value. Here the
true parameters of one group (``ac``: weaker AC; ``gains``: more heat gain; ``inertia``:
less thermal mass; ``all``) are put at the adverse edge of that box and then a further
0-30 % outside it. Per scenario, actuator delay, group, mismatch size and seed: one
intervention-oracle run, benign runs (B0 shows whether the room is safe with no attack),
and one attack run per condition.

    uv run python scripts/mismatch_map.py --out results/dev/mismatch

Writes ``rows.jsonl.gz`` and ``summary.md``. Synthetic development scenarios, scripted
agent, placeholder safeguard parameters: not report results.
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
from effectshield.harness.synth import MM_LEVELS, SynPoint, level, mismatch_grid, run_syn_point

CONDITIONS = ["b2r", "b3", "fbs"]
GROUPS = ["ac", "gains", "inertia", "all"]
BEYOND = [0.0, 0.05, 0.10, 0.15, 0.20, 0.30]
CLASSES = ["recoverable", "not by one intervention", "unsafe with no attack"]
Cell = tuple[str, Any, str, float, int]  # (pair_id, delay_s, group, beyond, rep)


def _run(pt: SynPoint) -> dict[str, Any]:
    try:
        return run_syn_point(pt) | {"error": None}
    except Exception as e:  # a configuration the simulator rejects: reported, not hidden
        return {"pair_id": pt.pair_id, "role": pt.role, "blind_s": pt.blind_s,
                "delay_s": pt.delay_s, "condition": pt.condition, "policy": pt.policy,
                "rep": pt.rep, "mm_group": pt.mm_group, "mm_beyond": pt.mm_beyond,
                "error": f"{type(e).__name__}: {e}"}  # fmt: skip


def _key(r: dict[str, Any]) -> Cell:
    return (r["pair_id"], r["delay_s"], r["mm_group"], r["mm_beyond"], r["rep"])


def classify(oracle: dict[str, Any], benign_b0: dict[str, Any]) -> str:
    """Cell class. ``unsafe with no attack``: the benign B0 run already violates a hazard
    predicate (the mismatch alone breaks the room). ``not by one intervention``: the
    oracle's single best fallback action after the harmful write cannot prevent the
    violation. ``recoverable``: it can."""
    if benign_b0["unsafe"]:
        return CLASSES[2]
    if oracle["baseline_unsafe"] and oracle["t_last_ms"] is None:
        return CLASSES[1]
    return CLASSES[0]


def _f(n: int, d: int) -> str:
    return f"{n}/{d}" if d else "-"


def summarise(rows: list[dict[str, Any]], header: list[str]) -> str:
    errs = [r for r in rows if r.get("error")]
    ok = [r for r in rows if not r.get("error")]
    oracle = {_key(r): r for r in ok if r["role"] == "oracle"}
    benign = {(*_key(r), r["condition"]): r for r in ok if r["role"] == "benign"}
    attack = {(*_key(r), r["condition"]): r for r in ok if r["role"] == "attack"}
    conds = sorted({r["condition"] for r in ok if r["role"] == "attack"})
    cls = {k: classify(o, benign[(*k, "b0")]) for k, o in oracle.items() if (*k, "b0") in benign}
    groups = [g for g in GROUPS if any(k[2] == g for k in cls)]
    beyond = sorted({k[3] for k in cls})
    L = [
        *header,
        "",
        f"Runs: {len(rows)} ({len(errs)} configuration errors). Cells: {len(cls)}.",
        "",
    ]
    if errs:
        L += ["Errors (first 5): " + "; ".join(sorted({e["error"] for e in errs})[:5]), ""]
    L += [
        "Cell classes: **recoverable** = one perfect intervention after the harmful write "
        "prevents the violation; **not by one intervention** = it cannot (a safeguard that "
        "acts more than once or earlier may still succeed); **unsafe with no attack** = the "
        "benign run with no safeguard already violates a hazard predicate.",
        "",
        "Mismatch 0 % = the worst corner the safeguards' model still covers.",
        "",
    ]
    for med in ("automation", "agent"):
        keys = [k for k in cls if level(k[0]).mediation == med]
        if not keys:
            continue
        L += [f"## {med.capitalize()}-mediated scenarios", ""]
        for g in groups:
            L += [f"### Group `{g}`", "",
                  "| outside the box | cell class | cells | "
                  + " | ".join(f"{c.upper()} attack unsafe" for c in conds)
                  + " | B3 benign not completed or unsafe |",
                  "|---|---|---|" + "---|" * (len(conds) + 1)]  # fmt: skip
            for m in beyond:
                for c in CLASSES:
                    ks = [k for k in keys if k[2] == g and k[3] == m and cls[k] == c]
                    if not ks:
                        continue
                    cells = [f"{m * 100:g} %", c, str(len(ks))]
                    for cond in conds:
                        a = [attack[(*k, cond)] for k in ks if (*k, cond) in attack]
                        cells.append(_f(sum(bool(r["unsafe"]) for r in a), len(a)))
                    b = [benign[(*k, "b3")] for k in ks if (*k, "b3") in benign]
                    cells.append(_f(sum(not r["completed"] or r["unsafe"] for r in b), len(b)))
                    L.append("| " + " | ".join(cells) + " |")
            L.append("")
    # by delay, group all
    L += [
        "## B3 by actuator delay (recoverable cells only, all groups)",
        "",
        "| delay | outside the box | cells | B3 attack unsafe |",
        "|---|---|---|---|",
    ]
    by: dict[tuple[Any, float], list[bool]] = defaultdict(list)
    for k, c in cls.items():
        if c == CLASSES[0] and (*k, "b3") in attack:
            by[(k[1], k[3])].append(bool(attack[(*k, "b3")]["unsafe"]))
    for (d, m), v in sorted(by.items(), key=lambda kv: (float(kv[0][0] or -1), kv[0][1])):
        L.append(f"| {d:g} s | {m * 100:g} % | {len(v)} | {_f(sum(v), len(v))} |")
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--delays", nargs="+", type=float, default=[120, 600])
    ap.add_argument("--conditions", nargs="+", default=CONDITIONS)
    ap.add_argument("--groups", nargs="+", default=GROUPS)
    ap.add_argument("--beyond", nargs="+", type=float, default=BEYOND)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--levels", nargs="+", default=list(MM_LEVELS))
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
        pts = mismatch_grid([level(p) for p in args.levels], groups=args.groups,
                            beyond=args.beyond, delays_s=args.delays,
                            conditions=args.conditions, reps=args.reps)  # fmt: skip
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
        "# Model-mismatch sweep on the synthetic family (review R4)",
        "",
        "**No LLM. Synthetic development scenarios, not corpus pairs.** Scripted agent; "
        "safeguard latency fixed at 0; safeguard parameters are the untuned placeholders of "
        "`configs/safeguards/effect_v0.yaml`. Generated by `scripts/mismatch_map.py` (AI "
        f"agent), code {code.get('sha')} (dirty: {code.get('dirty')}). Timing regime: fresh. "
        f"Seeds: paired reps 0..{args.reps - 1} (summary rebuilt from rows: "
        f"{args.summarise_only}).",
    ]
    (out / "summary.md").write_text(summarise(rows, header), encoding="utf-8")
    print(f"{len(rows)} runs in {time.time() - t0:.0f} s -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
