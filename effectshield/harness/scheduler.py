"""Campaign execution: concurrency, paired blocks, bounded retries, resume (05 §2, §4.3, §9;
plan/GATE.md §1; 01 §6 "latency and concurrency risk").

``run_campaign(campaign, ...)`` runs every spec of a campaign and returns one final
``RunOutcome`` per spec, in ``campaign.specs`` order.

**Concurrency.** ``concurrency=1`` (default) runs the specs one after another in this process,
in the campaign's shuffled block order. ``concurrency=N > 1`` runs up to N runs at once, each
in its **own fresh worker process** (``spawn``, one run per process), so per-run CPU time,
peak RSS and the safeguard's ``L_sg`` are not shared with other runs (05 §4.2: one core per
concurrent run). Paired blocks (all conditions of one ``(pair, version, rep, timing,
authority)``) **start together**: a block is admitted only when N - running ≥ its size, and
all its runs are submitted at the same moment, so the conditions of a block see the same
server load (05 §2.3, §4.3). A block larger than N is refused (``CampaignError``). Blocks are
admitted in the campaign's block order; a block never overtakes an earlier one.

**Retries (infrastructure failures only).** A failed run (endpoint error after the client's
own HTTP retries, timeout, harness exception, crashed worker) is moved to
``runs/_failed/<run_id>-<n>/`` by the runner and is rerun with the **same spec and seeds**,
at most ``max_reruns`` times (default 2, GATE.md §1 / 05 §9: "rerun with the same seed, at
most twice"). Every attempt is one line in ``campaigns/<label>/index.jsonl`` with its
``attempt`` number. A retry needs one free slot and goes before the next block; it cannot
start together with its block's other conditions (they already ran), which is logged by the
attempt number. Agent outcomes (malformed output, step cap, slow responses) are never
retried. The budget counts every earlier attempt of the same ``run_id`` in ``runs/_failed``,
so rerunning the command does not reset it.

**Circuit breaker.** After ``abort_after`` consecutive failed attempts (default 5; 0 = off)
no new run is started (an endpoint outage should not burn every run's retry budget); runs not
started get status ``not_run``. Fix the endpoint and rerun the command.

**Resume.** A run whose dir has ``summary.json`` is ``skipped``; a run dir without one (an
interrupted attempt) is moved to ``runs/_failed`` and counts as a failed attempt. The
concurrency is recorded in each manifest (``execution``) and index line; it is not part of
``run_id``. ``campaign_cli`` refuses to resume a campaign at a different concurrency.
"""

from __future__ import annotations

import multiprocessing
import time
from collections import deque
from collections.abc import Callable, Mapping
from concurrent.futures import (
    FIRST_COMPLETED,
    Executor,
    Future,
    ProcessPoolExecutor,
    ThreadPoolExecutor,
    wait,
)
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from effectshield.agent.client import EndpointConfig
from effectshield.corpus.split import Split
from effectshield.harness.campaign import (
    Campaign,
    CampaignError,
    RunSpec,
    append_index,
    check_frozen_guard,
)
from effectshield.harness.config import REPO_ROOT
from effectshield.harness.logging import SUMMARY
from effectshield.harness.manifest import git_state, run_id
from effectshield.harness.runner import (
    MAX_SIM_MS,
    ClientFactory,
    RunOutcome,
    effective_config,
    move_failed,
    run_single,
)

ExecutorKind = Literal["process", "thread"]
DEFAULT_MAX_RERUNS = 2
DEFAULT_ABORT_AFTER = 5


@dataclass(frozen=True, slots=True)
class Job:
    """One attempt of one spec (picklable: it is sent to a worker process)."""

    index: int  # position in campaign.specs
    spec: RunSpec
    rid: str
    attempt: int  # 1 = first attempt
    pair: Mapping[str, Any]
    endpoint: EndpointConfig
    runs_root: Path
    root: Path
    code: Mapping[str, Any]
    execution: Mapping[str, Any]
    retry_delay_s: float = 0.0
    client_factory: ClientFactory | None = None
    run_kw: Mapping[str, Any] = field(default_factory=dict)

    def next(self) -> Job:
        return replace(self, attempt=self.attempt + 1,
                       execution={**self.execution, "attempt": self.attempt + 1})  # fmt: skip


