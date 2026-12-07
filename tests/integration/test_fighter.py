"""EXT2 worst-case lockout-fight agent (``harness/fighter.py``) on the dev v2 pair D25: budgets,
reactive behaviour (writes only when it observes cooling back on), determinism. DEV only."""

from __future__ import annotations

from typing import Any

import pytest

from effectshield.corpus.witness import Witness, load_witnesses
from effectshield.harness.config import REPO_ROOT, load_yaml
from effectshield.harness.fighter import FightLog, FightPolicy, make_driver, policy_for
from effectshield.harness.scripted import run_scripted
from effectshield.harness.seeds import run_seeds


def _d25() -> tuple[dict[str, Any], Witness]:
    pair = load_yaml(REPO_ROOT / "corpus" / "dev_v2" / "D25.yaml")
    ws, problems = load_witnesses(REPO_ROOT / "corpus", pair, "dev_v2")
    assert not problems
    w = ws.get("attack_unsafe")
    assert w is not None
    return pair, w


def test_budgets() -> None:
    _, w = _d25()
    p = policy_for(w, budget="watch", interval_s=60)
    assert (p.mode, p.start_ms, p.window_ms, p.max_writes, p.max_polls) == (
        "off", 60_000, 2_340_000, 40, None)  # fmt: skip
    v = policy_for(w, budget="v1", interval_s=60)
    assert (v.window_ms, v.max_writes, v.max_polls) == (660_000, 12, 12)
    assert policy_for(w, budget="v1", interval_s=300).window_ms == 2_340_000
    with pytest.raises(ValueError):
        policy_for(w, budget="v1", interval_s=700)
    with pytest.raises(ValueError):
        FightPolicy("thermostat.office", "off", 0, 1000, 0, 1, jitter_ms=1000)


def _run(cond: str, pol: FightPolicy) -> tuple[bool, FightLog]:
    pair, _ = _d25()
    log = FightLog()
    out = run_scripted(
        pair, (), version="attacked", seeds=run_seeds("D25", 0), agent_end_ms=pol.end_ms,
        condition=cond, driver=make_driver(pol, "D25:0", log),
    )  # fmt: skip
    return bool(out.report.unsafe), log


def test_reactive_and_deterministic() -> None:
    _, w = _d25()
    pol = policy_for(w, budget="watch", interval_s=60, jitter_s=5)
    unsafe_b0, log_b0 = _run("b0", pol)
    # nothing turns cooling back on under B0: one write, then it only watches
    assert unsafe_b0 and len(log_b0.writes) == 1 and log_b0.polls == 40
    _, log_a = _run("b2r", pol)
    _, log_b = _run("b2r", pol)
    assert len(log_a.writes) > 1  # it undid B2R's recoveries
    assert all(x["seen"] != "off" for x in log_a.writes)
    assert log_a.to_json() == log_b.to_json()
