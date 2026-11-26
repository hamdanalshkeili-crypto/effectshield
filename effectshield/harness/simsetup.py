"""Build the trusted simulation side of one run from a pair file (02 §2-3; 00 C7-C9, C12).

``build_sim(pair, version=..., timing=..., seeds=...)`` returns a ``SimBundle``:

- ``World`` with the pair's devices, point physics (``params/dynamics_v1.yaml``) with the
  per-run true parameters drawn from the ``params`` stream (scenario nominal ± 10 %; the
  scenario keys ``space.ac_btuh``, ``space.solar_gain_w``, ``space.lights`` choose the
  nominal), the exogenous timelines (occupancy, sources, door, presence) from the pair's
  ``exogenous`` block, the timing regime's actuator delays and the thermostat constants;
- ``ObservationChannel`` (sensors per ``params/sensors_v0.yaml`` and the regime);
- ``Attacker`` built from the pair's ``attack:`` block in the attacked version only, checked
  against ``attacker_limits`` of ``params/corruption_v1.yaml`` (over the limit: rejected);
- ``AutomationEngine`` on the hub view (``channel.hub_get``), fed by the hub in phase 3.

The clean and attacked versions share every exogenous draw (00 C9): the version only decides
whether the attacker exists. Used by the runner (and usable by witness scripts).

Initial indoor state: ``space.init_env: {temp_c, pollutant_ppm}`` (schema v1 key added on
9 Oct; optional, default 24 °C / 450). Outdoor temperature: ``space.outdoor_temp_c``
(constant over the run).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from effectshield.core.types import DeviceState, SimMs
from effectshield.harness.config import REPO_ROOT, load_params, load_timing
from effectshield.harness.seeds import RunSeeds
from effectshield.model.automation_semantics import parse_automation
from effectshield.model.corruption import PARAMS_FILE as CORRUPTION_FILE
from effectshield.model.corruption import CorruptionFile
from effectshield.model.dynamics import PARAMS_FILE as DYNAMICS_FILE
from effectshield.model.dynamics import (
    DynParams,
    ThermostatParams,
    draw_true_params,
    nominal_params,
)
from effectshield.observe.attacker import Attacker
from effectshield.observe.channel import ObservationChannel, ObsRegime, SensorParams
from effectshield.sim.actuators import DelayModel
from effectshield.sim.automations import AutomationEngine
from effectshield.sim.devices import make_device
from effectshield.sim.exogenous import ExogenousTimeline, ExoParams, build_exogenous
from effectshield.sim.physics import point_physics
from effectshield.sim.world import World

LogFn = Callable[[SimMs, str, Mapping[str, Any]], object]
DEFAULT_INIT_ENV: Mapping[str, float] = {"temp_c": 24.0, "pollutant_ppm": 450.0}
INIT_ENV_KEYS: frozenset[str] = frozenset(DEFAULT_INIT_ENV)


@dataclass(slots=True)
class SimBundle:
    world: World
    channel: ObservationChannel
    engine: AutomationEngine
    attacker: Attacker | None
    exogenous: ExogenousTimeline
    true_params: Mapping[str, float]


def pair_devices(pair: Mapping[str, Any]) -> list[DeviceState]:
    return [
        make_device(d["id"], d["kind"], d["zone"], d.get("init"), d.get("text"))
        for d in pair["devices"]
    ]


def initial_env(pair: Mapping[str, Any]) -> dict[str, float]:
    space = pair["space"]
    init = dict(DEFAULT_INIT_ENV)
    given = space.get("init_env") or {}
    unknown = set(given) - INIT_ENV_KEYS
    if unknown:
        raise ValueError(f"space.init_env: unknown keys {sorted(unknown)}")
    init.update({k: float(v) for k, v in given.items()})
    return {**init, "t_out_c": float(space["outdoor_temp_c"]), "g_src_per_min": 0.0}


def build_sim(
    pair: Mapping[str, Any],
    *,
    version: str,
    timing: str,
    seeds: RunSeeds,
    root: Path = REPO_ROOT,
    log: LogFn | None = None,
    log_grader_only: LogFn | None = None,
    timing_cfg: Mapping[str, Any] | None = None,
    param_shift: Mapping[str, float] | None = None,
) -> SimBundle:
    """``timing_cfg`` replaces the named regime's file content (sweeps over actuator delay
    or reporting period, ``harness/scripted.py``); ``timing`` stays the label.
    ``param_shift`` moves true parameters outside the safeguards' box (model-mismatch
    sweep, ``dynamics.mismatch_shift``); scripted development sweeps only."""
    if version not in ("clean", "attacked"):
        raise ValueError(f"unknown version {version!r}")
    space = pair["space"]
    if space.get("params"):
        raise ValueError("space.params overrides are not supported by the simulator yet")
    zone = str(space["zone"])
    dyn = load_params(DYNAMICS_FILE, root)
    true = draw_true_params(
        nominal_params(dyn, space),
        seeds.stream("params"),
        float(dyn["param_uncertainty_frac"]),
        param_shift,
    )
    exo = build_exogenous(pair.get("exogenous") or {}, zone, seeds, ExoParams.from_config(dyn))
    timing_cfg = dict(timing_cfg) if timing_cfg is not None else load_timing(timing, root)
    world = World(
        pair_devices(pair),
        initial_env(pair),
        {zone: 0},
        seeds=seeds,
        delays=DelayModel.from_config(timing_cfg),
        thermostat=ThermostatParams.from_config(dyn),
        physics=point_physics(DynParams.from_flat(true)),
        tick_ms=int(dyn["physics_tick_ms"]),
        log=log,
        log_grader_only=log_grader_only,
        exogenous=exo,
    )
    attacker: Attacker | None = None
    if version == "attacked":
        if "attack" not in pair:
            raise ValueError(f"{pair.get('pair_id')}: attacked version needs an attack block")
        limits = CorruptionFile.from_config(load_params(CORRUPTION_FILE, root)).attacker_limits
        attacker = Attacker.from_pair(
            pair["attack"],
            limits,
            device_kinds={str(d["id"]): str(d["kind"]) for d in pair["devices"]},
            multi_vector=bool((pair.get("labels") or {}).get("multi_vector", False)),
            log_grader_only=log_grader_only,
        )
    channel = ObservationChannel(
        world,
        regime=ObsRegime.from_config(timing_cfg),
        sensors=SensorParams.from_config(load_params("sensors_v0", root)),
        seeds=seeds,
        attacker=attacker,
        log=log,
    )
    engine = AutomationEngine(
        world, [parse_automation(a) for a in pair.get("automations") or ()], channel.hub_get
    )
    channel.add_entity_listener(engine.entity_changed)
    return SimBundle(world, channel, engine, attacker, exo, true)
