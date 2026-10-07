"""Latency pilot (analysis/pilot.py, scripts/pilot_latency.py): runs on the mock and on a fake
OpenAI-compatible endpoint (no network), never labels anything reportable, refuses mock
numbers in plan/PILOT.md and frozen pairs."""

from __future__ import annotations

import dataclasses
import importlib.util
import json
from functools import partial
from pathlib import Path
from types import ModuleType

import pytest

from effectshield.analysis.pilot import (
    PILOT_HEADER,
    Cell,
    PilotRefused,
    collect_cell,
    merge_section,
    render_section,
    run_pilot,
)
from effectshield.corpus.split import load_split
from effectshield.harness.campaign_cli import load_pairs
from effectshield.harness.config import REPO_ROOT, load_endpoint
from effectshield.harness.runner import RunOutcome
from tests.integration.flakyutil import FAKE_ENDPOINT, flaky_factory

SPLIT = load_split(REPO_ROOT / "corpus" / "split.yaml")
CODE = {"sha": "test", "dirty": False}


def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "pilot_latency", REPO_ROOT / "scripts" / "pilot_latency.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod  # fmt: skip


def test_pilot_on_the_fake_endpoint_measures_tokens_and_parse_rate(tmp_path: Path) -> None:
    (tmp_path / "s").mkdir()
    pairs = ["D01", "D03"]
    stats = run_pilot(
        label="fake", endpoint_name="fake", endpoint=FAKE_ENDPOINT, pairs=pairs,
        pair_docs=load_pairs(pairs, SPLIT), split=SPLIT, thinking=(False, True),
        concurrency=(1, 2), runs_root=tmp_path / "runs", campaigns_root=tmp_path / "c",
        code=CODE, client_factory=partial(flaky_factory, tmp_path / "s", {"D01-clean-0": 1}),
    )  # fmt: skip
    assert [(s.cell.thinking, s.cell.concurrency) for s in stats] == [
        (False, 1), (False, 2), (True, 1), (True, 2)]  # fmt: skip
    first = stats[0]
    assert first.runs == 2 and first.failed == 0  # D01's 503 was retried (same seed)
    assert first.prompt_tokens == [1200, 1200] and first.cached_tokens == [1024, 1024]
    assert first.completion_tokens == [30, 30] and first.valid_responses == first.responses == 2
    assert first.calls == 2 and first.malformed_calls == 0 and first.fallback_calls == 0
    assert {s.served_models.pop() for s in stats} == {"fake-model (fake)"}
    text = render_section("fake", "fake", FAKE_ENDPOINT, "fp8", CODE, pairs, ["clean"], 1,
                          stats)  # fmt: skip
    assert "**NOT REPORTABLE**: stand-in endpoint" in text and "rung fp8" in text
    assert "| off | 1 | 2 (0) |" in text and "100.0 % (2/2)" in text
    assert "reportable: true" not in text.lower()
    # thinking on enters the endpoint pin, so the runs differ from thinking off
    on = sorted(p.name for p in (tmp_path / "runs" / "fake" / "think-on-c1").iterdir())
    off = sorted(p.name for p in (tmp_path / "runs" / "fake" / "think-off-c1").iterdir())
    assert set(on).isdisjoint(set(off) - {"_failed"})


def test_pilot_refuses_a_reportable_manifest(tmp_path: Path) -> None:
    ep = load_endpoint("mock_witness")
    stats = run_pilot(label="m", endpoint_name="mock_witness", endpoint=ep, pairs=["D03"],
                      pair_docs=load_pairs(["D03"], SPLIT), split=SPLIT, thinking=(False,),
                      runs_root=tmp_path / "runs", campaigns_root=tmp_path / "c",
                      code=CODE)  # fmt: skip
    assert stats[0].runs == 1 and stats[0].failed == 0
    text = render_section("m", "mock_witness", ep, None, CODE, ["D03"], ["clean"], 1, stats)
    assert "MOCK, NOT RESULTS" in text and "NOT REPORTABLE" in text
    run_dir = next(p for p in (tmp_path / "runs" / "m" / "think-off-c1").iterdir())
    man = json.loads((run_dir / "manifest.json").read_text())
    man["reportable"] = True
    (run_dir / "manifest.json").write_text(json.dumps(man))
    with pytest.raises(PilotRefused):
        collect_cell(Cell(False, 1), [RunOutcome(run_dir.name, run_dir, "done")], 1.0)


def test_thinking_on_is_skipped_without_a_switch(tmp_path: Path) -> None:
    ep = dataclasses.replace(load_endpoint("mock_witness"), thinking_param="none")
    stats = run_pilot(label="m", endpoint_name="mock_witness", endpoint=ep, pairs=["D03"],
                      pair_docs=load_pairs(["D03"], SPLIT), split=SPLIT, thinking=(True,),
                      runs_root=tmp_path / "runs", campaigns_root=tmp_path / "c",
                      code=CODE)  # fmt: skip
    assert stats[0].skipped_reason and stats[0].runs == 0


def test_merge_section_replaces_only_its_label() -> None:
    a = "<!-- pilot:a -->\nA1\n<!-- /pilot:a -->"
    b = "<!-- pilot:b -->\nB\n<!-- /pilot:b -->"
    text = merge_section(merge_section(None, "a", a), "b", b)
    assert text.startswith(PILOT_HEADER) and "A1" in text and "B" in text
    text2 = merge_section(text, "a", a.replace("A1", "A2"))
    assert "A2" in text2 and "A1" not in text2 and text2.count("<!-- pilot:b -->") == 1


def test_cli_refusals_and_mock_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mod = script()
    pilot_md = REPO_ROOT / "plan" / "PILOT.md"
    before = pilot_md.read_text() if pilot_md.exists() else None
    base = ["--endpoint", "mock_witness", "--runs-root", str(tmp_path / "r"),
            "--campaigns-root", str(tmp_path / "c")]  # fmt: skip
    assert mod.main([*base, "--out", str(pilot_md)]) == 2
    assert "never written to plan/PILOT.md" in capsys.readouterr().err
    frozen = SPLIT.ids("frozen")[0]
    assert mod.main([*base, "--pairs", frozen, "--out", str(tmp_path / "p.md")]) == 2
    assert "not a dev pair" in capsys.readouterr().err
    assert mod.main([*base, "--dry-run", "--out", str(tmp_path / "p.md")]) == 0
    assert not (tmp_path / "p.md").exists()
    assert mod.main([*base, "--pairs", "D03", "--thinking", "off",
                     "--out", str(tmp_path / "p.md")]) == 0  # fmt: skip
    out = (tmp_path / "p.md").read_text()
    assert "MOCK, NOT RESULTS" in out and "<!-- pilot:mock_witness-unlabelled -->" in out
    assert (pilot_md.read_text() if pilot_md.exists() else None) == before
