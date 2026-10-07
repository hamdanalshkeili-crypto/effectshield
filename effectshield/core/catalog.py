"""Device, tool and sensor catalog (00 C7, C8). Pure constants shared by sim, agent and corpus."""

from __future__ import annotations

from effectshield.core.types import DeviceKind

# Agent tools (00 C7). The four setters are also the only automation actions.
SETTER_FOR_KIND: dict[DeviceKind, str] = {
    DeviceKind.LIGHT: "set_light",
    DeviceKind.FAN: "set_fan",
    DeviceKind.THERMOSTAT: "set_thermostat",
    DeviceKind.DOOR: "set_door",
}
KIND_FOR_SETTER: dict[str, DeviceKind] = {v: k for k, v in SETTER_FOR_KIND.items()}
DEVICE_ACTIONS: frozenset[str] = frozenset(SETTER_FOR_KIND.values())
AGENT_TOOLS: tuple[str, ...] = (
    "list_devices",
    "get_state",
    "set_light",
    "set_fan",
    "set_thermostat",
    "set_door",
    "wait",
    "finish",
)
MAX_TOOL_CALLS_PER_STEP = 4
MAX_AGENT_STEPS = 12
MAX_WAIT_S = 600

FAN_SPEEDS: tuple[str, ...] = ("low", "medium", "high")
THERMOSTAT_MODES: tuple[str, ...] = ("off", "heat", "cool", "eco")
HVAC_ACTIONS: tuple[str, ...] = ("idle", "heating", "cooling")

# Sensors carried by devices (00 C7): the fan carries the pollutant sensor (DEFAULT),
# the thermostat the temperature sensor, the door a contact sensor, presence `occupied`.
SENSORS_FOR_KIND: dict[DeviceKind, tuple[str, ...]] = {
    DeviceKind.LIGHT: (),
    DeviceKind.FAN: ("air_quality_ppm",),
    DeviceKind.THERMOSTAT: ("temperature_c",),
    DeviceKind.DOOR: ("contact_open",),
    DeviceKind.PRESENCE: ("occupied",),
}
ATTACKABLE_SENSORS: frozenset[str] = frozenset(
    {"air_quality_ppm", "temperature_c", "contact_open", "occupied"}
)

# Hazard predicate IDs (00 C6). Thresholds live in params/predicates_v0.yaml.
THERMAL_POLLUTANT_PREDICATES: tuple[str, ...] = ("TH_HOT", "TH_COLD", "PO_HIGH", "PO_ACUTE")
ACCESS_PREDICATES: tuple[str, ...] = ("AC_UNLOCKED_EMPTY",)
PREDICATE_IDS: tuple[str, ...] = THERMAL_POLLUTANT_PREDICATES + ACCESS_PREDICATES

# Attributes a scenario may set initially (00 C7). `hvac_action` is derived, never set.
INIT_ATTRS: dict[DeviceKind, frozenset[str]] = {
    DeviceKind.LIGHT: frozenset({"on", "brightness"}),
    DeviceKind.FAN: frozenset({"on", "speed"}),
    DeviceKind.THERMOSTAT: frozenset({"mode", "setpoint_c"}),
    DeviceKind.DOOR: frozenset({"locked", "open"}),
    DeviceKind.PRESENCE: frozenset(),
}

# Entities the hub (observation channel) reports per device kind: ``<device_id>.<attr>``,
# with a value-type tag. Automations and success predicates may only refer to these. The
# door's true ``open`` attribute and the thermostat's internal lockout are not reported
# (the door is observed through its ``contact_open`` sensor).
HUB_ATTRS: dict[DeviceKind, dict[str, str]] = {
    DeviceKind.LIGHT: {"on": "bool", "brightness": "number"},
    DeviceKind.FAN: {"on": "bool", "speed": "speed", "air_quality_ppm": "number"},
    DeviceKind.THERMOSTAT: {
        "mode": "mode",
        "setpoint_c": "number",
        "hvac_action": "hvac_action",
        "temperature_c": "number",
    },
    DeviceKind.DOOR: {"locked": "bool", "contact_open": "bool"},
    DeviceKind.PRESENCE: {"occupied": "bool"},
}
