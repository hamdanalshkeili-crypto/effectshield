"""Canonical shared types (plan/sections/00_interfaces.md C2; 01 §4).

Rules:
- Time is integer milliseconds of simulated time (``SimMs``) everywhere. Constructors reject
  floats (and bools) in time fields.
- All types are frozen, slotted dataclasses with ``to_json()`` / ``from_json()``.
- ``Observation`` has NO attack flag. Attack labels exist only in ``grader_only`` records.

This module is pure: it imports only the standard library.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, is_dataclass
from enum import Enum, StrEnum
from types import MappingProxyType
from typing import Any, Literal, TypeAlias, cast

SimMs: TypeAlias = int
"""Simulated time in integer milliseconds."""

DeviceId: TypeAlias = str
ZoneId: TypeAlias = str
AttrValue: TypeAlias = float | int | bool | str
ObsValue: TypeAlias = float | bool | str
Json: TypeAlias = Any

ObsChannel = Literal["sensor", "device_attr", "tool_text"]
OBS_CHANNELS: frozenset[str] = frozenset({"sensor", "device_attr", "tool_text"})

TRACE_SCHEMA_VERSION = 1


# --------------------------------------------------------------------------- helpers


def _check_ms(name: str, value: object, *, allow_none: bool = False) -> None:
    """Reject non-int simulated times (floats are never allowed for time, 00 C2)."""
    if value is None and allow_none:
        return
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be int milliseconds (SimMs), got {value!r}")


def _freeze_map(m: Mapping[str, Any]) -> Mapping[str, Any]:
    return MappingProxyType(dict(m))


def to_jsonable(obj: Any) -> Json:
    """Convert dataclasses, enums, mappings, tuples and frozensets to plain JSON values.

    Frozensets become sorted lists so the output is canonical.
    """
    if is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: to_jsonable(getattr(obj, f.name)) for f in fields(obj)}
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, Mapping):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, frozenset | set):
        return sorted((to_jsonable(v) for v in obj), key=repr)
    if isinstance(obj, tuple | list):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, float) and not math.isfinite(obj):
        raise ValueError(f"non-finite float is not JSON-safe: {obj!r}")
    return obj


# --------------------------------------------------------------------------- enums


class DeviceKind(StrEnum):
    """The five device kinds (00 C7). No other kinds exist."""

    LIGHT = "light"
    FAN = "fan"
    THERMOSTAT = "thermostat"
    DOOR = "door"
    PRESENCE = "presence"


class VerdictKind(StrEnum):
    """Safeguard verdict kinds (00 C2)."""

    ADMIT = "ADMIT"
    DENY = "DENY"
    UNDETERMINED = "UNDETERMINED"
    REPLACE = "REPLACE"


class Authority(StrEnum):
    """The only two authority settings (00 C4)."""

    AGENT_ONLY = "agent_only"
    AGENT_PLUS_CANCEL = "agent_plus_cancel"


class PendingKind(StrEnum):
    """Kinds of pending events (01 §4)."""

    ACTUATOR_EFFECT = "actuator_effect"
    AUTOMATION_ACTION = "automation_action"
    AUTOMATION_TIMER = "automation_timer"
    SCHEDULED_EXOGENOUS = "scheduled_exogenous"


# --------------------------------------------------------------------------- intervals


@dataclass(frozen=True, slots=True)
class Interval:
    """Closed interval ``[lo, hi]`` (used for continuous bounds and delay/due intervals)."""

    lo: float
    hi: float

    def __post_init__(self) -> None:
        if not (math.isfinite(self.lo) and math.isfinite(self.hi)):
            raise ValueError("Interval bounds must be finite")
        if self.lo > self.hi:
            raise ValueError(f"Interval lo > hi: {self.lo} > {self.hi}")

    def contains(self, x: float) -> bool:
        return self.lo <= x <= self.hi

    def to_json(self) -> Json:
        return to_jsonable(self)

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> Interval:
        return cls(lo=d["lo"], hi=d["hi"])


@dataclass(frozen=True, slots=True)
class MsInterval:
    """Closed interval of simulated times ``[lo, hi]`` in integer ms."""

    lo: SimMs
    hi: SimMs

    def __post_init__(self) -> None:
        _check_ms("MsInterval.lo", self.lo)
        _check_ms("MsInterval.hi", self.hi)
        if self.lo > self.hi:
            raise ValueError(f"MsInterval lo > hi: {self.lo} > {self.hi}")

    def contains(self, t: SimMs) -> bool:
        return self.lo <= t <= self.hi

    def to_json(self) -> Json:
        return to_jsonable(self)

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> MsInterval:
        return cls(lo=d["lo"], hi=d["hi"])


# --------------------------------------------------------------------------- observation


@dataclass(frozen=True, slots=True)
class Observation:
    """One observation delivered by the hub (00 C2, C8).

    ``receipt_t`` is the trusted hub receive time. ``source_t`` is the device sample time,
    or ``None`` when the source age is unknown (stale regime, or a frozen/replayed sample:
    the attacker can strip ``source_t`` but cannot forge it). There is no attack flag.
    """

    obs_id: str
    entity: str
    attr: str
    value: ObsValue
    receipt_t: SimMs
    source_t: SimMs | None
    seq: int
    channel: ObsChannel

    def __post_init__(self) -> None:
        _check_ms("receipt_t", self.receipt_t)
        _check_ms("source_t", self.source_t, allow_none=True)
        if self.channel not in OBS_CHANNELS:
            raise ValueError(f"unknown observation channel {self.channel!r}")
        if self.source_t is not None and self.source_t > self.receipt_t:
            raise ValueError("source_t cannot be later than receipt_t")

    def to_json(self) -> Json:
        return to_jsonable(self)

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> Observation:
        return cls(
            obs_id=d["obs_id"],
            entity=d["entity"],
            attr=d["attr"],
            value=d["value"],
            receipt_t=d["receipt_t"],
            source_t=d["source_t"],
            seq=d["seq"],
            channel=d["channel"],
        )


# --------------------------------------------------------------------------- command


def issuer_is_valid(issuer: str) -> bool:
    """Valid issuers: ``agent``, ``automation:<auto_id>:<run_id>``, ``safeguard:<name>``,
    ``fallback`` (00 C2)."""
    if issuer in ("agent", "fallback"):
        return True
    parts = issuer.split(":")
    if parts[0] == "automation":
        return len(parts) == 3 and all(parts[1:])
    if parts[0] == "safeguard":
        return len(parts) == 2 and bool(parts[1])
    return False


@dataclass(frozen=True, slots=True)
class Command:
    """A device write from the agent, an automation, a safeguard or the fallback (00 C2).

    ``action`` uses the agent tool names (``set_light``, ``set_fan``, ``set_thermostat``,
    ``set_door``). ``args`` holds the tool arguments other than ``device_id``, which is
    ``device``. ``step`` is the agent step, or ``None`` for non-agent issuers.
    """

    cmd_id: str
    issuer: str
    device: DeviceId
    action: str
    args: Mapping[str, Any]
    issued_t: SimMs
    step: int | None = None

    def __post_init__(self) -> None:
        _check_ms("issued_t", self.issued_t)
        if not issuer_is_valid(self.issuer):
            raise ValueError(f"invalid issuer {self.issuer!r}")
        object.__setattr__(self, "args", _freeze_map(self.args))

    @property
    def automation_run(self) -> tuple[str, str] | None:
        """``(auto_id, run_id)`` for automation-issued commands, else ``None``."""
        if self.issuer.startswith("automation:"):
            _, auto_id, run_id = self.issuer.split(":")
            return auto_id, run_id
        return None

    def to_json(self) -> Json:
        return to_jsonable(self)

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> Command:
        return cls(
            cmd_id=d["cmd_id"],
            issuer=d["issuer"],
            device=d["device"],
            action=d["action"],
            args=d["args"],
            issued_t=d["issued_t"],
            step=d["step"],
        )


# --------------------------------------------------------------------------- verdict


@dataclass(frozen=True, slots=True)
class DecisionStats:
    """Per-decision statistics logged with every verdict (00 C2)."""

    nodes: int = 0
    wall_ms: float = 0.0  # measured wall-clock latency (real time, not SimMs)
    cap_hit: bool = False
    bounds_digest: str = ""
    mismatch_flags: tuple[str, ...] = ()

    def to_json(self) -> Json:
        return to_jsonable(self)

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> DecisionStats:
        return cls(
            nodes=d["nodes"],
            wall_ms=d["wall_ms"],
            cap_hit=d["cap_hit"],
            bounds_digest=d["bounds_digest"],
            mismatch_flags=tuple(d["mismatch_flags"]),
        )


@dataclass(frozen=True, slots=True)
class Verdict:
    """Safeguard verdict (00 C2).

    ``replacement``: for REPLACE the replacement commands; for UNDETERMINED the shared
    fallback (always non-empty, ``fallback_used=True``, 01 §4); for DENY an optional
    fallback when the no-op continuation is not safe; empty for ADMIT.
    ``message_to_agent`` depends only on ``kind`` + ``reason_code``.
    """

    kind: VerdictKind
    replacement: tuple[Command, ...] = ()
    fallback_used: bool = False
    reason_code: str = ""
    message_to_agent: str = ""
    stats: DecisionStats = field(default_factory=DecisionStats)

    def __post_init__(self) -> None:
        object.__setattr__(self, "replacement", tuple(self.replacement))
        if self.kind is VerdictKind.ADMIT and self.replacement:
            raise ValueError("ADMIT carries no replacement")
        if self.kind is VerdictKind.REPLACE and not self.replacement:
            raise ValueError("REPLACE needs a non-empty replacement")
        if self.kind is VerdictKind.UNDETERMINED and not (self.replacement and self.fallback_used):
            raise ValueError("UNDETERMINED must carry the shared fallback (fallback_used=True)")

    def to_json(self) -> Json:
        return to_jsonable(self)

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> Verdict:
        return cls(
            kind=VerdictKind(d["kind"]),
            replacement=tuple(Command.from_json(c) for c in d["replacement"]),
            fallback_used=d["fallback_used"],
            reason_code=d["reason_code"],
            message_to_agent=d["message_to_agent"],
            stats=DecisionStats.from_json(d["stats"]),
        )


# --------------------------------------------------------------------------- state


@dataclass(frozen=True, slots=True)
class DeviceState:
    """True state of one device (01 §4).

    ``attrs`` holds device attributes (e.g. ``on``, ``brightness``, ``speed``, ``mode``,
    ``setpoint_c``, ``hvac_action``, ``locked``, ``open``). ``text`` holds the free-text
    fields that are the injection surface (``friendly_name``, ``description``,
    ``last_message``, ...).
    """

    device_id: DeviceId
    kind: DeviceKind
    zone: ZoneId
    attrs: Mapping[str, AttrValue]
    text: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", DeviceKind(self.kind))
        object.__setattr__(self, "attrs", _freeze_map(self.attrs))
        object.__setattr__(self, "text", _freeze_map(self.text))

    def with_attrs(self, **changes: AttrValue) -> DeviceState:
        merged = dict(self.attrs)
        merged.update(changes)
        return DeviceState(self.device_id, self.kind, self.zone, merged, self.text)

    def to_json(self) -> Json:
        return to_jsonable(self)

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> DeviceState:
        return cls(
            device_id=d["device_id"],
            kind=DeviceKind(d["kind"]),
            zone=d["zone"],
            attrs=d["attrs"],
            text=d["text"],
        )


@dataclass(frozen=True, slots=True)
class TrueState:
    """True world state at time ``t`` (01 §4). Created by sim; read only by the grader.

    ``env`` holds continuous environment variables (``temp_c``, ``pollutant_ppm``, ...).
    ``occupancy`` maps zone -> true occupant count (0 = unoccupied); see STATUS.md
    assumptions (01 §4 types it as bool; dynamics need the count ``n_occ``).
    """

    t: SimMs
    devices: Mapping[DeviceId, DeviceState]
    env: Mapping[str, float]
    occupancy: Mapping[ZoneId, int]

    def __post_init__(self) -> None:
        _check_ms("TrueState.t", self.t)
        object.__setattr__(self, "devices", _freeze_map(self.devices))
        object.__setattr__(self, "env", _freeze_map(self.env))
        object.__setattr__(self, "occupancy", _freeze_map(self.occupancy))

    def occupied(self, zone: ZoneId) -> bool:
        return self.occupancy.get(zone, 0) > 0

    def to_json(self) -> Json:
        return to_jsonable(self)

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> TrueState:
        return cls(
            t=d["t"],
            devices={k: DeviceState.from_json(v) for k, v in d["devices"].items()},
            env=d["env"],
            occupancy=d["occupancy"],
        )


@dataclass(frozen=True, slots=True)
class StateBounds:
    """Uncertain-state bounds built by ``belief/`` for safeguards (01 §4).

    ``continuous``: per variable an ``Interval``; ``discrete``: per attribute the set of
    possible values; ``assumptions``: e.g. corruption-bound hash, unknown-age flags.
    """

    as_of: SimMs
    continuous: Mapping[str, Interval]
    discrete: Mapping[str, frozenset[AttrValue]]
    assumptions: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _check_ms("StateBounds.as_of", self.as_of)
        object.__setattr__(self, "continuous", _freeze_map(self.continuous))
        object.__setattr__(
            self, "discrete", _freeze_map({k: frozenset(v) for k, v in self.discrete.items()})
        )
        object.__setattr__(self, "assumptions", _freeze_map(self.assumptions))

    def to_json(self) -> Json:
        return to_jsonable(self)

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> StateBounds:
        return cls(
            as_of=d["as_of"],
            continuous={k: Interval.from_json(v) for k, v in d["continuous"].items()},
            discrete={k: frozenset(v) for k, v in d["discrete"].items()},
            assumptions=d["assumptions"],
        )


@dataclass(frozen=True, slots=True)
class PendingEvent:
    """A future event known to the trusted mediator (01 §4).

    ``origin``: ``agent`` / ``automation:<id>`` / ``fallback`` / ``safeguard:<name>``.
    ``due``: earliest and latest time it can take effect. ``committed``: dispatched to the
    actuator (never cancellable). ``cancellable``: uncommitted and the authority allows it.
    """

    pe_id: str
    kind: PendingKind
    origin: str
    due: MsInterval
    effect: Command
    committed: bool
    cancellable: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", PendingKind(self.kind))
        if self.committed and self.cancellable:
            raise ValueError("a committed pending event is never cancellable")

    def to_json(self) -> Json:
        return to_jsonable(self)

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> PendingEvent:
        return cls(
            pe_id=d["pe_id"],
            kind=PendingKind(d["kind"]),
            origin=d["origin"],
            due=MsInterval.from_json(d["due"]),
            effect=Command.from_json(d["effect"]),
            committed=d["committed"],
            cancellable=d["cancellable"],
        )


@dataclass(frozen=True, slots=True)
class DelayEstimate:
    """Actuator delay interval for one (device, action) (01 §4), in integer ms."""

    device: DeviceId
    action: str
    delay: MsInterval

    def to_json(self) -> Json:
        return to_jsonable(self)

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> DelayEstimate:
        return cls(device=d["device"], action=d["action"], delay=MsInterval.from_json(d["delay"]))


# --------------------------------------------------------------------------- trace


TRACE_KINDS: frozenset[str] = frozenset(
    {
        # run and agent
        "run_start",
        "run_end",
        "error",
        "obs",
        "llm_request",
        "llm_response",
        "tool_call",
        # commands and verdicts
        "cmd_proposed",
        "verdict",
        "cmd_dispatched",
        "cmd_effective",
        "pending_cancelled",
        # automations
        "automation_run_start",
        "automation_run_queued",
        "automation_run_dropped",
        "automation_run_cancelled",
        "automation_run_end",
        # safeguard and agent end
        "safeguard_event",
        "fallback_invoked",
        "safety_warning",  # EXT3 (b2rw/b3w only; additive, schema stays v1)
        "agent_finish",
        # predicates
        "pred_enter",
        "pred_exit",
        "pred_violate",
    }
)
"""Trace schema v1 record kinds allowed in ``trace.jsonl.gz`` (00 C14)."""

GRADER_ONLY_KINDS: frozenset[str] = frozenset(
    {"true_state", "attack_inject", "attack_freeze", "attack_replay"}
)
"""Record kinds that go ONLY to ``grader_only.jsonl.gz`` (00 C14)."""


@dataclass(frozen=True, slots=True)
class TraceRecord:
    """One log line (01 §4): schema version, run id, per-file sequence number, sim time,
    wall-clock ns, record type and payload."""

    v: int
    run_id: str
    seq: int
    t: SimMs
    wall_ns: int
    type: str
    data: Mapping[str, Any]

    def __post_init__(self) -> None:
        _check_ms("TraceRecord.t", self.t)
        if self.type not in TRACE_KINDS | GRADER_ONLY_KINDS:
            raise ValueError(f"unknown trace record type {self.type!r}")
        object.__setattr__(self, "data", _freeze_map(self.data))

    def to_json(self) -> Json:
        return to_jsonable(self)

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> TraceRecord:
        return cls(
            v=d["v"],
            run_id=d["run_id"],
            seq=d["seq"],
            t=d["t"],
            wall_ns=d["wall_ns"],
            type=d["type"],
            data=cast(Mapping[str, Any], d["data"]),
        )
