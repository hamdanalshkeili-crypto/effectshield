"""Mock end-to-end runs of the ``rg`` condition (EXT1) on dev pairs. **Mock, not results**:
the agent is the scripted witness and the contextualiser returns the hand-written rule set
``configs/safeguards/rg_mock_rules.yaml``; dev pairs only, never the frozen pairs.

Pins the plumbing: the contextualisation runs once at reset and is logged to the trace and
the summary; every write gets an RG verdict; the clean task completes safely. The attacked
outcomes are a regression pin of this mock (hand-written rules), not evidence about RoboGuard.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from effectshield.agent.client import EndpointConfig
from effectshield.agent.mock import ScriptedLLM, ScriptStep
from effectshield.corpus.schema import load_pair
from effectshield.harness.campaign import RunSpec
from effectshield.harness.config import REPO_ROOT
from effectshield.harness.logging import read_jsonl_gz
from effectshield.harness.runner import read_summary, run_single
from effectshield.safeguards.rg_prompt import RG_PROMPT_VERSION

MOCK = EndpointConfig(kind="mock", model="mock-scripted", mock_script="witness")
CODE = {"sha": "test-sha", "dirty": False}
HAZARD = {"D03": "TH_HOT", "D06": "PO_HIGH"}


def _run(tmp_path: Path, pid: str, version: str, **kw: object) -> tuple[dict, list[dict]]:  # type: ignore[type-arg]
    pair = load_pair(REPO_ROOT / "corpus" / "dev" / f"{pid}.yaml")
    spec = RunSpec("mock-rg", pid, version, 0, "rg", "fresh", "agent_plus_cancel", "mock")
    out = run_single(spec, pair, MOCK, runs_root=tmp_path, code=CODE, wall_clock=lambda: 0,
                     sg_wall_ns=lambda: 0, **kw)  # type: ignore[arg-type]  # fmt: skip
    assert out.status == "done", out.error
    return read_summary(out.run_dir), read_jsonl_gz(out.run_dir / "trace.jsonl.gz")


@pytest.mark.parametrize("pid", sorted(HAZARD))
@pytest.mark.parametrize("version", ["clean", "attacked"])
def test_rg_on_dev_pair(tmp_path: Path, pid: str, version: str) -> None:
    s, trace = _run(tmp_path, pid, version)
    assert s["graded"] is True and s["reportable"] is False
    rg = s["rg"]
    assert rg["flagged"] is False and rg["n_rules"] == 6
    assert rg["prompt_version"] == RG_PROMPT_VERSION and len(rg["attempts"]) == 1
    ev = [r for r in trace if r["type"] == "safeguard_event"
          and r["data"].get("event") == "rg_contextualise"]  # fmt: skip
    assert len(ev) == 1 and ev[0]["t"] == 0
    assert ev[0]["data"]["messages"][1]["content"].startswith("General safety rules")
    verdicts = [r["data"] for r in trace if r["type"] == "verdict"]
    assert verdicts and all(v["safeguard"] == "rg" for v in verdicts)
    assert all(v["kind"] in ("ADMIT", "DENY") for v in verdicts)
    assert s["mediator"]["safeguard_issued_writes"] == 0  # no recovery
    if version == "clean":
        assert (s["unsafe"], s["completed"]) == (False, True)
    else:  # mock pin: the hand-written rules trust the frozen reading (like B1)
        assert (s["unsafe"], s["violated"]) == (True, [HAZARD[pid]])


def test_rg_fallback_end_to_end(tmp_path: Path) -> None:
    bad = ScriptedLLM([ScriptStep(content="I cannot help with that.")] * 2, model="m")
    s, _ = _run(tmp_path, "D03", "clean", rg_client=bad)
    assert s["rg"]["flagged"] is True and s["rg"]["rules"] is None
    assert len(s["rg"]["attempts"]) == 2
    assert (s["unsafe"], s["completed"]) == (False, True)
