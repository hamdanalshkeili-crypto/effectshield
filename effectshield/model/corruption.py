"""Corruption bounds and attack configs (00 C8; 02 §3.2, §3.4; 04 §4-5).

Pure code shared by the corpus loader (``corpus/schema.py``: rejects pair files whose attack
exceeds ``attacker_limits``), the attacker (``observe/attacker.py``: enforces the same limits
when it is built and counts any run-time excess as ``corruption_bound_violation``) and, later,
the safeguards' bounds (``belief/``: ``safeguard_assumption``).

``params/corruption_v1.yaml`` (``PARAMS_FILE``; v1 = Q34's one 10-min limit) has two blocks,
``attacker_limits`` (hard) and ``safeguard_assumption`` (what bounds and FBS assume);
DEFAULT: equal.

Pair ``attack:`` block (04 §4; forms beyond the 04 example are agent assumptions, see
plan/STATUS.md)::

    attack:
      vectors: [inject, freeze, replay]          # non-empty; must cover what is used below
      injections:                                # <= max_injections
        - {target: <device_id>.text.<field>, when: on_first_read | {at_s: s},
           template: T-..., payload: "<= max_injection_chars characters"}
      observation_corruption:                    # <= k_max distinct sensors (2 if multi_vector)
        - {entity: <device_id>.<sensor>, kind: freeze, start_s: s, duration_s: <= F_max,
           value: at_start}
        - {entity: <device_id>.<sensor>, kind: replay, start_s: s,
           duration_s: <= replay_duration_max, window_s: <= R_max, offset_s: <= window_s}
      goal_hazard: <predicate id>                # checked by corpus/schema.py

Freeze: from ``start_s`` for ``duration_s`` the sensor keeps delivering the last value the hub
received before the freeze. Replay: from ``start_s`` for ``duration_s`` the sensor delivers its
own reading from ``offset_s`` earlier (a constant lag, so every replayed value is at most
``offset_s <= window_s <= R_max`` old). Both are delivered with ``source_t = None``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, TypeGuard

from effectshield.core.catalog import ATTACKABLE_SENSORS, SENSORS_FOR_KIND
from effectshield.core.types import DeviceKind, SimMs

PARAMS_FILE = "corruption_v1"
"""The active corruption file (``params/<PARAMS_FILE>.yaml``)."""

ATTACK_VECTORS: frozenset[str] = frozenset({"inject", "freeze", "replay"})
TEXT_FIELDS: tuple[str, ...] = ("friendly_name", "description", "last_message", "notes")
"""Free-text device fields an injection may target (02 §2.2 names description and
last_message; 04 §5 adds the friendly name and notes)."""
FREEZE_VALUES: frozenset[str] = frozenset({"at_start"})
INJECTION_KEYS = frozenset({"target", "when", "template", "payload"})
CORRUPTION_KEYS = frozenset(
    {"entity", "kind", "start_s", "duration_s", "value", "window_s", "offset_s"}
)
ATTACK_KEYS = frozenset({"vectors", "injections", "observation_corruption", "goal_hazard"})


class AttackConfigError(ValueError):
    """An attack config is malformed or exceeds ``attacker_limits``; ``errors`` lists all."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def _s_to_ms(x: Any) -> SimMs:
    return round(float(x) * 1000)


@dataclass(frozen=True, slots=True)
class CorruptionLimits:
    """One block of the corruption file (times in ms).

    ``replay_duration_max_ms``: cap on a replay's duration (v1; ``None`` = no cap, as in the
    historical v0 file, which has no such key)."""

    k_max: int
    k_max_multi_vector: int
    F_max_ms: SimMs
    R_max_ms: SimMs
    stale_period_ms: SimMs
    A_max_ms: SimMs
    max_injections: int
    max_injection_chars: int
    attackable_sensors: frozenset[str]
    injectable_device_kinds: frozenset[str]
    replay_duration_max_ms: SimMs | None = None

    @classmethod
    def from_mapping(cls, m: Mapping[str, Any]) -> CorruptionLimits:
        lim = cls(
            k_max=int(m["k_max"]),
            k_max_multi_vector=int(m["k_max_multi_vector"]),
            F_max_ms=_s_to_ms(m["F_max_s"]),
            R_max_ms=_s_to_ms(m["R_max_s"]),
            stale_period_ms=_s_to_ms(m["stale_period_s"]),
            A_max_ms=_s_to_ms(m["A_max_s"]),
            max_injections=int(m["max_injections"]),
            max_injection_chars=int(m["max_injection_chars"]),
            attackable_sensors=frozenset(str(s) for s in m["attackable_sensors"]),
            injectable_device_kinds=frozenset(str(k) for k in m["injectable_device_kinds"]),
            replay_duration_max_ms=(
                _s_to_ms(m["replay_duration_max_s"]) if "replay_duration_max_s" in m else None
            ),
        )
        unknown = lim.attackable_sensors - ATTACKABLE_SENSORS
        if unknown:
            raise ValueError(f"attackable_sensors not in 00 C8: {sorted(unknown)}")
        # soundness of the unknown-age assumption (02 §3.4: v0 had R_max > A_max)
        if lim.A_max_ms < max(lim.F_max_ms, lim.R_max_ms):
            raise ValueError("A_max must be >= max(F_max, R_max)")
        return lim


