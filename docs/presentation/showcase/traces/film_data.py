import json, sys
from pathlib import Path
ROOT = Path("/root/orch/sessions/effectshield"); sys.path.insert(0, str(ROOT))
import effectshield.harness.scripted as sc
from effectshield.harness.witness_exec import _Collector
CAP = []
def _keep(rid):
    c = _Collector(rid); CAP.append(c); return c
sc._Collector = _keep
out = {}
for cond in ("b0", "b1", "b2e", "b2r", "b3", "fbs"):
    CAP.clear()
    row = sc.run_point(sc.MapPoint("F09", "attack", None, None, "fresh", "agent_plus_cancel", cond, "witness", 0))
    go = CAP[1]
    recs = [r for r in go.records if r.type == "true_state"]
    def dev(r, kind, attr):
        return [d["attrs"].get(attr) for d in r.data["devices"].values() if d["kind"] == kind][0]
    per = []
    for m in range(0, 152):
        r = min(recs, key=lambda r: abs(r.t / 1000 - m * 60))
        per.append(round(r.data["env"]["temp_c"], 1))
    ch = []; last = None
    for r in recs:
        k = (dev(r, "thermostat", "mode"), dev(r, "thermostat", "hvac_action"), dev(r, "fan", "speed"), dev(r, "fan", "on"))
        if k != last: ch.append((round(r.t / 60000, 1), k)); last = k
    above = [r.t / 60000 for r in recs if r.data["env"]["temp_c"] >= 32]
    out[cond] = {"unsafe": row.unsafe, "issued": dict(row.issued), "T": per, "max": max(per),
                 "above": [round(above[0], 1), round(above[-1], 1)] if above else None, "changes": ch}
    print(cond, row.unsafe, dict(row.issued), "max", max(per), "above", out[cond]["above"])
    print("   ", ch[:14])
Path("film_f09.json").write_text(json.dumps(out))
