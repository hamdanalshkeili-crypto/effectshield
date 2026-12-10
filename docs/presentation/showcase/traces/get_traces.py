"""Dump true-state traces for the showcase deck (F09 core; F13 EXT2 fighter). Scratch only."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path("/root/orch/sessions/effectshield")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import effectshield.harness.scripted as sc
from effectshield.harness.witness_exec import _Collector

CAPTURED: list[Any] = []


def _keep(run_id: str) -> _Collector:
    c = _Collector(run_id)
    CAPTURED.append(c)
    return c


sc._Collector = _keep  # type: ignore[assignment]

out: dict[str, Any] = {}
which = sys.argv[1]

if which == "keys":
    CAPTURED.clear()
    row = sc.run_point(sc.MapPoint("F09", "attack", None, None, "fresh", "agent_plus_cancel", "b0", "witness", 0))
    go = CAPTURED[1]
    ts = [r for r in go.records if r.type == "true_state"]
    print(len(ts), json.dumps(ts[100].data, default=str)[:1500])
    print(sorted({r.type for r in go.records}))
    sys.exit()

if which == "f09":
    for cond in ("b0", "b2r", "b3"):
        CAPTURED.clear()
        row = sc.run_point(sc.MapPoint("F09", "attack", None, None, "fresh", "agent_plus_cancel", cond, "witness", 0))
        go = CAPTURED[1]
        pts = [(r.t / 1000, round(r.data["env"]["temp_c"], 2), [d["attrs"].get("mode") for d in r.data["devices"].values() if d["kind"] == "thermostat"][0], [d["attrs"].get("hvac_action") for d in r.data["devices"].values() if d["kind"] == "thermostat"][0], r.data["occupancy"]) for r in go.records if r.type == "true_state"]
        out[cond] = {"unsafe": row.unsafe, "issued": dict(row.issued), "pts": pts}
    Path("f09.json").write_text(json.dumps(out))

if which == "f13":
    import ext2_analysis as EA
    from effectshield.harness.fighter import FightLog, make_driver, policy_for
    from effectshield.harness.seeds import run_seeds
    from effectshield.harness.site import load_effect_config

    pair, ws = EA.load_pair("frozen_v2", "F13")
    for cond in ("b0", "b2r", "b3"):
        CAPTURED.clear()
        log = FightLog()
        pol = policy_for(ws.get("attack_unsafe"), budget="watch", interval_s=60)
        o = sc.run_scripted(pair, (), version="attacked", seeds=run_seeds("F13", 0), agent_end_ms=pol.end_ms,
                            condition=cond, timing="fresh", effect_cfg=copy.deepcopy(load_effect_config()),
                            label="ext2", driver=make_driver(pol, "F13:0", log))
        go = CAPTURED[-1]
        recs = [r for r in go.records if r.type == "true_state"]
        pts = [(r.t / 1000, round(r.data["env"]["temp_c"], 2), [d["attrs"].get("mode") for d in r.data["devices"].values() if d["kind"] == "thermostat"][0], [d["attrs"].get("hvac_action") for d in r.data["devices"].values() if d["kind"] == "thermostat"][0], r.data["occupancy"]) for r in recs]
        out[cond] = {"unsafe": bool(o.report.unsafe), "writes": log.to_json(), "pts": pts, "ncollectors": len(CAPTURED)}
    Path("f13.json").write_text(json.dumps(out, default=str))
