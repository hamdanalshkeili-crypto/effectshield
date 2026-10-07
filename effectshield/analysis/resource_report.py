"""Resource table (05 §4.4; proposal: "record GPU/CPU hours, memory, and storage use").

``build_report`` reads, without running anything:

- ``campaigns/<label>/index.jsonl``: the runs and attempts of each campaign;
- ``runs/<run_id>/resources.json`` and ``summary.json`` (per-run wall/CPU time, peak RSS,
  tokens, per-step ``L_llm``), and the size on disk of each run dir;
- SLURM exports, if any: ``campaigns/<label>/sacct_*.psv`` (written by the campaign CLI on
  SLURM) and ``<hpc_logs>/**/sacct*.psv`` / ``<hpc_logs>/**/nvidia_smi*.csv`` (written by the
  ``hpc/`` job scripts);

and writes markdown: totals per campaign, cost per run (mean / p95), pooled ``L_llm``
percentiles, storage, failed attempts, and the job-level GPU-hours / CPU-hours / max memory.
Every campaign line says whether its runs are mock and that nothing here is reportable before
``prereg-v1`` (all P1 runs carry ``reportable: false``).
"""

from __future__ import annotations

import csv
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from effectshield.harness.resources import latency_stats, parse_sacct, percentile


@dataclass(slots=True)
class CampaignResources:
    label: str
    runs: int = 0  # distinct run ids in the index
    with_resources: int = 0
    attempts: int = 0
    failed_attempts: int = 0
    mock: bool = False
    endpoints: set[str] = field(default_factory=set)
    concurrency: set[int] = field(default_factory=set)
    wall_s: list[float] = field(default_factory=list)
    cpu_s: list[float] = field(default_factory=list)
    rss_kb: list[float] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    l_llm_ms: list[float] = field(default_factory=list)
    steps: list[int] = field(default_factory=list)
    bytes_on_disk: int = 0


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else None


def dir_bytes(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) if path.is_dir() else 0


def campaign_resources(label: str, index: Sequence[Mapping[str, Any]],
                       runs_root: Path) -> CampaignResources:  # fmt: skip
    cr = CampaignResources(label)
    run_ids: list[str] = []
    for rec in index:
        rid = str(rec.get("run_id"))
        if rec.get("status") in ("done", "failed"):
            cr.attempts += 1
        if rec.get("status") == "failed":
            cr.failed_attempts += 1
        if rec.get("endpoint"):
            cr.endpoints.add(str(rec["endpoint"]))
        if rec.get("concurrency"):
            cr.concurrency.add(int(rec["concurrency"]))
        if rid not in run_ids and rid != "-":
            run_ids.append(rid)
    cr.runs = len(run_ids)
    for rid in run_ids:
        d = runs_root / rid
        res = _json(d / "resources.json")
        summ = _json(d / "summary.json")
        if res is None or summ is None:
            continue
        cr.with_resources += 1
        cr.bytes_on_disk += dir_bytes(d)
        cr.mock = cr.mock or summ.get("label") == "mock, not results"
        cr.wall_s.append(float(res.get("wall_s", 0.0)))
        cr.cpu_s.append(float(res.get("cpu_s", 0.0)))
        cr.rss_kb.append(float(res.get("peak_rss_kb", 0.0)))
        llm = res.get("llm") or {}
        cr.prompt_tokens += int(llm.get("prompt_tokens", res.get("prompt_tokens", 0)) or 0)
        cr.completion_tokens += int(
            llm.get("completion_tokens", res.get("completion_tokens", 0)) or 0
        )
        cr.cached_tokens += int(llm.get("cached_prompt_tokens", 0) or 0)
        cr.steps.append(int(res.get("steps", 0) or 0))
        agent = summ.get("agent") or {}
        cr.l_llm_ms.extend(float(x) for x in agent.get("llm_latencies_ms", []))
    return cr


def _fmt(x: float | None, nd: int = 1) -> str:
    return "-" if x is None else f"{x:,.{nd}f}"


