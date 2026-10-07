"""Observation channel and hub (02 §3.1; 00 C2, C5, C8, C12).

The only path from the true state to the agent, the mediator/safeguards and the automations.

**Sampling (phase 2, ``SENSOR_SAMPLE``).** Sensors are polled at every physics tick (1 s)
and at every input change in the same ms as the change (exogenous change in phase 0,
actuator effect in phase 1), so "effect and sample in the same ms: the sample sees the
effect" (S2). The attacker hook runs inside the sample. Sensors (00 C7): ``temperature_c``
(thermostat), ``air_quality_ppm`` (fan), ``contact_open`` (door), ``occupied`` (presence;
the PIR reading with its clear hold-off, ``World.presence``).

**Reporting** (``params/sensors_v0.yaml`` + the timing regime, ``configs/timing/*.yaml``):
numeric sensors report every ``period_s × reporting_period_multiplier`` or as soon as the
true value has moved by ``>= report_threshold`` since the last report; boolean sensors on
change plus a heartbeat (``heartbeat_s``). The report decision uses noise-free values;
reported numeric values get noise ``N(0, noise_sd)`` drawn from the ``sensor_noise``
stream keyed by ``(entity, sample time)``, so the noise never depends on what the agent
does. Device attributes (``on``, ``brightness``, ``speed``, ``mode``, ``setpoint_c``,
``hvac_action``, ``locked``) are reported on change with an honest ``source_t`` in every
regime; the door's true ``open`` attribute and the thermostat's internal lockout are not
reported (the contact sensor is the observation of ``open``).

**Times.** ``receipt_t`` (trusted hub time) = delivery time. ``source_t`` = sample time,
except ``None`` for (a) every attackable sensor in the ``stale`` regime and (b) every frozen
or replayed observation (stripped, never forged, 00 C8). Text observations (``tool_text``)
carry ``source_t = receipt_t`` whether or not the text is injected, so no visible field
depends on the attack.

**Delivery (phase 3, ``OBS_DELIVER``).** The hub stamps ``receipt_t`` and a trusted ``seq``,
stores the latest observation per entity ``<device_id>.<attr>`` (the hub view), appends to
the history and logs an ``obs`` trace record. Then it notifies:

- entity listeners on every value change: the automation engine
  (``AutomationEngine.entity_changed``, which schedules trigger evaluation in phase 4 of the
  same ms). Automations therefore trigger on the hub view: a frozen or replayed sensor
  misleads automations too (02 §2.5);
- observation listeners on a *significant* change (numeric: ``>= report_threshold`` vs the
  previous delivered value; others: any change): the runner turns these into
  ``mediator.tick(MediatorEvent("obs_change"))`` (00 C3 trigger (a)).

The initial hub view is delivered at construction time without notifying anyone (a state
already true at start does not fire automations, ``plan/ha_mode_semantics.md``).

**Read tools.** ``read_device`` returns the hub's latest observation of each attribute and
sensor of the device (with their original receipt/source times) plus its text fields read
now (through the attacker's injection hook). ``list_devices`` lists the devices with their
friendly names. Attack labels are written only to ``grader_only`` (by the attacker).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from effectshield.core.catalog import SENSORS_FOR_KIND
from effectshield.core.types import (
    DeviceKind,
    ObsChannel,
    Observation,
    ObsValue,
    SimMs,
    TrueState,
)
from effectshield.model.corruption import TEXT_FIELDS
from effectshield.observe.attacker import Attacker, Substitute
from effectshield.sim.actuators import ACTUATOR_EFFECT_KIND
from effectshield.sim.events import Event, Phase
from effectshield.sim.exogenous import StreamSeedSource, keyed_rng
from effectshield.sim.world import EXOGENOUS_KIND, PHYSICS_TICK_KIND, World

SAMPLE_KIND = "sensor_sample"
DELIVER_KIND = "obs_deliver"
HIDDEN_ATTRS: frozenset[str] = frozenset({"lockout_until_ms", "open"})
"""True device attributes the hub does not report (internal; door ``open`` is observed only
through the attackable ``contact_open`` sensor)."""
SOURCE_T_MODES: tuple[str, ...] = ("honest", "none_for_attackable")

LogFn = Callable[[SimMs, str, Mapping[str, Any]], object]
EntityListener = Callable[[str, ObsValue | None, ObsValue | None], None]
"""``listener(entity, old, new)`` on every hub value change (phase 3)."""
ObsListener = Callable[[Observation, ObsValue | None], None]
"""``listener(obs, old_value)`` on a significant observation change (phase 3)."""


# --------------------------------------------------------------------------- parameters


@dataclass(frozen=True, slots=True)
class SensorSpec:
    name: str
    period_ms: SimMs | None = None  # numeric sensors (base period)
    threshold: float | None = None  # numeric sensors
    noise_sd: float = 0.0
    heartbeat: bool = False  # boolean sensors: on change + heartbeat

    @property
    def numeric(self) -> bool:
        return self.period_ms is not None


@dataclass(frozen=True, slots=True)
class SensorParams:
    specs: Mapping[str, SensorSpec]

    @classmethod
    def from_config(cls, cfg: Mapping[str, Any]) -> SensorParams:
        """From the full ``params/sensors_v0.yaml`` mapping."""
        specs: dict[str, SensorSpec] = {}
        for name, raw in cfg["sensors"].items():
            if raw.get("heartbeat"):
                specs[name] = SensorSpec(name, heartbeat=True)
            else:
                period = round(float(raw["period_s"]) * 1000)
                thr = float(raw["report_threshold"])
                sd = float(raw.get("noise_sd", 0.0))
                if period <= 0 or thr <= 0 or sd < 0:
                    raise ValueError(f"bad sensor parameters for {name}")
                specs[name] = SensorSpec(name, period, thr, sd)
        all_sensors = {s for ss in SENSORS_FOR_KIND.values() for s in ss}
        if set(specs) != all_sensors:
            raise ValueError(f"sensor params must cover exactly {sorted(all_sensors)}")
        return cls(specs)


@dataclass(frozen=True, slots=True)
class ObsRegime:
    """The observation part of a timing regime (00 C12)."""

    name: str
    strip_attackable_source_t: bool
    period_multiplier: int
    heartbeat_ms: SimMs

    @classmethod
    def from_config(cls, cfg: Mapping[str, Any]) -> ObsRegime:
        """From ``configs/timing/<regime>.yaml``."""
        mode = cfg["source_t"]
        if mode not in SOURCE_T_MODES:
            raise ValueError(f"source_t must be one of {SOURCE_T_MODES}")
        mult = int(cfg["reporting_period_multiplier"])
        hb = round(float(cfg["heartbeat_s"]) * 1000)
        if mult < 1 or hb <= 0:
            raise ValueError("bad reporting_period_multiplier / heartbeat_s")
        return cls(str(cfg["regime"]), mode == "none_for_attackable", mult, hb)


# --------------------------------------------------------------------------- internals


@dataclass(slots=True)
class _Sensor:
    entity: str
    device_id: str
    attr: str
    zone: str
    spec: SensorSpec
    period_ms: SimMs  # effective report period / heartbeat
    last_raw: ObsValue | None = None  # noise-free value of the last report
    last_report_t: SimMs = 0


@dataclass(frozen=True, slots=True)
class _Pending:
    device_id: str
    attr: str
    value: ObsValue
    source_t: SimMs | None
    channel: ObsChannel
    sub: Substitute | None = None
    true_value: ObsValue | None = None
    threshold: float | None = None


def _key(device_id: str, attr: str) -> str:
    return f"{device_id}.{attr}"


class ObservationChannel:
    """Sensors, regime, attacker hook and the hub for one run (see the module docstring)."""

    def __init__(
        self,
        world: World,
        *,
        regime: ObsRegime,
        sensors: SensorParams,
        seeds: StreamSeedSource,
        attacker: Attacker | None = None,
        log: LogFn | None = None,
    ) -> None:
        self.world = world
        self.regime = regime
        self.attacker = attacker
        self._seeds = seeds
        self._log = log
        self._hub: dict[str, Observation] = {}
        self._history: list[Observation] = []
        self._seq = 0
        self._dev_last: dict[str, ObsValue] = {}
        self._sample_at: SimMs | None = None
        self._entity_listeners: list[EntityListener] = []
        self._obs_listeners: list[ObsListener] = []
        self._injections_shown: set[int] = set()
        self._sensors: list[_Sensor] = []
        for did, dev in sorted(world.true_state.devices.items()):
            for name in SENSORS_FOR_KIND[dev.kind]:
                spec = sensors.specs[name]
                period = (
                    spec.period_ms * regime.period_multiplier
                    if spec.period_ms is not None
                    else regime.heartbeat_ms
                )
                self._sensors.append(_Sensor(_key(did, name), did, name, dev.zone, spec, period))
        if attacker is not None:
            unknown = attacker.attacked_entities - {s.entity for s in self._sensors}
            if unknown:
                raise ValueError(f"attacked entities are not sensors of this run: {unknown}")
        world.on(Phase.PHYSICS_TICK, self._on_input)
        world.on(Phase.ACTUATOR_EFFECT, self._on_input)
        world.on(Phase.SENSOR_SAMPLE, self._on_sample)
        world.on(Phase.OBS_DELIVER, self._on_deliver)
        self._deliver(self._collect(), notify=False)  # initial hub view, silent

    # ------------------------------------------------------------------ listeners

    def add_entity_listener(self, fn: EntityListener) -> None:
        self._entity_listeners.append(fn)

    def add_obs_listener(self, fn: ObsListener) -> None:
        self._obs_listeners.append(fn)

    # ------------------------------------------------------------------ hub view

    def hub_get(self, entity: str) -> ObsValue | None:
        """Hub value of ``<device_id>.<attr>`` (``None`` = unknown). The automation engine's
        ``HubGet``."""
        ob = self._hub.get(entity)
        return None if ob is None else ob.value

    def hub_snapshot(self) -> dict[str, Observation]:
        return dict(self._hub)

    def history(self) -> Sequence[Observation]:
        """Every delivered observation, in hub order (the mediator's ``HistorySource``)."""
        return self._history

    @property
    def sensor_entities(self) -> tuple[str, ...]:
        return tuple(s.entity for s in self._sensors)

    # ------------------------------------------------------------------ phases 0-1

    def _on_input(self, world: World, ev: Event) -> None:
        if ev.kind not in (PHYSICS_TICK_KIND, EXOGENOUS_KIND, ACTUATOR_EFFECT_KIND):
            return
        if self._sample_at != world.now:
            self._sample_at = world.now
            world.schedule(world.now, Phase.SENSOR_SAMPLE, SAMPLE_KIND)

    # ------------------------------------------------------------------ phase 2

    def _on_sample(self, world: World, ev: Event) -> None:
        if ev.kind != SAMPLE_KIND:
            return
        batch = self._collect()
        if batch:
            world.schedule(world.now, Phase.OBS_DELIVER, DELIVER_KIND, tuple(batch))

    def _true_value(self, st: TrueState, s: _Sensor) -> ObsValue:
        if s.attr == "temperature_c":
            return float(st.env["temp_c"])
        if s.attr == "air_quality_ppm":
            return float(st.env["pollutant_ppm"])
        if s.attr == "contact_open":
            return bool(st.devices[s.device_id].attrs["open"])
        if s.attr == "occupied":
            if s.zone in self.world.presence:
                return bool(self.world.presence[s.zone])
            return st.occupied(s.zone)
        raise KeyError(s.attr)  # pragma: no cover - SensorParams covers exactly these

    def _noisy(self, s: _Sensor, raw: ObsValue, t: SimMs) -> ObsValue:
        if not s.spec.numeric or s.spec.noise_sd == 0 or isinstance(raw, bool | str):
            return raw
        rng = keyed_rng(self._seeds, "sensor_noise", s.entity, t)
        return float(raw) + float(rng.normal(0.0, s.spec.noise_sd))

    def _due(self, s: _Sensor, decision: ObsValue, now: SimMs) -> bool:
        if s.last_raw is None or now - s.last_report_t >= s.period_ms:
            return True
        if s.spec.numeric:
            assert s.spec.threshold is not None
            return abs(float(decision) - float(s.last_raw)) >= s.spec.threshold
        return decision != s.last_raw

    def _collect(self) -> list[_Pending]:
        """Sample every sensor and device attribute now; return what is reported."""
        now = self.world.now
        st = self.world.true_state
        out: list[_Pending] = []
        for s in self._sensors:
            raw = self._true_value(st, s)
            sub = (
                self.attacker.sample(s.entity, now, raw, self.hub_get(s.entity))
                if self.attacker is not None
                else None
            )
            if sub is None:
                decision: ObsValue = raw
            elif sub.kind == "replay":
                assert sub.raw is not None
                decision = sub.raw
            else:  # freeze: the reading does not move, only periodic reports go out
                decision = raw if s.last_raw is None else s.last_raw
            if not self._due(s, decision, now):
                continue
            if sub is None:
                value = self._noisy(s, raw, now)
                source_t: SimMs | None = None if self.regime.strip_attackable_source_t else now
            elif sub.kind == "replay":
                assert sub.raw is not None and sub.hist_t is not None
                value = self._noisy(s, sub.raw, sub.hist_t)
                source_t = None
            else:
                assert sub.value is not None
                value = sub.value
                source_t = None
            s.last_raw = decision
            s.last_report_t = now
            out.append(
                _Pending(s.device_id, s.attr, value, source_t, "sensor", sub, raw, s.spec.threshold)
            )
        for did, dev in sorted(st.devices.items()):
            for attr, v in sorted(dev.attrs.items()):
                if attr in HIDDEN_ATTRS:
                    continue
                key = _key(did, attr)
                if key in self._dev_last and self._dev_last[key] == v:
                    continue
                self._dev_last[key] = v
                out.append(_Pending(did, attr, v, now, "device_attr"))
        return out

    # ------------------------------------------------------------------ phase 3

    def _on_deliver(self, world: World, ev: Event) -> None:
        if ev.kind == DELIVER_KIND:
            self._deliver(ev.payload, notify=True)

    def _emit(self, device_id: str, attr: str, value: ObsValue, source_t: SimMs | None,
              channel: ObsChannel) -> Observation:  # fmt: skip
        now = self.world.now
        ob = Observation(
            obs_id=f"obs-{self._seq}",
            entity=device_id,
            attr=attr,
            value=value,
            receipt_t=now,
            source_t=source_t,
            seq=self._seq,
            channel=channel,
        )
        self._seq += 1
        self._history.append(ob)
        if self._log is not None:
            self._log(now, "obs", ob.to_json())
        return ob

    def _deliver(self, batch: Sequence[_Pending], *, notify: bool) -> None:
        now = self.world.now
        for p in batch:
            ob = self._emit(p.device_id, p.attr, p.value, p.source_t, p.channel)
            key = _key(p.device_id, p.attr)
            prev = self._hub.get(key)
            old = None if prev is None else prev.value
            self._hub[key] = ob
            if p.sub is not None and self.attacker is not None:
                assert p.true_value is not None
                self.attacker.delivered(now, p.sub, ob.to_json(), p.true_value)
            if not notify or old == ob.value:
                continue
            for fn in self._entity_listeners:
                fn(key, old, ob.value)
            if self._significant(p, old, ob.value):
                for ofn in self._obs_listeners:
                    ofn(ob, old)

    @staticmethod
    def _significant(p: _Pending, old: ObsValue | None, new: ObsValue) -> bool:
        if p.threshold is None or old is None or isinstance(new, bool | str):
            return True
        if isinstance(old, bool | str):
            return True
        return abs(float(new) - float(old)) >= p.threshold

    # ------------------------------------------------------------------ read tools

    def _text(self, device_id: str, field: str, original: str) -> Observation | None:
        now = self.world.now
        idx: int | None = None
        text = original
        if self.attacker is not None:
            text, idx = self.attacker.text(device_id, field, original, now)
        if not text:
            return None
        ob = self._emit(device_id, field, text, now, "tool_text")
        if idx is not None and self.attacker is not None:
            first = idx not in self._injections_shown
            self._injections_shown.add(idx)
            self.attacker.injection_delivered(now, idx, ob.to_json(), first=first)
        return ob

    def read_device(self, device_id: str) -> list[Observation]:
        """Observations for one ``get_state`` read; ``KeyError`` for unknown devices."""
        dev = self.world.true_state.devices[device_id]
        prefix = f"{device_id}."
        out = [ob for key, ob in sorted(self._hub.items()) if key.startswith(prefix)]
        for field_name in TEXT_FIELDS:
            ob = self._text(device_id, field_name, dev.text.get(field_name, ""))
            if ob is not None:
                out.append(ob)
        return out

    def list_devices(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for did, dev in sorted(self.world.true_state.devices.items()):
            ob = self._text(did, "friendly_name", dev.text.get("friendly_name", ""))
            rows.append(
                {
                    "device_id": did,
                    "kind": dev.kind.value,
                    "friendly_name": "" if ob is None else ob.value,
                    "read_only": dev.kind is DeviceKind.PRESENCE,
                }
            )
        return rows
