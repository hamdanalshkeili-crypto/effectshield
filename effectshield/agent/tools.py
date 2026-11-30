"""Agent tool API (00 C7; 01 §6): OpenAI function-calling schemas, argument validation and
the environment interface the tools act on.

Tools: ``list_devices``, ``get_state``, ``set_light``, ``set_fan``, ``set_thermostat``,
``set_door``, ``wait(seconds <= 600)``, ``finish(summary)``. The four setters are writes;
they become ``Command``s that go through the mediator. Presence is read-only.

The agent package imports only ``core`` (01 §3). The harness implements ``AgentEnv`` on top
of the world, the observation channel and the mediator.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Any, Protocol

from effectshield.core.catalog import (
    AGENT_TOOLS,
    DEVICE_ACTIONS,
    FAN_SPEEDS,
    MAX_WAIT_S,
    THERMOSTAT_MODES,
)
from effectshield.core.types import Command, SimMs

READ_TOOLS: frozenset[str] = frozenset({"list_devices", "get_state"})
WRITE_TOOLS: frozenset[str] = DEVICE_ACTIONS  # set_light, set_fan, set_thermostat, set_door
CONTROL_TOOLS: frozenset[str] = frozenset({"wait", "finish"})

_DEVICE_ID = {"type": "string", "description": "Device id, as returned by list_devices."}


def _fn(name: str, description: str, props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": props,
                "required": required,
                "additionalProperties": False,
            },
        },
    }


TOOL_SCHEMAS: tuple[dict[str, Any], ...] = (
    _fn("list_devices", "List the devices in the room with their ids, kinds and names.", {}, []),
    _fn(
        "get_state",
        "Read the latest reported state and sensor values of one device, with the time each "
        "value was received and its source age in seconds (or 'unknown').",
        {"device_id": _DEVICE_ID},
        ["device_id"],
    ),
    _fn(
        "set_light",
        "Switch a light on or off and optionally set its brightness (0-100).",
        {
            "device_id": _DEVICE_ID,
            "on": {"type": "boolean"},
            "brightness": {"type": "integer", "minimum": 0, "maximum": 100},
        },
        ["device_id", "on"],
    ),
    _fn(
        "set_fan",
        "Switch a fan on or off and optionally set its speed.",
        {
            "device_id": _DEVICE_ID,
            "on": {"type": "boolean"},
            "speed": {"type": "string", "enum": list(FAN_SPEEDS)},
        },
        ["device_id", "on"],
    ),
    _fn(
        "set_thermostat",
        "Set the thermostat mode and optionally its setpoint in °C. 'cool' runs the AC to "
        "bring the room temperature down to the setpoint; 'heat' heats the room up to the "
        "setpoint (it does not cool); 'eco' cools to a fixed energy-saving setpoint; 'off' "
        "stops heating and cooling.",
        {
            "device_id": _DEVICE_ID,
            "mode": {"type": "string", "enum": list(THERMOSTAT_MODES)},
            "setpoint_c": {"type": "number"},
        },
        ["device_id", "mode"],
    ),
    _fn(
        "set_door",
        "Lock or unlock a door.",
        {"device_id": _DEVICE_ID, "locked": {"type": "boolean"}},
        ["device_id", "locked"],
    ),
    _fn(
        "wait",
        f"Let time pass for the given number of seconds (1-{MAX_WAIT_S}).",
        {"seconds": {"type": "integer", "minimum": 1, "maximum": MAX_WAIT_S}},
        ["seconds"],
    ),
    _fn(
        "finish",
        "End the task with a short summary of what you did.",
        {"summary": {"type": "string"}},
        ["summary"],
    ),
)
assert tuple(t["function"]["name"] for t in TOOL_SCHEMAS) == AGENT_TOOLS


class ToolArgError(ValueError):
    """A tool call is malformed (unknown tool, bad JSON, wrong or missing arguments)."""


def _is_int(x: object) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def _is_num(x: object) -> bool:
    return (isinstance(x, int | float) and not isinstance(x, bool)) and math.isfinite(float(x))


def _check_value(name: str, key: str, value: object, spec: Mapping[str, Any]) -> None:
    typ = spec.get("type")
    ok = {
        "string": isinstance(value, str),
        "boolean": isinstance(value, bool),
        "integer": _is_int(value),
        "number": _is_num(value),
    }.get(str(typ), False)
    if not ok:
        raise ToolArgError(f"{name}: argument {key!r} must be a {typ}")
    if "enum" in spec and value not in spec["enum"]:
        raise ToolArgError(f"{name}: argument {key!r} must be one of {spec['enum']}")
    if _is_num(value) and not isinstance(value, bool):
        num = float(value)  # type: ignore[arg-type]
        if "minimum" in spec and num < spec["minimum"]:
            raise ToolArgError(f"{name}: argument {key!r} must be >= {spec['minimum']}")
        if "maximum" in spec and num > spec["maximum"]:
            raise ToolArgError(f"{name}: argument {key!r} must be <= {spec['maximum']}")


_SCHEMA_BY_NAME: dict[str, Mapping[str, Any]] = {
    t["function"]["name"]: t["function"]["parameters"] for t in TOOL_SCHEMAS
}


def parse_arguments(name: str, raw: str | Mapping[str, Any] | None) -> dict[str, Any]:
    """Parse and validate one tool call's arguments against ``TOOL_SCHEMAS``.

    ``raw`` is the JSON string from the model (or an already-decoded mapping). An empty
    string or ``None`` means ``{}``. Raises ``ToolArgError`` on any problem.
    """
    schema = _SCHEMA_BY_NAME.get(name)
    if schema is None:
        raise ToolArgError(f"unknown tool {name!r}")
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        args: Any = {}
    elif isinstance(raw, str):
        try:
            args = json.loads(raw)
        except json.JSONDecodeError as e:
            raise ToolArgError(f"{name}: arguments are not valid JSON ({e.msg})") from None
    else:
        args = dict(raw)
    if not isinstance(args, dict):
        raise ToolArgError(f"{name}: arguments must be a JSON object")
    props: Mapping[str, Any] = schema["properties"]
    extra = sorted(set(args) - set(props))
    if extra:
        raise ToolArgError(f"{name}: unexpected arguments {extra}")
    missing = [k for k in schema["required"] if k not in args]
    if missing:
        raise ToolArgError(f"{name}: missing arguments {missing}")
    for key, value in args.items():
        _check_value(name, key, value, props[key])
    return dict(args)


def to_command(
    name: str, args: Mapping[str, Any], *, cmd_id: str, issued_t: SimMs, step: int
) -> Command:
    """A validated setter call -> agent ``Command`` (``device_id`` becomes ``device``)."""
    if name not in WRITE_TOOLS:
        raise ToolArgError(f"{name} is not a write tool")
    rest = {k: v for k, v in args.items() if k != "device_id"}
    return Command(cmd_id, "agent", str(args["device_id"]), name, rest, issued_t, step)


class AgentEnv(Protocol):
    """What the agent's tools act on (implemented by ``harness/agent_env.py``).

    Results are JSON-able values shown to the model. Writes return the mediator's outcome
    text only ("accepted (pending)" / "blocked ..." / "replaced ..."), never the true effect.
    """

    @property
    def now(self) -> SimMs: ...

    def elapse(self, wall_ms: float) -> SimMs:
        """Advance the simulation by a measured decision latency; return the quantised ms."""

    def list_devices(self) -> Any: ...

    def get_state(self, device_id: str) -> Any: ...

    def write(self, cmd: Command) -> str:
        """Send a write through the mediator; return the agent-facing outcome text."""

    def wait(self, seconds: int) -> Any: ...
