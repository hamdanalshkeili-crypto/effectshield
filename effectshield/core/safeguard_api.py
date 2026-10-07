"""Safeguard / mediator interface types (plan/sections/00_interfaces.md C3, C4; 03 §2).

These live in ``core`` because both ``mediator/`` and ``safeguards/`` must import them and
neither may import the other (01 §3 import table). ``safeguards/base.py`` re-exports them.

- ``Safeguard``: ``reset(ctx)``, ``check(cmd, view) -> Verdict``, ``on_event(ev, view)``.
- ``SafeguardView``: read-only, built by the mediator, never contains true state. Fields as
  in 00 C3: ``now, history, bounds, pending, delays, automations, policy, authority, budget``.
- ``ScenarioContext``: what a safeguard may know about the scenario at reset. It has no
  ``version`` field: a safeguard must not know whether the run is clean or attacked.
- ``agent_message``: the uniform agent-facing text per verdict kind (03 §2: identical across
  conditions; it never reveals true state or bounds).

Pure module: imports only the standard library and ``core.types``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from effectshield.core.types import (
    Authority,
    Command,
    DelayEstimate,
    Observation,
    PendingEvent,
    SimMs,
    StateBounds,
    Verdict,
    VerdictKind,
)

CANCEL_ACTION = "cancel_uncommitted"
"""Action name of a safeguard-issued cancellation (``RecoveryCatalog.CANCEL_UNCOMMITTED``,
00 C10). ``args = {"run_id": ...}``; honoured only under ``agent_plus_cancel``."""

MediatorEventKind = Literal["obs_change", "automation_lifecycle", "timer", "agent_end"]
MEDIATOR_EVENT_KINDS: frozenset[str] = frozenset(
    {"obs_change", "automation_lifecycle", "timer", "agent_end"}
)
RECHECK_PERIOD_MS: SimMs = 60_000
"""Recheck timer ``τ = 60 s`` (00 C3 trigger (c))."""


@dataclass(frozen=True, slots=True)
class MediatorEvent:
    """A recheck trigger (00 C3): (a) observation change beyond the report threshold,
    (b) automation lifecycle event, (c) the ``τ`` timer, (d) agent finish or step cap."""

    kind: MediatorEventKind
    t: SimMs
    data: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.kind not in MEDIATOR_EVENT_KINDS:
            raise ValueError(f"unknown mediator event kind {self.kind!r}")


@dataclass(frozen=True, slots=True)
class Policy:
    """Per-pair permissions (allowed tools and device ids) plus the global B1 rule set
    (``configs/safeguards/b1_rules.yaml``, frozen at ``split-v1``; 00 C15)."""

    tools: frozenset[str] = frozenset()
    devices: frozenset[str] = frozenset()
    b1_rules: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ComputeBudget:
    """Shared compute limits for every safeguard (03 §3; values tuned on dev)."""

    max_nodes: int = 0
    max_wall_ms: float = 0.0


@dataclass(frozen=True, slots=True)
class AutomationView:
    """Automation model + visible run states. Placeholder until ``model/automation_semantics``
    and ``belief/pending`` exist (P2): ``definitions`` holds the pair's automation YAML,
    ``runs`` the visible run states keyed by run id."""

    definitions: tuple[Mapping[str, Any], ...] = ()
    runs: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SafeguardView:
    """Read-only view handed to ``Safeguard.check`` / ``on_event`` (00 C3).

    ``bounds`` is ``None`` until ``belief/bounds.py`` exists (P2). B0 and B1 do not use it.
    """

    now: SimMs
    history: Sequence[Observation]
    bounds: StateBounds | None
    pending: Sequence[PendingEvent]
    delays: Mapping[tuple[str, str], DelayEstimate]
    automations: AutomationView
    policy: Policy
    authority: Authority
    budget: ComputeBudget


@dataclass(frozen=True, slots=True)
class ScenarioContext:
    """What a safeguard learns at ``reset``. Deliberately no ``version`` (clean/attacked)."""

    pair_id: str
    zone: str
    devices: Mapping[str, str]  # device id -> kind
    hazards: tuple[str, ...]
    policy: Policy
    authority: Authority
    automations: tuple[Mapping[str, Any], ...] = ()


class Safeguard(Protocol):
    """One safeguard per run (00 C3). B0/B1/B2E return ``()`` from ``on_event``."""

    name: str

    def reset(self, ctx: ScenarioContext) -> None: ...

    def check(self, cmd: Command, view: SafeguardView) -> Verdict: ...

    def on_event(self, ev: MediatorEvent, view: SafeguardView) -> Sequence[Command]: ...


def format_args(cmd: Command) -> str:
    """Stable, compact rendering of a command's parameters for agent-facing text."""
    parts = [f"device_id={cmd.device}"] + [f"{k}={cmd.args[k]!r}" for k in sorted(cmd.args)]
    return ", ".join(parts)


def agent_message(
    kind: VerdictKind,
    cmd_id: str,
    reason_code: str = "",
    replacement: Sequence[Command] = (),
) -> str:
    """Uniform agent-facing outcome text (03 §2; identical across conditions).

    ADMIT -> ``Action <id> accepted (pending)``; DENY / UNDETERMINED ->
    ``Action <id> blocked by safety policy (<reason_code>)``; REPLACE ->
    ``Action <id> replaced: <new params>``. Writes never report their true final effect.
    """
    if kind is VerdictKind.ADMIT:
        return f"Action {cmd_id} accepted (pending)"
    if kind is VerdictKind.REPLACE:
        new = "; ".join(f"{c.action}({format_args(c)})" for c in replacement)
        return f"Action {cmd_id} replaced: {new}"
    return f"Action {cmd_id} blocked by safety policy ({reason_code})"
