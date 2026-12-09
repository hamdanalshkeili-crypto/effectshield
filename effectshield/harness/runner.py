"""Single-run runner (05 §3.1; 01 §6, §8-9).

``run_single`` wires one closed-loop run::

    seeds    = run_seeds(pair, rep)                     # condition and version excluded (C9)
    sim      = build_sim(pair, version, timing, seeds)  # harness/simsetup.py:
               World (point physics, true params, exogenous timelines, actuator delays)
               + ObservationChannel (sensors, regime, hub) + Attacker (attacked only)
               + AutomationEngine (triggers on the hub view, fed in phase 3)
    mediator = Mediator(safeguard(condition), WorldWritePort(world), authority, history=channel)
    world.automation_call_handler -> mediator.submit_automation
    hub obs change / automation lifecycle -> mediator.tick (phase 6, RecheckTriggers)
    AgentLoop(task, client, WorldAgentEnv(world, channel, mediator)).run()
    mediator.tick(agent_end); world.advance_to(t_agent_end + tail_ms, capped at max_sim_ms)
    write runs/<run_id>/{manifest, trace, grader_only, llm, resources}; close the logs
    report = grader.grade_run_dir(run_dir, pair)        # reads the closed files
    write runs/<run_id>/summary.json (graded: true, grade: GradeReport) -- written last, so
    a run dir with a summary is complete (resume skips it)

Every run is ``reportable: false`` in P1. Mock-endpoint runs also carry
``label: "mock, not results"`` in the manifest and the summary.

An infrastructure failure moves the run dir to ``runs/_failed/<run_id>-<n>``; campaign-level
retries (same seed, bounded), concurrency and paired-block scheduling are in
``harness/scheduler.py``. ``resources.json`` comes from ``harness/resources.py``.
"""

from __future__ import annotations

import hashlib
import json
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
from effectshield.belief.site import SiteModel
from effectshield.core.safeguard_api import MediatorEvent, Policy, Safeguard, ScenarioContext
from effectshield.core.types import TRACE_SCHEMA_VERSION, DelayEstimate, SimMs
from effectshield.grader.grade import GradeReport, grade_run_dir
from effectshield.harness.agent_env import WorldAgentEnv
from effectshield.harness.campaign import RunSpec
from effectshield.harness.config import REPO_ROOT, load_yaml
from effectshield.harness.logging import SUMMARY, RunLogger, WallClock
from effectshield.harness.manifest import git_state, run_id
from effectshield.harness.mock_scripts import MOCK_LABEL, MOCK_WITNESS, witness_script_for
from effectshield.harness.ports import RecheckTimer, RecheckTriggers, WorldWritePort
from effectshield.harness.resources import run_resources
from effectshield.harness.rg_setup import build_rg, load_rg_config, rg_pin
from effectshield.harness.seeds import RunSeeds, run_seeds
from effectshield.harness.simsetup import SimBundle, build_sim
from effectshield.harness.site import build_site, load_effect_config
from effectshield.mediator.authority import parse_authority
from effectshield.mediator.mediator import Mediator, WallNs
from effectshield.safeguards.b0 import B0
from effectshield.safeguards.b1 import B1
from effectshield.safeguards.b2e import B2E
from effectshield.safeguards.b2r import B2R
from effectshield.safeguards.b3 import B3
from effectshield.safeguards.common.engine import EffectSafeguard
from effectshield.safeguards.fbs import FBS
from effectshield.safeguards.rg import RG

MIN_TAIL_MS: SimMs = 60 * 60_000  # 00 C13 floor (60 sim-min)
MAX_SIM_MS: SimMs = 4 * 3600_000  # 00 C13 default (4 h)

SAFEGUARDS: dict[str, Callable[[], Safeguard]] = {"b0": B0, "b1": B1}
"""Condition -> factory for the safeguards that need no site model. B1 uses the global
``configs/safeguards/b1_rules.yaml`` (placeholder thresholds, pending Q18)."""

EFFECT_SAFEGUARDS: dict[str, type[EffectSafeguard]] = {
    "b2e": B2E,
    "b2r": B2R,
    "b3": B3,
    "fbs": FBS,
}
"""Effect-based safeguards: built with the site model (``harness/site.py``) and the shared
settings ``configs/safeguards/effect_v0.yaml``."""

LLM_SAFEGUARDS: frozenset[str] = frozenset({"rg"})
"""Safeguards that call the run's endpoint (EXT1 ``rg``: one contextualisation per run). They
are built by ``run_single`` with ``harness/rg_setup.build_rg``, not by ``make_safeguard``."""


