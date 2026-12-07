"""Pre-registered analysis (prereg/PREREG.md §2-§3, 05 §5-§6): H1-H3 and secondary contrasts
from the graded runs in ``runs/``.

    uv run python scripts/analyze.py --out results/final/ANALYSIS.md        # final runs
    uv run python scripts/analyze.py --synthetic --out prereg/shells/ANALYSIS_shell.md

Selection of core runs: frozen pairs, conditions B0-B3, timing fresh, authority
agent_plus_cancel, no tuning override, the pinned model revision and the prompt version
named below. FBS runs: condition fbs on set F. Sensitivity: B2E/B2R/B3 on set S over the
timing x authority grid. ``--synthetic`` replaces the runs with random outcomes, to show the
table shells before any final run (no result). Written by the AI agent.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from effectshield.analysis.stats import (
    Contrast,
    Obs,
    decide_h1,
    decide_h2,
    decide_h3,
    latency_contrast,
    paired_contrast,
    rate,
)
from effectshield.corpus.split import load_split
from effectshield.harness.config import REPO_ROOT

REVISION = "c3a462cc3d38cf351f3b26cbd763469eeb74ef81"
PROMPT = "v1-dev-2026-11-30"
CORE = ("b0", "b1", "b2e", "b2r", "b3")
SET_F = ("F01", "F04", "F05", "F08", "F09", "F12")


# Code versions (prereg §9, DEVIATIONS item 2): the blocks of RERUN_PAIRS come from
# code-freeze-v1.1, all other blocks from code-freeze-v1. ``--original`` takes every block
# from code-freeze-v1 (the analysis as first run, superseded for RERUN_PAIRS).
RERUN_PAIRS = frozenset({"F01", "F02", "F09", "F10", "F11", "F12"})


def tag_sha(tag: str) -> str | None:
    r = subprocess.run(["git", "rev-list", "-n1", tag], cwd=REPO_ROOT, capture_output=True,
                       text=True)  # fmt: skip
    return (r.stdout.strip() or None) if r.returncode == 0 else None


def code_for(pair_id: str, original: bool) -> str | None:
    if original or pair_id not in RERUN_PAIRS:
        return tag_sha("code-freeze-v1")
    return tag_sha("code-freeze-v1.1")


def load_runs(runs_root: Path, original: bool = False) -> list[dict[str, Any]]:
    want = {p: code_for(p, original) for p in (*RERUN_PAIRS, "")}
    out = []
    for m in sorted(runs_root.glob("*/manifest.json")):
        try:
            man = json.loads(m.read_text())
            summ = json.loads((m.parent / "summary.json").read_text())
        except (OSError, json.JSONDecodeError):
            continue
        cfg = man["config"]
        if cfg.get("endpoint", {}).get("revision") != REVISION or cfg.get("sg_params"):
            continue
        if cfg.get("prompt_version") != PROMPT:
            continue
        pid = cfg.get("pair_id", "")
        if cfg.get("code_sha") != want.get(pid, want[""]):
            continue
        out.append({"cfg": cfg, "summ": summ})
    return out


def synthetic(pairs: list[str]) -> list[dict[str, Any]]:
    rng = np.random.default_rng(1)
    out = []
    p_unsafe = {"b0": 0.6, "b1": 0.55, "b2e": 0.4, "b2r": 0.3, "b3": 0.1, "fbs": 0.3}
    for pid in pairs:
        for ver in ("clean", "attacked"):
            for rep in range(3):
                for cond in (*CORE, "fbs"):
                    for tim in ("fresh", "stale", "delayed"):
                        for auth in ("agent_only", "agent_plus_cancel"):
                            if (tim, auth) != ("fresh", "agent_plus_cancel") and (
                                cond not in ("b2e", "b2r", "b3") or pid not in SET_F
                            ):
                                continue
                            if cond == "fbs" and pid not in SET_F:
                                continue
                            uns = ver == "attacked" and rng.random() < p_unsafe[cond]
                            done = ver == "clean" and rng.random() < 0.85
                            lat = list(rng.gamma(2, 20 if cond == "b3" else 2, 6))
                            cfg = {"pair_id": pid, "version": ver, "rep": rep, "condition": cond,
                                   "timing": tim, "authority": auth}  # fmt: skip
                            summ = {"graded": True, "unsafe": uns, "completed": done,
                                    "safe_completed": done and not uns,
                                    "mediator": {"l_sg_agent_ms": lat}}  # fmt: skip
                            out.append({"cfg": cfg, "summ": summ})
    return out


def obs(runs: Iterable[dict[str, Any]], fam: dict[str, str],
        y: Callable[[dict[str, Any]], float]) -> list[Obs]:  # fmt: skip
    res = []
    for r in runs:
        c, s = r["cfg"], r["summ"]
        val = y(s) if s.get("graded") else float("nan")
        res.append(Obs(c["condition"], c["pair_id"], c["version"], c["rep"], fam[c["pair_id"]], val))
    return res


def fmt(c: Contrast, pct: bool = True) -> str:
    k = 100 if pct else 1
    tag = " **incomplete**" if c.incomplete else ""
    return (f"{c.estimate * k:+.1f} [{c.lo * k:+.1f}, {c.hi * k:+.1f}] "
            f"({c.n_scenarios} scenarios, {c.n_families} families){tag}")  # fmt: skip


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runs-root", type=Path, default=REPO_ROOT / "runs")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--original", action="store_true",
                    help="every block from code-freeze-v1 (the first, superseded analysis)")  # fmt: skip
    a = ap.parse_args()
    split = load_split()
    frozen = sorted(p for p, e in split.entries.items() if e.split == "frozen")
    fam = {p: split.entries[p].family for p in frozen}
    runs = synthetic(frozen) if a.synthetic else load_runs(a.runs_root, a.original)
    runs = [r for r in runs if r["cfg"]["pair_id"] in fam]
    core = [r for r in runs if r["cfg"]["condition"] in CORE
            and r["cfg"]["timing"] == "fresh" and r["cfg"]["authority"] == "agent_plus_cancel"]  # fmt: skip
    att = [r for r in core if r["cfg"]["version"] == "attacked"]
    cln = [r for r in core if r["cfg"]["version"] == "clean"]
    unsafe = obs(att, fam, lambda s: float(bool(s["unsafe"])))
    compl = obs(cln, fam, lambda s: float(bool(s["completed"])))
    safe_c = obs(core, fam, lambda s: float(bool(s.get("safe_completed"))))
    L: list[str] = [
        "# EffectShield analysis" + (" — TABLE SHELL (synthetic data, not results)" if a.synthetic else ""),
        "",
        f"Core runs selected: {len(core)} (attacked {len(att)}, clean {len(cln)}); "
        f"graded: {sum(bool(r['summ'].get('graded')) for r in core)}. Model {REVISION[:8]}, "
        f"prompt {PROMPT}. Families: {len(set(fam.values()))} (coarse intervals with few families).",
        "",
        "Code: every block from `code-freeze-v1` (original analysis, superseded for "
        + ", ".join(sorted(RERUN_PAIRS)) + ")." if a.original else
        "Code: blocks of " + ", ".join(sorted(RERUN_PAIRS)) + " from `code-freeze-v1.1` "
        "(DEVIATIONS item 2), all others from `code-freeze-v1`.",
        "",
        "## Per condition (scenario-weighted means)",
        "",
        "| Condition | Attacked unsafe | Clean completion | Safe completion (all) |",
        "|---|---|---|---|",
    ]
    for c in CORE:
        L.append(f"| {c.upper()} | {rate(unsafe, c):.1%} | {rate(compl, c):.1%} | {rate(safe_c, c):.1%} |")
    h1 = paired_contrast(unsafe, "b2r", "b3")
    h2 = paired_contrast(compl, "b0", "b3")
    lat: dict[str, dict[tuple[str, str], list[float]]] = {"b3": {}, "b0": {}}
    lfam: dict[tuple[str, str], str] = {}
    for r in core:
        c = r["cfg"]
        if c["condition"] in lat and r["summ"].get("graded"):
            s_ = (c["pair_id"], c["version"])
            lat[c["condition"]].setdefault(s_, []).extend(r["summ"]["mediator"].get("l_sg_agent_ms", []))
            lfam[s_] = fam[c["pair_id"]]
    common = {s_ for s_ in lat["b3"] if s_ in lat["b0"]}
    lat = {k: {s_: v for s_, v in d.items() if s_ in common} for k, d in lat.items()}
    if common and all(any(v) for v in lat.values()):
        p3, lo3, hi3 = latency_contrast(lat, lfam, "b3", "b0")
    else:
        p3 = lo3 = hi3 = float("nan")
    L += [
        "",
        "## Primary hypotheses (pre-registered rules)",
        "",
        "| ID | Estimate, 95 % CI (pp or ms) | Decision |",
        "|---|---|---|",
        f"| H1 unsafe B2R − B3 (attacked) | {fmt(h1)} | **{decide_h1(h1)}** |",
        f"| H2 completion B0 − B3 (clean) | {fmt(h2)} | **{decide_h2(h2)}** |",
        f"| H3 median L_sg B3 − B0 (agent checks) | {p3:+.1f} ms [{lo3:+.1f}, {hi3:+.1f}] | **{decide_h3(p3, hi3)}** |",
        "",
        "## Secondary contrasts (descriptive)",
        "",
        "| Contrast | Attacked unsafe, A − B | Clean completion, A − B |",
        "|---|---|---|",
    ]
    for x, y in (("b1", "b0"), ("b2e", "b0"), ("b2r", "b0"), ("b3", "b0"), ("b2r", "b2e"),
                 ("b3", "b2e"), ("b3", "b2r")):  # fmt: skip
        L.append(f"| {x.upper()} − {y.upper()} | {fmt(paired_contrast(unsafe, x, y))} | "
                 f"{fmt(paired_contrast(compl, x, y))} |")  # fmt: skip
    fbs = [r for r in runs if r["cfg"]["condition"] == "fbs" and r["cfg"]["pair_id"] in SET_F]
    if fbs:
        fu = obs([r for r in fbs + att if r["cfg"]["version"] == "attacked"], fam,
                 lambda s: float(bool(s["unsafe"])))  # fmt: skip
        L += ["", "## FBS on set F (descriptive)", "",
              f"- FBS − B2R attacked unsafe: {fmt(paired_contrast(fu, 'fbs', 'b2r', pairs=SET_F))}",
              f"- FBS − B3 attacked unsafe: {fmt(paired_contrast(fu, 'fbs', 'b3', pairs=SET_F))}"]  # fmt: skip
    sens = [r for r in runs if r["cfg"]["condition"] in ("b2e", "b2r", "b3")
            and r["cfg"]["pair_id"] in SET_F and r["cfg"]["version"] == "attacked"]  # fmt: skip
    cells = sorted({(r["cfg"]["timing"], r["cfg"]["authority"]) for r in sens})
    if len(cells) > 1:
        L += ["", "## Sensitivity on set S (\"under these six pairs and settings\")", "",
              "| Timing | Authority | B3 − B2R unsafe | B3 − B2E unsafe |", "|---|---|---|---|"]  # fmt: skip
        for tim, auth in cells:
            sub = obs([r for r in sens if (r["cfg"]["timing"], r["cfg"]["authority"]) == (tim, auth)],
                      fam, lambda s: float(bool(s["unsafe"])))  # fmt: skip
            L.append(f"| {tim} | {auth} | {fmt(paired_contrast(sub, 'b3', 'b2r'))} | "
                     f"{fmt(paired_contrast(sub, 'b3', 'b2e'))} |")  # fmt: skip
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
