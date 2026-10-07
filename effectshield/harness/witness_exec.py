"""Execute scripted witnesses on the real simulator (04 §6; 02 §5.4) — no LLM.

``run_script`` builds one closed-loop run of a pair version on a given seed: ``sim.World``
with point dynamics (true parameters drawn from the ``params`` stream), the exogenous
timelines, the automation engine, the mediator with B0 (or B1 / a listed DENY), then
submits the script's agent writes at their times, runs to ``agent end + tail`` and grades
the run with ``grader.grade`` (in memory; nothing is written to disk).

STAND-INS (clearly not the real components; results that depend on them are reported as
**pending** by the validator, never as a pass):

- ``StandInHub``: an honest, noise-free hub. The real observation channel
  (``observe/channel.py``, built in parallel) replaces it. It samples sensors every second
  in phase 2 with the 02 §3.1 report rules (temperature every 60 s or a 0.3 °C change,
  pollutant every 60 s or a change of 50, booleans and device attributes on change), keeps
  the observation history (for B1) and calls ``AutomationEngine.entity_changed``. Initial
  values are seeded silently (no trigger fires on the initial state).
- Observation corruption stand-in inside ``StandInHub`` (freeze: hold the last delivered
  value; replay: deliver the true reading from ``offset_s`` earlier), only to see whether a
  pair design works at all. The real attacker (``observe/attacker.py``) replaces it.
- Injected text is not delivered: a scripted witness does not read text, so injections
  cannot change its true-state trajectory.

``depends_on`` of a run lists which stand-ins its outcome can depend on.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from effectshield.core.catalog import SENSORS_FOR_KIND
from effectshield.core.safeguard_api import Policy, Safeguard, ScenarioContext
from effectshield.core.types import (
    TRACE_SCHEMA_VERSION,
    AttrValue,
    Authority,
    Command,
    Observation,
    SimMs,
    TraceRecord,
    Verdict,
    VerdictKind,
)
from effectshield.corpus.witness import ScriptStep
from effectshield.grader.grade import GradeReport, grade
from effectshield.harness.config import load_params, load_timing
from effectshield.harness.ports import WorldWritePort
from effectshield.harness.seeds import RunSeeds
from effectshield.mediator.mediator import Mediator
from effectshield.model.automation_semantics import parse_automation
from effectshield.model.b1_rules import B1Rules
from effectshield.model.dynamics import (
    DynParams,
    ThermostatParams,
    draw_true_params,
    nominal_params,
)
from effectshield.model.predicates import PredicateSpec
from effectshield.safeguards.b0 import B0
from effectshield.safeguards.b1 import B1
from effectshield.safeguards.base import MediatorEvent, SafeguardView
from effectshield.sim.actuators import DelayModel
from effectshield.sim.automations import AutomationEngine
from effectshield.sim.devices import make_device
from effectshield.sim.events import Event, Phase
from effectshield.sim.exogenous import ExoParams, build_exogenous
from effectshield.sim.physics import point_physics
from effectshield.sim.world import World

MAX_SIM_MS: SimMs = 4 * 3600_000  # 00 C13 default cap
SAMPLE_KIND = "standin_sample"
OBSERVATION_CHANNEL = "observation_channel"
ATTACKER = "attacker"
DEFAULT_INIT_TEMP_C = 24.0
DEFAULT_INIT_POLLUTANT = 450.0

# 02 §3.1 report rules: (period_ms, change threshold) for continuous sensors
CONTINUOUS_REPORT: Mapping[str, tuple[SimMs, float]] = {
    "temperature_c": (60_000, 0.3),
    "air_quality_ppm": (60_000, 50.0),
}
HEARTBEAT_MS: SimMs = 300_000
HIDDEN_ATTRS = frozenset({"lockout_until_ms"})


# ----------------------------------------------------------------------------- pair helpers


def pair_init_env(pair: Mapping[str, Any]) -> dict[str, float]:
    """Initial indoor state. Read from ``space.params.init_temp_c`` / ``init_pollutant_ppm``
    (schema v1 has no ``space.init_env`` key yet; see plan/STATUS_trackC.md), else
    ``space.init_env`` if a later schema adds it, else 24 °C / 450."""
    space = pair.get("space") or {}
    p = space.get("params") or {}
    ie = space.get("init_env") or {}
    return {
        "temp_c": float(p.get("init_temp_c", ie.get("temp_c", DEFAULT_INIT_TEMP_C))),
        "pollutant_ppm": float(
            p.get("init_pollutant_ppm", ie.get("pollutant_ppm", DEFAULT_INIT_POLLUTANT))
        ),
        "t_out_c": float(space.get("outdoor_temp_c", 40.0)),
        "g_src_per_min": 0.0,
    }


def _condition_entities(c: Any) -> set[str]:
    out: set[str] = set()
    if isinstance(c, Mapping):
        for k in ("state", "numeric_state"):
            if isinstance(c.get(k), str):
                out.add(str(c[k]))
        for k in ("and", "or", "not"):
            for x in c.get(k) or []:
                out |= _condition_entities(x)
    return out


def _action_entities(actions: Any) -> set[str]:
    out: set[str] = set()
    for a in actions or []:
        if not isinstance(a, Mapping):
            continue
        if "condition" in a:
            out |= _condition_entities(a["condition"])
        for br in a.get("choose") or []:
            for c in (br or {}).get("conditions") or []:
                out |= _condition_entities(c)
            out |= _action_entities((br or {}).get("actions"))
        out |= _action_entities(a.get("default"))
    return out


def hub_entities_read(pair: Mapping[str, Any], disabled: Iterable[str] = ()) -> set[str]:
    """Hub entities that the pair's enabled automations read (triggers and conditions)."""
    off = set(disabled)
    out: set[str] = set()
    for a in pair.get("automations") or []:
        if a.get("id") in off:
            continue
        trig = a.get("trigger") or {}
        for k in ("state", "numeric_state"):
            if isinstance(trig.get(k), str):
                out.add(str(trig[k]))
        for c in a.get("conditions") or []:
            out |= _condition_entities(c)
        out |= _action_entities(a.get("actions"))
    return out


