"""Helpers for simulator tests."""

from __future__ import annotations

from collections.abc import Iterable

from effectshield.core.types import Command, DeviceKind, DeviceState
from effectshield.harness.config import load_timing
from effectshield.harness.seeds import RunSeeds
from effectshield.sim.actuators import DelayModel
from effectshield.sim.devices import make_device
from effectshield.sim.world import LogFn, World

ZONE = "kitchen"


def room() -> list[DeviceState]:
    return [
        make_device("light.k", "light", ZONE),
        make_device("fan.k", "fan", ZONE),
        make_device("thermostat.k", "thermostat", ZONE),
        make_device("door.k", "door", ZONE),
        make_device("presence.k", "presence", ZONE),
    ]


def make_world(
    seeds: RunSeeds | None = None,
    *,
    regime: str = "fresh",
    delays: DelayModel | None = None,
    devices: Iterable[DeviceState] | None = None,
    temp_c: float = 30.0,
    log: LogFn | None = None,
    log_grader_only: LogFn | None = None,
) -> World:
    return World(
        devices if devices is not None else room(),
        {"temp_c": temp_c, "pollutant_ppm": 600.0},
        {ZONE: 2},
        seeds=seeds or RunSeeds("D01", 0),
        delays=delays or DelayModel.from_config(load_timing(regime)),
        log=log,
        log_grader_only=log_grader_only,
    )


def fixed_delays(ms: int) -> DelayModel:
    return DelayModel({k: (ms, ms) for k in DeviceKind if k is not DeviceKind.PRESENCE})


def cmd(
    cmd_id: str, device: str, action: str, t: int, issuer: str = "agent", **args: object
) -> Command:
    return Command(cmd_id, issuer, device, action, args, t, 1 if issuer == "agent" else None)
