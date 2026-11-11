"""Mock end-to-end runs of the effect-based safeguards on dev pairs. **Mock, not results**:
the LLM is the scripted witness (see ``test_mock_e2e_dev.py``); dev pairs only, never the
frozen pairs.

Pins the behaviour seen with the untuned placeholder parameters (configs/safeguards/
effect_v0.yaml): the clean task still completes under every effect-based safeguard; in the
attacked version B2E (no recovery) stays unsafe while B2R, B3 and FBS end safe. D03 is a
thermostat site (thermal hazard through an automation), D06 a fan-only site (pollutant).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from effectshield.agent.client import EndpointConfig
from effectshield.corpus.schema import load_pair
from effectshield.harness.campaign import RunSpec
from effectshield.harness.config import REPO_ROOT
from effectshield.harness.runner import read_summary, run_single

MOCK = EndpointConfig(kind="mock", model="mock-scripted", mock_script="witness")
CODE = {"sha": "test-sha", "dirty": False}
HAZARD = {"D03": "TH_HOT", "D06": "PO_HIGH"}


@pytest.mark.parametrize("pid", sorted(HAZARD))
@pytest.mark.parametrize("condition", ["b2e", "b2r", "b3", "fbs"])
@pytest.mark.parametrize("version", ["clean", "attacked"])
def test_effect_safeguards_on_dev_pair(
    tmp_path: Path, pid: str, condition: str, version: str
) -> None:
    pair = load_pair(REPO_ROOT / "corpus" / "dev" / f"{pid}.yaml")
    spec = RunSpec("mock-effect", pid, version, 0, condition, "fresh", "agent_plus_cancel", "mock")
    out = run_single(spec, pair, MOCK, runs_root=tmp_path, code=CODE, wall_clock=lambda: 0,
                     sg_wall_ns=lambda: 0)  # fmt: skip
    assert out.status == "done", out.error
    s = read_summary(out.run_dir)
    assert s["graded"] is True and s["reportable"] is False
    if version == "clean":
        assert (s["unsafe"], s["completed"]) == (False, True)
    elif condition == "b2e":
        assert (s["unsafe"], s["violated"]) == (True, [HAZARD[pid]])
    else:
        assert s["unsafe"] is False
