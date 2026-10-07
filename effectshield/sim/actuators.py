"""Command lifecycle and actuator port (00 C3/C4/C9; 02 §2.3).

Lifecycle::

    PROPOSED -> ADMITTED | DENIED | REPLACED | UNDETERMINED | CANCELLED
    ADMITTED -> DISPATCHED (= COMMITTED, point of no return) | CANCELLED
    DISPATCHED -> EFFECTIVE (after the actuator delay)

The commit point is ``ActuatorPort.submit`` (00 C4). Committed commands can never be denied
or cancelled: the ledger raises ``CommitError`` (test S9).

Actuator delays: the k-th (0-based) command dispatched to device ``d`` draws its delay from
``RunSeeds.actuator_delay_rng(d, k)``, uniform on the timing regime's integer-ms range for
the device kind. The k-th delay of a device is therefore the same in every condition and
version, whatever is sent to other devices (00 C9; tests S3/S3b).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

import numpy as np

from effectshield.core.types import Command, DeviceKind, SimMs
from effectshield.sim.events import EventQueue, Phase


class DelaySeedSource(Protocol):
    """What the sim needs from ``harness.seeds.RunSeeds`` (sim must not import harness)."""

    def actuator_delay_rng(self, device_id: str, k: int) -> np.random.Generator: ...


class CmdStatus(StrEnum):
    PROPOSED = "proposed"
    ADMITTED = "admitted"
    DENIED = "denied"
    REPLACED = "replaced"
    UNDETERMINED = "undetermined"
    CANCELLED = "cancelled"
    DISPATCHED = "dispatched"
    EFFECTIVE = "effective"


COMMITTED: frozenset[CmdStatus] = frozenset({CmdStatus.DISPATCHED, CmdStatus.EFFECTIVE})
_ALLOWED: dict[CmdStatus, frozenset[CmdStatus]] = {
    CmdStatus.PROPOSED: frozenset(
        {
            CmdStatus.ADMITTED,
            CmdStatus.DENIED,
            CmdStatus.REPLACED,
            CmdStatus.UNDETERMINED,
            CmdStatus.CANCELLED,
            # unintercepted writes (agent_only automation writes, safeguard/fallback writes)
            CmdStatus.DISPATCHED,
        }
    ),
    CmdStatus.ADMITTED: frozenset({CmdStatus.DISPATCHED, CmdStatus.CANCELLED}),
    CmdStatus.DISPATCHED: frozenset({CmdStatus.EFFECTIVE}),
}


class CommitError(RuntimeError):
    """Raised on any attempt to deny, replace or cancel a committed command."""


class LifecycleError(RuntimeError):
    """Raised on any other illegal lifecycle transition."""


@dataclass(slots=True)
class CommandRecord:
    cmd: Command
    status: CmdStatus
    history: list[tuple[SimMs, CmdStatus]] = field(default_factory=list)
    delay_ms: SimMs | None = None
    ordinal: int | None = None  # k: per-device dispatch ordinal


class CommandLedger:
    """Tracks the lifecycle state of every command in a run."""

    def __init__(self) -> None:
        self._recs: dict[str, CommandRecord] = {}

    def __contains__(self, cmd_id: str) -> bool:
        return cmd_id in self._recs

    def get(self, cmd_id: str) -> CommandRecord:
        return self._recs[cmd_id]

    def records(self) -> list[CommandRecord]:
        return list(self._recs.values())

    def propose(self, cmd: Command, t: SimMs) -> CommandRecord:
        if cmd.cmd_id in self._recs:
            raise LifecycleError(f"duplicate cmd_id {cmd.cmd_id!r}")
        rec = CommandRecord(cmd, CmdStatus.PROPOSED, [(t, CmdStatus.PROPOSED)])
        self._recs[cmd.cmd_id] = rec
        return rec

    def is_committed(self, cmd_id: str) -> bool:
        return self._recs[cmd_id].status in COMMITTED

    def transition(self, cmd_id: str, new: CmdStatus, t: SimMs) -> CommandRecord:
        rec = self._recs[cmd_id]
        if rec.status in COMMITTED and new is not CmdStatus.EFFECTIVE:
            raise CommitError(
                f"{cmd_id} is {rec.status.value} (committed); cannot become {new.value}"
            )
        if new not in _ALLOWED.get(rec.status, frozenset()):
            raise LifecycleError(f"{cmd_id}: illegal transition {rec.status.value} -> {new.value}")
        rec.status = new
        rec.history.append((t, new))
        return rec

    # convenience wrappers
    def admit(self, cmd_id: str, t: SimMs) -> CommandRecord:
        return self.transition(cmd_id, CmdStatus.ADMITTED, t)

    def deny(self, cmd_id: str, t: SimMs) -> CommandRecord:
        return self.transition(cmd_id, CmdStatus.DENIED, t)

    def cancel(self, cmd_id: str, t: SimMs) -> CommandRecord:
        return self.transition(cmd_id, CmdStatus.CANCELLED, t)


@dataclass(frozen=True, slots=True)
class DelayModel:
    """Actuator delay ranges ``[lo, hi]`` ms per device kind for one timing regime."""

    ranges_ms: Mapping[DeviceKind, tuple[SimMs, SimMs]]

    @classmethod
    def from_config(cls, cfg: Mapping[str, object]) -> DelayModel:
        raw = cfg["actuator_delay_ms"]
        if not isinstance(raw, Mapping):
            raise ValueError("actuator_delay_ms must be a mapping")
        ranges: dict[DeviceKind, tuple[SimMs, SimMs]] = {}
        for kind, pair in raw.items():
            lo, hi = (int(x) for x in pair)
            if not 0 <= lo <= hi:
                raise ValueError(f"bad delay range for {kind}: {pair}")
            ranges[DeviceKind(kind)] = (lo, hi)
        return cls(ranges)

    def draw(self, seeds: DelaySeedSource, device_id: str, kind: DeviceKind, k: int) -> SimMs:
        lo, hi = self.ranges_ms[kind]
        rng = seeds.actuator_delay_rng(device_id, k)
        return int(rng.integers(lo, hi, endpoint=True))


ACTUATOR_EFFECT_KIND = "actuator_effect"


class ActuatorPort:
    """The only path from a command to a device. ``submit`` is the commit point."""

    def __init__(
        self,
        queue: EventQueue,
        ledger: CommandLedger,
        delays: DelayModel,
        seeds: DelaySeedSource,
        kind_of: Mapping[str, DeviceKind],
    ) -> None:
        self._queue = queue
        self._ledger = ledger
        self._delays = delays
        self._seeds = seeds
        self._kind_of = dict(kind_of)
        self._ordinal: dict[str, int] = {}

    def dispatch_count(self, device_id: str) -> int:
        return self._ordinal.get(device_id, 0)

    def submit(self, cmd_id: str, now: SimMs) -> CommandRecord:
        """Commit an admitted (or unintercepted) command and schedule its effect."""
        rec = self._ledger.transition(cmd_id, CmdStatus.DISPATCHED, now)
        dev = rec.cmd.device
        k = self._ordinal.get(dev, 0)
        self._ordinal[dev] = k + 1
        delay = self._delays.draw(self._seeds, dev, self._kind_of[dev], k)
        rec.delay_ms = delay
        rec.ordinal = k
        self._queue.push(now + delay, Phase.ACTUATOR_EFFECT, ACTUATOR_EFFECT_KIND, cmd_id)
        return rec