def _mean(xs: Sequence[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def _p95(xs: Sequence[float]) -> float | None:
    return percentile(xs, 95) if xs else None


def sacct_rows(paths: Iterable[Path]) -> list[dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    for p in sorted(set(paths)):
        for r in parse_sacct(p.read_text(encoding="utf-8")):
            rows[r["job_id"]] = {**r, "source": str(p)}  # later export of a job wins
    return list(rows.values())


def gpu_peaks(paths: Iterable[Path]) -> list[tuple[str, float, float | None]]:
    """(file, peak memory.used MiB, memory.total MiB) from ``nvidia-smi --format=csv``."""
    out: list[tuple[str, float, float | None]] = []
    for p in sorted(set(paths)):
        with p.open(encoding="utf-8") as f:
            reader = csv.reader(f)
            head = [h.strip() for h in next(reader, [])]
            used = next((i for i, h in enumerate(head) if h.startswith("memory.used")), None)
            total = next((i for i, h in enumerate(head) if h.startswith("memory.total")), None)
            if used is None:
                continue
            peak, tot = 0.0, None
            for row in reader:
                try:
                    peak = max(peak, float(row[used].strip().split()[0]))
                    if total is not None:
                        tot = float(row[total].strip().split()[0])
                except (ValueError, IndexError):
                    continue
            out.append((str(p), peak, tot))
    return out


def build_report(campaigns_root: Path, runs_root: Path, hpc_logs: Path | None = None,
                 *, generated_by: str = "scripts/resource_report.py") -> str:  # fmt: skip
    camps: list[CampaignResources] = []
    sacct_files: list[Path] = []
    for idx in sorted(campaigns_root.glob("*/index.jsonl")) if campaigns_root.is_dir() else []:
        camps.append(campaign_resources(idx.parent.name, _jsonl(idx), runs_root))
        sacct_files += list(idx.parent.glob("sacct_*.psv"))
    gpu_files: list[Path] = []
    if hpc_logs is not None and hpc_logs.is_dir():
        sacct_files += list(hpc_logs.rglob("sacct*.psv"))
        gpu_files += list(hpc_logs.rglob("nvidia_smi*.csv"))

    lines = [
        "# Resources",
        "",
        f"Generated by `{generated_by}` (written by the AI agent) from `campaigns/*/index.jsonl`,"
        " `runs/*/resources.json` + `summary.json` and the SLURM exports. **Not reportable**: "
        "every run so far is `reportable: false` (before `prereg-v1`); mock campaigns are "
        "plumbing checks, not results. Wall/CPU time per run exclude grading. Peak RSS is per "
        "run only where `rss_scope` is `run` (concurrency > 1); otherwise it is the process "
        "maximum.",
        "",
        "## Per campaign",
        "",
        "| Campaign | Mock | Endpoint | Conc. | Runs (with resources) | Attempts (failed) | "
        "Wall h | CPU h | Wall/run mean, p95 s | CPU/run mean, p95 s | Peak RSS max MiB | "
        "Tokens in (cached) / out | L_llm p50/p95/p99 ms | Steps mean | Storage MiB |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for c in camps:
        lat = latency_stats(c.l_llm_ms)
        rss = max(c.rss_kb) / 1024 if c.rss_kb else None
        lines.append(
            f"| {c.label} | {'yes' if c.mock else 'no'} | {', '.join(sorted(c.endpoints)) or '-'}"
            f" | {', '.join(map(str, sorted(c.concurrency))) or '-'} | {c.runs} "
            f"({c.with_resources}) | {c.attempts} ({c.failed_attempts}) | "
            f"{_fmt(sum(c.wall_s) / 3600, 3)} | {_fmt(sum(c.cpu_s) / 3600, 3)} | "
            f"{_fmt(_mean(c.wall_s))}, {_fmt(_p95(c.wall_s))} | "
            f"{_fmt(_mean(c.cpu_s), 2)}, {_fmt(_p95(c.cpu_s), 2)} | {_fmt(rss, 0)} | "
            f"{c.prompt_tokens:,} ({c.cached_tokens:,}) / {c.completion_tokens:,} | "
            f"{'scripted ' if c.mock else ''}"
            f"{_fmt(lat['p50'], 0)}/{_fmt(lat['p95'], 0)}/{_fmt(lat['p99'], 0)} | "
            f"{_fmt(_mean([float(s) for s in c.steps]))} | "
            f"{_fmt(c.bytes_on_disk / 2**20, 2)} |"
        )
    if not camps:
        lines.append("| (no campaigns found) | | | | | | | | | | | | | | |")
    sacct = sacct_rows(sacct_files)
    lines += ["", "## SLURM jobs (sacct; fields to verify on KU HPC)", ""]
    if sacct:
        lines += [
            "| Job | Name | State | GPUs | Elapsed h | GPU-h | CPU-h used | CPU-h allocated | "
            "Max RSS GiB |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for r in sacct:
            el = r["elapsed_s"]
            rss = r["max_rss_kb"]
            lines.append(
                f"| {r['job_id']} | {r['name']} | {r['state']} | {r['gpus']} | "
                f"{_fmt(None if el is None else el / 3600, 2)} | {_fmt(r['gpu_h'], 2)} | "
                f"{_fmt(r['cpu_h'], 2)} | {_fmt(r['alloc_cpu_h'], 2)} | "
                f"{_fmt(None if rss is None else rss / 2**20, 1)} |"
            )
        lines.append(
            f"| **Total** | | | | | **{_fmt(sum(r['gpu_h'] for r in sacct), 2)}** | "
            f"{_fmt(sum(r['cpu_h'] or 0.0 for r in sacct), 2)} | "
            f"{_fmt(sum(r['alloc_cpu_h'] or 0.0 for r in sacct), 2)} | |"
        )
    else:
        lines.append("No SLURM exports found (no HPC job has run yet).")
    peaks = gpu_peaks(gpu_files)
    lines += ["", "## GPU memory (nvidia-smi samples)", ""]
    if peaks:
        lines += ["| File | Peak used MiB | Total MiB |", "|---|---|---|"]
        lines += [f"| {f} | {_fmt(p, 0)} | {_fmt(t, 0)} |" for f, p, t in peaks]
    else:
        lines.append("No nvidia-smi samples found.")
    return "\n".join(lines) + "\n"