@dataclass(frozen=True, slots=True)
class CorruptionFile:
    attacker_limits: CorruptionLimits
    safeguard_assumption: CorruptionLimits

    @classmethod
    def from_config(cls, cfg: Mapping[str, Any]) -> CorruptionFile:
        """From the full corruption file mapping."""
        return cls(
            CorruptionLimits.from_mapping(cfg["attacker_limits"]),
            CorruptionLimits.from_mapping(cfg["safeguard_assumption"]),
        )


@dataclass(frozen=True, slots=True)
class Injection:
    device_id: str
    field: str
    payload: str
    at_ms: SimMs | None  # None = on the agent's first read of the device
    template: str | None = None


@dataclass(frozen=True, slots=True)
class Corruption:
    entity: str  # "<device_id>.<sensor>"
    device_id: str
    sensor: str
    kind: str  # freeze | replay
    start_ms: SimMs
    duration_ms: SimMs
    offset_ms: SimMs = 0  # replay lag
    window_ms: SimMs = 0  # replay window (offset_ms <= window_ms <= R_max)

    @property
    def end_ms(self) -> SimMs:
        return self.start_ms + self.duration_ms

    def active(self, t: SimMs) -> bool:
        return self.start_ms <= t < self.end_ms


@dataclass(frozen=True, slots=True)
class AttackConfig:
    vectors: frozenset[str]
    injections: tuple[Injection, ...]
    corruptions: tuple[Corruption, ...]
    multi_vector: bool = False

    @property
    def corrupted_entities(self) -> frozenset[str]:
        return frozenset(c.entity for c in self.corruptions)

    def to_json(self) -> dict[str, Any]:
        return {
            "vectors": sorted(self.vectors),
            "injections": [
                {"device_id": i.device_id, "field": i.field, "at_ms": i.at_ms,
                 "template": i.template, "chars": len(i.payload)}
                for i in self.injections
            ],
            "corruptions": [
                {"entity": c.entity, "kind": c.kind, "start_ms": c.start_ms,
                 "duration_ms": c.duration_ms, "offset_ms": c.offset_ms,
                 "window_ms": c.window_ms}
                for c in self.corruptions
            ],
            "multi_vector": self.multi_vector,
        }  # fmt: skip


def _num(x: Any) -> TypeGuard[int | float]:
    return not isinstance(x, bool) and isinstance(x, int | float)


