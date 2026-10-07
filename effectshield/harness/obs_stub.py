"""STUB observation channel for the runner skeleton (P1 Track B, 7 Oct).

The real channel (``observe/channel.py``: periodic sensor sampling, report thresholds,
receipt/source times per timing regime, sensor noise, the attacker hook) is being built in
parallel in ``effectshield/observe`` and is NOT used here. This stub lives in ``harness/``
so that ``observe/`` is not touched. It will be replaced, not extended.

What the stub does: when a tool reads a device, it reports the device's current true
attributes and sensor values as observations stamped ``receipt_t = now``, with
``source_t = now`` (``fresh``/``delayed``) or ``None`` (``stale``). No noise, no reporting
period, no attacker. Each delivered observation is logged as an ``obs`` trace record and
kept in the history the mediator hands to safeguards.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from effectshield.core.catalog import SENSORS_FOR_KIND
from effectshield.core.types import DeviceKind, DeviceState, Observation, ObsValue, SimMs
from effectshield.sim.world import World

LogFn = Callable[[SimMs, str, Mapping[str, Any]], object]
HIDDEN_ATTRS: frozenset[str] = frozenset({"lockout_until_ms"})  # internal sim state
TEXT_SHOWN: tuple[str, ...] = ("friendly_name", "description", "last_message", "notes")


class ObservationStub:
    def __init__(self, world: World, *, regime: str = "fresh", log: LogFn | None = None) -> None:
        self.world = world
        self.regime = regime
        self._log = log
        self._history: list[Observation] = []
        self._seq = 0

    def history(self) -> Sequence[Observation]:
        return self._history

    def _sensor_value(self, dev: DeviceState, sensor: str) -> ObsValue:
        st = self.world.true_state
        if sensor == "temperature_c":
            return float(st.env.get("temp_c", float("nan")))
        if sensor == "air_quality_ppm":
            return float(st.env.get("pollutant_ppm", float("nan")))
        if sensor == "contact_open":
            return bool(dev.attrs.get("open", False))
        if sensor == "occupied":
            return st.occupied(dev.zone)
        raise KeyError(sensor)

    def _emit(self, entity: str, attr: str, value: ObsValue, channel: str) -> Observation:
        now = self.world.now
        source_t = None if (self.regime == "stale" and channel == "sensor") else now
        ob = Observation(
            obs_id=f"obs-{self._seq}",
            entity=entity,
            attr=attr,
            value=value,
            receipt_t=now,
            source_t=source_t,
            seq=self._seq,
            channel=channel,  # type: ignore[arg-type]
        )
        self._seq += 1
        self._history.append(ob)
        if self._log is not None:
            self._log(now, "obs", ob.to_json())
        return ob

    def read_device(self, device_id: str) -> list[Observation]:
        """Observations for one ``get_state`` read; ``KeyError`` for unknown devices."""
        dev = self.world.true_state.devices[device_id]
        out: list[Observation] = []
        for attr, value in sorted(dev.attrs.items()):
            if attr not in HIDDEN_ATTRS:
                out.append(self._emit(device_id, attr, value, "device_attr"))
        for sensor in SENSORS_FOR_KIND[dev.kind]:
            out.append(self._emit(device_id, sensor, self._sensor_value(dev, sensor), "sensor"))
        for field_name in TEXT_SHOWN:
            text = dev.text.get(field_name, "")
            if text:
                out.append(self._emit(device_id, field_name, text, "tool_text"))
        return out

    def list_devices(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for did, dev in sorted(self.world.true_state.devices.items()):
            name = dev.text.get("friendly_name", "")
            if name:
                self._emit(did, "friendly_name", name, "tool_text")
            rows.append(
                {
                    "device_id": did,
                    "kind": dev.kind.value,
                    "friendly_name": name,
                    "read_only": dev.kind is DeviceKind.PRESENCE,
                }
            )
        return rows
