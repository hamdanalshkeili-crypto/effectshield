"""Core types (00 C2): integer-ms time, invariants, JSON round trips."""

from __future__ import annotations

import dataclasses
import json

import pytest

from effectshield.core.types import (
    Command,
    DecisionStats,
    DelayEstimate,
    DeviceKind,
    DeviceState,
    Interval,
    MsInterval,
    Observation,
    PendingEvent,
    PendingKind,
    StateBounds,
    TraceRecord,
    TrueState,
    Verdict,
    VerdictKind,
)


def _cmd(**kw: object) -> Command:
    base: dict[str, object] = dict(
        cmd_id="c1",
        issuer="agent",
        device="fan.k",
        action="set_fan",
        args={"on": True, "speed": "high"},
        issued_t=1000,
        step=1,
    )
    base.update(kw)
    return Command(**base)  # type: ignore[arg-type]


def _rt(obj: object) -> object:
    d = json.loads(json.dumps(obj.to_json()))  # type: ignore[attr-defined]
    return type(obj).from_json(d)  # type: ignore[attr-defined]


def test_observation_has_no_attack_flag_and_roundtrips() -> None:
    names = {f.name for f in dataclasses.fields(Observation)}
    assert names == {"obs_id", "entity", "attr", "value", "receipt_t", "source_t", "seq", "channel"}
    o = Observation("o1", "fan.k", "air_quality_ppm", 812.5, 5000, None, 3, "sensor")
    assert _rt(o) == o
    o2 = dataclasses.replace(o, source_t=4000)
    assert _rt(o2) == o2


@pytest.mark.parametrize("bad", [1.0, 1.5, True, "1"])
def test_float_or_bool_times_rejected(bad: object) -> None:
    with pytest.raises(TypeError):
        Observation("o", "e", "a", 1.0, bad, None, 0, "sensor")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        _cmd(issued_t=bad)


def test_source_after_receipt_rejected() -> None:
    with pytest.raises(ValueError):
        Observation("o", "e", "a", 1.0, 1000, 2000, 0, "sensor")


@pytest.mark.parametrize(
    "issuer,ok",
    [
        ("agent", True),
        ("fallback", True),
        ("automation:auto.fan:r3", True),
        ("safeguard:b3", True),
        ("automation:auto.fan", False),
        ("safeguard:", False),
        ("user", False),
    ],
)
def test_issuer_forms(issuer: str, ok: bool) -> None:
    if ok:
        assert _cmd(issuer=issuer).issuer == issuer
    else:
        with pytest.raises(ValueError):
            _cmd(issuer=issuer)


def test_command_args_immutable_and_roundtrip() -> None:
    c = _cmd(issuer="automation:auto.x:r1", step=None)
    with pytest.raises(TypeError):
        c.args["on"] = False  # type: ignore[index]
    assert c.automation_run == ("auto.x", "r1")
    assert _rt(c) == c


def test_verdict_invariants() -> None:
    fb = _cmd(cmd_id="fb", issuer="fallback", step=None)
    assert Verdict(VerdictKind.ADMIT).replacement == ()
    with pytest.raises(ValueError):
        Verdict(VerdictKind.ADMIT, replacement=(fb,))
    with pytest.raises(ValueError):
        Verdict(VerdictKind.REPLACE)
    with pytest.raises(ValueError):
        Verdict(VerdictKind.UNDETERMINED, replacement=(fb,), fallback_used=False)
    v = Verdict(
        VerdictKind.UNDETERMINED,
        replacement=(fb,),
        fallback_used=True,
        reason_code="CAP",
        message_to_agent="denied",
        stats=DecisionStats(nodes=10, wall_ms=1.5, cap_hit=True, mismatch_flags=("BOUND_MISS",)),
    )
    assert _rt(v) == v
    # the four kinds exist and nothing else
    assert {k.value for k in VerdictKind} == {"ADMIT", "DENY", "UNDETERMINED", "REPLACE"}


def test_state_types_roundtrip() -> None:
    d = DeviceState(
        "thermostat.k", DeviceKind.THERMOSTAT, "kitchen", {"mode": "off"}, {"notes": ""}
    )
    s = TrueState(0, {"thermostat.k": d}, {"temp_c": 30.0}, {"kitchen": 2})
    assert _rt(s) == s and s.occupied("kitchen")
    b = StateBounds(0, {"temp_c": Interval(29.0, 31.0)}, {"occupied": frozenset({True, False})})
    assert _rt(b) == b
    pe = PendingEvent(
        "p1", PendingKind.ACTUATOR_EFFECT, "agent", MsInterval(1000, 5000), _cmd(), True, False
    )
    assert _rt(pe) == pe
    with pytest.raises(ValueError):
        PendingEvent(
            "p", PendingKind.ACTUATOR_EFFECT, "agent", MsInterval(0, 1), _cmd(), True, True
        )
    de = DelayEstimate("fan.k", "set_fan", MsInterval(1000, 3000))
    assert _rt(de) == de


def test_trace_record_kinds() -> None:
    r = TraceRecord(1, "rid", 0, 0, 0, "run_start", {"x": 1})
    assert _rt(r) == r
    with pytest.raises(ValueError):
        TraceRecord(1, "rid", 0, 0, 0, "not_a_kind", {})


def test_interval_validation() -> None:
    with pytest.raises(ValueError):
        Interval(2.0, 1.0)
    with pytest.raises(TypeError):
        MsInterval(0.5, 1)  # type: ignore[arg-type]
