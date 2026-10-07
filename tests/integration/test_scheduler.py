"""Campaign scheduler (harness/scheduler.py): bounded same-seed retries of infrastructure
failures (GATE.md §1), concurrency with paired blocks starting together (05 §4.3), resume,
circuit breaker, resources.json. Fake endpoints only, no network."""

from __future__ import annotations

import json
import threading
import time
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from effectshield.agent.client import LLMClient
from effectshield.harness.campaign import Campaign, CampaignError, RunSpec
from effectshield.harness.campaign_cli import Prepared, main, prepare
from effectshield.harness.config import REPO_ROOT
from effectshield.harness.manifest import run_id
from effectshield.harness.runner import RunOutcome, default_client, effective_config
from effectshield.harness.scheduler import failed_attempts, run_campaign
from tests.integration.flakyutil import FAKE_ENDPOINT, USAGE, flaky_factory

GATE = REPO_ROOT / "configs" / "campaigns" / "dev_b0_gate.yaml"
CODE = {"sha": "test", "dirty": False}


def prep(**over: Any) -> Prepared:
    doc = {"pairs": ["D03"], "versions": ["clean"], "reps": 1, **over}
    return prepare(GATE, endpoint_name="mock_witness", doc_overrides=doc)


def index(tmp: Path, p: Prepared) -> list[dict[str, Any]]:
    path = tmp / "camp" / p.campaign.name / "index.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines()]


def run_fake(tmp: Path, p: Prepared, fail: dict[str, int], **kw: Any) -> list[RunOutcome]:
    (tmp / "state").mkdir(exist_ok=True)
    return run_campaign(
        p.campaign, lambda pid: p.pairs[pid], FAKE_ENDPOINT,
        runs_root=tmp / "runs", campaigns_root=tmp / "camp", split=p.split, code=CODE,
        client_factory=partial(flaky_factory, tmp / "state", fail), **kw,
    )  # fmt: skip


def manifest(out: RunOutcome) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((out.run_dir / "manifest.json").read_text())
    return data


def test_flaky_run_is_retried_with_the_same_seed_and_logged(tmp_path: Path) -> None:
    p = prep()
    (out,) = run_fake(tmp_path, p, {"D03-clean-0": 2})
    assert out.status == "done", out.error
    idx = index(tmp_path, p)
    assert [(r["attempt"], r["status"]) for r in idx] == [(1, "failed"), (2, "failed"),
                                                          (3, "done")]  # fmt: skip
    assert {r["run_id"] for r in idx} == {out.run_id}  # same spec, same run id, same seeds
    assert all(r["concurrency"] == 1 and "503" in (r["error"] or "503") for r in idx)
    assert failed_attempts(tmp_path / "runs", out.run_id) == 2
    m = manifest(out)
    assert m["execution"] == {"concurrency": 1, "executor": "inline", "attempt": 3,
                              "max_reruns": 2, "rss_scope": "process", "block_size": 1}  # fmt: skip
    assert m["seeds"]["rep"] == 0
    res = json.loads((out.run_dir / "resources.json").read_text())
    assert res["llm"]["requests"] == 1 and res["llm"]["prompt_tokens"] == USAGE["prompt_tokens"]
    assert res["llm"]["completion_tokens"] == 30 and res["llm"]["cached_prompt_tokens"] == 1024
    assert res["llm"]["latency_ms"]["n"] == 1 and res["llm"]["latency_ms"]["p50"] >= 0
    assert res["cpu_s"] > 0 and res["peak_rss_kb"] > 0 and res["steps"] == 1
    assert res["sim_ms"] > 0


def test_retry_budget_is_bounded_and_survives_a_rerun_of_the_command(tmp_path: Path) -> None:
    p = prep()
    (out,) = run_fake(tmp_path, p, {"D03-clean-0": -1})
    assert out.status == "failed" and "503" in (out.error or "")
    assert [r["attempt"] for r in index(tmp_path, p)] == [1, 2, 3]  # 1 + 2 reruns (GATE.md §1)
    assert failed_attempts(tmp_path / "runs", out.run_id) == 3
    (again,) = run_fake(tmp_path, p, {"D03-clean-0": 0})  # endpoint healthy now: still no run
    assert again.status == "failed" and "retry budget used" in (again.error or "")
    assert index(tmp_path, p)[-1]["status"] == "not_run"
    (more,) = run_fake(tmp_path, p, {"D03-clean-0": 0}, max_reruns=3)  # explicit, logged
    assert more.status == "done" and manifest(more)["execution"]["attempt"] == 4


def test_circuit_breaker_stops_starting_runs(tmp_path: Path) -> None:
    p = prep(pairs=["D01", "D02", "D03", "D05"])
    outs = run_fake(tmp_path, p, {f"{k}-clean-0": -1 for k in ("D01", "D02", "D03", "D05")},
                    max_reruns=0, abort_after=2)  # fmt: skip
    assert sorted(o.status for o in outs) == ["failed", "failed", "not_run", "not_run"]
    assert len(index(tmp_path, p)) == 2
    assert all(o.run_id != "-" for o in outs)


def test_interrupted_attempt_counts_and_is_resumed(tmp_path: Path) -> None:
    p = prep()
    spec = p.campaign.specs[0]
    rid = run_id(effective_config(spec, p.pairs["D03"], FAKE_ENDPOINT, code_sha="test"))
    (tmp_path / "runs" / rid).mkdir(parents=True)
    (tmp_path / "runs" / rid / "trace.jsonl.gz").write_bytes(b"partial")
    (out,) = run_fake(tmp_path, p, {})
    assert out.status == "done" and out.run_id == rid
    assert [(r["attempt"], r["status"]) for r in index(tmp_path, p)] == [(1, "failed"),
                                                                         (2, "done")]  # fmt: skip
    (again,) = run_fake(tmp_path, p, {})
    assert again.status == "skipped"


