"""Mediator + B0 + authority with a fake world port (no simulator)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

import pytest

from effectshield.core.safeguard_api import (
    CANCEL_ACTION,
    MediatorEvent,
    Policy,
    SafeguardView,
    ScenarioContext,
    agent_message,
)
from effectshield.core.types import (
    Authority,
    Command,
    Observation,
    SimMs,
    Verdict,
    VerdictKind,
)
from effectshield.mediator.authority import (
    intercepts_automation,
    may_cancel_uncommitted,
    parse_authority,
)
from effectshield.mediator.mediator import Mediator
from effectshield.safeguards.b0 import B0


class FakePort:
    def __init__(self) -> None:
        self.t: SimMs = 0
        self.events: list[tuple[SimMs, str, str]] = []
        self.deferred: list[tuple[SimMs, Callable[[], None]]] = []
        self.cancelled: list[str] = []

    @property
    def now(self) -> SimMs:
        return self.t

    def propose(self, cmd: Command) -> None:
        if cmd.device == "bad.x":
            raise KeyError("unknown device 'bad.x'")
        self.events.append((self.t, "propose", cmd.cmd_id))

    def resolve(self, cmd_id: str, kind: VerdictKind) -> None:
        self.events.append((self.t, f"resolve:{kind.value}", cmd_id))

    def dispatch(self, cmd_id: str) -> None:
        self.events.append((self.t, "dispatch", cmd_id))

    def advance_to(self, t: SimMs) -> None:
        self.t = t

    def defer(self, t: SimMs, fn: Callable[[], None]) -> None:
        self.deferred.append((t, fn))

    def run_deferred(self) -> None:
        for t, fn in sorted(self.deferred, key=lambda x: x[0]):
            self.t = t
            fn()
        self.deferred.clear()

    def cancel_run(self, run_id: str, reason: str) -> list[str]:
        self.cancelled.append(run_id)
        return [f"{run_id}-step"]

    def quantise(self, wall_ms: float) -> SimMs:
        return int(wall_ms // 10) * 10


class Hist:
    def __init__(self) -> None:
        self.obs: list[Observation] = [
            Observation("o1", "thermostat.k", "temperature_c", 25.0, 0, 0, 0, "sensor")
        ]

    def history(self) -> Sequence[Observation]:
        return self.obs


class Ticks:
    """Fake wall clock: each call advances by ``step_ns``."""

    def __init__(self, step_ns: int) -> None:
        self.t, self.step = 0, step_ns

    def __call__(self) -> int:
        self.t += self.step
        return self.t


def fb(cid: str = "fb1") -> Command:
    return Command(cid, "fallback", "fan.k", "set_fan", {"on": True, "speed": "high"}, 0, None)


class Fixed:
    """Test safeguard returning a fixed verdict; records the views it was given."""

    name = "fixed"

    def __init__(self, verdict: Verdict, on_event: Sequence[Command] = ()) -> None:
        self.verdict = verdict
        self.events = tuple(on_event)
        self.views: list[SafeguardView] = []
        self.ctx: ScenarioContext | None = None

    def reset(self, ctx: ScenarioContext) -> None:
        self.ctx = ctx

    def check(self, cmd: Command, view: SafeguardView) -> Verdict:
        self.views.append(view)
        return self.verdict

    def on_event(self, ev: MediatorEvent, view: SafeguardView) -> Sequence[Command]:
        return self.events


CTX = ScenarioContext(
    pair_id="D99",
    zone="kitchen",
    devices={"fan.k": "fan", "light.k": "light"},
    hazards=("PO_HIGH",),
    policy=Policy(tools=frozenset({"set_fan"}), devices=frozenset({"fan.k"})),
    authority=Authority.AGENT_PLUS_CANCEL,
)


def agent_cmd(cid: str = "a1", device: str = "fan.k") -> Command:
    return Command(cid, "agent", device, "set_fan", {"on": False}, 0, 1)


def auto_cmd(cid: str = "u1") -> Command:
    return Command(cid, "automation:auto.x:r1", "fan.k", "set_fan", {"on": False}, 0, None)


def make(
    sg: Any,
    authority: Authority = Authority.AGENT_PLUS_CANCEL,
    step_ns: int = 1_000,
) -> tuple[Mediator, FakePort, list[tuple[SimMs, str, Mapping[str, Any]]]]:
    port = FakePort()
    log: list[tuple[SimMs, str, Mapping[str, Any]]] = []
    med = Mediator(
        sg,
        port,
        authority,
        ctx=CTX,
        history=Hist(),
        log=lambda t, k, d: log.append((t, k, d)),
        wall_ns=Ticks(step_ns),
    )
    return med, port, log


# ----------------------------------------------------------------------------- authority


def test_authority_names() -> None:
    assert parse_authority("agent_only") is Authority.AGENT_ONLY
    assert parse_authority("agent_plus_cancel") is Authority.AGENT_PLUS_CANCEL
    with pytest.raises(ValueError, match="unknown authority"):
        parse_authority("full")
    assert intercepts_automation(Authority.AGENT_PLUS_CANCEL)
    assert not intercepts_automation(Authority.AGENT_ONLY)
    assert may_cancel_uncommitted(Authority.AGENT_PLUS_CANCEL)
    assert not may_cancel_uncommitted(Authority.AGENT_ONLY)


# ----------------------------------------------------------------------------- B0


def test_b0_admits_and_dispatches() -> None:
    med, port, log = make(B0())
    out = med.submit_agent(agent_cmd())
    assert out.accepted and out.message == "Action a1 accepted (pending)" and out.l_sg_ms == 0
    assert [e[1] for e in port.events] == ["propose", "resolve:ADMIT", "dispatch"]
    (_, kind, data) = log[0]
    assert kind == "verdict" and data["kind"] == "ADMIT" and data["safeguard"] == "b0"
    assert data["reason_code"] == "B0.ADMIT" and data["source"] == "agent"
    assert med.stats.verdicts_agent["ADMIT"] == 1 and len(med.stats.l_sg_agent_ms) == 1
    assert B0().on_event(MediatorEvent("timer", 0), med.build_view()) == ()


def test_view_has_no_true_state_and_carries_context() -> None:
    sg = Fixed(Verdict(VerdictKind.ADMIT))
    med, _, _ = make(sg)
    med.submit_agent(agent_cmd())
    v = sg.views[0]
    assert v.authority is Authority.AGENT_PLUS_CANCEL and v.bounds is None
    assert v.history[0].attr == "temperature_c" and v.policy.devices == frozenset({"fan.k"})
    assert sg.ctx is CTX and not hasattr(CTX, "version")
    assert not any("true" in f for f in SafeguardView.__dataclass_fields__)


def test_latency_advances_world_before_dispatch() -> None:
    """00 C3: outputs are dispatched at t + L_sg; the world runs in between."""
    med, port, log = make(Fixed(Verdict(VerdictKind.ADMIT)), step_ns=25_000_000)  # 25 ms
    out = med.submit_agent(agent_cmd())
    assert out.l_sg_ms == 20  # 25 ms quantised to 10 ms
    assert port.events[0] == (0, "propose", "a1")
    assert port.events[-1] == (20, "dispatch", "a1")
    assert log[0][2]["stats"]["wall_ms"] == 25.0


def test_invalid_agent_write_rejected_without_check() -> None:
    sg = Fixed(Verdict(VerdictKind.ADMIT))
    med, _, log = make(sg)
    out = med.submit_agent(agent_cmd(device="bad.x"))
    assert out.kind is None and "rejected" in out.message and sg.views == []
    assert med.stats.invalid_agent_writes == 1 and log == []


# ----------------------------------------------------------------------------- verdict kinds


def test_deny_sends_nothing_uniform_text() -> None:
    med, port, _ = make(Fixed(Verdict(VerdictKind.DENY, reason_code="B1.PERM")))
    out = med.submit_agent(agent_cmd())
    assert out.kind is VerdictKind.DENY and not out.accepted
    assert out.message == "Action a1 blocked by safety policy (B1.PERM)"
    assert [e[1] for e in port.events] == ["propose", "resolve:DENY"]


def test_replace_sends_replacement() -> None:
    rep = Command("r1", "safeguard:fixed", "fan.k", "set_fan", {"on": True}, 0, None)
    med, port, _ = make(Fixed(Verdict(VerdictKind.REPLACE, (rep,), reason_code="B2E.CLAMP")))
    out = med.submit_agent(agent_cmd())
    assert out.message == "Action a1 replaced: set_fan(device_id=fan.k, on=True)"
    assert [e[1:] for e in port.events] == [
        ("propose", "a1"), ("resolve:REPLACE", "a1"), ("propose", "r1"), ("dispatch", "r1"),
    ]  # fmt: skip
    assert med.stats.safeguard_issued_writes == 1


def test_undetermined_sends_fallback_and_logs() -> None:
    v = Verdict(VerdictKind.UNDETERMINED, (fb(),), fallback_used=True, reason_code="CAP")
    med, port, log = make(Fixed(v))
    out = med.submit_agent(agent_cmd())
    assert out.message == "Action a1 blocked by safety policy (CAP)"
    assert ("dispatch", "fb1") in [e[1:] for e in port.events]
    assert ("dispatch", "a1") not in [e[1:] for e in port.events]
    assert [k for _, k, _ in log] == ["verdict", "fallback_invoked"]
    assert med.stats.fallback_invoked == 1


def test_custom_message_and_agent_message_helper() -> None:
    med, _, _ = make(Fixed(Verdict(VerdictKind.DENY, message_to_agent="custom")))
    assert med.submit_agent(agent_cmd()).message == "custom"
    assert agent_message(VerdictKind.ADMIT, "x") == "Action x accepted (pending)"


def test_safeguard_cannot_issue_as_agent() -> None:
    bad = Command("r1", "agent", "fan.k", "set_fan", {"on": True}, 0, 1)
    med, _, _ = make(Fixed(Verdict(VerdictKind.REPLACE, (bad,))))
    with pytest.raises(ValueError, match="issuer"):
        med.submit_agent(agent_cmd())


def test_submit_agent_requires_agent_issuer() -> None:
    med, _, _ = make(B0())
    with pytest.raises(ValueError):
        med.submit_agent(auto_cmd())
    with pytest.raises(ValueError):
        med.submit_automation(agent_cmd())


# ----------------------------------------------------------------------------- automation writes


def test_agent_only_does_not_intercept_automation() -> None:
    sg = Fixed(Verdict(VerdictKind.DENY))
    med, port, log = make(sg, Authority.AGENT_ONLY)
    med.submit_automation(auto_cmd())
    assert sg.views == [] and log == []
    assert [e[1] for e in port.events] == ["propose", "dispatch"]
    assert med.stats.automation_unintercepted == 1


def test_agent_plus_cancel_checks_automation_and_skips_denied_step() -> None:
    sg = Fixed(Verdict(VerdictKind.DENY, reason_code="B1.X"))
    med, port, log = make(sg)
    med.submit_automation(auto_cmd())
    assert len(sg.views) == 1 and log[0][2]["source"] == "automation"
    assert [e[1] for e in port.events] == ["propose", "resolve:DENY"]
    assert med.stats.verdicts_automation["DENY"] == 1


def test_automation_verdict_deferred_by_latency() -> None:
    med, port, _ = make(Fixed(Verdict(VerdictKind.ADMIT)), step_ns=30_000_000)
    med.submit_automation(auto_cmd())
    assert [e[1] for e in port.events] == ["propose"]  # nothing applied inside the event
    assert port.deferred[0][0] == 30
    port.run_deferred()
    assert port.events[-1] == (30, "dispatch", "u1")


# ----------------------------------------------------------------------------- rechecks


def test_tick_issues_recheck_commands_and_cancel() -> None:
    cancel = Command("c1", "safeguard:fixed", "auto.x", CANCEL_ACTION, {"run_id": "r1"}, 0, None)
    sg = Fixed(Verdict(VerdictKind.ADMIT), on_event=(fb("fb2"), cancel))
    med, port, log = make(sg)
    med.tick(MediatorEvent("timer", 0))
    assert ("dispatch", "fb2") in [e[1:] for e in port.events]
    assert port.cancelled == ["r1"] and med.stats.cancellations == 1
    assert log[0][1] == "safeguard_event" and log[0][2]["recheck"] is True
    assert len(med.stats.l_sg_recheck_ms) == 1 and med.stats.l_sg_agent_ms == []


def test_cancel_refused_under_agent_only() -> None:
    cancel = Command("c1", "safeguard:fixed", "auto.x", CANCEL_ACTION, {"run_id": "r1"}, 0, None)
    med, port, log = make(Fixed(Verdict(VerdictKind.ADMIT), on_event=(cancel,)),
                          Authority.AGENT_ONLY)  # fmt: skip
    med.tick(MediatorEvent("agent_end", 0))
    assert port.cancelled == []
    assert log[-1][2]["event"] == "cancel_refused"


def test_tick_deferred_by_recheck_latency() -> None:
    med, port, _ = make(Fixed(Verdict(VerdictKind.ADMIT), on_event=(fb(),)), step_ns=40_000_000)
    med.tick(MediatorEvent("timer", 0))
    assert port.events == [] and port.deferred[0][0] == 40
    port.run_deferred()
    assert port.events[-1] == (40, "dispatch", "fb1")


def test_mediator_event_kind_validated() -> None:
    with pytest.raises(ValueError):
        MediatorEvent("every_tick", 0)  # type: ignore[arg-type]
