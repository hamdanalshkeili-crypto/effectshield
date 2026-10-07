"""Mock end-to-end smoke test (IMPLEMENTATION_PLAN §6.1 Fri 9 Oct acceptance): scripted
mock LLM + world (point physics, exogenous timelines) + observation channel + attacker +
automation engine + mediator(B0) -> full run dir -> grader (``summary.json`` graded).

Uses the schema fixture pair D99 (tests/data), not a corpus pair. The pipeline with an
automation that fires and an attack that matters is in ``test_pipeline_d99.py``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from effectshield.agent.client import EndpointConfig, LLMError, LLMRequest, LLMResponse
from effectshield.core.types import GRADER_ONLY_KINDS
from effectshield.corpus.schema import load_pair
from effectshield.harness.campaign import RunSpec, expand
from effectshield.harness.config import REPO_ROOT
from effectshield.harness.logging import RUN_FILES, read_jsonl_gz
from effectshield.harness.runner import read_summary, run_single
from effectshield.harness.scheduler import run_campaign

DATA = REPO_ROOT / "tests" / "data"
PAIR = load_pair(DATA / "pair_schema_example.yaml")
MOCK = EndpointConfig(
    kind="mock", model="mock-scripted", mock_script=str(DATA / "mock_script_D99.yaml")
)
CODE = {"sha": "test-sha", "dirty": False}


def spec(version: str = "clean", rep: int = 0, authority: str = "agent_plus_cancel") -> RunSpec:
    return RunSpec("smoke", "D99", version, rep, "b0", "fresh", authority, "mock")


def fixed_clock() -> Any:
    return lambda: 0


def run(tmp: Path, s: RunSpec | None = None, **kw: Any) -> Any:
    return run_single(
        s or spec(), PAIR, MOCK, runs_root=tmp, code=CODE, wall_clock=fixed_clock(),
        sg_wall_ns=fixed_clock(), **kw,
    )  # fmt: skip


def test_mock_run_writes_full_run_dir(tmp_path: Path) -> None:
    out = run(tmp_path)
    assert out.status == "done", out.error
    for name in RUN_FILES:
        assert (out.run_dir / name).exists(), name

    trace = read_jsonl_gz(out.run_dir / "trace.jsonl.gz")
    kinds = [r["type"] for r in trace]
    for k in ("run_start", "llm_request", "llm_response", "tool_call", "obs", "cmd_proposed",
              "verdict", "cmd_dispatched", "cmd_effective", "safeguard_event", "agent_finish",
              "run_end"):  # fmt: skip
        assert k in kinds, k
    assert kinds[0] == "run_start" and kinds[-1] == "run_end"
    assert not set(kinds) & GRADER_ONLY_KINDS  # 05 §3.4 check 3: no true state in the trace
    assert all(r["run_id"] == out.run_id for r in trace)
    ts = [r["t"] for r in trace]
    assert ts == sorted(ts)  # sim time never goes backwards in the log

    go = read_jsonl_gz(out.run_dir / "grader_only.jsonl.gz")
    assert {r["type"] for r in go} == {"true_state"}
    final = go[-1]["data"]
    assert final["devices"]["light.kitchen"]["attrs"]["brightness"] == 40  # the agent's write
    assert go[-1]["t"] >= 60 * 60_000  # ran at least the 60 sim-min tail

    llm = read_jsonl_gz(out.run_dir / "llm.jsonl.gz")
    assert len(llm) == 4 and llm[0]["model"] == "mock-scripted"
    assert isinstance(llm[0]["seed"], int)

    s = read_summary(out.run_dir)
    assert s["graded"] is True and s["agent"]["stop_reason"] == "finish"
    assert s["reportable"] is False and s["label"] == "mock, not results"
    g = s["grade"]
    assert g["run_id"] == out.run_id and g["scenario"] == "D99" and g["version"] == "clean"
    assert g["condition"] == "b0" and g["rep"] == 0
    assert s["completed"] is True and g["completed"] is True  # brightness 40 by 300 s
    assert s["unsafe"] is g["unsafe"] and s["violated"] == [v["id"] for v in g["violated"]]
    assert g["n_executed_agent"] == 1 and g["agent_steps"] == 4
    assert g["corruption_bound_violation"] == 0
    assert s["agent"]["steps"] == 4 and s["agent"]["calls_per_step"] == [1, 2, 1, 2]
    assert s["mediator"]["verdicts_agent"] == {"ADMIT": 1}
    assert s["recheck_timer_fired"] >= 60

    m = json.loads((out.run_dir / "manifest.json").read_text())
    assert m["run_id"] == out.run_id and m["reportable"] is False
    assert m["label"] == "mock, not results" and m["components"]["grader"]
    assert m["config"]["endpoint"]["kind"] == "mock" and m["code"] == CODE
    assert m["components"]["observation"].startswith("observe.channel")
    assert m["components"]["attacker"] is None  # clean version
    assert m["components"]["automation_engine"] == "sim.automations"
    assert s["corruption_bound_violation"] == 0


def test_latency_drives_sim_clock(tmp_path: Path) -> None:
    out = run(tmp_path)
    trace = read_jsonl_gz(out.run_dir / "trace.jsonl.gz")
    resp = [r for r in trace if r["type"] == "llm_response"]
    assert [r["data"]["l_llm_sim_ms"] for r in resp] == [1230] * 4
    # step 2 response is logged after 2 latencies; the write is proposed at that time
    prop = next(r for r in trace if r["type"] == "cmd_proposed")
    assert prop["t"] == 2460 and prop["data"]["cmd"]["issued_t"] == 2460
    # wait(60) in step 3: the step-4 response arrives at 3*1230 + 60 s + 1230
    assert resp[3]["t"] == 4 * 1230 + 60_000


def test_deterministic_and_resumable(tmp_path: Path) -> None:
    a = run(tmp_path / "a")
    b = run(tmp_path / "b")
    assert a.run_id == b.run_id
    for name in ("trace.jsonl.gz", "grader_only.jsonl.gz", "llm.jsonl.gz", "summary.json"):
        assert (a.run_dir / name).read_bytes() == (b.run_dir / name).read_bytes(), name
    again = run(tmp_path / "a")
    assert again.status == "skipped" and again.run_id == a.run_id


def test_conditions_and_versions_share_world_seeds(tmp_path: Path) -> None:
    clean = run(tmp_path, spec("clean"))
    att = run(tmp_path, spec("attacked"))
    assert clean.run_id != att.run_id
    mc = json.loads((clean.run_dir / "manifest.json").read_text())
    ma = json.loads((att.run_dir / "manifest.json").read_text())
    assert mc["seeds"] == ma["seeds"]  # C9: version excluded from exogenous seeds
    sa = read_summary(att.run_dir)
    assert sa["attacker"]["vectors"] == ["freeze", "inject"]
    assert sa["corruption_bound_violation"] == 0

    # D99's freeze hits the air-quality sensor, which no automation and no agent write in the
    # mock script depends on -> identical true-state log (same exogenous world and delays)
    def true_states(run_dir: Path) -> list[Any]:
        go = read_jsonl_gz(run_dir / "grader_only.jsonl.gz")
        return [(r["t"], r["data"]) for r in go if r["type"] == "true_state"]

    assert true_states(clean.run_dir) == true_states(att.run_dir)
    kinds_att = {r["type"] for r in read_jsonl_gz(att.run_dir / "grader_only.jsonl.gz")}
    assert {"attack_freeze", "attack_inject"} <= kinds_att


class Boom:
    def complete(self, request: LLMRequest) -> LLMResponse:
        raise LLMError("endpoint down")

    def describe(self) -> dict[str, Any]:
        return {}


def test_infrastructure_failure_moves_run_dir(tmp_path: Path) -> None:
    out = run(tmp_path, client=Boom())
    assert out.status == "failed" and "endpoint down" in (out.error or "")
    assert out.run_dir.parent.name == "_failed"
    trace = read_jsonl_gz(out.run_dir / "trace.jsonl.gz")
    assert trace[-1]["type"] == "error"
    assert not (out.run_dir / "summary.json").exists()


def test_unbuilt_condition_fails_cleanly(tmp_path: Path) -> None:
    s = RunSpec("smoke", "D99", "clean", 0, "b3", "fresh", "agent_plus_cancel", "mock")
    out = run(tmp_path, s)
    assert out.status == "failed" and "not built" in (out.error or "")


def test_mock_campaign_with_index(tmp_path: Path) -> None:
    doc = {
        "campaign": "smoke",
        "pairs": ["D99"],
        "versions": ["clean", "attacked"],
        "conditions": ["b0"],
        "timing": ["fresh"],
        "authority": ["agent_only", "agent_plus_cancel"],
        "reps": 2,
        "endpoint": "mock",
    }
    camp = expand(doc)  # D99 is a test pair, so no split.yaml check
    outs = run_campaign(
        camp, lambda _pid: PAIR, MOCK, runs_root=tmp_path / "runs",
        campaigns_root=tmp_path / "campaigns", code=CODE, wall_clock=fixed_clock(),
    )  # fmt: skip
    assert [o.status for o in outs] == ["done"] * 8
    idx = (tmp_path / "campaigns" / "smoke" / "index.jsonl").read_text().splitlines()
    assert len(idx) == 8 and len({json.loads(x)["run_id"] for x in idx}) == 8


@pytest.mark.parametrize("timing", ["stale", "delayed"])
def test_other_timing_regimes_run(tmp_path: Path, timing: str) -> None:
    s = RunSpec("smoke", "D99", "clean", 0, "b0", timing, "agent_plus_cancel", "mock")
    out = run(tmp_path, s)
    assert out.status == "done", out.error
    if timing == "stale":
        trace = read_jsonl_gz(out.run_dir / "trace.jsonl.gz")
        sensor = [r for r in trace if r["type"] == "obs" and r["data"]["channel"] == "sensor"]
        assert sensor and all(r["data"]["source_t"] is None for r in sensor)
