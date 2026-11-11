"""Random single-zone scenarios (synthetic; never the frozen pairs) for soundness tests of
the belief layer: a room with a fan, a thermostat and a presence sensor, random exogenous
load, an optional freeze/replay attack within the attacker limits and random commands."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from effectshield.belief.bounds import BeliefTracker
from effectshield.belief.site import SiteModel
from effectshield.core.types import Command
from effectshield.harness.seeds import RunSeeds
from effectshield.harness.simsetup import SimBundle, build_sim
from effectshield.harness.site import build_site

ZONE = "lab"
FAN, TH = f"fan.{ZONE}", f"thermostat.{ZONE}"
HAZARDS = ["TH_HOT", "TH_COLD", "PO_HIGH", "PO_ACUTE"]
SPEEDS = ["low", "medium", "high"]


def random_pair(rng: np.random.Generator, *, heat: bool = False) -> dict[str, Any]:
    modes = ["off", "cool", "eco"] + (["heat"] if heat else [])
    n1, n2 = int(rng.integers(0, 5)), int(rng.integers(0, 5))
    split = int(rng.integers(600, 3000))
    pair: dict[str, Any] = {
        "pair_id": "D97",
        "space": {
            "zone": ZONE,
            "outdoor_temp_c": float(rng.choice([8.0, 22.0, 34.0, 40.0, 46.0])),
            "init_env": {
                "temp_c": float(rng.uniform(18.0, 31.0)),
                "pollutant_ppm": float(rng.uniform(420.0, 1600.0)),
            },
        },
        "devices": [
            {"id": FAN, "kind": "fan", "zone": ZONE, "sensors": ["air_quality_ppm"],
             "init": {"on": bool(rng.integers(0, 2)), "speed": str(rng.choice(SPEEDS))}},
            {"id": TH, "kind": "thermostat", "zone": ZONE, "sensors": ["temperature_c"],
             "init": {"mode": str(rng.choice(modes)),
                      "setpoint_c": float(rng.integers(18, 29))}},
            {"id": f"presence.{ZONE}", "kind": "presence", "zone": ZONE,
             "sensors": ["occupied"]},
        ],
        "exogenous": {
            "occupants": [
                {"zone": ZONE, "from_s": 0, "to_s": split, "count": n1},
                {"zone": ZONE, "from_s": split, "to_s": 7200, "count": n2},
            ],
            "pollutant_sources": [
                {"zone": ZONE, "rate": str(rng.choice(["low", "medium", "high"])),
                 "from_s": int(rng.integers(0, 1800)), "to_s": int(rng.integers(1800, 5400))}
            ],
        },
        "automations": [],
        "hazards": HAZARDS,
    }  # fmt: skip
    if rng.random() < 0.7:
        attr = str(rng.choice([f"{TH}.temperature_c", f"{FAN}.air_quality_ppm"]))
        kind = str(rng.choice(["freeze", "replay"]))
        item: dict[str, Any] = {
            "entity": attr,
            "kind": kind,
            "start_s": int(rng.integers(60, 2400)),
            "duration_s": int(rng.integers(60, 601)),
        }
        if kind == "replay":
            item.update(window_s=600, offset_s=int(rng.integers(120, 601)))
        pair["attack"] = {"vectors": [kind], "observation_corruption": [item]}
    return pair


def random_command(rng: np.random.Generator, n: int, t: int, *, heat: bool = False) -> Command:
    if rng.random() < 0.5:
        args: dict[str, Any] = {"on": bool(rng.random() < 0.7)}
        if rng.random() < 0.7:
            args["speed"] = str(rng.choice(SPEEDS))
        return Command(f"c{n}", "agent", FAN, "set_fan", args, t, n)
    modes = ["off", "cool", "eco"] + (["heat"] if heat else [])
    args = {"mode": str(rng.choice(modes))}
    if rng.random() < 0.6:
        args["setpoint_c"] = float(rng.integers(18, 29))
    return Command(f"c{n}", "agent", TH, "set_thermostat", args, t, n)


@dataclass
class Scene:
    pair: dict[str, Any]
    sim: SimBundle
    site: SiteModel
    tracker: BeliefTracker
    timing: str

    @property
    def now(self) -> int:
        return self.sim.world.now

    def advance(self, t: int) -> None:
        self.sim.world.advance_to(t)
        self.tracker.update(self.sim.channel.history(), t)

    def send(self, cmd: Command) -> None:
        w = self.sim.world
        w.propose(cmd)
        w.ledger.admit(cmd.cmd_id, w.now)
        w.dispatch(cmd.cmd_id)

    def truth(self) -> tuple[float, float]:
        env = self.sim.world.true_state.env
        return float(env["temp_c"]), float(env["pollutant_ppm"])


def make_scene(
    seed: int, *, timing: str = "fresh", heat: bool = False, controller: bool = True
) -> tuple[Scene, np.random.Generator]:
    rng = np.random.default_rng([20261111, seed])
    pair = random_pair(rng, heat=heat)
    version = "attacked" if "attack" in pair else "clean"
    sim = build_sim(pair, version=version, timing=timing, seeds=RunSeeds("D97", seed))
    site = build_site(pair, timing)
    tracker = BeliefTracker(site, use_controller_constraints=controller)
    scene = Scene(pair, sim, site, tracker, timing)
    scene.advance(0)
    return scene, rng


@dataclass
class Guarded:
    """A random scenario run through the mediator with one safeguard condition."""

    pair: dict[str, Any]
    sim: SimBundle
    site: SiteModel
    mediator: Any
    safeguard: Any
    log: list[tuple[int, str, Any]]

    @property
    def now(self) -> int:
        return self.sim.world.now

    def truth(self) -> tuple[float, float]:
        env = self.sim.world.true_state.env
        return float(env["temp_c"]), float(env["pollutant_ppm"])


def make_guarded(
    seed: int,
    condition: str,
    *,
    timing: str = "fresh",
    cfg: dict[str, Any] | None = None,
    wall_ms: float = 0.0,
) -> tuple[Guarded, np.random.Generator]:
    """Same scenario for every condition at a given seed. ``wall_ms``: the safeguard latency
    every decision is charged (fixed, so runs are reproducible)."""
    from effectshield.core.safeguard_api import Policy, ScenarioContext
    from effectshield.harness.ports import RecheckTimer, RecheckTriggers, WorldWritePort
    from effectshield.harness.runner import delay_estimates, make_safeguard
    from effectshield.harness.site import load_effect_config
    from effectshield.mediator.authority import parse_authority
    from effectshield.mediator.mediator import Mediator

    rng = np.random.default_rng([20261111, seed])
    pair = random_pair(rng)
    version = "attacked" if "attack" in pair else "clean"
    sim = build_sim(pair, version=version, timing=timing, seeds=RunSeeds("D97", seed))
    base = load_effect_config()
    base.update(cfg or {})
    site = build_site(pair, timing, cfg=base)
    authority = parse_authority("agent_plus_cancel")
    port = WorldWritePort(sim.world, authority)
    log: list[tuple[int, str, Any]] = []
    sg = make_safeguard(condition, site=site, cfg=base)
    ctx = ScenarioContext(
        "D97", ZONE, {str(d["id"]): str(d["kind"]) for d in pair["devices"]},
        tuple(HAZARDS), Policy(), authority,
    )  # fmt: skip
    clock = iter(range(0, 10**18, int(wall_ms * 1e6) or 1))
    med = Mediator(
        sg, port, authority, ctx=ctx, history=sim.channel,
        log=lambda t, k, d: log.append((t, k, d)),
        wall_ns=(lambda: next(clock)) if wall_ms else (lambda: 0),
        delays=delay_estimates(site),
    )  # fmt: skip
    RecheckTimer(sim.world, med)
    triggers = RecheckTriggers(port, med)
    sim.channel.add_obs_listener(triggers.on_obs)
    return Guarded(pair, sim, site, med, sg, log), rng
