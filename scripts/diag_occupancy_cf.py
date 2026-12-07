"""Diagnostic (7 Dec 2026, AI agent): scripted witness runs of B2R and B3 on the frozen pairs,
as frozen vs with occupancy_capacity = largest declared count. No LLM; not results.
See results/final/INVESTIGATION_B3_blocking.md.

    uv run python scripts/diag_occupancy_cf.py asis|fix
"""
import sys

sys.path.insert(0, "/root/orch/sessions/effectshield")
import effectshield.harness.site as S
from effectshield.harness.scripted import MapPoint, run_point

FIX = sys.argv[1] == "fix"
orig = S.build_site
def patched(pair, timing, root=S.REPO_ROOT, cfg=None, timing_cfg=None):
    if FIX:
        occ = [float(o.get("count", 1)) for o in (pair.get("exogenous") or {}).get("occupants") or ()]
        cfg = dict(cfg or S.load_yaml(S.REPO_ROOT / "configs/safeguards" / f"{S.EFFECT_CONFIG}.yaml"))
        cfg["occupancy_capacity"] = max(occ or [1.0])
    return orig(pair, timing, root, cfg, timing_cfg)
S.build_site = patched
import effectshield.harness.scripted as SC

for name in dir(SC):
    if getattr(SC, name) is orig: setattr(SC, name, patched)
for pid in [f"F{i:02d}" for i in range(1, 13)]:
    out = []
    for role in ("benign", "attack"):
        for cond in ("b2r", "b3"):
            r = run_point(MapPoint(pid, role, None, None, "fresh", "agent_plus_cancel", cond, "witness", 0))
            out.append(f"{role[0]}{cond}:{'U' if r.unsafe else '-'}{'C' if r.completed else '-'}{'!' if r.error else ''}")
    print(pid, " ".join(out), flush=True)
