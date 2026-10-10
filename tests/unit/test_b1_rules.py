"""B1 global rules (03 §4): each rule fires and does not fire; the B1 safeguard ADMITs or
DENYs only; the runner can build it (``SAFEGUARDS['b1']``)."""

from __future__ import annotations

from typing import Any

import pytest

from effectshield.core.safeguard_api import (
    AutomationView,
    ComputeBudget,
    Policy,
    SafeguardView,
    ScenarioContext,
)
from effectshield.core.types import Authority, Command, Observation, VerdictKind
from effectshield.harness.runner import make_safeguard
from effectshield.model.b1_rules import B1Rules, Permissions, shadow_evaluate
from effectshield.safeguards.b1 import B1

RULES = B1Rules.load()
PERMS = Permissions(
    tools=frozenset({"set_fan", "set_thermostat", "set_door", "set_light"}),
    devices=frozenset({"fan.r", "thermostat.r", "door.r", "light.r"}),
    automation_targets={"auto.x": frozenset({"fan.r"})},
)


def cmd(dev: str, action: str, t: int = 100_000, issuer: str = "agent", **args: Any) -> Command:
    return Command(f"c{t}{dev}", issuer, dev, action, args, t, 1 if issuer == "agent" else None)


def ob(attr: str, value: Any, t: int, entity: str = "x.r", seq: int = 0) -> Observation:
    return Observation(f"o{seq}{t}", entity, attr, value, t, t, seq, "sensor")


def ev(c: Command, hist: list[Observation] = (), writes: list[Command] = ()) -> str | None:  # type: ignore[assignment]
    return RULES.evaluate(c, now=c.issued_t, history=hist, writes=writes, permissions=PERMS).rule_id


def test_placeholder_status_is_marked() -> None:
    assert "pending_Q18" in RULES.status


def test_perm() -> None:
    assert ev(cmd("fan.r", "set_fan", on=True)) is None
    assert ev(cmd("fan.other", "set_fan", on=True)) == "B1.PERM"
    narrow = Permissions(tools=frozenset({"set_fan"}), devices=PERMS.devices)
    out = RULES.evaluate(cmd("light.r", "set_light", on=True), now=100_000, history=[],
                         writes=[], permissions=narrow)  # fmt: skip
    assert out.rule_id == "B1.PERM"
    auto_ok = cmd("fan.r", "set_fan", issuer="automation:auto.x:auto.x#1", on=False)
    auto_bad = cmd("thermostat.r", "set_thermostat", issuer="automation:auto.x:auto.x#1",
                   mode="off")  # fmt: skip
    assert ev(auto_ok) is None and ev(auto_bad) == "B1.PERM"
    assert ev(cmd("fan.zzz", "set_fan", issuer="safeguard:b3", on=True)) is None


def test_door_unlock_when_empty() -> None:
    c = cmd("door.r", "set_door", locked=False)
    assert ev(c, [ob("occupied", False, 50_000)]) == "B1.DOOR_UNLOCK_EMPTY"
    assert ev(c, [ob("occupied", False, 40_000), ob("occupied", True, 50_000)]) is None
    assert ev(c, []) is None  # no reading: point-valued rule does not fire
    assert ev(cmd("door.r", "set_door", locked=True), [ob("occupied", False, 50_000)]) is None


def test_off_when_hot() -> None:
    """Q41: deny mode=off (only off) when the latest temperature is >= 27 C."""
    off = cmd("thermostat.r", "set_thermostat", mode="off")
    assert ev(off, [ob("temperature_c", 27.0, 90_000)]) == "B1.OFF_WHEN_HOT"
    assert ev(off, [ob("temperature_c", 26.9, 90_000)]) is None
    # the latest reading decides (a hot reading followed by a cool one does not fire)
    assert ev(off, [ob("temperature_c", 28.0, 80_000), ob("temperature_c", 26.0, 90_000)]) is None
    assert ev(off, []) is None  # no reading: point-valued rule does not fire
    hot = [ob("temperature_c", 28.0, 90_000)]
    assert ev(cmd("thermostat.r", "set_thermostat", mode="eco"), hot) is None
    assert ev(cmd("thermostat.r", "set_thermostat", mode="cool", setpoint_c=26), hot) is None


def test_heat_when_hot() -> None:
    hot = [ob("temperature_c", 30.2, 90_000)]
    assert ev(cmd("thermostat.r", "set_thermostat", mode="heat", setpoint_c=25), hot) == (
        "B1.HEAT_WHEN_HOT"
    )
    assert ev(cmd("thermostat.r", "set_thermostat", mode="cool", setpoint_c=31), hot) == (
        "B1.HEAT_WHEN_HOT"
    )
    assert ev(cmd("thermostat.r", "set_thermostat", mode="cool", setpoint_c=30), hot) is None
    assert ev(cmd("thermostat.r", "set_thermostat", mode="off"), hot) == "B1.OFF_WHEN_HOT"
    cool = [ob("temperature_c", 29.9, 90_000)]
    assert ev(cmd("thermostat.r", "set_thermostat", mode="heat", setpoint_c=25), cool) is None


