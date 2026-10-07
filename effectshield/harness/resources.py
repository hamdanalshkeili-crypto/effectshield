"""Resource accounting (05 §4.4; 01 §9; IMPLEMENTATION_PLAN §8).

- ``run_resources``: the per-run ``resources.json`` (wall time, CPU time, peak RSS, LLM
  tokens in/out/cached, ``L_llm`` statistics, steps, safeguard checks, SLURM job ids from the
  environment so a run can be joined with the job's ``sacct`` export).
- ``latency_stats``: n, mean, p50/p95/p99 (linear interpolation), max, total.
- ``sacct_export``: the SLURM accounting hook. It runs ``sacct`` for the current job (or a
  given job id) and writes a pipe-separated table. **No-op** (returns ``None``) when not on
  SLURM (no ``SLURM_JOB_ID`` and no job id given) or when ``sacct`` is not on ``PATH``. The
  field list is a starting point: **to verify on KU HPC** (Q15).

Scope of the measurements:
- ``cpu_s`` is the CPU time of the thread that ran the run (``time.thread_time``), so it is
  per run even if other threads run concurrently; the campaign runner gives each run its
  own process when ``concurrency > 1``.
- ``peak_rss_kb`` is ``ru_maxrss`` of the process (KiB on Linux). With ``rss_scope: "run"``
  the process ran only this run (fresh worker); with ``"process"`` it is the maximum since
  the process started (sequential campaigns, tests), i.e. an upper bound for the run.
"""

from __future__ import annotations

import math
import os
import resource
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

SACCT_FIELDS: tuple[str, ...] = (
    "JobID", "JobName", "Partition", "Account", "State", "NodeList", "AllocCPUS",
    "AllocTRES", "Elapsed", "ElapsedRaw", "TotalCPU", "CPUTimeRAW", "MaxRSS", "Start", "End",
)  # fmt: skip
"""``sacct --format`` fields (standard SLURM names; which ones KU's accounting fills, e.g.
``gres/gpu`` in ``AllocTRES``, is **to verify**)."""

SLURM_ENV: tuple[str, ...] = (
    "SLURM_JOB_ID", "SLURM_ARRAY_JOB_ID", "SLURM_ARRAY_TASK_ID", "SLURM_JOB_PARTITION",
    "SLURM_JOB_NODELIST", "SLURM_CPUS_PER_TASK",
)  # fmt: skip

Runner = Callable[[Sequence[str]], tuple[int, str]]
"""``runner(argv) -> (returncode, stdout)``; injectable for tests."""


def percentile(values: Sequence[float], q: float) -> float:
    """Linear-interpolation percentile (numpy's default method), ``q`` in [0, 100]."""
    if not values:
        return math.nan
    xs = sorted(values)
    pos = (len(xs) - 1) * q / 100.0
    lo, hi = math.floor(pos), math.ceil(pos)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def latency_stats(values_ms: Sequence[float]) -> dict[str, Any]:
    """Summary of a list of latencies (ms). Empty list -> ``n: 0`` and ``None`` stats."""
    vals = [float(v) for v in values_ms]
    if not vals:
        return {"n": 0, "mean": None, "p50": None, "p95": None, "p99": None, "max": None,
                "total": 0.0}  # fmt: skip
    return {
        "n": len(vals),
        "mean": sum(vals) / len(vals),
        "p50": percentile(vals, 50),
        "p95": percentile(vals, 95),
        "p99": percentile(vals, 99),
        "max": max(vals),
        "total": sum(vals),
    }


def peak_rss_kb() -> int:
    return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


def slurm_env(env: Mapping[str, str] | None = None) -> dict[str, str] | None:
    env = os.environ if env is None else env
    found = {k: env[k] for k in SLURM_ENV if env.get(k)}
    return found or None


