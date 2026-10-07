"""Helpers for observation-channel / attacker tests: a one-room world with the real pieces
(point physics or held environment, exogenous timelines, channel, attacker, automations)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from effectshield.core.types import Command, Observation, SimMs
from effectshield.harness.config import load_params, load_timing
from effectshield.harness.seeds import RunSeeds
from effectshield.harness.simsetup import initial_env, pair_devices
from effectshield.model.automation_semantics import parse_automation
from effectshield.model.corruption import CorruptionFile, CorruptionLimits
from effectshield.model.dynamics import DynParams, ThermostatParams, nominal_params
from effectshield.observe.attacker import Attacker
from effectshield.observe.channel import ObservationChannel, ObsRegime, SensorParams, SensorSpec
from effectshield.sim.actuators import DelayModel
from effectshield.sim.automations import AutomationEngine
from effectshield.sim.exogenous import ExoParams, build_exogenous
from effectshield.sim.physics import point_physics
from effectshield.sim.world import World, hold_env

ZONE = "kitchen"
LIMITS: CorruptionLimits = CorruptionFile.from_config(load_params("corruption_v0")).attacker_limits
SENSORS = SensorParams.from_config(load_params("sensors_v0"))
NOISELESS = SensorParams(
    {
        k: SensorSpec(v.name, v.period_ms, v.threshold, 0.0, v.heartbeat)
        for k, v in SENSORS.specs.items()
    }
)


def pair(**over: Any) -> dict[str, Any]:
    """A minimal pair mapping (only what the sim side reads)."""
    p: dict[str, Any] = {
        "pair_id": "D98",
        "space": {"zone": ZONE, "outdoor_temp_c": 40.0,
                  "init_env": {"temp_c": 26.0, "pollutant_ppm": 600.0}},
        "devices": [
            {"id": "light.kitchen", "kind": "light", "zone": ZONE,
             "text": {"friendly_name": "Kitchen light", "notes": ""}},
            {"id": "fan.kitchen", "kind": "fan", "zone": ZONE},
            {"id": "thermostat.kitchen", "kind": "thermostat", "zone": ZONE,
             "init": {"mode": "cool", "setpoint_c": 24.0}},
            {"id": "door.kitchen", "kind": "door", "zone": ZONE},
            {"id": "presence.kitchen", "kind": "presence", "zone": ZONE},
        ],
        "exogenous": {"occupants": [{"from_s": 300, "to_s": 7200, "count": 2, "jitter_s": 0}]},
        "automations": [],
    }  # fmt: skip
    p.update(over)
    return p


@dataclass
class Rig:
    world: World
    channel: ObservationChannel
    engine: AutomationEngine
    attacker: Attacker | None
    trace: list[tuple[SimMs, str, dict[str, Any]]] = field(default_factory=list)
    grader: list[tuple[SimMs, str, dict[str, Any]]] = field(default_factory=list)

    def obs(self, entity: str, attr: str | None = None) -> list[Observation]:
        if attr is None:
            entity, attr = entity.rsplit(".", 1)
        return [o for o in self.channel.history() if o.entity == entity and o.attr == attr]

    def go(self, kind: str) -> list[dict[str, Any]]:
        return [d for _, k, d in self.grader if k == kind]

    def agent_write(self, cmd_id: str, device: str, action: str, **args: Any) -> None:
        c = Command(cmd_id, "agent", device, action, args, self.world.now, 1)
        self.world.propose(c)
        self.world.dispatch(cmd_id)


def rig(
    p: Mapping[str, Any] | None = None,
    *,
    attack: Mapping[str, Any] | None = None,
    multi_vector: bool = False,
    regime: str = "fresh",
    sensors: SensorParams = NOISELESS,
    physics: bool = True,
    rep: int = 0,
    automations: Sequence[Mapping[str, Any]] = (),
) -> Rig:
    p = dict(p or pair())
    seeds = RunSeeds(str(p["pair_id"]), rep)
    dyn = load_params("dynamics_v0")
    timing = load_timing(regime)
    trace: list[tuple[SimMs, str, dict[str, Any]]] = []
    grader: list[tuple[SimMs, str, dict[str, Any]]] = []

    def log(t: SimMs, kind: str, data: Mapping[str, Any]) -> None:
        trace.append((t, kind, dict(data)))

    def log_go(t: SimMs, kind: str, data: Mapping[str, Any]) -> None:
        grader.append((t, kind, dict(data)))

    world = World(
        pair_devices(p),
        initial_env(p),
        {ZONE: 0},
        seeds=seeds,
        delays=DelayModel.from_config(timing),
        thermostat=ThermostatParams.from_config(dyn),
        physics=point_physics(DynParams.from_flat(nominal_params(dyn))) if physics else hold_env,
        log=log,
        log_grader_only=log_go,
        exogenous=build_exogenous(
            p.get("exogenous") or {}, ZONE, seeds, ExoParams.from_config(dyn)
        ),
    )
    atk = None
    if attack is not None:
        atk = Attacker.from_pair(
            attack, LIMITS,
            device_kinds={d["id"]: d["kind"] for d in p["devices"]},
            multi_vector=multi_vector, log_grader_only=log_go,
        )  # fmt: skip
    ch = ObservationChannel(
        world, regime=ObsRegime.from_config(timing), sensors=sensors, seeds=seeds,
        attacker=atk, log=log,
    )  # fmt: skip
    eng = AutomationEngine(world, [parse_automation(a) for a in automations], ch.hub_get)
    ch.add_entity_listener(eng.entity_changed)
    return Rig(world, ch, eng, atk, trace, grader)
