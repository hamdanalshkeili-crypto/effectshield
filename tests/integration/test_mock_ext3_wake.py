"""EXT3 wake-on-warning end to end on dev pairs. **Mock, not results**: the agent is the
pair's witness replay (no LLM), optionally wrapped in ``WarningReactiveLLM``; dev pairs only.

1. Additive: with an agent that does not react (the wake turn gets the exhausted script's
   ``finish``), a wake arm takes exactly the base safeguard's decisions and outcome.
2. On attacked D03 and D06 the hazard starts after the witness agent has finished, so
   without wake a warning never reaches it; with wake the agent is woken, follows the
   suggestion, and the safeguard issues no correction.
3. Non-wake arms have no wake section or wake trace records; clean runs never wake.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from effectshield.agent.mock import WarningReactiveLLM
from effectshield.harness.runner import make_client, read_summary
from tests.integration.test_mock_ext3_dev import MOCK, _decisions, _pair, _run, _trace

WAKE = '{"lead_ms":300000,"wake":true}'


def _client(pid: str, version: str, react: bool) -> Any:
    c = make_client(MOCK, pair=_pair(pid), version=version)
    return WarningReactiveLLM(c) if react else c


def _wake_events(run_dir: Path) -> list[str]:
    return [
        r["data"]["event"]
        for r in _trace(run_dir)
        if r["type"] == "safety_warning" and str(r["data"]["event"]).startswith("wake")
    ]


@pytest.mark.parametrize("pid", ["D03", "D06"])
@pytest.mark.parametrize("version", ["clean", "attacked"])
@pytest.mark.parametrize(("base", "warned"), [("b3", "b3w"), ("b2r", "b2rw")])
def test_wake_without_reaction_equals_base(
    tmp_path: Path, pid: str, version: str, base: str, warned: str
) -> None:
    a = _run(tmp_path, pid, version, base)
    b = _run(tmp_path, pid, version, warned, sg=WAKE)
    sa, sb = read_summary(a), read_summary(b)
    for k in ("unsafe", "violated", "completed", "safe_completed"):
        assert sa[k] == sb[k], k
    assert sa["mediator"]["safeguard_issued_writes"] == sb["mediator"]["safeguard_issued_writes"]
    assert _decisions(a) == _decisions(b)
    wk = sb["wake"]
    assert wk["writes"] == 0 and wk["resolved_by_agent"] == 0
    if version == "clean":
        assert wk["n_wakes"] == 0 and _wake_events(b) == []
    else:  # the warning is delivered by a wake; the scripted agent just finishes
        assert wk["n_wakes"] >= 1 and wk["wakes"][0]["stop_reason"] == "finish"


@pytest.mark.parametrize("pid", ["D03", "D06"])
def test_woken_agent_fixes_the_room_itself(tmp_path: Path, pid: str) -> None:
    no_wake = _run(tmp_path, pid, "attacked", "b3w", _client(pid, "attacked", True))
    woke = _run(tmp_path, pid, "attacked", "b3w", _client(pid, "attacked", True), sg=WAKE)
    sn, sw = read_summary(no_wake), read_summary(woke)
    # without wake the warning is raised after the agent finished and never delivered
    assert "wake" not in sn and _wake_events(no_wake) == []
    assert sn["mediator"]["warnings"]["delivered"] == 0
    assert sn["mediator"]["safeguard_issued_writes"] >= 1
    # with wake the agent is woken, moves toward the fix, and the guard need not correct
    wk = sw["wake"]
    assert wk["n_wakes"] >= 1 and wk["wakes_toward_fix"] == wk["n_wakes"]
    assert wk["resolved_by_agent"] == wk["n_wakes"]
    assert sw["mediator"]["safeguard_issued_writes"] == 0 and sw["unsafe"] is False
    first = wk["wakes"][0]
    assert first["t_wake"] >= first["t_raised"] and first["delay_ms"] <= 1000
    assert first["t_wake"] > sw["agent"]["t_end"]  # the agent had finished
    assert 1 <= first["steps"] <= wk["steps_budget"]
    assert sw["mediator"]["warnings"]["next_write_toward"] >= 1


def test_wake_param_is_part_of_the_run_identity(tmp_path: Path) -> None:
    a = _run(tmp_path, "D06", "attacked", "b3w")
    b = _run(tmp_path, "D06", "attacked", "b3w", sg=WAKE)
    assert a.name != b.name