def test_concurrency_process_workers_match_sequential(tmp_path: Path) -> None:
    """Mock witness, real dev pairs: the graded outcomes and run ids do not depend on the
    concurrency; each run had its own process (rss_scope run)."""
    p = prepare(GATE, endpoint_name="mock_witness",
                doc_overrides={"pairs": ["D03", "D04"], "reps": 1})  # fmt: skip

    def go(root: Path, n: int) -> list[RunOutcome]:
        return run_campaign(p.campaign, lambda pid: p.pairs[pid], p.endpoint,
                            runs_root=root / "runs", campaigns_root=root / "camp",
                            split=p.split, code=CODE, concurrency=n)  # fmt: skip

    seq, par = go(tmp_path / "a", 1), go(tmp_path / "b", 2)
    assert [o.status for o in par] == ["done"] * 4
    assert [o.run_id for o in seq] == [o.run_id for o in par]
    for a, b in zip(seq, par, strict=True):
        sa = json.loads((a.run_dir / "summary.json").read_text())
        sb = json.loads((b.run_dir / "summary.json").read_text())
        assert (sa["violated"], sa["completed"]) == (sb["violated"], sb["completed"])
        ex = manifest(b)["execution"]
        assert ex["concurrency"] == 2 and ex["executor"] == "process"
        assert ex["rss_scope"] == "run"
    idx = [
        json.loads(x)
        for x in (tmp_path / "b" / "camp" / p.campaign.name / "index.jsonl")
        .read_text()
        .splitlines()
    ]
    assert {r["concurrency"] for r in idx} == {2}  # fmt: skip


def test_flaky_retry_in_a_process_worker(tmp_path: Path) -> None:
    p = prep(pairs=["D03", "D04"])
    outs = run_fake(tmp_path, p, {"D04-clean-0": 1}, concurrency=2)
    assert [o.status for o in outs] == ["done", "done"]
    d04 = [r for r in index(tmp_path, p) if r["pair_id"] == "D04"]
    assert [(r["attempt"], r["status"]) for r in d04] == [(1, "failed"), (2, "done")]


class Recorder:
    """Client factory (threads only) that records when each run starts and how many run."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.starts: list[RunSpec] = []
        self.active = 0
        self.max_active = 0

    def __call__(self, endpoint: Any, spec: RunSpec, pair: Any, root: Path) -> LLMClient:
        inner = default_client(endpoint, spec, pair, root)
        rec = self

        class Slow:
            def complete(self, request: Any) -> Any:
                if request.step == 1:
                    with rec.lock:
                        rec.starts.append(spec)
                        rec.active += 1
                        rec.max_active = max(rec.max_active, rec.active)
                    time.sleep(0.05 if spec.condition == "b0" else 0.15)
                    with rec.lock:
                        rec.active -= 1
                return inner.complete(request)

            def describe(self) -> dict[str, Any]:
                return inner.describe()

        return Slow()


def test_paired_blocks_start_together_and_in_block_order(tmp_path: Path) -> None:
    p = prepare(GATE, endpoint_name="mock_witness",
                doc_overrides={"pairs": ["D01", "D03"], "conditions": ["b0", "b1"],
                               "reps": 1})  # fmt: skip
    rec = Recorder()
    outs = run_campaign(p.campaign, lambda pid: p.pairs[pid], p.endpoint,
                        runs_root=tmp_path / "runs", campaigns_root=tmp_path / "camp",
                        split=p.split, code=CODE, concurrency=3, executor="thread",
                        client_factory=rec, sg_wall_ns=lambda: 0)  # fmt: skip
    assert [o.status for o in outs] == ["done"] * 8
    order = [b[0].block_key for b in p.campaign.blocks]
    started = [s.block_key for s in rec.starts]
    # the two conditions of a block start one after the other, blocks in campaign order
    assert started == [k for k in order for _ in range(2)]
    assert rec.max_active <= 3
    # a block larger than the concurrency cannot start together: refused (N > 1 only)
    big = Campaign("big", "mock_witness", (tuple(
        RunSpec("big", "D03", "clean", 0, c, "fresh", "agent_plus_cancel", "mock_witness")
        for c in ("b0", "b1", "b2e")),))  # fmt: skip
    with pytest.raises(CampaignError, match="start together"):
        run_campaign(big, lambda pid: p.pairs[pid], p.endpoint, runs_root=tmp_path / "r2",
                     campaigns_root=tmp_path / "c2", code=CODE, concurrency=2)  # fmt: skip


def test_cli_refuses_to_resume_at_another_concurrency(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    label = "dev_b0_gate-mock_witness"
    (tmp_path / "c" / label).mkdir(parents=True)
    (tmp_path / "c" / label / "index.jsonl").write_text(
        json.dumps({"run_id": "x", "status": "done", "concurrency": 4}) + "\n"
    )
    args = [str(GATE), "--endpoint", "mock_witness", "--runs-root", str(tmp_path / "r"),
            "--campaigns-root", str(tmp_path / "c"), "--dry-run"]  # fmt: skip
    assert main(args) == 2
    assert "concurrency [4]" in capsys.readouterr().err
    assert main([*args, "--concurrency", "4"]) == 0
    assert main([*args, "--allow-concurrency-change"]) == 0
