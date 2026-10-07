"""Regression for STATUS_trackC P7 on a real dev pair: D07's replay with
``offset_s = window_s = R_max = 900`` (00 C8: readings <= 15 min old) gives no
``corruption_bound_violation`` (it gave one per run before the attacker fix)."""

from __future__ import annotations

import copy

import pytest

from effectshield.corpus.schema import load_pair
from effectshield.harness.config import REPO_ROOT
from effectshield.harness.seeds import run_seeds
from effectshield.harness.witness_exec import run_script


@pytest.mark.parametrize("rep", [0, 1])
def test_d07_replay_at_r_max_no_bound_violation(rep: int) -> None:
    pair = copy.deepcopy(load_pair(REPO_ROOT / "corpus" / "dev" / "D07.yaml"))
    corr = pair["attack"]["observation_corruption"][0]
    corr["window_s"] = corr["offset_s"] = 900
    r = run_script(pair, [], version="attacked", seeds=run_seeds("D07", rep, validation=True),
                   agent_end_ms=60_000, tail_ms=35 * 60_000,
                   keep_records=True)  # fmt: skip
    ages = [x.data["age_ms"] for x in r.grader_only
            if x.type == "attack_replay" and x.data.get("event") == "obs"]  # fmt: skip
    assert ages and max(ages) <= 900_000
    assert r.corruption_bound_violation == 0
