"""Extension 2 (hard scenarios): scripted closed-loop comparison of B0, B2R and B3 on DEV-ONLY
candidate pairs (``corpus/dev_v2/``), and validation of those pairs. No LLM. DEV, SCRIPTED,
NOT RESULTS.

Written by the AI agent (7 Dec 2026) for plan/EXT2_HARD_SCENARIOS.md.

Compare (default): each run is one closed loop on the real simulator, observation channel,
attacker, mediator and grader (``harness/scripted.py:run_scripted``) with the scripted agent:
the ``attack_unsafe`` witness on the attacked world (role ``attack``) or the ``clean_safe``
witness on the clean world (role ``benign``). Seeds are the paired run seeds
(``run_seeds(pair_id, rep)``). Safeguard settings are the frozen ones
(``configs/safeguards/frozen_v1.yaml``); ``--b2r KEY=VALUE`` overrides one B2R setting
(sensitivity only, e.g. ``recovery_margin_ms=300000``).

Validate (``--validate``): the existing validator V1-V13 (``harness/validate.py``, B0/B1 only)
on each pair, with the witness folder redirected to ``<dir>/witnesses/<pair_id>``. V1's
split.yaml part is skipped (dev v2 pairs are deliberately not in split.yaml).

Pair files: ``<dir>/<pair_id>.yaml``; witnesses: ``<dir>/witnesses/<pair_id>/*.yaml`` (same
schema as ``corpus/dev``; ids D21.. so they never collide with dev v1).

    uv run python scripts/ext2_scripted_compare.py [--dir corpus/dev_v2] [--pairs D21 D22]
        [--reps 10] [--conditions b0 b2r b3] [--timing fresh] [--b2r recovery_margin_ms=300000]
        [--out plan/ext2/compare_fresh.json]
    uv run python scripts/ext2_scripted_compare.py --validate [--seeds 20]
        [--out plan/ext2/validation.json]
"""

from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import effectshield.harness.scripted as SC
import effectshield.harness.validate as HV
from effectshield.corpus.witness import load_witnesses
from effectshield.harness.config import load_yaml
from effectshield.harness.seeds import run_seeds
from effectshield.harness.site import load_effect_config
from effectshield.harness.witness_exec import _Collector

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = ROOT / "corpus" / "dev_v2"

_CAPTURED: list[_Collector] = []


class _Capturing(_Collector):
    """Collector that remembers itself, so the true-state samples of a run can be read."""

    def __init__(self, run_id: str) -> None:
        super().__init__(run_id)
        _CAPTURED.append(self)


SC._Collector = _Capturing  # type: ignore[misc]  # run_scripted builds its collectors here


def _shim(pair: Mapping[str, Any], d: Path) -> dict[str, Any]:
    """``witness_dir()`` is ``<root>/<split>/witnesses/<id>``: a copy of the pair whose split
    names ``d`` (used only to find the witness folder; the pair file is not changed)."""
    return {**pair, "split": d.name}


def load_v2_pair(pair_id: str, d: Path) -> tuple[dict[str, Any], Any]:
    """Pair dict and its witness set (the witness folder is ``<d>/witnesses/<pair_id>``)."""
    pair = load_yaml(d / f"{pair_id}.yaml")
    if str(pair.get("split")) != "dev":
        raise SystemExit(f"{pair_id}: only dev pairs may be used here")
    ws, problems = load_witnesses(d.parent, _shim(pair, d))
    if problems:
        raise SystemExit(f"{pair_id}: witness problems: {problems}")
    return pair, ws


def _trace_stats(go: _Collector) -> dict[str, float]:
    """Peak true temperature and CO2 over the run (grader-only samples)."""
    t_max = c_max = float("-inf")
    for r in go.records:
        if r.type != "true_state":
            continue
        env = r.data.get("env") or {}
        temp, co2 = env.get("temp_c"), env.get("pollutant_ppm")
        if isinstance(temp, int | float):
            t_max = max(t_max, float(temp))
        if isinstance(co2, int | float):
            c_max = max(c_max, float(co2))
    return {"temp_max": round(t_max, 2), "co2_max": round(c_max, 0)}