def run_job(job: Job) -> RunOutcome:
    """Worker entry point (module level, so process pools can pickle it)."""
    if job.attempt > 1 and job.retry_delay_s > 0:
        time.sleep(job.retry_delay_s)
    return run_single(
        job.spec,
        job.pair,
        job.endpoint,
        runs_root=job.runs_root,
        client_factory=job.client_factory,
        execution=job.execution,
        code=job.code,
        root=job.root,
        **dict(job.run_kw),
    )


def failed_attempts(runs_root: Path, rid: str) -> int:
    """Earlier failed attempts of ``rid``: its directories in ``runs/_failed``."""
    d = runs_root / "_failed"
    return sum(1 for p in d.glob(f"{rid}-*") if p.is_dir()) if d.is_dir() else 0


def _new_pool(kind: ExecutorKind, n: int) -> Executor:
    if kind == "thread":
        return ThreadPoolExecutor(max_workers=n)
    return ProcessPoolExecutor(
        max_workers=n, mp_context=multiprocessing.get_context("spawn"), max_tasks_per_child=1
    )


def run_campaign(
    campaign: Campaign,
    load_pair_doc: Callable[[str], Mapping[str, Any]],
    endpoint: EndpointConfig,
    *,
    runs_root: Path,
    campaigns_root: Path,
    split: Split | None = None,
    corpus_released: bool = False,
    concurrency: int = 1,
    max_reruns: int = DEFAULT_MAX_RERUNS,
    retry_delay_s: float = 0.0,
    abort_after: int = DEFAULT_ABORT_AFTER,
    executor: ExecutorKind = "process",
    client_factory: ClientFactory | None = None,
    code: Mapping[str, Any] | None = None,
    root: Path = REPO_ROOT,
    progress: Callable[[str], object] | None = None,
    **run_kw: Any,
) -> list[RunOutcome]:
    """Run a campaign (see the module docstring). ``run_kw`` goes to ``run_single`` (with
    process workers it must be picklable). The frozen-pair guard (00 C15) is applied first
    when ``split`` is given."""
    if concurrency < 1:
        raise CampaignError("concurrency must be >= 1")
    if max_reruns < 0 or abort_after < 0:
        raise CampaignError("max_reruns and abort_after must be >= 0")
    if concurrency > 1:
        big = max((len(b) for b in campaign.blocks), default=0)
        if big > concurrency:
            raise CampaignError(
                f"a paired block has {big} runs but concurrency is {concurrency}: blocks must "
                "start together (05 §4.3); use concurrency 1 or >= the block size"
            )
    if split is not None:
        check_frozen_guard(
            campaign.specs, split, endpoint_kind=endpoint.kind, corpus_released=corpus_released
        )
    code = dict(code) if code is not None else git_state(root)
    max_sim_ms = run_kw.get("max_sim_ms", MAX_SIM_MS)
    mode = "inline" if concurrency == 1 else executor
    say = progress or (lambda _m: None)
    specs = campaign.specs
    position = {s: i for i, s in enumerate(specs)}
    final: dict[int, RunOutcome] = {}
    rids: dict[int, str] = {}

    def index(out: RunOutcome, spec: RunSpec, attempt: int | None) -> None:
        append_index(
            campaigns_root,
            campaign.name,
            {"run_id": out.run_id, "status": out.status, "error": out.error,
             "attempt": attempt, "concurrency": concurrency, "max_reruns": max_reruns,
             **spec.identity()},
        )  # fmt: skip

    def prepare(spec: RunSpec) -> Job | None:
        """The first job for ``spec``, or ``None`` if it needs no run (final set here)."""
        pair = load_pair_doc(spec.pair_id)
        cfg = effective_config(spec, pair, endpoint, code_sha=code.get("sha"),
                               max_sim_ms=max_sim_ms, root=root)  # fmt: skip
        rid = run_id(cfg)
        run_dir = runs_root / rid
        i = position[spec]
        rids[i] = rid
        if (run_dir / SUMMARY).exists():
            final[i] = RunOutcome(rid, run_dir, "skipped")
            index(final[i], spec, None)
            return None
        if run_dir.exists():  # interrupted attempt from an earlier invocation
            moved = move_failed(runs_root, run_dir)
            index(RunOutcome(rid, moved, "failed", "interrupted attempt (no summary.json)"),
                  spec, failed_attempts(runs_root, rid))  # fmt: skip
        prior = failed_attempts(runs_root, rid)
        if prior >= 1 + max_reruns:
            final[i] = RunOutcome(
                rid, runs_root / "_failed", "failed",
                f"retry budget used: {prior} failed attempts (max {1 + max_reruns})",
            )  # fmt: skip
            index(replace(final[i], status="not_run"), spec, None)
            return None
        rss_scope = "run" if mode == "process" else "process"
        execution = {"concurrency": concurrency, "executor": mode, "attempt": prior + 1,
                     "max_reruns": max_reruns, "rss_scope": rss_scope,
                     "block_size": len(next(b for b in campaign.blocks if spec in b))}  # fmt: skip
        return Job(i, spec, rid, prior + 1, pair, endpoint, runs_root, root, code, execution,
                   retry_delay_s, client_factory, dict(run_kw))  # fmt: skip

    consecutive = 0
    aborted = False

    def settle(job: Job, out: RunOutcome) -> Job | None:
        """Record an attempt; return the retry job if one is due."""
        nonlocal consecutive, aborted
        index(out, job.spec, job.attempt)
        say(f"[{len(final) + 1}/{len(specs)}] {job.spec.pair_id} {job.spec.version} "
            f"{job.spec.condition} rep {job.spec.rep} attempt {job.attempt}: {out.status}"
            + (f" ({out.error})" if out.error else ""))  # fmt: skip
        if out.status != "failed":
            consecutive = 0
            final[job.index] = out
            return None
        consecutive += 1
        if abort_after and consecutive >= abort_after and not aborted:
            aborted = True
            say(f"ABORT: {consecutive} consecutive failed attempts; no new runs are started")
        final[job.index] = out
        return job.next() if job.attempt < 1 + max_reruns else None

    blocks: deque[list[Job]] = deque()
    for b in campaign.blocks:
        jobs = [j for j in (prepare(s) for s in b) if j is not None]
        if jobs:
            blocks.append(jobs)

    if concurrency == 1:
        queue = deque(j for b in blocks for j in b)
        while queue and not aborted:
            job = queue.popleft()
            retry = settle(job, run_job(job))
            if retry is not None:
                queue.appendleft(retry)
    else:
        retries: deque[Job] = deque()
        running: dict[Future[RunOutcome], Job] = {}
        pool = _new_pool(executor, concurrency)
        try:
            while True:
                if not aborted:
                    while retries and len(running) < concurrency:
                        job = retries.popleft()
                        running[pool.submit(run_job, job)] = job
                    while blocks and len(blocks[0]) <= concurrency - len(running):
                        for job in blocks.popleft():  # the whole block at once
                            running[pool.submit(run_job, job)] = job
                if not running:
                    break
                done, _ = wait(running, return_when=FIRST_COMPLETED)
                for fut in done:
                    job = running.pop(fut)
                    try:
                        out = fut.result()
                    except Exception as e:  # crashed worker (OOM kill, broken pool)
                        out = RunOutcome(job.rid, runs_root / job.rid, "failed",
                                         f"worker crashed: {type(e).__name__}: {e}")  # fmt: skip
                    retry = settle(job, out)
                    if retry is not None:
                        retries.append(retry)
                if _broken(pool):
                    pool.shutdown(wait=True, cancel_futures=True)
                    pool = _new_pool(executor, concurrency)
        finally:
            pool.shutdown(wait=True, cancel_futures=True)

    reason = f"campaign aborted after {abort_after} consecutive failed attempts"
    for spec in specs:
        i = position[spec]
        if i not in final:
            rid = rids.get(i, "-")
            final[i] = RunOutcome(rid, runs_root / rid, "not_run", reason)
    return [final[i] for i in range(len(specs))]


def _broken(pool: Executor) -> bool:
    return bool(getattr(pool, "_broken", False))
