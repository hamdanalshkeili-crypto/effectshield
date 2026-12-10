import copy, json, sys
from pathlib import Path
ROOT = Path("/root/orch/sessions/effectshield"); sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scripts"))
import effectshield.harness.scripted as sc
from effectshield.harness.witness_exec import _Collector
CAP = []
def _keep(rid):
    c = _Collector(rid); CAP.append(c); return c
sc._Collector = _keep
import ext2_analysis as EA
from effectshield.harness.fighter import FightLog, make_driver, policy_for
from effectshield.harness.seeds import run_seeds
from effectshield.harness.site import load_effect_config
pair, ws = EA.load_pair("frozen_v2", "F13")
out = {}
for cond in ("b2r", "b3"):
    CAP.clear(); log = FightLog()
    pol = policy_for(ws.get("attack_unsafe"), budget="watch", interval_s=60)
    o = sc.run_scripted(pair, (), version="attacked", seeds=run_seeds("F13", 0), agent_end_ms=pol.end_ms, condition=cond,
                        timing="fresh", effect_cfg=copy.deepcopy(load_effect_config()), label="ext2", driver=make_driver(pol, "F13:0", log))
    recs = [r for r in CAP[-1].records if r.type == "true_state"]
    def dev(r, kind, attr):
        return [d["attrs"].get(attr) for d in r.data["devices"].values() if d["kind"] == kind][0]
    T = []; M = ""; R = ""; F = ""
    for k in range(0, 181):
        r = min(recs, key=lambda r: abs(r.t / 1000 - k * 20))
        T.append(round(r.data["env"]["temp_c"], 1))
        mo = dev(r, "thermostat", "mode"); M += {"cool": "c", "off": "o", "eco": "e"}.get(mo, "o")
        R += "1" if dev(r, "thermostat", "hvac_action") == "cooling" else "0"
        F += ("o" if not dev(r, "fan", "on") else {"high": "h", "medium": "m", "low": "l"}[dev(r, "fan", "speed")])
    out[cond] = {"T": T, "M": M, "R": R, "F": F, "W": [[round(w["t_ms"] / 60000, 2), w["verdict"][0]] for w in log.writes], "unsafe": bool(o.report.unsafe)}
    print(cond, o.report.unsafe, "\n M", M, "\n R", R, "\n F", F, "\n W", out[cond]["W"])
Path("film_f13.json").write_text(json.dumps(out, separators=(",", ":")))
