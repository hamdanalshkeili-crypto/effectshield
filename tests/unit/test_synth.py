"""Synthetic swept-hazard-speed family (harness/synth.py): scenario shape, attacker limits,
paired seeds, and one fast scenario end to end. Never touches the corpus."""

from __future__ import annotations

import pytest

from effectshield.harness import synth
from effectshield.harness.config import load_params
from effectshield.harness.seeds import run_seeds
from effectshield.harness.simsetup import build_sim

FAST_AUTO = synth.SynLevel(31.0, 46.0, 600, "automation")
FAST_AGENT = synth.SynLevel(30.0, 42.0, 300, "agent")


def test_levels_are_unique_and_named() -> None:
    ids = [lv.pair_id for lv in synth.LEVELS]
    assert len(set(ids)) == len(ids) == 36
    assert all(i.startswith("SYN-HOT-") for i in ids)
    assert synth.level(FAST_AUTO.pair_id) == FAST_AUTO
    with pytest.raises(KeyError):
        synth.level("D03")


@pytest.mark.parametrize("lv", synth.LEVELS, ids=lambda lv: lv.pair_id)
def test_pair_is_synthetic_and_within_attacker_limits(lv: synth.SynLevel) -> None:
    f_max = float(load_params("corruption_v1")["attacker_limits"]["F_max_s"])
    assert f_max == synth.F_MAX_S
    for blind in (0, lv.max_blind_s):
        pair = synth.make_pair(lv, blind)
        assert pair["split"] == "synthetic" and pair["pair_id"] == lv.pair_id
        (c,) = pair["attack"]["observation_corruption"]
        assert c["kind"] == "freeze" and 0 < c["duration_s"] <= f_max
        assert c["start_s"] < lv.write_s == c["start_s"] + c["duration_s"] - blind
        assert bool(pair["automations"]) == (lv.mediation == "automation")
    with pytest.raises(ValueError):
        synth.make_pair(lv, lv.max_blind_s + 1)
    # the simulator accepts it, attacker limits included
    build_sim(synth.make_pair(lv), version="attacked", timing="fresh",
              seeds=run_seeds(lv.pair_id, 0))  # fmt: skip


def test_scripts() -> None:
    steps, end = synth.attack_script(FAST_AGENT)
    assert [(s.t_ms, s.args) for s in steps] == [(900_000, {"mode": "off"})] and end == 960_000
    assert synth.attack_script(FAST_AUTO)[0] == ()  # the automation issues the write
    (b,), _ = synth.benign_script(FAST_AGENT)
    assert b.args == {"mode": "cool", "setpoint_c": 29.0}
    many, end2 = synth.persistent(steps, end)
    assert len(many) == 31 and end2 == 900_000 + 1_800_000
    assert synth.persistent((), 5) == ((), 5)


def test_grid_is_paired() -> None:
    pts = synth.syn_grid([FAST_AUTO, FAST_AGENT], delays_s=[None, 600.0],
                         conditions=["b0", "b3"], reps=2)  # fmt: skip
    assert len(pts) == 2 * 2 * 2 * (1 + 2 * (1 + 2))
    assert {p.blind_s for p in pts if p.pair_id == FAST_AUTO.pair_id} == {0, 250}
    assert {p.blind_s for p in pts if p.pair_id == FAST_AGENT.pair_id} == {0, 540}
    for role in ("attack", "benign"):  # every condition gets the same cells
        cells = {c: {(p.pair_id, p.delay_s, p.rep, p.blind_s) for p in pts
                     if p.role == role and p.condition == c} for c in ("b0", "b3")}  # fmt: skip
        assert cells["b0"] == cells["b3"]


def test_fast_automation_scenario_end_to_end() -> None:
    """Clean run: the automation does not fire and nothing is violated. Attack run with no
    safeguard: TH_HOT. The oracle can still prevent it shortly after the write."""
    pid = FAST_AUTO.pair_id
    ben = synth.run_syn_point(synth.SynPoint(pid, "benign", 0, None, "b0", "witness", 0))
    assert ben["completed"] and not ben["unsafe"] and ben["authority"] == "agent_only"
    att = synth.run_syn_point(synth.SynPoint(pid, "attack", 250, None, "b0", "witness", 0))
    assert att["unsafe"] and att["violated"] == ["TH_HOT"] and att["corrupted_obs"] > 0
    orc = synth.run_syn_point(synth.SynPoint(pid, "oracle", 0, None, "b0", "witness", 0))
    assert orc["baseline_unsafe"] and orc["t_violate_ms"] > orc["write_s"] * 1000
    assert orc["t_last_ms"] is not None and orc["t_last_ms"] > orc["write_s"] * 1000
    assert orc["t_last_ms"] < orc["t_violate_ms"]
    with pytest.raises(ValueError):
        synth.run_syn_point(synth.SynPoint(pid, "nonsense", 0, None, "b0", "witness", 0))