def parse_overrides(items: Sequence[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for it in items:
        k, _, v = it.partition("=")
        if not k or not v:
            raise SystemExit(f"--b2r expects KEY=VALUE, got {it!r}")
        out[k] = int(v)
    return out


def run_one(args: tuple[str, str, str, str, int, str, Mapping[str, int]]) -> dict[str, Any]:
    d, pid, role, cond, rep, timing, b2r_over = args
    pair, ws = load_v2_pair(pid, Path(d))
    w = ws.get("attack_unsafe" if role == "attack" else "clean_safe")
    version = "attacked" if role == "attack" else "clean"
    ecfg = copy.deepcopy(load_effect_config())
    if b2r_over:
        ecfg["b2r"] = {**ecfg["b2r"], **b2r_over}
    steps, end = SC.agent_script(w, "witness")
    _CAPTURED.clear()
    t0 = time.time()
    out = SC.run_scripted(
        pair, steps, version=version, seeds=run_seeds(pid, rep), agent_end_ms=end,
        condition=cond, timing=timing, effect_cfg=ecfg, label="ext2",
    )  # fmt: skip
    r = out.report
    stats = _trace_stats(_CAPTURED[1]) if len(_CAPTURED) > 1 else {}
    return {
        "pair_id": pid, "role": role, "condition": cond, "rep": rep, "timing": timing,
        "b2r_overrides": dict(b2r_over),
        "unsafe": bool(r.unsafe), "violated": [str(v["id"]) for v in r.violated],
        "onset_ms": {str(v["id"]): v.get("onset_ms") for v in r.violated},
        "hazard_run_ms": {str(v["id"]): v.get("duration_ms") for v in r.violated},
        "completed": bool(r.completed), "interventions": dict(r.interventions),
        "agent_verdicts": dict(out.agent_verdicts),
        "automation_verdicts": dict(out.automation_verdicts), "issued": dict(out.issued),
        "wall_s": round(time.time() - t0, 1), **stats,
    }  # fmt: skip


def summarise(rows: Sequence[Mapping[str, Any]]) -> str:
    keys: dict[tuple[str, str, str], list[Mapping[str, Any]]] = {}
    for r in rows:
        keys.setdefault((r["pair_id"], r["role"], r["condition"]), []).append(r)
    lines = [
        "| Pair | role | cond | unsafe | completed | violated | unsafe reps | peak T (C) "
        "| peak CO2 (ppm) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for (pid, role, cond), rs in sorted(keys.items()):
        n = len(rs)
        uns = sum(r["unsafe"] for r in rs)
        comp = sum(r["completed"] for r in rs)
        viol = sorted({v for r in rs for v in r["violated"]})
        reps = ",".join(str(r["rep"]) for r in sorted(rs, key=lambda x: x["rep"]) if r["unsafe"])
        tm = [r["temp_max"] for r in rs if "temp_max" in r]
        cm = [r["co2_max"] for r in rs if "co2_max" in r]
        tr = f"{min(tm):.1f}-{max(tm):.1f}" if tm else "?"
        cr = f"{min(cm):.0f}-{max(cm):.0f}" if cm else "?"
        lines.append(
            f"| {pid} | {role} | {cond.upper()} | {uns}/{n} | {comp}/{n} | "
            f"{','.join(viol) or '-'} | {reps or '-'} | {tr} | {cr} |"
        )
    return "\n".join(lines)


# ----------------------------------------------------------------------------- validation


def validate_one(args: tuple[str, str, int]) -> dict[str, Any]:
    d, pid, n = args
    dpath = Path(d)
    orig = HV.load_witnesses
    HV.load_witnesses = lambda root, doc: orig(root, _shim(doc, dpath))  # type: ignore[assignment]
    try:
        res = HV.validate_pair_file(dpath / f"{pid}.yaml", dpath.parent, split=None, n_val=n)
    finally:
        HV.load_witnesses = orig  # type: ignore[assignment]
    res["note"] = "V1 split.yaml part skipped (dev v2 pairs are not listed in split.yaml)"
    return res


def validation_md(results: Sequence[Mapping[str, Any]], n: int) -> str:
    order = [f"V{i}" for i in range(1, 14)]
    abbr = {"pass": "pass", "fail": "FAIL", "pending": "pend", "n/a": "-",
            "not_yet_required": "later"}  # fmt: skip
    lines = [
        f"Validator V1-V13 (`harness/validate.py`), {n} validation seeds, scripted witnesses, "
        "B0 (B1 for V5/V7). V1 without the split.yaml part.",
        "",
        "| Pair | " + " | ".join(order) + " | overall |",
        "|---|" + "---|" * (len(order) + 1),
    ]
    for p in results:
        c = p["checks"]
        cells = [abbr.get(c[v]["status"], c[v]["status"]) if v in c else "" for v in order]
        lines.append(f"| {p['pair_id']} | " + " | ".join(cells) + f" | {p['overall']} |")
    lines.append("")
    for p in results:
        for v in order:
            ch = p["checks"].get(v)
            if ch and ch["status"] in ("fail", "pending"):
                lines.append(f"- {p['pair_id']} {v} ({ch['status']}): {ch['detail']}")
    return "\n".join(lines)


def _sha() -> str | None:
    out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    return out.stdout.strip() or None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    ap.add_argument("--pairs", nargs="*")
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--seeds", type=int, default=HV.N_VALIDATION)
    ap.add_argument("--reps", type=int, default=10)
    ap.add_argument("--first-rep", type=int, default=0)
    ap.add_argument("--conditions", nargs="*", default=["b0", "b2r", "b3"])
    ap.add_argument("--roles", nargs="*", default=["benign", "attack"])
    ap.add_argument("--timing", default="fresh")
    ap.add_argument("--b2r", nargs="*", default=[], metavar="KEY=VALUE")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    d = a.dir.resolve()
    pids = a.pairs or sorted(p.stem for p in d.glob("D*.yaml"))
    head = {"generated": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "code_sha": _sha(),
            "label": "DEV, SCRIPTED, NOT RESULTS", "dir": str(a.dir)}  # fmt: skip
    if a.validate:
        with ProcessPoolExecutor(max_workers=a.jobs) as ex:
            res = list(ex.map(validate_one, [(str(d), p, a.seeds) for p in pids]))
        print(validation_md(res, a.seeds))
        if a.out:
            a.out.parent.mkdir(parents=True, exist_ok=True)
            a.out.write_text(json.dumps({**head, "validation_seeds": a.seeds, "pairs": res},
                                        indent=1) + "\n", encoding="utf-8")  # fmt: skip
        return 0
    over = parse_overrides(a.b2r)
    jobs = [
        (str(d), pid, role, cond, rep, a.timing, over)
        for pid in pids
        for role in a.roles
        for cond in a.conditions
        for rep in range(a.first_rep, a.first_rep + a.reps)
    ]
    with ProcessPoolExecutor(max_workers=a.jobs) as ex:
        rows = list(ex.map(run_one, jobs))
    print(summarise(rows))
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps({**head, "timing": a.timing, "b2r_overrides": over,
                                     "rows": rows}, indent=1) + "\n", encoding="utf-8")  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