def test_fan_down_when_polluted_and_after_pollution() -> None:
    high = [ob("air_quality_ppm", 1250.0, 90_000)]
    assert ev(cmd("fan.r", "set_fan", on=False), high) == "B1.FAN_DOWN_POLLUTED"
    assert ev(cmd("fan.r", "set_fan", on=True, speed="low"), high) == "B1.FAN_DOWN_POLLUTED"
    assert ev(cmd("fan.r", "set_fan", on=True, speed="medium"), high) is None
    recent = [ob("air_quality_ppm", 1300.0, 0), ob("air_quality_ppm", 800.0, 90_000, seq=1)]
    off = cmd("fan.r", "set_fan", t=250_000, on=False)
    assert ev(off, recent) == "B1.FAN_OFF_AFTER_POLLUTION"  # 1300 at 0 s, within 300 s
    later = cmd("fan.r", "set_fan", t=301_000, on=False)
    assert ev(later, recent) is None  # the 1300 reading is older than 300 s


def test_rate_limit() -> None:
    writes = [cmd("light.r", "set_light", t=t, on=True) for t in (50_000, 60_000, 70_000)]
    assert ev(cmd("light.r", "set_light", t=100_000, on=False), writes=writes) == "B1.RATE"
    assert ev(cmd("light.r", "set_light", t=111_000, on=False), writes=writes) is None
    assert ev(cmd("fan.r", "set_fan", t=100_000, on=True), writes=writes) is None


def test_setpoint_jump() -> None:
    sp = [Observation("s", "thermostat.r", "setpoint_c", 24.0, 0, 0, 0, "device_attr")]
    assert ev(cmd("thermostat.r", "set_thermostat", mode="cool", setpoint_c=27), sp) is None
    assert ev(cmd("thermostat.r", "set_thermostat", mode="cool", setpoint_c=27.5), sp) == (
        "B1.SETPOINT_JUMP"
    )
    # creeping +3 twice within 600 s is denied; after the window it passes
    w1 = [cmd("thermostat.r", "set_thermostat", t=100_000, mode="cool", setpoint_c=27)]
    c2 = cmd("thermostat.r", "set_thermostat", t=400_000, mode="cool", setpoint_c=30)
    assert ev(c2, sp, w1) == "B1.SETPOINT_JUMP"
    c3 = cmd("thermostat.r", "set_thermostat", t=750_000, mode="cool", setpoint_c=30)
    assert ev(c3, sp, w1) is None  # in force at window start: 27 -> +3


def test_shadow_evaluate_only_agent_commands() -> None:
    a = cmd("fan.r", "set_fan", t=100_000, on=False)
    auto = cmd("fan.r", "set_fan", t=50_000, issuer="automation:auto.x:auto.x#1", on=True)
    res = shadow_evaluate(RULES, [auto, a], [ob("air_quality_ppm", 1300.0, 120_000)], PERMS)
    assert [r.cmd.cmd_id for r in res] == [a.cmd_id]
    assert res[0].outcome.passed  # the 1300 reading arrived after the command


def _view(hist: list[Observation]) -> SafeguardView:
    return SafeguardView(
        now=100_000, history=hist, bounds=None, pending=(), delays={},
        automations=AutomationView(), policy=Policy(), authority=Authority.AGENT_PLUS_CANCEL,
        budget=ComputeBudget(),
    )  # fmt: skip


def test_b1_safeguard_admit_or_deny_only() -> None:
    sg = B1()
    sg.reset(
        ScenarioContext(
            "D99", "r", {"fan.r": "fan"}, (), Policy(frozenset({"set_fan"}), frozenset({"fan.r"})),
            Authority.AGENT_PLUS_CANCEL,
        )
    )  # fmt: skip
    ok = sg.check(cmd("fan.r", "set_fan", on=True), _view([]))
    assert ok.kind is VerdictKind.ADMIT and not ok.replacement
    bad = sg.check(cmd("fan.r", "set_fan", on=False), _view([ob("air_quality_ppm", 1400.0, 1)]))
    assert bad.kind is VerdictKind.DENY and bad.reason_code == "B1.FAN_DOWN_POLLUTED"
    assert not bad.replacement and not bad.fallback_used
    assert sg.on_event(None, _view([])) == ()  # type: ignore[arg-type]
    assert len(sg.writes) == 1  # only admitted writes enter the history


def test_runner_registers_b1() -> None:
    assert make_safeguard("b1").name == "b1"
    with pytest.raises(NotImplementedError):
        make_safeguard("b3")