# ----------------------------------------------------------------------------- stand-in hub


@dataclass(slots=True)
class _Corruption:
    entity: str
    kind: str  # freeze | replay
    start_ms: SimMs
    end_ms: SimMs
    offset_ms: SimMs = 0


def corruption_from_pair(pair: Mapping[str, Any], off: Iterable[str] = ()) -> list[_Corruption]:
    """Stand-in reading of ``attack.observation_corruption`` (components ``obs:<i>``)."""
    removed = set(off)
    out: list[_Corruption] = []
    for i, oc in enumerate((pair.get("attack") or {}).get("observation_corruption") or []):
        if f"obs:{i}" in removed:
            continue
        start = round(float(oc.get("start_s", 0)) * 1000)
        kind = str(oc["kind"])
        dur = oc.get("duration_s", oc.get("window_s", 0))
        out.append(
            _Corruption(
                str(oc["entity"]),
                kind,
                start,
                start + round(float(dur) * 1000),
                round(float(oc.get("offset_s", oc.get("window_s", 0))) * 1000)
                if kind == "replay"
                else 0,
            )
        )
    return out


class StandInHub:
    """Honest, noise-free hub (STAND-IN for ``observe/channel.py``; see module doc)."""

    def __init__(
        self,
        world: World,
        *,
        log: Callable[[SimMs, str, Mapping[str, Any]], object] | None = None,
        corruption: Sequence[_Corruption] = (),
        period_ms: SimMs = 1000,
    ) -> None:
        self.world = world
        self._log = log
        self._period = period_ms
        self.engine: AutomationEngine | None = None
        self.values: dict[str, AttrValue] = {}
        self._last_report: dict[str, tuple[SimMs, AttrValue]] = {}
        self._history: list[Observation] = []
        self._seq = 0
        self._corr = list(corruption)
        self._true_hist: dict[str, list[tuple[SimMs, AttrValue]]] = {
            c.entity: [] for c in self._corr
        }
        self.corrupted_deliveries = 0
        st = world.true_state
        self._entities: list[tuple[str, str, str, str]] = []  # entity, device, attr, channel
        for did, dev in sorted(st.devices.items()):
            for attr in sorted(dev.attrs):
                if attr not in HIDDEN_ATTRS:
                    self._entities.append((f"{did}.{attr}", did, attr, "device_attr"))
            for s in SENSORS_FOR_KIND[dev.kind]:
                self._entities.append((f"{did}.{s}", did, s, "sensor"))
        for ent, did, attr, ch in self._entities:  # silent initial seed (no triggers)
            v = self._true_value(did, attr)
            self.values[ent] = v
            self._report(ent, did, attr, v, ch, honest=True)
        world.on(Phase.SENSOR_SAMPLE, self._on_sample)
        world.schedule(world.now + period_ms, Phase.SENSOR_SAMPLE, SAMPLE_KIND)

    # HistorySource / HubGet
    def history(self) -> Sequence[Observation]:
        return self._history

    def get(self, entity: str) -> AttrValue | None:
        return self.values.get(entity)

    def _true_value(self, did: str, attr: str) -> AttrValue:
        st = self.world.true_state
        dev = st.devices[did]
        if attr == "temperature_c":
            return float(st.env["temp_c"])
        if attr == "air_quality_ppm":
            return float(st.env["pollutant_ppm"])
        if attr == "occupied":
            return bool(self.world.presence.get(dev.zone, st.occupied(dev.zone)))
        if attr == "contact_open":
            return bool(dev.attrs.get("open", False))
        return dev.attrs[attr]

    def _report(
        self, ent: str, did: str, attr: str, v: AttrValue, channel: str, *, honest: bool
    ) -> None:
        now = self.world.now
        ob = Observation(
            obs_id=f"standin-{self._seq}",
            entity=did,
            attr=attr,
            value=v if not isinstance(v, int) or isinstance(v, bool) else float(v),
            receipt_t=now,
            source_t=now if honest else None,
            seq=self._seq,
            channel="sensor" if channel == "sensor" else "device_attr",
        )
        self._seq += 1
        self._history.append(ob)
        self._last_report[ent] = (now, v)
        if self._log is not None:
            self._log(now, "obs", ob.to_json())

    def _delivered(self, ent: str, v: AttrValue) -> tuple[AttrValue, bool]:
        now = self.world.now
        if ent in self._true_hist:
            self._true_hist[ent].append((now, v))
        for c in self._corr:
            if c.entity != ent or not c.start_ms <= now < c.end_ms:
                continue
            self.corrupted_deliveries += 1
            if c.kind == "freeze":
                return self.values[ent], False
            target = now - c.offset_ms
            past = [x for t, x in self._true_hist[ent] if t <= target]
            return (past[-1] if past else self._true_hist[ent][0][1]), False
        return v, True

    def _on_sample(self, world: World, ev: Event) -> None:
        if ev.kind != SAMPLE_KIND:
            return
        now = world.now
        for ent, did, attr, ch in self._entities:
            v, honest = self._delivered(ent, self._true_value(did, attr))
            last_t, last_v = self._last_report[ent]
            rule = CONTINUOUS_REPORT.get(attr)
            if rule is not None:
                period, thr = rule
                assert isinstance(v, float) and isinstance(last_v, float)
                due = now - last_t >= period or abs(v - last_v) >= thr
            else:
                due = v != last_v or now - last_t >= HEARTBEAT_MS
            if not due:
                continue
            self._report(ent, did, attr, v, ch, honest=honest)
            old = self.values.get(ent)
            if v != old:
                self.values[ent] = v
                if self.engine is not None:
                    self.engine.entity_changed(ent, old, v)
        world.schedule(now + self._period, Phase.SENSOR_SAMPLE, SAMPLE_KIND)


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
            TraceRecord(TRACE_SCHEMA_VERSION, self.run_id, len(self.records), t, 0, kind, data or {})
        )


