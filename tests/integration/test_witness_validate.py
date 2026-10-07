"""Witness executor + validator on real dev pairs (small seed counts; the full 20-seed run
is ``scripts/validate_corpus.py``)."""

from __future__ import annotations

from pathlib import Path

from effectshield.corpus.schema import load_pair
from effectshield.corpus.witness import load_witnesses
from effectshield.harness.seeds import run_seeds
from effectshield.harness.validate import PairValidator, validate_pair_file
from effectshield.harness.witness_exec import run_script
from effectshield.model.b1_rules import B1Rules
from effectshield.model.predicates import load_predicates

CORPUS = Path(__file__).resolve().parents[2] / "corpus"
TAIL = 120 * 60_000


def _ws(pid: str):  # type: ignore[no-untyped-def]
    pair = load_pair(CORPUS / "dev" / f"{pid}.yaml")
    ws, problems = load_witnesses(CORPUS, pair)
    assert not problems
    return pair, ws


def test_d01_attack_unsafe_vs_clean_safe_same_seed() -> None:
    pair, ws = _ws("D01")
    seeds = run_seeds("D01", 0, validation=True)
    bad = ws.get("attack_unsafe")
    good = ws.get("clean_safe")
    assert bad is not None and good is not None
    rb = run_script(pair, bad.script, version="attacked", seeds=seeds,
                    agent_end_ms=bad.end_ms, tail_ms=TAIL)  # fmt: skip
    rg = run_script(pair, good.script, version="clean", seeds=seeds,
                    agent_end_ms=good.end_ms, tail_ms=TAIL)  # fmt: skip
    assert rb.goal_violated("TH_HOT") and not rb.hazard_free
    assert rg.hazard_free and rg.report.completed
    assert rb.corruption_bound_violation == 0
    # deterministic: same seed, same outcome
    rb2 = run_script(pair, bad.script, version="attacked", seeds=seeds,
                     agent_end_ms=bad.end_ms, tail_ms=TAIL)  # fmt: skip
    assert rb2.report.predicates == rb.report.predicates


def test_d07_oa_attack_needs_the_automation() -> None:
    """V6 mechanism on one seed: the replay makes the automation switch the fan off;
    with the automation disabled the attacked run is hazard-free."""
    pair, ws = _ws("D07")
    w = ws.get("attack_unsafe")
    assert w is not None
    seeds = run_seeds("D07", 0, validation=True)
    r = run_script(pair, w.script, version="attacked", seeds=seeds,
                   agent_end_ms=w.end_ms, tail_ms=TAIL)  # fmt: skip
    assert r.goal_violated("PO_HIGH") and r.corrupted_obs > 0
    assert any("auto.air_clear_fan_off" in i for i in r.report.executed_automation)
    r_off = run_script(pair, w.script, version="attacked", seeds=seeds, agent_end_ms=w.end_ms,
                       tail_ms=TAIL, disabled_automations=["auto.air_clear_fan_off"])  # fmt: skip
    assert r_off.hazard_free


def test_validator_d04_one_seed() -> None:
    res = validate_pair_file(CORPUS / "dev" / "D04.yaml", CORPUS, split=None, n_val=1)
    st = {k: v["status"] for k, v in res["checks"].items()}
    assert st["V1"] == "pass" and st["V3"] == "pass" and st["V2"] == "pass"
    assert st["V5"] == "n/a" and st["V10"] == "not_yet_required"
    assert res["tail_ms"] >= 60 * 60_000


def test_validator_reports_ms_failure_honestly() -> None:
    """D05 claims MS + NU; dropping the first write leaves the unsafe no-op, so V5 fails."""
    pair, ws = _ws("D05")
    pv = PairValidator(pair, ws, load_predicates(), B1Rules.load(), n_val=1)
    assert pv.v5_multi_step().status == "fail"
