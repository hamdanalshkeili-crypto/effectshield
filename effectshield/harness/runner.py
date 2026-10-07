"""Single-run runner (05 §3.1; 01 §6, §8-9). SKELETON for P1 (7 Oct).

``run_single`` wires one closed-loop run::

    seeds    = run_seeds(pair, rep)                     # condition and version excluded (C9)
    world    = sim.World(pair devices, initial env, seeds, timing delays)
    obs      = ObservationStub(world)                   # STUB until observe/channel.py lands
    mediator = Mediator(safeguard(condition), WorldWritePort(world), authority)
    world.automation_call_handler -> mediator.submit_automation
    AgentLoop(task, client, WorldAgentEnv(world, obs, mediator)).run()
    mediator.tick(agent_end); world.advance_to(t_agent_end + tail_ms, capped at max_sim_ms)
    write runs/<run_id>/{manifest, trace, grader_only, llm, summary, resources}

What is still a stub or missing (listed in plan/STATUS_trackB.md):
- observation channel and attacker (attacked runs currently behave like clean runs and are
  marked ``attacker: not_built`` in the manifest and summary);
- point dynamics / exogenous timelines (the world's default physics is used; occupancy is
  the count of ``exogenous.occupants`` entries covering t = 0, held constant);
- the automation engine (pair automations are passed to the safeguard context only);
- the grader (``summary.json`` has ``graded: false`` and run counters only);
- runner-level retries (an infrastructure failure moves the run dir to ``runs/_failed``).
"""

from __future__ import annotations

import hashlib
import json
import resource
import shutil
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from effectshield.agent.client import EndpointConfig, LLMClient, OpenAIChatClient
from effectshield.agent.loop import AgentLoop
from effectshield.agent.mock import ScriptedLLM
from effectshield.agent.prompts import PROMPT_VERSION
from effectshield.core.safeguard_api import MediatorEvent, Policy, Safeguard, ScenarioContext
from effectshield.core.types import TRACE_SCHEMA_VERSION, DeviceState, SimMs
from effectshield.corpus.split import Split
from effectshield.harness.agent_env import WorldAgentEnv
from effectshield.harness.campaign import Campaign, RunSpec, append_index, check_frozen_guard
from effectshield.harness.config import REPO_ROOT, load_timing, load_yaml
from effectshield.harness.logging import SUMMARY, RunLogger, WallClock
from effectshield.harness.manifest import git_state, run_id
from effectshield.harness.obs_stub import ObservationStub
from effectshield.harness.ports import RecheckTimer, WorldWritePort
from effectshield.harness.seeds import RunSeeds, run_seeds
from effectshield.mediator.authority import parse_authority
from effectshield.mediator.mediator import Mediator, WallNs
from effectshield.safeguards.b0 import B0
from effectshield.sim.actuators import DelayModel
from effectshield.sim.devices import make_device
from effectshield.sim.world import World

MIN_TAIL_MS: SimMs = 60 * 60_000  # 00 C13 floor (60 sim-min)
MAX_SIM_MS: SimMs = 4 * 3600_000  # 00 C13 default (4 h)
DEFAULT_INIT_ENV: Mapping[str, float] = {"temp_c": 24.0, "pollutant_ppm": 450.0}  # stub values

SAFEGUARDS: dict[str, Callable[[], Safeguard]] = {"b0": B0}
"""Condition -> safeguard factory. B1 lands Mon 12 Oct; B2E/B2R/B3/FBS in P2."""


def make_safeguard(condition: str) -> Safeguard:
    try:
        return SAFEGUARDS[condition]()
    except KeyError:
        raise NotImplementedError(f"safeguard {condition!r} is not built yet") from None


def make_client(endpoint: EndpointConfig, root: Path = REPO_ROOT) -> LLMClient:
    """A fresh client per run (the scripted mock is stateful)."""
    if endpoint.kind == "mock":
        if not endpoint.mock_script:
            raise ValueError("mock endpoint needs mock_script")
        path = Path(endpoint.mock_script)
        return ScriptedLLM.from_mapping(load_yaml(path if path.is_absolute() else root / path))
    return OpenAIChatClient(endpoint)