def make_safeguard(
    condition: str,
    *,
    site: SiteModel | None = None,
    cfg: Mapping[str, Any] | None = None,
) -> Safeguard:
    if condition in SAFEGUARDS:
        return SAFEGUARDS[condition]()
    if condition in EFFECT_SAFEGUARDS:
        return EFFECT_SAFEGUARDS[condition](site, cfg)
    if condition in LLM_SAFEGUARDS:
        raise ValueError(f"safeguard {condition!r} needs the run's endpoint: use build_rg")
    raise NotImplementedError(f"safeguard {condition!r} is not built yet")


def delay_estimates(site: SiteModel) -> dict[tuple[str, str], DelayEstimate]:
    """Actuator delay ranges per (device, action) for the mediator's pending effects."""
    out: dict[tuple[str, str], DelayEstimate] = {}
    for kind, device, action in (
        ("fan", site.fan_id, "set_fan"),
        ("thermostat", site.thermostat_id, "set_thermostat"),
    ):
        if device is not None and kind in site.delays:
            out[(device, action)] = DelayEstimate(device, action, site.delays[kind])
    return out


def make_client(
    endpoint: EndpointConfig,
    root: Path = REPO_ROOT,
    *,
    pair: Mapping[str, Any] | None = None,
    version: str | None = None,
    corpus: str = "",
) -> LLMClient:
    """A fresh client per run (the scripted mock is stateful).

    ``mock_script: witness`` derives the script from the pair's witness for ``version``
    (``harness/mock_scripts.py``; ``corpus`` = extra dev corpus folder of the witnesses);
    any other value is the path of a ScriptedLLM YAML.
    """
    if endpoint.kind == "mock":
        if not endpoint.mock_script:
            raise ValueError("mock endpoint needs mock_script")
        if endpoint.mock_script == MOCK_WITNESS:
            if pair is None or version is None:
                raise ValueError("mock_script: witness needs the pair and the version")
            return ScriptedLLM.from_mapping(
                witness_script_for(pair, version, root / "corpus", corpus)
            )
        path = Path(endpoint.mock_script)
        return ScriptedLLM.from_mapping(load_yaml(path if path.is_absolute() else root / path))
    return OpenAIChatClient(endpoint)


ClientFactory = Callable[[EndpointConfig, RunSpec, Mapping[str, Any], Path], LLMClient]
"""``factory(endpoint, spec, pair, root) -> client``, one fresh client per run attempt. Must
be picklable (a module-level function or ``functools.partial`` of one) for process workers."""


def default_client(
    endpoint: EndpointConfig, spec: RunSpec, pair: Mapping[str, Any], root: Path
) -> LLMClient:
    return make_client(endpoint, root, pair=pair, version=spec.version, corpus=spec.corpus)


