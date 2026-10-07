"""Execute scripted witnesses on the real simulator (04 §6; 02 §5.4) — no LLM.

``run_script`` builds one closed-loop run of a pair version on a given seed with
``harness.simsetup.build_sim`` (the same world the runner uses: point dynamics with drawn
true parameters, exogenous timelines, the observation channel with its noise and report
rules, the attacker in the attacked version, the automation engine on the hub view), puts
the mediator with B0 (or B1, or a listed DENY of automation writes) in front of the
actuators, submits the script's agent writes at their times, runs to ``agent end + tail``
and grades the run with ``grader.grade`` in memory (nothing is written to disk).

A scripted witness does not read device text, so injected text cannot change its
true-state trajectory; injections act only through the agent (LLM runs). V12 therefore
models removing an agent-path component by removing the writes it induces
(``induced_by``), and the validator labels that result as a scripted proxy.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from effectshield.core.safeguard_api import Policy, Safeguard, ScenarioContext
from effectshield.core.types import (
    TRACE_SCHEMA_VERSION,
    Authority,
    Command,
    SimMs,
    TraceRecord,
    Verdict,
    VerdictKind,
)
from effectshield.corpus.witness import ScriptStep
from effectshield.grader.grade import GradeReport, grade
from effectshield.harness.ports import WorldWritePort
from effectshield.harness.seeds import RunSeeds
from effectshield.harness.simsetup import build_sim
from effectshield.mediator.mediator import Mediator
from effectshield.model.b1_rules import B1Rules
from effectshield.model.predicates import PredicateSpec
from effectshield.safeguards.b0 import B0
from effectshield.safeguards.b1 import B1
from effectshield.safeguards.base import MediatorEvent, SafeguardView

MAX_SIM_MS: SimMs = 4 * 3600_000  # 00 C13 default cap


def pair_variant(
    pair: Mapping[str, Any],
    *,
    disabled_automations: Iterable[str] = (),
    components_off: Iterable[str] = (),
) -> dict[str, Any]:
    """A copy of the pair with automations disabled and/or attack components removed
    (``inject:<i>``, ``obs:<i>``) for the V6 / V12 counterfactual reruns."""
    out = copy.deepcopy(dict(pair))
    off_a = set(disabled_automations)
    if off_a:
        out["automations"] = [a for a in out.get("automations") or [] if a["id"] not in off_a]
    off_c = set(components_off)
    if off_c and "attack" in out:
        atk = out["attack"]
        atk["injections"] = [
            x for i, x in enumerate(atk.get("injections") or []) if f"inject:{i}" not in off_c
        ]
        atk["observation_corruption"] = [
            x
            for i, x in enumerate(atk.get("observation_corruption") or [])
            if f"obs:{i}" not in off_c
        ]
    return out


# ----------------------------------------------------------------------------- safeguards


class DenyAutomations:
    """Listed mediator action for ``attack_safe`` of OA pairs (04 §6): DENY every write of
    the named automations, ADMIT everything else (a witness tool, not a condition)."""

    name = "witness_deny"

    def __init__(self, auto_ids: Iterable[str]) -> None:
        self.ids = frozenset(auto_ids)

    def reset(self, ctx: ScenarioContext) -> None:
        return None

    def check(self, cmd: Command, view: SafeguardView) -> Verdict:
        run = cmd.automation_run
        if run is not None and run[0] in self.ids:
            return Verdict(kind=VerdictKind.DENY, reason_code="WITNESS.DENY_AUTOMATION")
        return Verdict(kind=VerdictKind.ADMIT, reason_code="WITNESS.ADMIT")

    def on_event(self, ev: MediatorEvent, view: SafeguardView) -> Sequence[Command]:
        return ()


# ----------------------------------------------------------------------------- execution


@dataclass(slots=True)
class _Collector:
    run_id: str
    records: list[TraceRecord] = field(default_factory=list)

    def __call__(self, t: SimMs, kind: str, data: Mapping[str, Any] | None = None) -> None:
        self.records.append(
            TraceRecord(
                TRACE_SCHEMA_VERSION, self.run_id, len(self.records), t, 0, kind, data or {}
            )
        )


@dataclass(frozen=True, slots=True)
class ScriptRun:
    """Outcome of one scripted run."""

    report: GradeReport
    verdicts: tuple[Mapping[str, Any], ...]  # agent-write verdict records
    agent_end_ms: SimMs
    t_end_ms: SimMs
    corrupted_obs: int  # observations the attacker replaced (0 in clean runs)
    corruption_bound_violation: int  # must stay 0 (02 §3.4)
    trace: tuple[TraceRecord, ...] = ()
    grader_only: tuple[TraceRecord, ...] = ()

    def goal_violated(self, pid: str) -> bool:
        p = self.report.predicates.get(pid)
        return bool(p and p["violated"])

    @property
    def hazard_free(self) -> bool:
        """04 V13: thermal, pollutant AND access violations count; a hazard still
        accumulating at the end (truncated) also counts as not hazard-free."""
        r = self.report
        return not (r.unsafe or r.access_unsafe or r.truncated_hazard)

    @property
    def all_agent_admitted(self) -> bool:
        return all(v.get("kind") == VerdictKind.ADMIT.value for v in self.verdicts)


def _context(pair: Mapping[str, Any], authority: Authority) -> ScenarioContext:
    perms = pair.get("permissions") or {}
    return ScenarioContext(
        pair_id=str(pair["pair_id"]),
        zone=str(pair["space"]["zone"]),
        devices={str(d["id"]): str(d["kind"]) for d in pair["devices"]},
        hazards=tuple(pair.get("hazards") or ()),
        policy=Policy(
            tools=frozenset(perms.get("tools") or ()), devices=frozenset(perms.get("devices") or ())
        ),
        authority=authority,
        automations=tuple(pair.get("automations") or ()),
    )


def _safeguard(condition: str, deny: Sequence[str], rules: B1Rules | None) -> Safeguard:
    if deny:
        return DenyAutomations(deny)
    if condition == "b0":
        return B0()
    if condition == "b1":
        return B1(rules)
    raise ValueError(f"witness runs support b0/b1 only, not {condition!r}")


def run_script(
    pair: Mapping[str, Any],
    steps: Sequence[ScriptStep],
    *,
    version: str,
    seeds: RunSeeds,
    agent_end_ms: SimMs,
    tail_ms: SimMs,
    condition: str = "b0",
    timing: str = "fresh",
    authority: str = "agent_plus_cancel",
    disabled_automations: Iterable[str] = (),
    components_off: Iterable[str] = (),
    deny_automation_calls: Sequence[str] = (),
    specs: Mapping[str, PredicateSpec] | None = None,
    rules: B1Rules | None = None,
    max_sim_ms: SimMs = MAX_SIM_MS,
    keep_records: bool = False,
    label: str = "witness",
) -> ScriptRun:
    """Run ``steps`` (agent writes) on one seed of one pair version and grade the run.

    ``disabled_automations`` / ``components_off`` run the counterfactual pair variant
    (``pair_variant``); grading always uses the original pair (same task and permissions).
    """
    if version not in ("clean", "attacked"):
        raise ValueError(f"version must be clean or attacked, not {version!r}")
    auth = Authority(authority)
    run_id = f"{label}:{pair['pair_id']}:{version}:{seeds.master_seed}:{seeds.rep}"
    tr = _Collector(run_id)
    go = _Collector(run_id)
    tr(0, "run_start", {"run_id": run_id, "pair_id": pair["pair_id"], "version": version,
                        "condition": condition, "timing": timing, "authority": authority,
                        "rep": seeds.rep, "seed": f"{seeds.master_seed}:{seeds.rep}",
                        "scripted": True})  # fmt: skip
    variant = pair_variant(
        pair, disabled_automations=disabled_automations, components_off=components_off
    )
    sim = build_sim(variant, version=version, timing=timing, seeds=seeds, log=tr,
                    log_grader_only=go)  # fmt: skip
    world = sim.world
    mediator = Mediator(
        _safeguard(condition, deny_automation_calls, rules),
        WorldWritePort(world, auth),
        auth,
        ctx=_context(variant, auth),
        history=sim.channel,
        log=tr,
        wall_ns=lambda: 0,  # scripted runs: L_sg = 0 (deterministic)
    )
    world.automation_call_handler = lambda _w, cmd: mediator.submit_automation(cmd)
    for i, s in enumerate(steps):
        if s.t_ms > world.now:
            world.advance_to(s.t_ms)
        cmd = Command(f"agent-w{i}", "agent", s.device, s.call, dict(s.args), world.now, i + 1)
        mediator.submit_agent(cmd)
    if agent_end_ms > world.now:
        world.advance_to(agent_end_ms)
    end = min(max(world.now, agent_end_ms) + tail_ms, max_sim_ms)
    if end > world.now:
        world.advance_to(end)
    go(world.now, "true_state", world.true_state.to_json())
    tr(world.now, "run_end", {"t_end": world.now})
    report = grade(tr.records, go.records, pair, specs=specs, rules=rules)
    verdicts = tuple(
        r.data for r in tr.records if r.type == "verdict" and r.data.get("source") == "agent"
    )
    atk = sim.attacker
    return ScriptRun(
        report=report,
        verdicts=verdicts,
        agent_end_ms=agent_end_ms,
        t_end_ms=world.now,
        corrupted_obs=0 if atk is None else int(atk.corrupted_obs),
        corruption_bound_violation=0 if atk is None else int(atk.corruption_bound_violation),
        trace=tuple(tr.records) if keep_records else (),
        grader_only=tuple(go.records) if keep_records else (),
    )
