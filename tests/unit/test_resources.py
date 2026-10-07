"""Resource accounting (harness/resources.py, analysis/resource_report.py): latency
statistics, the SLURM sacct hook (no-op off SLURM, fake sacct otherwise), sacct parsing and
the RESOURCES.md aggregator on a tiny mock campaign."""

from __future__ import annotations

import math
from collections.abc import Sequence
from pathlib import Path

import pytest

from effectshield.analysis.resource_report import build_report
from effectshield.harness.campaign_cli import prepare
from effectshield.harness.config import REPO_ROOT
from effectshield.harness.resources import (
    SACCT_FIELDS,
    latency_stats,
    parse_sacct,
    percentile,
    run_resources,
    sacct_export,
)
from effectshield.harness.scheduler import run_campaign

SACCT = """JobID|JobName|Partition|Account|State|NodeList|AllocCPUS|AllocTRES|Elapsed|ElapsedRaw|TotalCPU|CPUTimeRAW|MaxRSS|Start|End
1234|es-campaign|gpu|proj|COMPLETED|node01|16|billing=16,cpu=16,gres/gpu=1,mem=64G,node=1|02:00:00|7200|01:30:00|115200||s|e
1234.batch|batch||proj|COMPLETED|node01|16|cpu=16,gres/gpu=1,mem=64G,node=1|02:00:00|7200|01:30:00|115200|2048000K|s|e
1235|es-serve|gpu|proj|TIMEOUT|node02|16|cpu=16,gres/gpu=2,node=1|1-00:00:00||10:00.5|||s|e
"""  # noqa: E501


def test_percentiles_match_linear_interpolation() -> None:
    xs = [10.0, 20.0, 30.0, 40.0]
    assert percentile(xs, 50) == 25.0 and percentile(xs, 0) == 10.0 and percentile(xs, 100) == 40
    assert math.isclose(percentile(xs, 95), 38.5)
    s = latency_stats(xs)
    assert s["n"] == 4 and s["mean"] == 25.0 and s["max"] == 40.0 and s["total"] == 100.0
    assert latency_stats([])["p50"] is None


def test_run_resources_sums_tokens_and_reads_slurm_ids() -> None:
    recs = [
        {"latency_ms": 100.0, "total_wall_ms": 2100.0, "attempts": 2,
         "usage": {"prompt_tokens": 10, "completion_tokens": 3,
                   "prompt_tokens_details": {"cached_tokens": 8}}},
        {"latency_ms": 300.0, "usage": {"prompt_tokens": 20, "completion_tokens": 5}},
    ]  # fmt: skip
    r = run_resources(wall_s=1.0, cpu_s=0.5, rss_scope="run", llm_records=recs, steps=2,
                      safeguard_checks=1, sim_ms=5, env={"SLURM_JOB_ID": "77"})  # fmt: skip
    assert r["llm"]["prompt_tokens"] == 30 and r["llm"]["completion_tokens"] == 8
    assert r["llm"]["cached_prompt_tokens"] == 8 and r["llm"]["http_attempts"] == 3
    assert r["llm"]["latency_ms"]["p50"] == 200.0 and r["llm"]["wall_incl_retries_ms"] == 2400.0
    assert r["slurm"] == {"SLURM_JOB_ID": "77"} and r["rss_scope"] == "run"
    assert run_resources(wall_s=0, cpu_s=0, rss_scope="process", llm_records=[], steps=0,
                         safeguard_checks=0, sim_ms=0, env={})["slurm"] is None  # fmt: skip


def test_sacct_hook_is_a_noop_off_slurm(tmp_path: Path) -> None:
    out = tmp_path / "s.psv"
    calls: list[Sequence[str]] = []

    def runner(argv: Sequence[str]) -> tuple[int, str]:
        calls.append(argv)
        return 0, SACCT

    assert sacct_export(out, env={}, runner=runner) is None and not calls  # no job id
    assert sacct_export(out, env={"SLURM_JOB_ID": "1"}, which=lambda _c: None) is None
    assert not out.exists()
    assert sacct_export(out, env={"SLURM_JOB_ID": "1234"}, runner=runner) == out
    assert calls[0][:3] == ["sacct", "-j", "1234"] and ",".join(SACCT_FIELDS) in calls[0][-1]
    assert out.read_text() == SACCT
    with pytest.raises(RuntimeError):
        sacct_export(out, job_id="9", runner=lambda _a: (1, ""))


def test_parse_sacct_job_level_rows() -> None:
    rows = {r["job_id"]: r for r in parse_sacct(SACCT)}
    a, b = rows["1234"], rows["1235"]
    assert a["gpus"] == 1 and a["gpu_h"] == 2.0 and a["cpu_h"] == 1.5
    assert a["alloc_cpu_h"] == 32.0 and a["max_rss_kb"] == 2048000.0  # from the .batch step
    assert b["elapsed_s"] == 86400.0 and b["gpu_h"] == 48.0
    assert math.isclose(b["cpu_h"], 600.5 / 3600)


def test_resource_report_on_a_mock_campaign(tmp_path: Path) -> None:
    gate = REPO_ROOT / "configs" / "campaigns" / "dev_b0_gate.yaml"
    p = prepare(gate, endpoint_name="mock_witness",
                doc_overrides={"pairs": ["D03"], "reps": 1})  # fmt: skip
    run_campaign(p.campaign, lambda pid: p.pairs[pid], p.endpoint, runs_root=tmp_path / "runs",
                 campaigns_root=tmp_path / "camp", code={"sha": "t", "dirty": False})  # fmt: skip
    label = p.campaign.name
    (tmp_path / "camp" / label / "sacct_1234.psv").write_text(SACCT)
    logs = tmp_path / "hpc_logs" / "1234"
    logs.mkdir(parents=True)
    (logs / "nvidia_smi.csv").write_text(
        "timestamp, index, memory.used [MiB], memory.total [MiB], utilization.gpu [%]\n"
        "2026/10/13 10:00:00.000, 0, 70000, 81559, 90\n"
        "2026/10/13 10:00:30.000, 0, 72000, 81559, 95\n"
    )
    text = build_report(tmp_path / "camp", tmp_path / "runs", tmp_path / "hpc_logs")
    assert "Not reportable" in text
    row = next(x for x in text.splitlines() if x.startswith(f"| {label} |"))
    assert "| yes |" in row and "| 2 (2) |" in row and "| 2 (0) |" in row
    assert "| **Total** | | | | | **50.00** |" in text  # 2 + 48 GPU-h
    assert "| 72,000 | 81,559 |" in text
    empty = build_report(tmp_path / "none", tmp_path / "runs")
    assert "no campaigns found" in empty and "No SLURM exports" in empty