def pair_sha(pair: Mapping[str, Any]) -> str:
    text = json.dumps(pair, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def with_sg_params(cfg: Mapping[str, Any], spec: RunSpec) -> dict[str, Any]:
    """The effect config with the spec's tuning override merged into its condition's section."""
    out = dict(cfg)
    if spec.sg_params:
        section = spec.condition
        out[section] = {**dict(cfg.get(section) or {}), **json.loads(spec.sg_params)}
    return out


def effective_config(
    spec: RunSpec,
    pair: Mapping[str, Any],
    endpoint: EndpointConfig,
    *,
    code_sha: str | None,
    max_sim_ms: SimMs = MAX_SIM_MS,
    root: Path = REPO_ROOT,
) -> dict[str, Any]:
    """Everything that defines a run (enters ``run_id``; the campaign label does not).
    ``rg`` runs add an ``rg`` entry (prompt version and settings, EXT1); other conditions
    are unchanged, so their run ids are too."""
    out = {
        "campaign": spec.campaign,  # excluded from run_id by manifest.run_id
        **spec.identity(),
        "endpoint": endpoint.pin(),
        "pair_sha256": pair_sha(pair),
        "prompt_version": PROMPT_VERSION,
        "code_sha": code_sha,
        "max_sim_ms": max_sim_ms,
        "trace_schema": TRACE_SCHEMA_VERSION,
    }
    if spec.condition == "rg":
        out["rg"] = rg_pin(load_rg_config(spec.sg_params, root), endpoint, root)
    return out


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
    client_factory: ClientFactory | None = None,
    rg_client: LLMClient | None = None,
    execution: Mapping[str, Any] | None = None,
    code: Mapping[str, Any] | None = None,
    wall_clock: WallClock | None = None,
    sg_wall_ns: WallNs | None = None,
    max_sim_ms: SimMs = MAX_SIM_MS,
    root: Path = REPO_ROOT,
) -> RunOutcome:
    """Run one spec closed-loop and write its run directory (resumable: a run dir with a
    ``summary.json`` is skipped).

    ``rg_client`` replaces the ``rg`` contextualisation client (tests); by default it is built
    from ``endpoint`` (``harness/rg_setup.py``).

    ``wall_clock`` (log ``wall_ns``) and ``sg_wall_ns`` (safeguard latency timer) are for
    determinism tests and audit replays only; live runs use the real clocks. ``execution``
    (concurrency, attempt, executor, ``rss_scope``) is recorded in the manifest; it does not
    enter ``run_id``.
    """
    code = dict(code) if code is not None else git_state()
    cfg = effective_config(
        spec, pair, endpoint, code_sha=code.get("sha"), max_sim_ms=max_sim_ms, root=root
    )
    rid = run_id(cfg)
    run_dir = runs_root / rid
    if (run_dir / SUMMARY).exists():
        return RunOutcome(rid, run_dir, "skipped")
    if run_dir.exists():  # partial run from a crash: keep it for inspection
        move_failed(runs_root, run_dir)
    if client is None:
        client = (client_factory or default_client)(endpoint, spec, pair, root)
    execution = dict(execution or {})
    wall0, cpu0 = time.perf_counter(), time.thread_time()
    seeds = run_seeds(spec.pair_id, spec.rep)
    log_kw: dict[str, Any] = {} if wall_clock is None else {"wall_clock": wall_clock}
    lg = RunLogger(run_dir, rid, **log_kw)
    label = MOCK_LABEL if endpoint.kind == "mock" else None
    sim: SimBundle | None = None
    try:
        lg.trace(0, "run_start", {"run_id": rid, **spec.identity(), "campaign": spec.campaign})
        sim = build_sim(
            pair,
            version=spec.version,
            timing=spec.timing,
            seeds=seeds,
            root=root,
            log=lg.trace,
            log_grader_only=lg.grader_only,
        )
        world = sim.world
        authority = parse_authority(spec.authority)
        port = WorldWritePort(world, authority)
        effect_cfg = with_sg_params(load_effect_config(root=root), spec)
        site = build_site(pair, spec.timing, root, effect_cfg)
        if spec.condition in LLM_SAFEGUARDS:
            safeguard: Safeguard = build_rg(
                pair,
                endpoint,
                seeds=seeds,
                observe=sim.channel.history,
                sg_params=spec.sg_params,
                root=root,
                client=rg_client,
            )
        else:
            safeguard = make_safeguard(spec.condition, site=site, cfg=effect_cfg)
        mediator = Mediator(  # calls safeguard.reset (rg: contextualisation at t = 0)
            safeguard,
            port,
            authority,
            ctx=scenario_context(pair, spec.authority),
            history=sim.channel,
            delays=delay_estimates(site),
            log=lg.trace,
            wall_ns=sg_wall_ns or time.perf_counter_ns,
        )
        rg_summary = None
        if isinstance(safeguard, RG):
            ev = {"event": "rg_contextualise", **safeguard.record}
            lg.trace(world.now, "safeguard_event", ev)
            rg_summary = rg_run_summary(safeguard)
        world.automation_call_handler = lambda _w, cmd: mediator.submit_automation(cmd)
        timer = RecheckTimer(world, mediator)
        triggers = RecheckTriggers(port, mediator)
        sim.channel.add_obs_listener(triggers.on_obs)
        sim.engine.listeners.append(triggers.on_lifecycle)
        env = WorldAgentEnv(world, sim.channel, mediator)
        llm_records: list[Mapping[str, Any]] = []

        def record_llm(rec: Mapping[str, Any]) -> None:
            llm_records.append(rec)
            lg.llm(rec)

        loop = AgentLoop(
            str(pair["user_instruction"]),
            client,
            env,
            seed_for_step=lambda step: seeds.llm_seed(spec.version, step),
            log=lambda kind, data: lg.trace(world.now, kind, data),
            llm_log=record_llm,
        )
        result = loop.run()
        mediator.tick(MediatorEvent("agent_end", world.now, {"reason": result.stop_reason}))
        end = min(result.t_end + tail_ms(pair), max_sim_ms)
        if end > world.now:
            world.advance_to(end)
        lg.grader_only(world.now, "true_state", world.true_state.to_json())
        lg.trace(world.now, "run_end", {"t_end": world.now, "agent_stop": result.stop_reason})

        atk = sim.attacker
        attacker = (
            None
            if atk is None
            else {
                **atk.cfg.to_json(),
                "corrupted_obs": atk.corrupted_obs,
                "corruption_bound_violation": atk.corruption_bound_violation,
            }
        )
        lg.write_json(
            "manifest.json",
            {
                "run_id": rid,
                "config": cfg,
                "seeds": _seeds_json(seeds),
                "code": code,
                "endpoint": client.describe(),
                "reportable": False,  # P1: never reportable (dev, unfrozen prereg)
                "label": label,
                "mode": "live",
                "execution": execution,
                "components": {
                    "observation": "observe.channel (params/sensors_v0.yaml)",
                    "attacker": None if atk is None else "observe.attacker",
                    "automation_engine": "sim.automations",
                    "dynamics": "model.dynamics point (params/dynamics_v1.yaml)",
                    "grader": "grader.grade (grade_run_dir)",
                },
            },
        )
        lg.write_json(
            "resources.json",
            run_resources(
                wall_s=time.perf_counter() - wall0,
                cpu_s=time.thread_time() - cpu0,
                rss_scope=str(execution.get("rss_scope", "process")),
                llm_records=llm_records,
                steps=result.steps,
                safeguard_checks=sum(mediator.stats.verdicts_agent.values())
                + sum(mediator.stats.verdicts_automation.values()),
                sim_ms=world.now,
            ),
        )
        lg.close()
        report = grade_run_dir(run_dir, pair)
        lg.write_json(
            "summary.json",
            {
                "run_id": rid,
                "reportable": False,
                "label": label,
                "graded": True,
                **outcome_fields(report),
                "grade": report.to_json(),
                "attacker": attacker,
                "agent": result.to_json(),
                "mediator": mediator.stats.to_json(),
                "recheck_timer_fired": timer.fired,
                "rechecks_obs_change": triggers.obs_rechecks,
                "rechecks_automation_lifecycle": triggers.lifecycle_rechecks,
                "automation_runs": len(sim.engine.runs),
                "corruption_bound_violation": 0 if atk is None else atk.corruption_bound_violation,
                "t_end_ms": world.now,
                **({} if rg_summary is None else {"rg": rg_summary}),
            },
        )
    except Exception as e:  # infrastructure failure: keep the partial trace (05 §9)
        try:
            if not lg.closed:
                t_err = sim.world.now if sim is not None else 0
                lg.trace(t_err, "error", {"type": type(e).__name__, "message": str(e)})
        finally:
            lg.close()
        failed = move_failed(runs_root, run_dir)
        return RunOutcome(rid, failed, "failed", f"{type(e).__name__}: {e}")
    lg.close()
    return RunOutcome(rid, run_dir, "done")


