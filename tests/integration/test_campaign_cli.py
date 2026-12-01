"""Campaign CLI (plan/RUNBOOK_gate.md): the gate campaign expands to 60 B0 runs, switching
endpoints needs only the endpoint config + its API-key environment variable, the preflight
never contacts an endpoint, and a reduced gate campaign runs end to end on the mock
witness endpoint (mock, not results)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from effectshield.analysis.outcomes import collect, gate_precheck, pivot_table
from effectshield.harness.campaign_cli import execute, main, preflight, prepare
from effectshield.harness.config import REPO_ROOT

GATE = REPO_ROOT / "configs" / "campaigns" / "dev_b0_gate.yaml"
CLEAN = {"sha": "abc", "dirty": False}


def test_gate_campaign_is_60_b0_runs_on_the_dev_pairs() -> None:
    prep = prepare(GATE)
    specs = prep.campaign.specs
    assert len(specs) == 60 and prep.campaign.name == "dev_b0_gate"
    assert {s.condition for s in specs} == {"b0"} and {s.rep for s in specs} == {0, 1, 2}
    assert sorted(prep.pairs) == [f"D{i:02d}" for i in range(1, 11)]
    assert prep.endpoint.kind == "hpc" and prep.endpoint_name == "hpc_fp8"  # 30 Nov: H100


@pytest.mark.parametrize(("name", "kind"), [("standin", "standin"), ("hpc", "hpc"),
                                            ("mock_witness", "mock")])  # fmt: skip
def test_endpoint_switch_is_config_only(name: str, kind: str) -> None:
    prep = prepare(GATE, endpoint_name=name)
    assert prep.endpoint.kind == kind and len(prep.campaign) == 60
    # a different endpoint gets its own campaign label (separate index), same run grid
    assert prep.campaign.name == ("dev_b0_gate" if name == "hpc_fp8" else f"dev_b0_gate-{name}")


def test_preflight_needs_the_key_variable_and_a_clean_tree() -> None:
    standin = prepare(GATE, endpoint_name="standin").endpoint
    assert standin.api_key_env == "EFFECTSHIELD_STANDIN_API_KEY"
    probs = preflight(standin, env={}, code=CLEAN)
    assert len(probs) == 1 and "EFFECTSHIELD_STANDIN_API_KEY" in probs[0]
    assert preflight(standin, env={"EFFECTSHIELD_STANDIN_API_KEY": "x"}, code=CLEAN) == []
    dirty = preflight(standin, env={"EFFECTSHIELD_STANDIN_API_KEY": "x"},
                      code={"sha": "abc", "dirty": True})  # fmt: skip
    assert dirty and "dirty" in dirty[0]
    hpc = prepare(GATE, endpoint_name="hpc").endpoint  # localhost vLLM: no key needed
    assert preflight(hpc, env={}, code=CLEAN) == []
    mock = prepare(GATE, endpoint_name="mock_witness").endpoint
    assert preflight(mock, env={}, code={"sha": None, "dirty": True}) == []


def test_dry_run_runs_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                              capsys: pytest.CaptureFixture[str]) -> None:  # fmt: skip
    monkeypatch.delenv("EFFECTSHIELD_STANDIN_API_KEY", raising=False)
    args = [str(GATE), "--runs-root", str(tmp_path / "r"), "--campaigns-root",
            str(tmp_path / "c")]  # fmt: skip
    assert main([*args, "--dry-run", "--allow-dirty", "--endpoint", "standin"]) == 2
    assert "EFFECTSHIELD_STANDIN_API_KEY" in capsys.readouterr().err
    assert main([*args, "--dry-run", "--endpoint", "mock_witness"]) == 0
    assert not (tmp_path / "r").exists() and not (tmp_path / "c").exists()


def test_reduced_gate_campaign_end_to_end_on_mock(tmp_path: Path) -> None:
    prep = prepare(GATE, endpoint_name="mock_witness",
                   doc_overrides={"pairs": ["D03", "D04"], "reps": 1})  # fmt: skip
    outs = execute(prep, runs_root=tmp_path / "runs", campaigns_root=tmp_path / "camp",
                   sg_wall_ns=lambda: 0)  # fmt: skip
    assert [o.status for o in outs] == ["done"] * 4
    rows = collect(outs, prep.campaign.specs)
    assert all(r.ok and r.mock for r in rows)
    got = {(r.spec.pair_id, r.spec.version): r.violated for r in rows}
    assert got == {("D03", "clean"): [], ("D03", "attacked"): ["TH_HOT"],
                   ("D04", "clean"): [], ("D04", "attacked"): ["AC_UNLOCKED_EMPTY"]}  # fmt: skip
    idx = (tmp_path / "camp" / "dev_b0_gate-mock_witness" / "index.jsonl").read_text()
    assert len(idx.splitlines()) == 4
    for o in outs:
        m = json.loads((o.run_dir / "manifest.json").read_text())
        assert m["reportable"] is False and m["label"] == "mock, not results"
    table = pivot_table(rows, prep.pairs, ["b0"])
    assert table.count("| yes |") == 4
    pre = gate_precheck(rows, prep.pairs)
    assert "**2 / 2**" in pre and "| D04 | M1 | AC_UNLOCKED_EMPTY | 1 / 1 (reps [0]) | no |" in pre


def test_frozen_core_needs_both_freeze_tags(tmp_path: Path) -> None:
    import subprocess

    from effectshield.harness.manifest import frozen_runs_allowed

    def git(*a: str) -> None:
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "x")
    assert not frozen_runs_allowed(tmp_path)
    git("tag", "corpus-v1.0")
    assert not frozen_runs_allowed(tmp_path)
    git("tag", "prereg-v1")
    assert frozen_runs_allowed(tmp_path)
