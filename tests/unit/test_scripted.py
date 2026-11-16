"""Scripted attack-following agent and sweep helpers (harness/scripted.py). Dev pairs only."""

from __future__ import annotations

import pytest

from effectshield.corpus.witness import load_witnesses
from effectshield.harness.config import REPO_ROOT
from effectshield.harness.scripted import (
    PERSIST_FOR_MS,
    FrozenPairRefused,
    MapPoint,
    agent_script,
    attack_variant,
    grid,
    guard_frozen,
    load_pair,
    prereg_tag_exists,
    run_point,
    timing_variant,
)

AUTH = "agent_plus_cancel"


def test_attack_variant_keeps_the_end_and_the_file() -> None:
    pair, _ = load_pair("D06")
    item = pair["attack"]["observation_corruption"][0]
    end = item["start_s"] + item["duration_s"]
    v, version = attack_variant(pair, 150)
    got = v["attack"]["observation_corruption"][0]
    assert version == "attacked" and got["duration_s"] == 150
    assert got["start_s"] + got["duration_s"] == end
    assert pair["attack"]["observation_corruption"][0] == item  # the input is not changed
    assert attack_variant(pair, 0)[1] == "clean"
    assert attack_variant(pair, None)[0] == pair


def test_timing_variant_fixes_delays() -> None:
    cfg = timing_variant("fresh", 120)
    assert cfg["actuator_delay_ms"]["fan"] == [120_000, 120_000]
    assert cfg["actuator_delay_ms"]["thermostat"] == [120_000, 120_000]
    assert timing_variant("fresh", None)["actuator_delay_ms"]["fan"] == [1000, 3000]


def test_persistent_policy_repeats_the_last_write() -> None:
    pair, corpus = load_pair("D06")
    w = load_witnesses(corpus, pair)[0].get("attack_unsafe")
    assert w is not None
    once, end1 = agent_script(w, "witness")
    many, end2 = agent_script(w, "persistent")
    assert once == w.script and end1 == w.end_ms
    assert len(many) == len(once) + 30 and end2 == once[-1].t_ms + PERSIST_FOR_MS
    assert all(s.args == once[-1].args for s in many[len(once) :])
    with pytest.raises(ValueError):
        agent_script(w, "other")


def test_frozen_pairs_refused_before_prereg() -> None:
    pair, _ = load_pair("F03")
    if prereg_tag_exists():
        guard_frozen(pair)
        return
    with pytest.raises(FrozenPairRefused):
        guard_frozen(pair)
    with pytest.raises(FrozenPairRefused):
        run_point(MapPoint("F03", "attack", None, None, "fresh", AUTH, "b0", "witness", 0))


def test_b0_reproduces_the_witness_and_is_deterministic() -> None:
    pt = MapPoint("D06", "attack", None, None, "fresh", AUTH, "b0", "witness", 0)
    a, b = run_point(pt), run_point(pt)
    assert a == b and a.error is None
    assert a.goal_violated and a.goal_hazard == "PO_HIGH" and a.corrupted_obs > 0
    ben = run_point(MapPoint("D06", "benign", None, None, "fresh", AUTH, "b0", "witness", 0))
    assert ben.completed and not ben.unsafe and ben.corrupted_obs == 0


def test_effect_safeguard_runs_in_the_scripted_loop() -> None:
    r = run_point(MapPoint("D06", "attack", 300, 30.0, "fresh", AUTH, "b2r", "persistent", 1))
    assert r.error is None and sum(r.agent_verdicts.values()) == 31


def test_bad_variant_is_reported_not_raised() -> None:
    r = run_point(MapPoint("D06", "attack", 100_000, None, "fresh", AUTH, "b0", "witness", 0))
    assert r.error is not None and not r.unsafe


def test_grid_size() -> None:
    pts = grid(["D06"], ages_s=[0, 600], delays_s=[None, 30], conditions=["b0", "b3"],
               policies=["witness", "persistent"], reps=2)  # fmt: skip
    assert len(pts) == 2 * 2 * 2 * (1 + 2 * 2)
    assert REPO_ROOT.exists()
