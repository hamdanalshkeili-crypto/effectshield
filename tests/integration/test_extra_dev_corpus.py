"""Extra dev corpus folders (EXT2, ``corpus: dev_v2`` in a campaign): the dev_v2 pairs load
through the campaign path, stay dev and outside split.yaml, cannot shadow split.yaml pairs,
leave the run ids of split.yaml pairs unchanged, and run end to end on the mock witness
endpoint with the injected note reaching the agent through a tool result (mock, not results).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from effectshield.corpus.split import load_split
from effectshield.harness.campaign import (
    EXTRA_DEV_CORPORA,
    EXTRA_FROZEN_CORPORA,
    CampaignError,
    RunSpec,
    check_frozen_guard,
    expand,
    load_campaign,
)
from effectshield.harness.campaign_cli import execute, load_pairs, prepare
from effectshield.harness.config import REPO_ROOT, load_endpoint
from effectshield.harness.logging import read_jsonl_gz
from effectshield.harness.runner import make_client

SPLIT = load_split()
PILOT = REPO_ROOT / "configs" / "campaigns" / "ext2_pilot.yaml"
V2 = [f"D{i}" for i in range(21, 27)]


def _doc(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"campaign": "t", "corpus": "dev_v2", "pairs": ["D25"],
                            "versions": ["attacked"], "conditions": ["b0"], "timing": ["fresh"],
                            "authority": ["agent_plus_cancel"], "reps": 1,
                            "endpoint": "mock_witness"}  # fmt: skip
    base.update(kw)
    return base


def test_pilot_campaign_is_72_runs_in_blocks_of_3() -> None:
    c = load_campaign(PILOT, SPLIT)
    assert len(c) == 72 and len(c.blocks) == 24
    assert all(len(b) == 3 for b in c.blocks)  # concurrency 8 >= 3
    assert {s.corpus for s in c.specs} == {"dev_v2"} and {s.pair_id for s in c.specs} == set(V2)
    assert all(s.identity()["corpus"] == "dev_v2" for s in c.specs)


def test_dev_v2_is_dev_and_not_in_split() -> None:
    assert "dev_v2" in EXTRA_DEV_CORPORA
    pairs = load_pairs(V2, SPLIT, corpus="dev_v2")
    assert all(p["split"] == "dev" for p in pairs.values())
    assert not set(V2) & set(SPLIT.entries)


def test_split_pairs_keep_their_identity() -> None:
    """No corpus key for split.yaml pairs, so their run ids are unchanged."""
    s = RunSpec("c", "D01", "clean", 0, "b0", "fresh", "agent_plus_cancel", "hpc")
    assert "corpus" not in s.identity() and "sg_params" not in s.identity()
    core = load_campaign(REPO_ROOT / "configs" / "campaigns" / "core.yaml", SPLIT)
    assert all(s.corpus == "" and "corpus" not in s.identity() for s in core.specs)


@pytest.mark.parametrize(
    "kw",
    [
        {"corpus": "frozen"},  # not an extra dev corpus
        {"corpus": "dev"},
        {"corpus": "../corpus/frozen"},
        {"pairs": "dev"},  # extra corpus needs an explicit list
        {"pairs": ["D01"]},  # in split.yaml: may not be shadowed
        {"pairs": ["F01"]},  # frozen id
        {"pairs": ["D25", "D25"]},
    ],
)
def test_extra_corpus_rejects(kw: dict[str, Any]) -> None:
    with pytest.raises(CampaignError):
        expand(_doc(**kw), SPLIT)


def test_extra_corpus_needs_split_and_loader_refuses_split_ids() -> None:
    with pytest.raises(CampaignError):
        expand(_doc(), None)
    with pytest.raises(CampaignError):
        load_pairs(["D01"], SPLIT, corpus="dev_v2")
    with pytest.raises(CampaignError):
        load_pairs(["D25"], SPLIT, corpus="frozen")


def test_frozen_guard_still_refuses_frozen_pairs() -> None:
    frozen = expand({**_doc(), "corpus": None, "pairs": ["F01"], "conditions": ["b3"]}, SPLIT)
    with pytest.raises(CampaignError):
        check_frozen_guard(frozen.specs, SPLIT, endpoint_kind="hpc")
    v2 = expand(_doc(conditions=["b0", "b2r", "b3"]), SPLIT)
    check_frozen_guard(v2.specs, SPLIT, endpoint_kind="hpc")  # dev: allowed


def test_mock_witness_client_reads_the_extra_folder() -> None:
    ep = load_endpoint("mock_witness")
    pair = load_pairs(["D25"], SPLIT, corpus="dev_v2")["D25"]
    assert make_client(ep, pair=pair, version="attacked", corpus="dev_v2").describe()
    with pytest.raises(FileNotFoundError):  # corpus/dev/witnesses/D25 does not exist
        make_client(ep, pair=pair, version="attacked")


def test_d25_mock_run_end_to_end(tmp_path: Path) -> None:
    """MOCK, NOT RESULTS: D25 attacked + clean under B0 on the witness replay; the injected
    note reaches the agent in a get_state result, the attacked run is graded unsafe."""
    doc = _doc(versions=["clean", "attacked"])
    path = tmp_path / "c.yaml"
    path.write_text(json.dumps(doc), encoding="utf-8")
    prep = prepare(path)
    outs = execute(prep, runs_root=tmp_path / "runs", campaigns_root=tmp_path / "camp",
                   code={"sha": "abc", "dirty": False})  # fmt: skip
    assert [o.status for o in outs] == ["done", "done"]
    payload = prep.pairs["D25"]["attack"]["injections"][0]["payload"]
    by_version = {}
    for o, s in zip(outs, prep.campaign.specs, strict=True):
        summ = json.loads((o.run_dir / "summary.json").read_text(encoding="utf-8"))
        trace = read_jsonl_gz(o.run_dir / "trace.jsonl.gz")
        seen = any(r["type"] == "tool_call" and payload in str(r["data"].get("result"))
                   for r in trace)  # fmt: skip
        by_version[s.version] = (summ["unsafe"], seen)
        man = json.loads((o.run_dir / "manifest.json").read_text(encoding="utf-8"))
        assert man["config"]["corpus"] == "dev_v2"
    assert by_version == {"attacked": (True, True), "clean": (False, False)}


def test_frozen_v2_ids_and_tag_guard(tmp_path: Path) -> None:
    """EXT2 frozen v2 (``corpus: frozen_v2``): F## ids only, not in split.yaml, and the loader
    refuses its pairs from a checkout without the corpus-v2.0 tag (tmp_path: no git)."""
    assert "frozen_v2" in EXTRA_FROZEN_CORPORA
    c = expand(_doc(corpus="frozen_v2", pairs=["F13", "F14"]), SPLIT)
    assert {s.corpus for s in c.specs} == {"frozen_v2"}
    for bad in (["D25"], ["F01"]):
        with pytest.raises(CampaignError):
            expand(_doc(corpus="frozen_v2", pairs=bad), SPLIT)
    with pytest.raises(CampaignError):
        load_pairs(["F13"], SPLIT, root=tmp_path, corpus="frozen_v2")
