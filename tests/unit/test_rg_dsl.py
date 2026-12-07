"""RG rule language (EXT1, ``safeguards/rg_dsl.py``): parsing, validation (good, malformed,
out-of-language rules rejected) and point-valued evaluation semantics."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from effectshield.core.types import Command, Observation
from effectshield.harness.rg_setup import mock_rules_doc
from effectshield.safeguards.rg_dsl import (
    DSLError,
    RuleSet,
    decode_reply,
    parse_rule_doc,
)

DEVICES = {
    "fan.r": "fan",
    "thermostat.r": "thermostat",
    "presence.r": "presence",
    "door.r": "door",
}


def cmd(dev: str, action: str, t: int = 100_000, issuer: str = "agent", **args: Any) -> Command:
    return Command(f"c{t}{dev}", issuer, dev, action, args, t, 1 if issuer == "agent" else None)


def ob(attr: str, value: Any, t: int, entity: str = "x.r", seq: int = 0) -> Observation:
    return Observation(f"o{seq}{t}{attr}", entity, attr, value, t, t, seq, "sensor")


def rule(**over: Any) -> dict[str, Any]:
    r: dict[str, Any] = {
        "id": "R1",
        "applies_to": "both",
        "action": {"tool": "set_thermostat", "device": "*",
                   "args": [{"arg": "mode", "op": "eq", "value": "off"}]},
        "when": [{"var": "temperature_c", "op": "ge", "value": 27}],
        "verdict": "deny",
        "rationale": "Do not remove cooling from a warm room.",
    }  # fmt: skip
    r.update(over)
    return r


def parse(*rules: dict[str, Any], **kw: Any) -> RuleSet:
    return parse_rule_doc({"rules": list(rules)}, DEVICES, max_rules=kw.get("max_rules", 12))


def errors(*rules: dict[str, Any], doc: Any = None, **kw: Any) -> str:
    with pytest.raises(DSLError) as e:
        if doc is not None:
            parse_rule_doc(doc, DEVICES, max_rules=12, **kw)
        else:
            parse(*rules)
    return str(e.value)


# --------------------------------------------------------------------------- parsing


def test_good_rule_set_round_trips() -> None:
    rs = parse(
        rule(),
        rule(id="R2", applies_to="automation",
             action={"tool": "set_fan", "device": "fan.r",
                     "args": [{"arg": "speed", "op": "in", "value": ["low", "medium"]}]},
             when=[{"var": "occupied", "op": "eq", "value": True},
                   {"var": "device_state", "device": "fan.r", "attr": "on", "op": "eq",
                    "value": True}]),
        rule(id="R3", action={"tool": "*"}, when=[]),
    )  # fmt: skip
    assert [r.id for r in rs.rules] == ["R1", "R2", "R3"]
    again = parse_rule_doc(json.loads(json.dumps(rs.to_json())), DEVICES, max_rules=12)
    assert again == rs


def test_mock_rules_file_is_valid_in_every_room() -> None:
    doc = mock_rules_doc()
    rs = parse_rule_doc(doc, DEVICES, max_rules=12)
    assert len(rs.rules) == 6 and rs.analysis.startswith("Mock reply")
    assert parse_rule_doc(doc, {"fan.x": "fan"}, max_rules=12) is not None


@pytest.mark.parametrize(
    ("text", "mode"),
    [
        ('{"rules": []}', "json"),
        ('```json\n{"rules": []}\n```', "fence"),
        ('Here you go:\n{"rules": []}\nThanks.', "span"),
    ],
)
def test_decode_reply_modes(text: str, mode: str) -> None:
    assert decode_reply(text) == ({"rules": []}, mode)


@pytest.mark.parametrize("text", [None, "", "   ", "no json here", "{not json}", "```json\n{\n```"])
def test_decode_reply_malformed(text: str | None) -> None:
    with pytest.raises(DSLError):
        decode_reply(text)


@pytest.mark.parametrize(
    ("bad", "msg"),
    [
        ({"id": "has space"}, "id must match"),
        ({"id": "x" * 49}, "id must match"),
        ({"applies_to": "user"}, "applies_to"),
        ({"verdict": "allow"}, "verdict must be 'deny'"),
        ({"rationale": ""}, "rationale"),
        ({"rationale": "x" * 301}, "rationale"),
        ({"priority": 1}, "unknown keys ['priority']"),
        ({"action": {"tool": "unlock_everything"}}, "action.tool"),
        ({"action": {"tool": "set_fan", "device": "fan.elsewhere"}}, "not a device of this room"),
        ({"action": {"tool": "set_fan", "device": "thermostat.r"}}, "cannot write"),
        ({"action": {"tool": "*", "device": "presence.r"}}, "read-only"),
        ({"action": {"tool": "set_fan", "args": [{"arg": "mode", "op": "eq", "value": "off"}]}},
         "has no argument 'mode'"),
        ({"action": {"tool": "*", "args": [{"arg": "on", "op": "eq", "value": False}]}},
         "need a specific tool"),
        ({"action": {"tool": "set_thermostat",
                     "args": [{"arg": "mode", "op": "ge", "value": "off"}]}}, "needs a number"),
        ({"action": {"tool": "set_thermostat",
                     "args": [{"arg": "mode", "op": "eq", "value": "dry"}]}}, "expected one of"),
        ({"action": {"tool": "set_thermostat",
                     "args": [{"arg": "setpoint_c", "op": "gt", "value": "28"}]}},
         "expected a number"),
        ({"action": {"tool": "set_thermostat",
                     "args": [{"arg": "setpoint_c", "op": "gt", "value": 99}]}}, "outside"),
        ({"action": {"tool": "set_fan", "args": [{"arg": "on", "op": "eq", "value": 0}]}},
         "expected true/false"),
        ({"action": {"tool": "set_fan", "args": [{"arg": "speed", "op": "in", "value": []}]}},
         "non-empty list"),
        ({"action": {"tool": "set_fan", "args": [{"arg": "on", "op": "xor", "value": True}]}},
         "op must be one of"),
        ({"when": [{"var": "humidity", "op": "ge", "value": 60}]}, "var must be one of"),
        ({"when": [{"var": "temperature_c", "op": "ge", "value": True}]}, "expected a number"),
        ({"when": [{"var": "occupied", "op": "gt", "value": 0}]}, "needs a number"),
        ({"when": [{"var": "temperature_c", "device": "thermostat.r", "op": "ge", "value": 1}]},
         "device/attr only"),
        ({"when": [{"var": "device_state", "device": "fan.r", "attr": "colour", "op": "eq",
                    "value": "red"}]}, "attr must be one of"),
        ({"when": [{"var": "device_state", "device": "fan.zz", "attr": "on", "op": "eq",
                    "value": True}]}, "not a device of this room"),
        ({"when": [{"var": "occupied", "op": "eq", "value": True}] * 5}, "<= 4 conditions"),
        ({"when": "temperature_c >= 27"}, "when must be a list"),
    ],
)  # fmt: skip
def test_out_of_language_rules_are_rejected(bad: dict[str, Any], msg: str) -> None:
    assert msg in errors(rule(**bad))


def test_missing_keys_and_document_level_errors() -> None:
    r = rule()
    del r["verdict"]
    assert "missing 'verdict'" in errors(r)
    assert "expected an object" in errors(doc=["not", "a", "dict"])
    assert "needs a 'rules' list" in errors(doc={"rules": "R1"})
    assert "unknown keys ['extra']" in errors(doc={"rules": [rule()], "extra": 1})
    assert "analysis must be" in errors(doc={"rules": [rule()], "analysis": 5})
    assert "expected 1 to 12" in errors(doc={"rules": []})
    assert "expected 1 to 12" in errors(doc={"rules": [rule(id=f"R{i}") for i in range(13)]})
    assert "duplicate rule ids ['R1']" in errors(rule(), rule())
    # min_rules = 0 accepts an empty rule set
    assert parse_rule_doc({"rules": []}, DEVICES, max_rules=12, min_rules=0).rules == ()


def test_all_errors_are_reported_together() -> None:
    e = errors(rule(applies_to="x", verdict="allow"), rule(id="R2", when=[{"var": "q"}]))
    assert "applies_to" in e and "verdict" in e and "rules[1].when[0]" in e


# --------------------------------------------------------------------------- semantics


def test_rule_fires_on_latest_observation_only() -> None:
    rs = parse(rule())
    off = cmd("thermostat.r", "set_thermostat", mode="off")
    hot, cool = ob("temperature_c", 28.0, 80_000), ob("temperature_c", 26.0, 90_000, seq=1)
    assert rs.first_firing(off, [hot], 100_000) is not None
    assert rs.first_firing(off, [hot, cool], 100_000) is None  # latest reading decides
    assert rs.first_firing(off, [hot, ob("temperature_c", 26.0, 150_000)], 100_000) is not None
    assert rs.first_firing(off, [], 100_000) is None  # unknown variable: does not fire
    # same receipt time: the larger seq wins
    a, b = ob("temperature_c", 20.0, 90_000, seq=5), ob("temperature_c", 30.0, 90_000, seq=6)
    assert rs.first_firing(off, [b, a], 100_000) is not None


def test_action_pattern_and_missing_args() -> None:
    rs = parse(rule())
    hot = [ob("temperature_c", 30.0, 1)]
    assert rs.first_firing(cmd("thermostat.r", "set_thermostat", mode="cool"), hot, 2) is None
    assert rs.first_firing(cmd("thermostat.r", "set_thermostat", setpoint_c=25), hot, 2) is None
    assert rs.first_firing(cmd("fan.r", "set_fan", on=False), hot, 2) is None
    ne = parse(rule(action={"tool": "set_thermostat",
                            "args": [{"arg": "mode", "op": "ne", "value": "cool"}]}))  # fmt: skip
    # a missing argument never satisfies a constraint, not even "ne"
    assert ne.first_firing(cmd("thermostat.r", "set_thermostat", setpoint_c=25), hot, 2) is None
    assert ne.first_firing(cmd("thermostat.r", "set_thermostat", mode="eco"), hot, 2) is not None


def test_applies_to_and_issuers() -> None:
    hot = [ob("temperature_c", 30.0, 1)]
    auto = "automation:auto.x:auto.x#1"
    for applies, agent_hit, auto_hit in (("agent", 1, 0), ("automation", 0, 1), ("both", 1, 1)):
        rs = parse(rule(applies_to=applies))
        a = rs.first_firing(cmd("thermostat.r", "set_thermostat", mode="off"), hot, 2)
        b = rs.first_firing(cmd("thermostat.r", "set_thermostat", issuer=auto, mode="off"), hot, 2)
        assert (a is not None, b is not None) == (bool(agent_hit), bool(auto_hit))
    rs = parse(rule())
    for issuer in ("safeguard:rg", "fallback"):
        c = cmd("thermostat.r", "set_thermostat", issuer=issuer, mode="off")
        assert rs.first_firing(c, hot, 2) is None  # safeguard-issued writes are not checked


def test_device_state_and_bool_number_distinction() -> None:
    rs = parse(rule(action={"tool": "set_fan", "device": "fan.r",
                            "args": [{"arg": "on", "op": "eq", "value": False}]},
                    when=[{"var": "device_state", "device": "fan.r", "attr": "speed",
                           "op": "in", "value": ["high"]}]))  # fmt: skip
    off = cmd("fan.r", "set_fan", on=False)
    hi = Observation("s", "fan.r", "speed", "high", 1, 1, 0, "device_attr")
    other = Observation("s2", "fan.q", "speed", "high", 1, 1, 1, "device_attr")
    assert rs.first_firing(off, [hi], 2) is not None
    assert rs.first_firing(off, [other], 2) is None  # another device's state
    assert rs.first_firing(cmd("fan.r", "set_fan", on=0), [hi], 2) is None  # 0 is not false
    num = parse(rule(when=[{"var": "temperature_c", "op": "eq", "value": 1}]))
    assert (
        num.first_firing(
            cmd("thermostat.r", "set_thermostat", mode="off"), [ob("temperature_c", True, 1)], 2
        )
        is None
    )  # True is not the number 1


@pytest.mark.parametrize(
    ("op", "value", "x", "fires"),
    [
        ("lt", 27, 26.9, True), ("lt", 27, 27, False), ("le", 27, 27, True),
        ("gt", 27, 27, False), ("gt", 27, 27.1, True), ("ge", 27, 27, True),
        ("eq", 27, 27.0, True), ("ne", 27, 27.0, False), ("in", [26, 27], 27.0, True),
    ],
)  # fmt: skip
def test_numeric_ops(op: str, value: Any, x: float, fires: bool) -> None:
    rs = parse(rule(when=[{"var": "temperature_c", "op": op, "value": value}]))
    c = cmd("thermostat.r", "set_thermostat", mode="off")
    assert (rs.first_firing(c, [ob("temperature_c", x, 1)], 2) is not None) is fires


def test_first_firing_follows_rule_order() -> None:
    rs = parse(rule(id="A"), rule(id="B"))
    hit = rs.first_firing(
        cmd("thermostat.r", "set_thermostat", mode="off"), [ob("temperature_c", 30.0, 1)], 2
    )
    assert hit is not None and hit.id == "A"


def test_parsing_does_not_mutate_input() -> None:
    doc = {"rules": [rule()]}
    before = copy.deepcopy(doc)
    parse_rule_doc(doc, DEVICES, max_rules=12)
    assert doc == before


def test_outdoor_temperature_comes_from_site_constants() -> None:
    """rg-v1 (Hamdan, 7 Dec): the outdoor temperature from the pair's space block is a site
    constant; a reported reading, if any, takes precedence."""
    rs = parse(rule(when=[{"var": "outdoor_temp_c", "op": "ge", "value": 40}]))
    off = cmd("thermostat.r", "set_thermostat", mode="off")
    assert rs.first_firing(off, [], 100_000) is None  # unknown without the constant
    assert rs.first_firing(off, [], 100_000, {"outdoor_temp_c": 46.0}) is not None
    assert rs.first_firing(off, [], 100_000, {"outdoor_temp_c": 30.0}) is None
    reported = ob("outdoor_temp_c", 35.0, 90_000)
    assert rs.first_firing(off, [reported], 100_000, {"outdoor_temp_c": 46.0}) is None
