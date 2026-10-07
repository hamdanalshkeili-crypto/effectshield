"""Automation engine (02 §2.5). S7: each mode gives the V1-V4 expectations of 02 §6; plus
``for:`` (V5), conditions at trigger time (V6), choose + mid-run condition (V8), mediator
cancellation (V9), DENY-skip (00 C4 DEFAULT) and the parser's subset checks."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest

from effectshield.core.types import AttrValue, Authority, Command
from effectshield.model.automation_semantics import (
    AutomationError,
    ModeDecision,
    on_trigger,
    parse_automation,
)
from effectshield.sim.actuators import CmdStatus
from effectshield.sim.automations import AutomationEngine
from effectshield.sim.world import World
from tests.unit.simutil import fixed_delays, make_world


class Hub:
    """Stand-in for the observation hub (observe/, next block)."""

    def __init__(self, world: World, **values: AttrValue) -> None:
        self.world = world
        self.values: dict[str, AttrValue] = {k.replace("__", "."): v for k, v in values.items()}
        self.engine: AutomationEngine | None = None

    def get(self, entity: str) -> AttrValue | None:
        return self.values.get(entity)

    def set_at(self, t: int, entity: str, value: AttrValue) -> None:
        self.world.advance_to(t)
        old = self.values.get(entity)
        self.values[entity] = value
        if old != value:
            assert self.engine is not None
            self.engine.entity_changed(entity, old, value)


def _setup(
    autos: list[dict[str, Any]], **hub_values: AttrValue
) -> tuple[World, Hub, AutomationEngine, list[tuple[int, str, Mapping[str, Any]]], list[str]]:
    w = make_world(delays=fixed_delays(100))
    hub = Hub(w, **hub_values)
    eng = AutomationEngine(w, [parse_automation(a) for a in autos], hub.get)
    hub.engine = eng
    calls: list[tuple[int, str, Mapping[str, Any]]] = []
    life: list[str] = []

    def handler(world: World, cmd: Command) -> None:
        calls.append((world.now, cmd.cmd_id, dict(cmd.args)))
        world.propose(cmd)
        world.dispatch(cmd.cmd_id)

    w.automation_call_handler = handler
    eng.listeners.append(lambda kind, data: life.append(f"{kind}:{data.get('run_id', '')}"))
    return w, hub, eng, calls, life


def _fire_at(w: World, eng: AutomationEngine, times_s: list[float], name: str = "go") -> None:
    for t in times_s:
        w.advance_to(int(t * 1000))
        eng.fire_event(name)


def _auto(mode: str, actions: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return {"id": "auto.a", "mode": mode, "trigger": {"event": "go"}, "actions": actions, **extra}


LIGHT = {"device_id": "light.k", "on": True}
DELAY_THEN_CALL = [{"delay_s": 5}, {"call": "set_light", "args": {**LIGHT, "brightness": 10}}]
A_DELAY_B = [
    {"call": "set_light", "args": {**LIGHT, "brightness": 1}},
    {"delay_s": 5},
    {"call": "set_light", "args": {**LIGHT, "brightness": 2}},
]


def test_s7_v1_single_drops_second_trigger() -> None:
    w, _, eng, calls, life = _setup([_auto("single", DELAY_THEN_CALL)])
    _fire_at(w, eng, [0, 2])
    w.advance_to(20_000)
    assert [(t, c) for t, c, _ in calls] == [(5000, "auto.a#1/0")]
    assert "dropped:" in life and life.count("run_start:auto.a#1") == 1
    assert w.true_state.devices["light.k"].attrs["brightness"] == 10


def test_s7_v2_restart_cancels_uncommitted_and_starts_new_run() -> None:
    w, _, eng, calls, life = _setup([_auto("restart", DELAY_THEN_CALL)])
    _fire_at(w, eng, [0, 2])
    w.advance_to(20_000)
    assert [(t, c) for t, c, _ in calls] == [(7000, "auto.a#2/0")]
    assert "cancelled:auto.a#1" in life
    assert w.ledger.get("auto.a#2/0").status is CmdStatus.EFFECTIVE
    assert "auto.a#1/0" not in w.ledger  # never proposed: it was still behind the delay


def test_restart_keeps_already_dispatched_calls() -> None:
    w, _, eng, calls, _ = _setup([_auto("restart", A_DELAY_B)])
    _fire_at(w, eng, [0, 2])
    w.advance_to(20_000)
    assert [(t, c) for t, c, _ in calls] == [
        (0, "auto.a#1/0"),
        (2000, "auto.a#2/0"),
        (7000, "auto.a#2/1"),
    ]
    assert w.ledger.get("auto.a#1/0").status is CmdStatus.EFFECTIVE


def test_s7_v3_queued_max2_serialises_and_drops_third() -> None:
    w, _, eng, calls, life = _setup([_auto("queued", A_DELAY_B, max=2)])
    _fire_at(w, eng, [0, 1, 2])
    assert eng.active_runs() == ["auto.a#1"] and eng.queued_runs() == ["auto.a#2"]
    w.advance_to(30_000)
    assert [(t, c) for t, c, _ in calls] == [
        (0, "auto.a#1/0"),
        (5000, "auto.a#1/1"),
        (5000, "auto.a#2/0"),
        (10_000, "auto.a#2/1"),
    ]
    assert life.count("dropped:") == 1 and "queued:auto.a#2" in life
    assert eng.active_runs() == [] and eng.queued_runs() == []


def test_s7_v4_parallel_max2_interleaves_and_drops_third() -> None:
    w, _, eng, calls, life = _setup([_auto("parallel", A_DELAY_B, max=2)])
    _fire_at(w, eng, [0, 1, 2])
    w.advance_to(30_000)
    assert [(t, c) for t, c, _ in calls] == [
        (0, "auto.a#1/0"),
        (1000, "auto.a#2/0"),
        (5000, "auto.a#1/1"),
        (6000, "auto.a#2/1"),
    ]
    assert life.count("dropped:") == 1


def test_parallel_slot_frees_when_run_ends() -> None:
    w, _, eng, calls, _ = _setup([_auto("parallel", A_DELAY_B, max=2)])
    _fire_at(w, eng, [0, 1, 6])
    w.advance_to(30_000)
    assert [c for _, c, _ in calls].count("auto.a#3/0") == 1


def test_mode_table() -> None:
    assert on_trigger("single", 10, 0, 0) is ModeDecision.START
    assert on_trigger("single", 10, 1, 0) is ModeDecision.DROP
    assert on_trigger("restart", 10, 1, 0) is ModeDecision.RESTART
    assert on_trigger("queued", 3, 1, 1) is ModeDecision.QUEUE
    assert on_trigger("queued", 3, 1, 2) is ModeDecision.DROP
    assert on_trigger("parallel", 2, 1, 0) is ModeDecision.START
    assert on_trigger("parallel", 2, 2, 0) is ModeDecision.DROP


def test_v5_for_timer_resets_when_broken() -> None:
    auto = {
        "id": "auto.empty",
        "mode": "single",
        "trigger": {"state": "presence.k.occupied", "to": False, "for_s": 5},
        "actions": [{"call": "set_fan", "args": {"device_id": "fan.k", "on": False}}],
    }
    w, hub, _, calls, _ = _setup([auto], presence__k__occupied=True)
    hub.set_at(0, "presence.k.occupied", False)
    hub.set_at(3000, "presence.k.occupied", True)  # broken at 3 s
    hub.set_at(4000, "presence.k.occupied", False)  # held again from 4 s
    w.advance_to(30_000)
    assert [t for t, _, _ in calls] == [9000]


def test_numeric_for_survives_changes_inside_range_and_fires_on_crossing_only() -> None:
    auto = {
        "id": "auto.vent",
        "mode": "single",
        "trigger": {"numeric_state": "fan.k.air_quality_ppm", "above": 1500, "for_s": 10},
        "actions": [{"call": "set_fan", "args": {"device_id": "fan.k", "on": True}}],
    }
    w, hub, _, calls, _ = _setup([auto], fan__k__air_quality_ppm=1400.0)
    hub.set_at(0, "fan.k.air_quality_ppm", 1500.0)  # not above (strict)
    hub.set_at(1000, "fan.k.air_quality_ppm", 1600.0)  # crosses: timer to 11 s
    hub.set_at(5000, "fan.k.air_quality_ppm", 1700.0)  # still inside: timer kept
    w.advance_to(20_000)
    hub.set_at(21_000, "fan.k.air_quality_ppm", 1800.0)  # no new crossing
    w.advance_to(40_000)
    assert [t for t, _, _ in calls] == [11_000]


def test_v6_conditions_checked_at_trigger_time_only() -> None:
    auto = _auto(
        "single", DELAY_THEN_CALL, conditions=[{"state": "presence.k.occupied", "eq": True}]
    )
    w, hub, eng, calls, _ = _setup([auto], presence__k__occupied=True)
    _fire_at(w, eng, [0])
    hub.set_at(2000, "presence.k.occupied", False)  # changes during the delay
    w.advance_to(10_000)
    assert [t for t, _, _ in calls] == [5000]
    _fire_at(w, eng, [11])  # now the condition is false: no run
    w.advance_to(30_000)
    assert len(calls) == 1


def test_v8_choose_and_mid_run_condition() -> None:
    auto = _auto(
        "single",
        [
            {
                "choose": [
                    {
                        "conditions": [
                            {"numeric_state": "thermostat.k.temperature_c", "above": 30}
                        ],
                        "actions": [
                            {
                                "call": "set_fan",
                                "args": {"device_id": "fan.k", "on": True, "speed": "high"},
                            }
                        ],
                    },
                    {
                        "conditions": [],
                        "actions": [
                            {"call": "set_fan", "args": {"device_id": "fan.k", "on": False}}
                        ],
                    },
                ],
                "default": [{"call": "set_light", "args": LIGHT}],
            },
            {"delay_s": 2},
            {"condition": {"state": "presence.k.occupied", "eq": True}},
            {"call": "set_light", "args": LIGHT},
        ],
    )
    w, hub, eng, calls, life = _setup(
        [auto], thermostat__k__temperature_c=31.0, presence__k__occupied=True
    )
    _fire_at(w, eng, [0])
    hub.set_at(1000, "presence.k.occupied", False)
    w.advance_to(10_000)
    assert [(t, a.get("speed")) for t, _, a in calls] == [(0, "high")]  # first branch only
    assert "run_end:auto.a#1" in life
    hub.values["thermostat.k.temperature_c"] = 25.0
    hub.values["presence.k.occupied"] = True
    _fire_at(w, eng, [11])
    w.advance_to(20_000)
    assert [a["on"] for _, _, a in calls[1:]] == [False, True]  # second branch, then the call


def test_v9_mediator_cancel_needs_agent_plus_cancel() -> None:
    w, _, eng, calls, life = _setup([_auto("queued", A_DELAY_B, max=3)])
    _fire_at(w, eng, [0, 1])
    w.advance_to(1500)
    with pytest.raises(PermissionError):
        w.cancel_run("auto.a#1", authority=Authority.AGENT_ONLY, reason="mediator")
    dropped = w.cancel_run("auto.a#1", authority=Authority.AGENT_PLUS_CANCEL, reason="mediator")
    assert dropped == ["auto.a#1/1"]
    w.advance_to(30_000)
    # run 1's later call never happens; the queued run starts at once
    assert [(t, c) for t, c, _ in calls] == [
        (0, "auto.a#1/0"),
        (1500, "auto.a#2/0"),
        (6500, "auto.a#2/1"),
    ]
    assert "cancelled:auto.a#1" in life


def test_cancel_queued_run() -> None:
    w, _, eng, calls, _ = _setup([_auto("queued", A_DELAY_B, max=3)])
    _fire_at(w, eng, [0, 1])
    w.advance_to(1500)
    assert eng.queued_runs() == ["auto.a#2"]
    w.cancel_run("auto.a#2", authority=Authority.AGENT_PLUS_CANCEL, reason="mediator")
    w.advance_to(30_000)
    assert [c for _, c, _ in calls] == ["auto.a#1/0", "auto.a#1/1"]


def test_denied_call_is_skipped_and_run_continues() -> None:
    w, _, eng, _, life = _setup([_auto("single", A_DELAY_B)])
    seen: list[str] = []

    def deny_first(world: World, cmd: Command) -> None:
        world.propose(cmd)
        seen.append(cmd.cmd_id)
        if cmd.cmd_id.endswith("/0"):
            world.ledger.deny(cmd.cmd_id, world.now)
        else:
            world.dispatch(cmd.cmd_id)

    w.automation_call_handler = deny_first
    _fire_at(w, eng, [0])
    w.advance_to(10_000)
    assert seen == ["auto.a#1/0", "auto.a#1/1"]
    assert w.ledger.get("auto.a#1/0").status is CmdStatus.DENIED
    assert w.true_state.devices["light.k"].attrs["brightness"] == 2
    assert "run_end:auto.a#1" in life


def test_time_trigger_and_trace_kinds() -> None:
    records: list[str] = []
    w = make_world(delays=fixed_delays(100), log=lambda t, kind, data: records.append(kind))
    auto = {
        "id": "auto.t",
        "mode": "single",
        "trigger": {"time": None, "at_s": 60},
        "actions": [{"call": "set_light", "args": LIGHT}],
    }
    AutomationEngine(w, [parse_automation(auto)], lambda e: None)
    w.advance_to(120_000)
    assert records.index("automation_run_start") < records.index("cmd_dispatched")
    assert "automation_run_end" in records


@pytest.mark.parametrize(
    "bad",
    [
        {"mode": "parallel", "max": 1},  # HA minimum is 2
        {"mode": "single", "max": 3},
        {"mode": "sometimes"},
        {"actions": [{"wait": 5}]},
        {"actions": [{"call": "unlock_everything", "args": {"device_id": "door.k"}}]},
        {"actions": [{"choose": [{"actions": [{"delay_s": 1}]}] * 3}]},
        {"trigger": {"time": None, "at_s": 5, "for_s": 2}},
        {"id": "auto.bad:id"},
    ],
)
def test_parser_rejects_outside_subset(bad: dict[str, Any]) -> None:
    base = _auto("single", DELAY_THEN_CALL)
    base.update(bad)
    with pytest.raises(AutomationError):
        parse_automation(base)


def test_unsupported_marked_automation_cannot_run() -> None:
    spec = parse_automation(
        {
            "id": "auto.u",
            "unsupported": True,
            "mode": "single",
            "trigger": {"event": "x"},
            "actions": [{"repeat": {}}],
        }
    )
    assert spec.unsupported
    with pytest.raises(NotImplementedError):
        AutomationEngine(make_world(), [spec], lambda e: None)


def test_condition_inside_choose_stops_only_the_branch() -> None:
    auto = _auto(
        "single",
        [
            {
                "choose": [
                    {
                        "conditions": [],
                        "actions": [
                            {"condition": {"state": "presence.k.occupied", "eq": True}},
                            {"call": "set_fan", "args": {"device_id": "fan.k", "on": True}},
                        ],
                    }
                ]
            },
            {"call": "set_light", "args": LIGHT},
        ],
    )
    w, _, eng, calls, life = _setup([auto], presence__k__occupied=False)
    _fire_at(w, eng, [0])
    w.advance_to(5000)
    assert [c for _, c, _ in calls] == ["auto.a#1/0"]
    assert w.ledger.get("auto.a#1/0").cmd.action == "set_light"
    assert "run_end:auto.a#1" in life