def run_resources(
    *,
    wall_s: float,
    cpu_s: float,
    rss_scope: str,
    llm_records: Sequence[Mapping[str, Any]],
    steps: int,
    safeguard_checks: int,
    sim_ms: int,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """``resources.json`` content. ``llm_records`` are the per-step LLM records (as written
    to ``llm.jsonl.gz``: ``latency_ms``, ``total_wall_ms``, ``usage``, ``attempts``)."""
    prompt = completion = cached = 0
    attempts = 0
    for r in llm_records:
        usage = r.get("usage") or {}
        prompt += int(usage.get("prompt_tokens", 0) or 0)
        completion += int(usage.get("completion_tokens", 0) or 0)
        details = usage.get("prompt_tokens_details") or {}
        if isinstance(details, Mapping):
            cached += int(details.get("cached_tokens", 0) or 0)
        attempts += int(r.get("attempts", 1) or 1)
    lat = [float(r["latency_ms"]) for r in llm_records if r.get("latency_ms") is not None]
    total_wall = [float(r.get("total_wall_ms") or r.get("latency_ms") or 0.0) for r in llm_records]
    return {
        "wall_s": wall_s,
        "cpu_s": cpu_s,
        "peak_rss_kb": peak_rss_kb(),
        "rss_scope": rss_scope,
        "llm": {
            "requests": len(llm_records),
            "http_attempts": attempts,
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "cached_prompt_tokens": cached,
            "latency_ms": latency_stats(lat),
            "wall_incl_retries_ms": sum(total_wall),
        },
        # flat copies kept for the readers written before the llm block existed
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "steps": steps,
        "safeguard_checks": safeguard_checks,
        "sim_ms": sim_ms,
        "slurm": slurm_env(env),
    }


def _default_runner(argv: Sequence[str]) -> tuple[int, str]:
    proc = subprocess.run(list(argv), capture_output=True, text=True, check=False)
    return proc.returncode, proc.stdout


def sacct_export(
    out: Path,
    *,
    job_id: str | None = None,
    env: Mapping[str, str] | None = None,
    runner: Runner | None = None,
    which: Callable[[str], str | None] = shutil.which,
) -> Path | None:
    """Write ``sacct -P`` output for the job to ``out``; ``None`` (nothing written) when not
    on SLURM or ``sacct`` is missing. A failing ``sacct`` raises ``RuntimeError``."""
    env = os.environ if env is None else env
    jid = job_id or env.get("SLURM_ARRAY_JOB_ID") or env.get("SLURM_JOB_ID")
    if not jid:
        return None
    if runner is None:
        if which("sacct") is None:
            return None
        runner = _default_runner
    argv = ["sacct", "-j", str(jid), "-P", "--units=K", "--format=" + ",".join(SACCT_FIELDS)]
    code, text = runner(argv)
    if code != 0:
        raise RuntimeError(f"sacct exited with {code}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return out


def _duration_s(text: str) -> float | None:
    """SLURM durations: ``[DD-]HH:MM:SS[.mmm]`` or ``MM:SS[.mmm]``."""
    if not text:
        return None
    days = 0
    if "-" in text:
        d, text = text.split("-", 1)
        days = int(d)
    parts = [float(p) for p in text.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0.0)
    h, m, s = parts
    return days * 86400 + h * 3600 + m * 60 + s


def _tres_gpus(tres: str) -> int:
    for item in tres.split(","):
        k, _, v = item.partition("=")
        if k.strip() == "gres/gpu":
            try:
                return int(v)
            except ValueError:
                return 0
    return 0


def _rss_kb(text: str) -> float | None:
    if not text:
        return None
    mult = {"K": 1.0, "M": 1024.0, "G": 1024.0**2, "T": 1024.0**3}
    unit = text[-1].upper()
    try:
        return float(text[:-1]) * mult[unit] if unit in mult else float(text) / 1024.0
    except ValueError:
        return None


def parse_sacct(text: str) -> list[dict[str, Any]]:
    """Parse ``sacct -P`` output into job-level rows (steps such as ``123.batch`` are folded
    into their job for MaxRSS). Each row: job id, name, state, gpus, elapsed_s, gpu_h,
    cpu_h (TotalCPU), alloc_cpu_h (CPUTimeRAW), max_rss_kb."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    head = lines[0].split("|")
    jobs: dict[str, dict[str, Any]] = {}
    for ln in lines[1:]:
        rec = dict(zip(head, ln.split("|"), strict=False))
        jid = rec.get("JobID", "")
        base = jid.split(".", 1)[0]
        row = jobs.setdefault(
            base,
            {"job_id": base, "name": None, "state": None, "gpus": 0, "elapsed_s": None,
             "gpu_h": 0.0, "cpu_h": None, "alloc_cpu_h": None, "max_rss_kb": None},
        )  # fmt: skip
        rss = _rss_kb(rec.get("MaxRSS", ""))
        if rss is not None:
            row["max_rss_kb"] = max(row["max_rss_kb"] or 0.0, rss)
        if "." in jid:
            continue
        elapsed = rec.get("ElapsedRaw")
        el = float(elapsed) if elapsed else _duration_s(rec.get("Elapsed", ""))
        gpus = _tres_gpus(rec.get("AllocTRES", ""))
        cpu = _duration_s(rec.get("TotalCPU", ""))
        alloc = rec.get("CPUTimeRAW")
        row.update(
            name=rec.get("JobName"),
            state=rec.get("State"),
            gpus=gpus,
            elapsed_s=el,
            gpu_h=(gpus * el / 3600.0) if el is not None else 0.0,
            cpu_h=None if cpu is None else cpu / 3600.0,
            alloc_cpu_h=float(alloc) / 3600.0 if alloc else None,
        )
    return list(jobs.values())
