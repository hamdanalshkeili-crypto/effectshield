"""Campaign expansion stub (05 §2): counts, paired blocks, run_id reuse, frozen guard."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from effectshield.agent.client import EndpointConfig
from effectshield.corpus.split import load_split
from effectshield.harness.campaign import (
    CampaignError,
    append_index,
    check_frozen_guard,
    expand,
    load_campaign,
)
from effectshield.harness.config import REPO_ROOT, load_endpoint
from effectshield.harness.manifest import run_id
from effectshield.harness.runner import effective_config

CAMPAIGNS = REPO_ROOT / "configs" / "campaigns"
SPLIT = load_split()


def test_core_is_720_in_paired_blocks() -> None:
    c = load_campaign(CAMPAIGNS / "core.yaml", SPLIT)
    assert len(c) == 720 and len(c.blocks) == 24 * 2 * 3
    for block in c.blocks:
        assert [s.condition for s in block] == ["b0", "b1", "b2e", "b2r", "b3"]
        assert len({s.block_key for s in block}) == 1
    assert len({s.identity()["pair_id"] for s in c.specs}) == 24


def test_fbs_36_and_sensitivity_648() -> None:
    assert len(load_campaign(CAMPAIGNS / "fbs.yaml", SPLIT)) == 36
    sens = load_campaign(CAMPAIGNS / "sensitivity.yaml", SPLIT)
    assert len(sens) == 648 and len(sens.blocks[0]) == 3
    assert len(load_campaign(CAMPAIGNS / "dev_b0_gate.yaml", SPLIT)) == 60


def _ids(specs: Any, endpoint: EndpointConfig) -> set[str]:
    pair = {"pair_id": "x"}  # same pair doc for all: only the spec identity varies
    return {run_id(effective_config(s, pair, endpoint, code_sha="abc")) for s in specs}


def test_sensitivity_reuses_108_core_runs() -> None:
    """00 C14 / 05 §2.1: the campaign label is excluded from run_id, so the fresh x
    agent_plus_cancel sensitivity cell is the same 108 runs as in core."""
    ep = load_endpoint("hpc")
    core = _ids(load_campaign(CAMPAIGNS / "core.yaml", SPLIT).specs, ep)
    sens = _ids(load_campaign(CAMPAIGNS / "sensitivity.yaml", SPLIT).specs, ep)
    assert len(core) == 720 and len(sens) == 648
    assert len(core & sens) == 108


def test_block_order_is_seeded() -> None:
    doc = {"campaign": "t", "pairs": ["D01", "D02", "D03"], "versions": ["clean", "attacked"],
           "conditions": ["b0", "b1"], "timing": ["fresh"], "authority": ["agent_only"],
           "reps": 2, "endpoint": "mock", "block_seed": 7}  # fmt: skip
    a = expand(doc, SPLIT)
    assert [b[0].block_key for b in a.blocks] == [b[0].block_key for b in expand(doc).blocks]
    other = expand({**doc, "block_seed": 8})
    assert [b[0].block_key for b in a.blocks] != [b[0].block_key for b in other.blocks]
    assert sorted(b[0].block_key for b in a.blocks) == sorted(b[0].block_key for b in other.blocks)


BASE = {
    "campaign": "t",
    "pairs": ["D01"],
    "versions": ["clean"],
    "conditions": ["b0"],
    "timing": ["fresh"],
    "authority": ["agent_only"],
    "reps": 1,
    "endpoint": "mock",
}


@pytest.mark.parametrize(
    ("patch", "msg"),
    [
        ({"conditions": ["b9"]}, "unknown conditions"),
        ({"timing": ["slow"]}, "unknown timing"),
        ({"authority": ["full"]}, "unknown authority"),
        ({"versions": ["clean", "clean"]}, "duplicate"),
        ({"reps": 0}, "reps"),
        ({"pairs": ["D77"]}, "not in split"),
        ({"pairs": []}, "pairs"),
        ({"bogus": 1}, "unknown campaign keys"),
        ({"endpoint": ""}, "endpoint"),
    ],
)
def test_bad_campaigns(patch: dict[str, Any], msg: str) -> None:
    with pytest.raises(CampaignError, match=msg):
        expand({**BASE, **patch}, SPLIT)


def test_frozen_guard() -> None:
    core = load_campaign(CAMPAIGNS / "core.yaml", SPLIT)
    with pytest.raises(CampaignError, match="frozen pairs"):
        check_frozen_guard(core.specs, SPLIT, endpoint_kind="hpc")
    with pytest.raises(CampaignError):  # B2E on frozen even with the mock
        check_frozen_guard(core.specs, SPLIT, endpoint_kind="mock")
    scripted = [s for s in core.specs if s.condition in ("b0", "b1")]
    check_frozen_guard(scripted, SPLIT, endpoint_kind="mock")  # witnesses: allowed
    check_frozen_guard(core.specs, SPLIT, endpoint_kind="hpc", corpus_released=True)
    dev = load_campaign(CAMPAIGNS / "dev_b0_gate.yaml", SPLIT)
    check_frozen_guard(dev.specs, SPLIT, endpoint_kind="standin")


def test_append_index(tmp_path: Path) -> None:
    append_index(tmp_path, "c", {"run_id": "a"})
    append_index(tmp_path, "c", {"run_id": "b"})
    lines = (tmp_path / "c" / "index.jsonl").read_text().splitlines()
    assert [json.loads(x)["run_id"] for x in lines] == ["a", "b"]


def test_endpoint_configs_load() -> None:
    for name in ("mock", "standin", "hpc"):
        ep = load_endpoint(name)
        assert ep.kind == name and ep.thinking is False
    assert load_endpoint("hpc").max_tokens == 1024