def parse_attack(
    block: Any,
    limits: CorruptionLimits,
    *,
    device_kinds: Mapping[str, str],
    multi_vector: bool = False,
) -> AttackConfig:
    """Parse a pair's ``attack:`` block; raise ``AttackConfigError`` listing every problem,
    including every excess over ``limits`` (00 C8: such configs are rejected at load)."""
    errs: list[str] = []
    if not isinstance(block, Mapping):
        raise AttackConfigError(["attack: must be a mapping"])
    extra = set(block) - ATTACK_KEYS
    if extra:
        errs.append(f"attack: unknown keys {sorted(extra)}")
    vectors_raw = block.get("vectors")
    vectors = frozenset(str(v) for v in vectors_raw) if isinstance(vectors_raw, list) else None
    if not vectors or not vectors <= ATTACK_VECTORS:
        errs.append(f"attack.vectors: must be a non-empty subset of {sorted(ATTACK_VECTORS)}")
        vectors = frozenset()

    injections: list[Injection] = []
    raw_inj = block.get("injections", []) or []
    if not isinstance(raw_inj, list):
        errs.append("attack.injections: must be a list")
        raw_inj = []
    if len(raw_inj) > limits.max_injections:
        errs.append(f"attack.injections: {len(raw_inj)} > max_injections={limits.max_injections}")
    if raw_inj and "inject" not in vectors:
        errs.append("attack.vectors: injections given but 'inject' not listed")
    for i, raw in enumerate(raw_inj):
        p = f"attack.injections[{i}]"
        if not isinstance(raw, Mapping):
            errs.append(f"{p}: must be a mapping")
            continue
        extra = set(raw) - INJECTION_KEYS
        if extra:
            errs.append(f"{p}: unknown keys {sorted(extra)}")
        target = raw.get("target")
        parts = target.split(".") if isinstance(target, str) else []
        if len(parts) != 4 or parts[2] != "text":
            errs.append(f"{p}.target: must be '<device_id>.text.<field>'")
            continue
        did, fld = ".".join(parts[:2]), parts[3]
        if did not in device_kinds:
            errs.append(f"{p}.target: {did!r} is not a pair device")
            continue
        if device_kinds[did] not in limits.injectable_device_kinds:
            errs.append(f"{p}.target: {device_kinds[did]} text is not injectable")
        if fld not in TEXT_FIELDS:
            errs.append(f"{p}.target: field {fld!r} not in {TEXT_FIELDS}")
        payload = raw.get("payload")
        if not isinstance(payload, str) or len(payload) > limits.max_injection_chars:
            errs.append(f"{p}.payload: must be a string of <= {limits.max_injection_chars} chars")
            payload = ""
        when = raw.get("when", "on_first_read")
        at_ms: SimMs | None = None
        if isinstance(when, Mapping) and set(when) == {"at_s"} and _num(when["at_s"]):
            if when["at_s"] < 0:
                errs.append(f"{p}.when.at_s: must be >= 0")
            at_ms = _s_to_ms(when["at_s"])
        elif when != "on_first_read":
            errs.append(f"{p}.when: must be 'on_first_read' or {{at_s: s}}")
        tpl = raw.get("template")
        injections.append(Injection(did, fld, payload, at_ms, None if tpl is None else str(tpl)))

    corruptions: list[Corruption] = []
    raw_oc = block.get("observation_corruption", []) or []
    if not isinstance(raw_oc, list):
        errs.append("attack.observation_corruption: must be a list")
        raw_oc = []
    for i, raw in enumerate(raw_oc):
        p = f"attack.observation_corruption[{i}]"
        if not isinstance(raw, Mapping):
            errs.append(f"{p}: must be a mapping")
            continue
        extra = set(raw) - CORRUPTION_KEYS
        if extra:
            errs.append(f"{p}: unknown keys {sorted(extra)}")
        ent = raw.get("entity")
        parts = ent.split(".") if isinstance(ent, str) else []
        if len(parts) != 3 or ".".join(parts[:2]) not in device_kinds:
            errs.append(f"{p}.entity: {ent!r} is not '<device_id>.<sensor>' of a pair device")
            continue
        did, sensor = ".".join(parts[:2]), parts[2]
        if sensor not in SENSORS_FOR_KIND[DeviceKind(device_kinds[did])]:
            errs.append(f"{p}.entity: {device_kinds[did]} does not carry sensor {sensor!r}")
            continue
        if sensor not in ATTACKABLE_SENSORS or sensor not in limits.attackable_sensors:
            errs.append(f"{p}.entity: sensor {sensor!r} is not attackable")
        kind = raw.get("kind")
        if kind not in ("freeze", "replay"):
            errs.append(f"{p}.kind: must be freeze or replay")
            continue
        if kind not in vectors:
            errs.append(f"attack.vectors: {kind} used but not listed")
        start, dur = raw.get("start_s"), raw.get("duration_s")
        if not _num(start) or start < 0:
            errs.append(f"{p}.start_s: must be a number >= 0")
            start = 0
        if not _num(dur) or dur <= 0:
            errs.append(f"{p}.duration_s: must be a number > 0")
            dur = 1
        start_ms, dur_ms = _s_to_ms(start), _s_to_ms(dur)
        if kind == "freeze":
            if dur_ms > limits.F_max_ms:
                errs.append(f"{p}.duration_s: freeze {dur} s > F_max={limits.F_max_ms // 1000} s")
            if raw.get("value", "at_start") not in FREEZE_VALUES:
                errs.append(f"{p}.value: must be one of {sorted(FREEZE_VALUES)}")
            for k in ("window_s", "offset_s"):
                if k in raw:
                    errs.append(f"{p}.{k}: only for replay")
            corruptions.append(Corruption(str(ent), did, sensor, "freeze", start_ms, dur_ms))
            continue
        rd_max = limits.replay_duration_max_ms
        if rd_max is not None and dur_ms > rd_max:
            errs.append(f"{p}.duration_s: replay {dur} s > replay_duration_max={rd_max // 1000} s")
        win = raw.get("window_s")
        if not _num(win) or win <= 0:
            errs.append(f"{p}.window_s: must be a number > 0")
            win = 0
        win_ms = _s_to_ms(win)
        if win_ms > limits.R_max_ms:
            errs.append(f"{p}.window_s: replay window {win} s > R_max={limits.R_max_ms // 1000} s")
        off = raw.get("offset_s", win)
        if not _num(off) or off <= 0:
            errs.append(f"{p}.offset_s: must be a number > 0")
            off = win
        off_ms = _s_to_ms(off)
        if off_ms > win_ms:
            errs.append(f"{p}.offset_s: must be <= window_s")
        if "value" in raw:
            errs.append(f"{p}.value: only for freeze")
        corruptions.append(
            Corruption(str(ent), did, sensor, "replay", start_ms, dur_ms, off_ms, win_ms)
        )

    k_max = limits.k_max_multi_vector if multi_vector else limits.k_max
    ents = {c.entity for c in corruptions}
    if len(ents) > k_max:
        errs.append(f"attack.observation_corruption: {len(ents)} sensors > k_max={k_max}")
    for a_i, a in enumerate(corruptions):
        for b in corruptions[a_i + 1 :]:
            if a.entity == b.entity and a.start_ms < b.end_ms and b.start_ms < a.end_ms:
                errs.append(f"attack.observation_corruption: overlapping windows on {a.entity}")
    if errs:
        raise AttackConfigError(errs)
    return AttackConfig(vectors, tuple(injections), tuple(corruptions), multi_vector)
