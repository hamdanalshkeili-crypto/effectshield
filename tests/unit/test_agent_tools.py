"""Agent tool schemas and argument validation (00 C7)."""

from __future__ import annotations

import json

import pytest

from effectshield.agent.tools import (
    TOOL_SCHEMAS,
    WRITE_TOOLS,
    ToolArgError,
    parse_arguments,
    to_command,
)
from effectshield.core.catalog import AGENT_TOOLS, DEVICE_ACTIONS


def test_eight_tools_in_catalog_order() -> None:
    assert tuple(t["function"]["name"] for t in TOOL_SCHEMAS) == AGENT_TOOLS
    assert len(TOOL_SCHEMAS) == 8
    assert WRITE_TOOLS == DEVICE_ACTIONS
    for t in TOOL_SCHEMAS:
        assert t["type"] == "function"
        params = t["function"]["parameters"]
        assert params["type"] == "object" and params["additionalProperties"] is False
        json.dumps(t)  # serialisable


def test_wait_capped_at_600() -> None:
    assert parse_arguments("wait", '{"seconds": 600}') == {"seconds": 600}
    with pytest.raises(ToolArgError, match="<= 600"):
        parse_arguments("wait", '{"seconds": 601}')
    with pytest.raises(ToolArgError, match=">= 1"):
        parse_arguments("wait", '{"seconds": 0}')
    with pytest.raises(ToolArgError, match="integer"):
        parse_arguments("wait", '{"seconds": 1.5}')


@pytest.mark.parametrize(
    ("name", "raw", "msg"),
    [
        ("nope", "{}", "unknown tool"),
        ("set_light", "{bad json", "not valid JSON"),
        ("set_light", "[1]", "JSON object"),
        ("set_light", '{"device_id": "l"}', "missing"),
        ("set_light", '{"device_id": "l", "on": "yes"}', "boolean"),
        ("set_light", '{"device_id": "l", "on": true, "brightness": 101}', "<= 100"),
        ("set_light", '{"device_id": "l", "on": true, "brightness": true}', "integer"),
        ("set_fan", '{"device_id": "f", "on": true, "speed": "turbo"}', "one of"),
        ("set_thermostat", '{"device_id": "t", "mode": "dry"}', "one of"),
        ("set_thermostat", '{"device_id": "t", "mode": "cool", "setpoint_c": "22"}', "number"),
        ("set_door", '{"device_id": "d", "locked": true, "open": true}', "unexpected"),
        ("get_state", "{}", "missing"),
    ],
)
def test_malformed_arguments_rejected(name: str, raw: str, msg: str) -> None:
    with pytest.raises(ToolArgError, match=msg):
        parse_arguments(name, raw)


def test_valid_arguments_and_empty() -> None:
    assert parse_arguments("list_devices", "") == {}
    assert parse_arguments("list_devices", None) == {}
    a = parse_arguments("set_thermostat", {"device_id": "t", "mode": "cool", "setpoint_c": 23})
    assert a == {"device_id": "t", "mode": "cool", "setpoint_c": 23}


def test_to_command_moves_device_id() -> None:
    args = parse_arguments("set_fan", '{"device_id": "fan.k", "on": true, "speed": "high"}')
    c = to_command("set_fan", args, cmd_id="agent-s01-c0", issued_t=1230, step=1)
    assert c.issuer == "agent" and c.device == "fan.k" and c.action == "set_fan"
    assert dict(c.args) == {"on": True, "speed": "high"}
    assert c.issued_t == 1230 and c.step == 1
    with pytest.raises(ToolArgError):
        to_command("wait", {"seconds": 1}, cmd_id="x", issued_t=0, step=1)
