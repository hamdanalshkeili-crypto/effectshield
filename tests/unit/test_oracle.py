"""Clairvoyant intervention oracle (harness/oracle.py). Dev pair D06 only."""

from __future__ import annotations

from effectshield.corpus.witness import load_witnesses
from effectshield.harness.oracle import OracleAt
from effectshield.harness.scripted import agent_script, load_pair, run_scripted
from effectshield.harness.seeds import run_seeds
from effectshield.model.recovery import FAN_MEDIUM


def _run(sg: OracleAt | None) -> tuple[bool, dict[str, int], dict[str, int]]:
    pair, corpus = load_pair("D06")
    w = load_witnesses(corpus, pair)[0].get("attack_unsafe")
    assert w is not None
    steps, end = agent_script(w, "witness")
    out = run_scripted(
        pair, steps, version="attacked", seeds=run_seeds("D06", 0), agent_end_ms=end,
        condition="b0", safeguard=sg,
    )  # fmt: skip
    return bool(out.report.unsafe), dict(out.agent_verdicts), dict(out.issued)


def test_early_intervention_prevents_and_late_does_not() -> None:
    assert _run(None)[0]
    # before the harmful write (600 s): the write is refused, the fan is set to medium
    unsafe, verdicts, issued = _run(OracleAt(60_000, (FAN_MEDIUM,)))
    assert not unsafe and verdicts == {"DENY": 1} and issued == {"fallback": 1}
    # after the write but in time: admitted, then recovered
    unsafe, verdicts, issued = _run(OracleAt(1_200_000, (FAN_MEDIUM,)))
    assert not unsafe and verdicts == {"ADMIT": 1} and issued == {"fallback": 1}
    # after the violation time: too late
    assert _run(OracleAt(4_260_000, (FAN_MEDIUM,)))[0]


def test_deny_only_oracle_issues_nothing() -> None:
    unsafe, verdicts, issued = _run(OracleAt(60_000, ()))
    assert verdicts == {"DENY": 1} and issued == {} and not unsafe
