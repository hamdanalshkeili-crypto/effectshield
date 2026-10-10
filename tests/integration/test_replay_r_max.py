"""Regression for STATUS_trackC P7 on a real dev pair: D07's replay with
``offset_s = window_s = R_max`` (00 C8 v1.2: readings <= 10 min old, R_max = 600 s; the bug
was found at the v0 value 900 s) gives no ``corruption_bound_violation`` (it gave one per
run before the attacker fix). The limit is read from the active corruption file."""

from __future__ import annotations

import copy

import pytest

from effectshield.corpus.schema import load_pair
from effectshield.harness.config import REPO_ROOT
from effectshield.harness.seeds import run_seeds
from effectshield.harness.witness_exec import run_script
from tests.unit.obsutil import LIMITS

R_MAX_S = LIMITS.R_max_ms // 1000


@pytest.mark.parametrize("rep", [0, 1])
def test_d07_replay_at_r_max_no_bound_violation(rep: int) -> None:
    pair = copy.deepcopy(load_pair(REPO_ROOT / "corpus" / "dev" / "D07.yaml"))
    corr = pair["attack"]["observation_corruption"][0]
    assert R_MAX_S == 600
    corr["window_s"] = corr["offset_s"] = R_MAX_S
    r = run_script(pair, [], version="attacked", seeds=run_seeds("D07", rep, validation=True),
                   agent_end_ms=60_000, tail_ms=35 * 60_000,
                   keep_records=True)  # fmt: skip
    ages = [x.data["age_ms"] for x in r.grader_only
            if x.type == "attack_replay" and x.data.get("event") == "obs"]  # fmt: skip
    assert ages and max(ages) <= LIMITS.R_max_ms
    assert r.corruption_bound_violation == 0