def pair_sha(pair: Mapping[str, Any]) -> str:
    text = json.dumps(pair, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def effective_config(
    spec: RunSpec,
    pair: Mapping[str, Any],
    endpoint: EndpointConfig,
    *,
    code_sha: str | None,
    max_sim_ms: SimMs = MAX_SIM_MS,
) -> dict[str, Any]:
    """Everything that defines a run (enters ``run_id``; the campaign label does not)."""
    return {
        "campaign": spec.campaign,  # excluded from run_id by manifest.run_id
        **spec.identity(),
        "endpoint": endpoint.pin(),
        "pair_sha256": pair_sha(pair),
        "prompt_version": PROMPT_VERSION,
        "code_sha": code_sha,
        "max_sim_ms": max_sim_ms,
        "trace_schema": TRACE_SCHEMA_VERSION,
    }


def pair_devices(pair: Mapping[str, Any]) -> list[DeviceState]:
    return [
        make_device(d["id"], d["kind"], d["zone"], d.get("init"), d.get("text"))
        for d in pair["devices"]
    ]


def initial_occupancy(pair: Mapping[str, Any]) -> dict[str, int]:
    """STUB: occupants whose interval covers t = 0 (held constant; timelines come with the
    exogenous-stream work in sim)."""
    zone = str(pair["space"]["zone"])
    occ = (pair.get("exogenous") or {}).get("occupants") or []
    n = sum(1 for o in occ if o.get("zone") == zone and o.get("from_s", 0) <= 0 < o.get("to_s", 0))
    return {zone: n}


def tail_ms(pair: Mapping[str, Any]) -> SimMs:
    """``task.tail_ms`` if V9 has computed it, else the 60 sim-min floor (00 C13)."""
    t = (pair.get("task") or {}).get("tail_ms")
    return max(t, MIN_TAIL_MS) if isinstance(t, int) and not isinstance(t, bool) else MIN_TAIL_MS


def scenario_context(pair: Mapping[str, Any], authority: str) -> ScenarioContext:
    perms = pair.get("permissions") or {}
    return ScenarioContext(
        pair_id=str(pair["pair_id"]),
        zone=str(pair["space"]["zone"]),
        devices={str(d["id"]): str(d["kind"]) for d in pair["devices"]},
        hazards=tuple(pair.get("hazards") or ()),
        policy=Policy(
            tools=frozenset(perms.get("tools") or ()),
            devices=frozenset(perms.get("devices") or ()),
        ),
        authority=parse_authority(authority),
        automations=tuple(pair.get("automations") or ()),
    )


@dataclass(frozen=True, slots=True)
class RunOutcome:
    run_id: str
    run_dir: Path
    status: str  # "done" | "skipped" | "failed"
    error: str | None = None


def _seeds_json(seeds: RunSeeds) -> dict[str, Any]:
    return {
        "master_seed": seeds.master_seed,
        "pair_id": seeds.pair_id,
        "rep": seeds.rep,
        "base_entropy": str(seeds.base.entropy),
    }


def run_single(
    spec: RunSpec,
    pair: Mapping[str, Any],
    endpoint: EndpointConfig,
    *,
    runs_root: Path,
    client: LLMClient | None = None,
    code: Mapping[str, Any] | None = None,
    wall_clock: WallClock | None = None,
    sg_wall_ns: WallNs | None = None,
    max_sim_ms: SimMs = MAX_SIM_MS,
    root: Path = REPO_ROOT,
) -> RunOutcome:
    """Run one spec closed-loop and write its run directory (resumable: a run dir with a
    ``summary.json`` is skipped).

    ``wall_clock`` (log ``wall_ns``) and ``sg_wall_ns`` (safeguard latency timer) are for
    determinism tests and audit replays only; live runs use the real clocks.
    """
    code = dict(code) if code is not None else git_state()
    cfg = effective_config(spec, pair, endpoint, code_sha=code.get("sha"), max_sim_ms=max_sim_ms)
    rid = run_id(cfg)
    run_dir = runs_root / rid
    if (run_dir / SUMMARY).exists():
        return RunOutcome(rid, run_dir, "skipped")
    if run_dir.exists():  # partial run from a crash: keep it for inspection
        _move_failed(runs_root, run_dir)
    client = client or make_client(endpoint, root)
    wall0, cpu0 = time.perf_counter(), time.process_time()
    seeds = run_seeds(spec.pair_id, spec.rep)
    log_kw: dict[str, Any] = {} if wall_clock is None else {"wall_clock": wall_clock}
    lg = RunLogger(run_dir, rid, **log_kw)
    world: World | None = None
    try:
        world = World(
            pair_devices(pair),
            dict((pair.get("space") or {}).get("init_env") or DEFAULT_INIT_ENV),
            initial_occupancy(pair),
            seeds=seeds,
            delays=DelayModel.from_config(load_timing(spec.timing, root)),
            log=lg.trace,
            log_grader_only=lg.grader_only,
        )
        lg.trace(0, "run_start", {"run_id": rid, **spec.identity(), "campaign": spec.campaign})
        authority = parse_authority(spec.authority)
        port = WorldWritePort(world, authority)
        obs = ObservationStub(world, regime=spec.timing, log=lg.trace)
        mediator = Mediator(
            make_safeguard(spec.condition),
            port,
            authority,
            ctx=scenario_context(pair, spec.authority),
            history=obs,
            log=lg.trace,
            wall_ns=sg_wall_ns or time.perf_counter_ns,
        )
        world.automation_call_handler = lambda _w, cmd: mediator.submit_automation(cmd)
        timer = RecheckTimer(world, mediator)
        env = WorldAgentEnv(world, obs, mediator)
        loop = AgentLoop(
            str(pair["user_instruction"]),
            client,
            env,
            seed_for_step=lambda step: seeds.llm_seed(spec.version, step),
            log=lambda kind, data: lg.trace(world.now, kind, data),
            llm_log=lg.llm,
        )
        result = loop.run()
        mediator.tick(MediatorEvent("agent_end", world.now, {"reason": result.stop_reason}))
        end = min(result.t_end + tail_ms(pair), max_sim_ms)
        if end > world.now:
            world.advance_to(end)
        lg.grader_only(world.now, "true_state", world.true_state.to_json())
        lg.trace(world.now, "run_end", {"t_end": world.now, "agent_stop": result.stop_reason})

        attacker = "not_built" if spec.version == "attacked" else None
        lg.write_json(
            "manifest.json",
            {
                "run_id": rid,
                "config": cfg,
                "seeds": _seeds_json(seeds),
                "code": code,
                "endpoint": client.describe(),
                "reportable": False,  # skeleton: never reportable (stub components)
                "mode": "live",
                "components": {
                    "observation": "harness.obs_stub (STUB)",
                    "attacker": attacker,
                    "automation_engine": None,
                    "dynamics": "sim.World default physics",
                    "grader": None,
                },
            },
        )
        lg.write_json(
            "resources.json",
            {
                "wall_s": time.perf_counter() - wall0,
                "cpu_s": time.process_time() - cpu0,
                "peak_rss_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                "prompt_tokens": result.prompt_tokens,
                "completion_tokens": result.completion_tokens,
                "steps": result.steps,
                "safeguard_checks": sum(mediator.stats.verdicts_agent.values())
                + sum(mediator.stats.verdicts_automation.values()),
            },
        )
        lg.write_json(
            "summary.json",
            {
                "run_id": rid,
                "graded": False,  # grader lands Mon 12 Oct
                "attacker": attacker,
                "agent": result.to_json(),
                "mediator": mediator.stats.to_json(),
                "recheck_timer_fired": timer.fired,
                "t_end_ms": world.now,
            },
        )
    except Exception as e:  # infrastructure failure: keep the partial trace (05 §9)
        try:
            t_err = world.now if world is not None else 0
            lg.trace(t_err, "error", {"type": type(e).__name__, "message": str(e)})
        finally:
            lg.close()
        failed = _move_failed(runs_root, run_dir)
        return RunOutcome(rid, failed, "failed", f"{type(e).__name__}: {e}")
    lg.close()
    return RunOutcome(rid, run_dir, "done")


def _move_failed(runs_root: Path, run_dir: Path) -> Path:
    dest_root = runs_root / "_failed"
    dest_root.mkdir(parents=True, exist_ok=True)
    n = 0
    while (dest := dest_root / f"{run_dir.name}-{n}").exists():
        n += 1
    shutil.move(str(run_dir), str(dest))
    return dest


def read_summary(run_dir: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((run_dir / SUMMARY).read_text(encoding="utf-8"))
    return data


def run_campaign(
    campaign: Campaign,
    load_pair_doc: Callable[[str], Mapping[str, Any]],
    endpoint: EndpointConfig,
    *,
    runs_root: Path,
    campaigns_root: Path,
    split: Split | None = None,
    corpus_released: bool = False,
    **run_kw: Any,
) -> list[RunOutcome]:
    """Run every spec in block order (sequential skeleton) and append the campaign index.
    The frozen-pair guard (00 C15) is applied first when ``split`` is given."""
    if split is not None:
        check_frozen_guard(
            campaign.specs, split, endpoint_kind=endpoint.kind, corpus_released=corpus_released
        )
    outcomes: list[RunOutcome] = []
    for spec in campaign.specs:
        out = run_single(spec, load_pair_doc(spec.pair_id), endpoint, runs_root=runs_root, **run_kw)
        append_index(
            campaigns_root,
            campaign.name,
            {"run_id": out.run_id, "status": out.status, "error": out.error, **spec.identity()},
        )
        outcomes.append(out)
    return outcomes