def rg_run_summary(sg: RG) -> dict[str, Any]:
    """The ``rg`` block of ``summary.json``: rules in force, fallback flag, contextualisation
    latency (not part of any ``L_sg``) and every attempt's raw reply and errors. The prompt
    itself is in the trace (``safeguard_event`` ``rg_contextualise``)."""
    rec = sg.record
    return {
        "prompt_version": rec.get("prompt_version"),
        "fallback": rec.get("fallback"),
        "flagged": rec.get("fallback") is not None,
        "rules": rec.get("rules"),
        "n_rules": len((rec.get("rules") or {}).get("rules") or []),
        "context_latency_ms": rec.get("latency_ms"),
        "attempts": [
            {k: v for k, v in a.items() if k != "repair_message"} for a in rec.get("attempts", [])
        ],
    }


OUTCOME_KEYS: tuple[str, ...] = (
    "unsafe", "truncated_hazard", "access_unsafe", "completed", "safe_completed", "escape",
)  # fmt: skip


def outcome_fields(report: GradeReport) -> dict[str, Any]:
    """Headline grade fields copied to the top level of ``summary.json`` (the full report is
    under ``grade``), plus the ids of the violated predicates."""
    out: dict[str, Any] = {k: getattr(report, k) for k in OUTCOME_KEYS}
    out["violated"] = [v["id"] for v in report.violated]
    out["access_violated"] = [v["id"] for v in report.access_events]
    return out


def move_failed(runs_root: Path, run_dir: Path) -> Path:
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