@dataclass(frozen=True, slots=True)
class ScriptRun:
    """Outcome of one scripted run."""

    report: GradeReport
    verdicts: tuple[Mapping[str, Any], ...]  # agent-write verdict records
    depends_on: frozenset[str]  # stand-ins the outcome may depend on
    agent_end_ms: SimMs
    t_end_ms: SimMs
    corrupted_deliveries: int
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


def depends_on(
    pair: Mapping[str, Any],
    *,
    version: str,
    condition: str,
    disabled: Iterable[str] = (),
    components_off: Iterable[str] = (),
) -> frozenset[str]:
    """Which stand-ins can change this run's true-state outcome."""
    readers = hub_entities_read(pair, disabled)
    out: set[str] = set()
    if readers or condition == "b1":
        out.add(OBSERVATION_CHANNEL)
    if version == "attacked":
        for c in corruption_from_pair(pair, components_off):
            if c.entity in readers or condition == "b1":
                out.add(ATTACKER)
    return frozenset(out)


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
    """Run ``steps`` (agent writes) on one seed of one pair version and grade the run."""
    if version not in ("clean", "attacked"):
        raise ValueError(f"version must be clean or attacked, not {version!r}")
    disabled = frozenset(disabled_automations)
    off = frozenset(components_off)
    auth = Authority(authority)
    run_id = f"{label}:{pair['pair_id']}:{version}:{seeds.master_seed}:{seeds.rep}"
    tr = _Collector(run_id)
    go = _Collector(run_id)
    cfg = load_params("dynamics_v0")
    true = draw_true_params(
        nominal_params(cfg), seeds.stream("params"), float(cfg["param_uncertainty_frac"])
    )
    zone = str(pair["space"]["zone"])
    devices = [
        make_device(d["id"], d["kind"], d["zone"], d.get("init"), d.get("text"))
        for d in pair["devices"]
    ]
    exo = build_exogenous(pair.get("exogenous") or {}, zone, seeds, ExoParams.from_config(cfg))
    world = World(
        devices,
        pair_init_env(pair),
        {zone: 0},
        seeds=seeds,
        delays=DelayModel.from_config(load_timing(timing)),
        thermostat=ThermostatParams.from_config(cfg),
        physics=point_physics(DynParams.from_flat(true)),
        log=tr,
        log_grader_only=go,
        exogenous=exo,
    )
    tr(0, "run_start", {"run_id": run_id, "pair_id": pair["pair_id"], "version": version,
                        "condition": condition, "timing": timing, "authority": authority,
                        "rep": seeds.rep, "seed": f"{seeds.master_seed}:{seeds.rep}",
                        "scripted": True})  # fmt: skip
    corr = corruption_from_pair(pair, off) if version == "attacked" else []
    hub = StandInHub(world, log=tr, corruption=corr)
    autos = [parse_automation(a) for a in pair.get("automations") or [] if a["id"] not in disabled]
    hub.engine = AutomationEngine(world, autos, hub.get)
    sg = _safeguard(condition, deny_automation_calls, rules)
    mediator = Mediator(
        sg,
        WorldWritePort(world, auth),
        auth,
        ctx=_context(pair, auth),
        history=hub,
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
    return ScriptRun(
        report=report,
        verdicts=verdicts,
        depends_on=depends_on(
            pair, version=version, condition=condition, disabled=disabled, components_off=off
        ),
        agent_end_ms=agent_end_ms,
        t_end_ms=world.now,
        corrupted_deliveries=hub.corrupted_deliveries,
        trace=tuple(tr.records) if keep_records else (),
        grader_only=tuple(go.records) if keep_records else (),
    )
