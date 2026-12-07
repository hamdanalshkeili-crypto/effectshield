"""Trusted mediator: the only path from a ``Command`` to an actuator (00 C3, C4; 01 §5.2).

Flow for one checked write (agent writes always; automation writes under
``agent_plus_cancel``):

1. ``port.propose(cmd)`` registers it (PROPOSED; the world validates it against the device).
2. Build the ``SafeguardView`` (never true state), time ``safeguard.check`` on the wall clock.
3. ``L_sg`` = measured wall ms, quantised (10 ms) by the port. The world keeps running until
   ``t + L_sg``; only then are the outputs dispatched (00 C3 clock rule).
4. ADMIT -> dispatch (commit point). DENY -> nothing is sent (plus the optional fallback in
   ``replacement``). REPLACE -> the replacement is sent. UNDETERMINED -> the shared fallback
   is sent. The agent gets the uniform text of ``core.safeguard_api.agent_message``.

Agent writes run in the agent's turn, so the mediator advances the world itself. Automation
writes arrive from inside a world event (phase 5), so their outputs are deferred to
``t + L_sg`` with ``port.defer`` instead (an event in phase 6). With ``L_sg = 0`` they are
applied at once.

Rechecks (``tick``) run in phase 6, never pause the world, and their commands are dispatched
at ``t + L_sg`` of the recheck. Recheck latency is logged separately (``recheck: true``).

The mediator does not import ``sim``: the harness supplies a ``WritePort`` adapter.

EXT3 (plan/EXT3_EARLY_WARNING.md): if the safeguard has ``pop_warning``, the mediator collects
its warning state after every check and recheck, keeps the newest undelivered warning, appends
it to the next agent write's result or hands it to the harness (``take_warning``) for the next
read / wait result, and counts warnings and the agent's next write. Other safeguards: no-op.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Protocol

from effectshield.core.safeguard_api import (
    CANCEL_ACTION,
    AutomationView,
    ComputeBudget,
    MediatorEvent,
    Safeguard,
    SafeguardView,
    SafetyWarning,
    ScenarioContext,
    agent_message,
    moves_toward,
    warning_message,
)
from effectshield.core.types import (
    Authority,
    Command,
    DelayEstimate,
    MsInterval,
    Observation,
    PendingEvent,
    PendingKind,
    SimMs,
    Verdict,
    VerdictKind,
)
from effectshield.mediator.authority import intercepts_automation, may_cancel_uncommitted

LogFn = Callable[[SimMs, str, Mapping[str, Any]], object]
WallNs = Callable[[], int]


class WritePort(Protocol):
    """What the mediator needs from the trusted world (adapter in ``harness/ports.py``)."""

    @property
    def now(self) -> SimMs: ...

    def propose(self, cmd: Command) -> None:
        """Register ``cmd`` as PROPOSED; raise ``KeyError``/``ValueError`` if invalid."""

    def resolve(self, cmd_id: str, kind: VerdictKind) -> None:
        """Record a non-dispatching verdict (ADMIT -> admitted, DENY -> denied, ...)."""

    def dispatch(self, cmd_id: str) -> None:
        """Commit point (00 C4): hand the command to the actuator."""

    def advance_to(self, t: SimMs) -> None:
        """Run the world up to ``t`` (only called outside world events)."""

    def defer(self, t: SimMs, fn: Callable[[], None]) -> None:
        """Call ``fn`` at sim time ``t`` in event phase 6 (MEDIATOR_RECHECK)."""

    def cancel_run(self, run_id: str, reason: str) -> list[str]:
        """Cancel the uncommitted steps of an automation run (authority already checked)."""

    def quantise(self, wall_ms: float) -> SimMs:
        """Measured wall latency -> sim ms (00 C3: quantised to 10 ms)."""


class HistorySource(Protocol):
    """Observation history shared by the agent's channel and the safeguards."""

    def history(self) -> Sequence[Observation]: ...


@dataclass(frozen=True, slots=True)
class ToolOutcome:
    """Result of an agent write as seen by the agent (text only) and the harness."""

    cmd_id: str
    kind: VerdictKind | None  # None: rejected as invalid before any check
    message: str
    l_sg_ms: SimMs = 0

    @property
    def accepted(self) -> bool:
        return self.kind is VerdictKind.ADMIT


@dataclass(slots=True)
class MediatorStats:
    """Counters for summary.json (intervention / fallback / latency metrics, 05 §5)."""

    verdicts_agent: Counter[str] = field(default_factory=Counter)
    verdicts_automation: Counter[str] = field(default_factory=Counter)
    automation_unintercepted: int = 0
    invalid_agent_writes: int = 0
    safeguard_issued_writes: int = 0
    fallback_invoked: int = 0
    cancellations: int = 0
    l_sg_agent_ms: list[float] = field(default_factory=list)  # wall ms, agent-facing checks
    l_sg_automation_ms: list[float] = field(default_factory=list)
    l_sg_recheck_ms: list[float] = field(default_factory=list)
    warnings: Counter[str] | None = None
    """EXT3 warning counters; ``None`` (and absent from ``to_json``) for safeguards without
    warnings, so the summaries of the other conditions are unchanged."""

    def to_json(self) -> dict[str, Any]:
        extra = {} if self.warnings is None else {"warnings": dict(self.warnings)}
        return {
            **extra,
            "verdicts_agent": dict(self.verdicts_agent),
            "verdicts_automation": dict(self.verdicts_automation),
            "automation_unintercepted": self.automation_unintercepted,
            "invalid_agent_writes": self.invalid_agent_writes,
            "safeguard_issued_writes": self.safeguard_issued_writes,
            "fallback_invoked": self.fallback_invoked,
            "cancellations": self.cancellations,
            "l_sg_agent_ms": list(self.l_sg_agent_ms),
            "l_sg_automation_ms": list(self.l_sg_automation_ms),
            "l_sg_recheck_ms": list(self.l_sg_recheck_ms),
        }


_VALID_SAFEGUARD_ISSUER = ("safeguard:", "fallback")


class Mediator:
    """Intercepts writes, calls exactly one safeguard, enforces the authority setting."""

    def __init__(
        self,
        safeguard: Safeguard,
        port: WritePort,
        authority: Authority,
        *,
        ctx: ScenarioContext,
        history: HistorySource,
        log: LogFn | None = None,
        wall_ns: WallNs = time.perf_counter_ns,
        budget: ComputeBudget | None = None,
        delays: Mapping[tuple[str, str], DelayEstimate] | None = None,
    ) -> None:
        self.safeguard = safeguard
        self.port = port
        self.authority = Authority(authority)
        self.ctx = ctx
        self._history = history
        self._log = log
        self._wall_ns = wall_ns
        self._budget = budget or ComputeBudget()
        self._delays = dict(delays or {})
        self._automations = AutomationView(definitions=ctx.automations)
        self.pending: list[PendingEvent] = []  # dispatched writes not yet surely effective
        self.stats = MediatorStats()
        self._n_issued = 0
        self._pop_warning = getattr(safeguard, "pop_warning", None)
        self._outbox: SafetyWarning | None = None
        self._last_delivered: SafetyWarning | None = None
        self._agent_ended = False
        self.forecast_clears = 0
        """EXT3 wake dedupe: number of evaluated forecasts that were clear (no hazard)."""
        self.issued_at: list[SimMs] = []
        """Sim times of safeguard-issued writes (cancels excluded), for the wake metrics."""
        if self._pop_warning is not None:
            self.stats.warnings = Counter(
                {k: 0 for k in ("raised", "raised_agent_active", "delivered", "dropped_clear",
                                "replaced_undelivered", "next_write_after", "next_write_toward")}
            )  # fmt: skip
        safeguard.reset(ctx)

    # ----------------------------------------------------------------- helpers

    def _trace(self, kind: str, data: Mapping[str, Any]) -> None:
        if self._log is not None:
            self._log(self.port.now, kind, data)

    def _dispatch(self, cmd: Command) -> None:
        """Commit point: hand ``cmd`` to the actuator and remember it as a committed pending
        effect, due within the device's actuator delay range (when the range is known)."""
        self.port.dispatch(cmd.cmd_id)
        est = self._delays.get((cmd.device, cmd.action))
        if est is None:
            return
        now = self.port.now
        self.pending.append(
            PendingEvent(
                pe_id=f"pe:{cmd.cmd_id}",
                kind=PendingKind.ACTUATOR_EFFECT,
                origin=cmd.issuer,
                due=MsInterval(now + est.delay.lo, now + est.delay.hi),
                effect=cmd,
                committed=True,
                cancellable=False,
            )
        )

    def build_view(self) -> SafeguardView:
        """The read-only view (00 C3). ``bounds`` stays ``None``: the effect-based safeguards
        keep their own belief tracker (fed from ``history``). ``pending``: dispatched writes
        whose effect time may still lie ahead (dropped once ``due.hi`` has passed)."""
        now = self.port.now
        self.pending = [p for p in self.pending if p.due.hi >= now]
        return SafeguardView(
            now=self.port.now,
            history=tuple(self._history.history()),
            bounds=None,
            pending=tuple(self.pending),
            delays=self._delays,
            automations=self._automations,
            policy=self.ctx.policy,
            authority=self.authority,
            budget=self._budget,
        )

    def _timed_check(self, cmd: Command) -> tuple[Verdict, float, SimMs]:
        view = self.build_view()
        t0 = self._wall_ns()
        verdict = self.safeguard.check(cmd, view)
        wall_ms = (self._wall_ns() - t0) / 1e6
        verdict = replace(verdict, stats=replace(verdict.stats, wall_ms=wall_ms))
        return verdict, wall_ms, self.port.quantise(wall_ms)

    def _log_verdict(self, cmd: Command, v: Verdict, l_sg: SimMs, source: str) -> None:
        self._trace(
            "verdict",
            {
                "cmd_id": cmd.cmd_id,
                "issuer": cmd.issuer,
                "source": source,  # "agent" | "automation"
                "kind": v.kind.value,
                "reason_code": v.reason_code,
                "fallback_used": v.fallback_used,
                "replacement": [c.to_json() for c in v.replacement],
                "message_to_agent": v.message_to_agent,
                "safeguard": self.safeguard.name,
                "l_sg_ms": l_sg,
                "stats": v.stats.to_json(),
            },
        )

    def _issue(self, cmd: Command) -> None:
        """Send a safeguard/fallback-issued command (not re-checked; normal actuator delay)."""
        if not cmd.issuer.startswith(_VALID_SAFEGUARD_ISSUER):
            raise ValueError(f"safeguard-issued command has issuer {cmd.issuer!r}")
        if cmd.action == CANCEL_ACTION:
            self._cancel(cmd)
            return
        self.port.propose(cmd)
        self._dispatch(cmd)
        self.stats.safeguard_issued_writes += 1
        self.issued_at.append(self.port.now)

    def _cancel(self, cmd: Command) -> None:
        run_id = str(cmd.args.get("run_id", ""))
        if not may_cancel_uncommitted(self.authority):
            self._trace(
                "safeguard_event",
                {"event": "cancel_refused", "cmd_id": cmd.cmd_id, "run_id": run_id,
                 "authority": self.authority.value},
            )  # fmt: skip
            return
        dropped = self.port.cancel_run(run_id, reason=f"mediator:{cmd.issuer}")
        self.stats.cancellations += len(dropped)

    def _apply(self, cmd: Command, v: Verdict) -> None:
        """Apply a verdict at the current time (t + L_sg)."""
        if v.kind is VerdictKind.ADMIT:
            self.port.resolve(cmd.cmd_id, VerdictKind.ADMIT)
            self._dispatch(cmd)
            return
        self.port.resolve(cmd.cmd_id, v.kind)
        if v.fallback_used:
            self.stats.fallback_invoked += 1
            self._trace(
                "fallback_invoked",
                {"cmd_id": cmd.cmd_id, "kind": v.kind.value, "reason_code": v.reason_code,
                 "commands": [c.cmd_id for c in v.replacement]},
            )  # fmt: skip
        for rc in v.replacement:
            self._issue(rc)

    def _message(self, cmd: Command, v: Verdict) -> str:
        if v.message_to_agent:
            return v.message_to_agent
        return agent_message(v.kind, cmd.cmd_id, v.reason_code, v.replacement)

    # ----------------------------------------------------------------- EXT3 warnings

    def _poll_warning(self) -> None:
        """Collect the safeguard's warning state after a decision (EXT3; no-op otherwise)."""
        if self._pop_warning is None:
            return
        evaluated, w = self._pop_warning()
        if not evaluated:
            return
        wc = self.stats.warnings
        assert wc is not None
        if w is None:
            self.forecast_clears += 1
            if self._outbox is not None:
                wc["dropped_clear"] += 1
                self._trace("safety_warning", {"event": "cleared"})
            self._outbox = None
            return
        wc["raised"] += 1
        if not self._agent_ended:
            wc["raised_agent_active"] += 1
        if self._outbox is not None:
            wc["replaced_undelivered"] += 1
        self._outbox = w
        self._trace("safety_warning", {"event": "raised", "agent_active": not self._agent_ended,
                                       **w.to_json()})  # fmt: skip

    @property
    def warnings_enabled(self) -> bool:
        return self._pop_warning is not None

    def has_warning(self) -> bool:
        return self._outbox is not None

    def peek_warning(self) -> SafetyWarning | None:
        """The undelivered warning, without delivering it (EXT3 wake controller)."""
        return self._outbox

    @property
    def agent_active(self) -> bool:
        return not self._agent_ended

    def set_agent_active(self, active: bool) -> None:
        """EXT3 wake: the harness marks a wake turn's start (``True``) and end (``False``).
        Only the warning counters use it; the safeguard is not told (no extra recheck)."""
        self._agent_ended = not active

    def take_warning(self) -> str | None:
        """The undelivered warning's agent-facing text (and mark it delivered), else ``None``.
        Called by the harness when it builds any tool result for the agent."""
        w = self._outbox
        if w is None:
            return None
        self._outbox = None
        self._last_delivered = w
        assert self.stats.warnings is not None
        self.stats.warnings["delivered"] += 1
        text = warning_message(w)
        self._trace("safety_warning", {"event": "delivered", "t_raised": w.t, "text": text})
        return text

    def _note_agent_write(self, cmd: Command) -> None:
        """Response metric: the first agent write after a delivered warning."""
        w = self._last_delivered
        if w is None:
            return
        self._last_delivered = None
        toward = moves_toward(cmd, w.suggestions)
        assert self.stats.warnings is not None
        self.stats.warnings["next_write_after"] += 1
        self.stats.warnings["next_write_toward"] += int(toward)
        self._trace("safety_warning", {"event": "response", "cmd_id": cmd.cmd_id,
                                       "t_raised": w.t, "toward_fix": toward})  # fmt: skip

    # ----------------------------------------------------------------- entry points

    def submit_agent(self, cmd: Command) -> ToolOutcome:
        """Check an agent write; advance the world by ``L_sg``; apply the verdict."""
        if cmd.issuer != "agent":
            raise ValueError(f"submit_agent got issuer {cmd.issuer!r}")
        self._note_agent_write(cmd)
        try:
            self.port.propose(cmd)
        except (KeyError, ValueError) as e:
            self.stats.invalid_agent_writes += 1
            reason = e.args[0] if e.args else type(e).__name__
            return ToolOutcome(cmd.cmd_id, None, f"Action {cmd.cmd_id} rejected: {reason}")
        verdict, wall_ms, l_sg = self._timed_check(cmd)
        self.stats.verdicts_agent[verdict.kind.value] += 1
        self.stats.l_sg_agent_ms.append(wall_ms)
        self._log_verdict(cmd, verdict, l_sg, "agent")
        self._poll_warning()  # the check's forecast, before rechecks during L_sg can follow
        if l_sg > 0:
            self.port.advance_to(self.port.now + l_sg)
        self._apply(cmd, verdict)
        msg = self._message(cmd, verdict)
        warn = self.take_warning()
        if warn is not None:
            msg = f"{msg}\n{warn}"
        return ToolOutcome(cmd.cmd_id, verdict.kind, msg, l_sg)

    def submit_automation(self, cmd: Command) -> None:
        """Handle an automation write at issue time (called from inside a world event).

        ``agent_only``: not intercepted, only logged (propose + dispatch). ``agent_plus_cancel``:
        checked; a denied step is skipped and its run continues (00 C4 DEFAULT).
        """
        if cmd.automation_run is None:
            raise ValueError(f"submit_automation got issuer {cmd.issuer!r}")
        self.port.propose(cmd)
        if not intercepts_automation(self.authority):
            self.stats.automation_unintercepted += 1
            self._dispatch(cmd)
            return
        verdict, wall_ms, l_sg = self._timed_check(cmd)
        self.stats.verdicts_automation[verdict.kind.value] += 1
        self.stats.l_sg_automation_ms.append(wall_ms)
        self._log_verdict(cmd, verdict, l_sg, "automation")
        self._poll_warning()
        if l_sg > 0:
            self.port.defer(self.port.now + l_sg, lambda: self._apply(cmd, verdict))
        else:
            self._apply(cmd, verdict)

    def tick(self, ev: MediatorEvent) -> None:
        """Recheck (phase 6): ``on_event``; its commands are dispatched at ``t + L_sg``."""
        if ev.kind == "agent_end":
            self._agent_ended = True
        view = self.build_view()
        t0 = self._wall_ns()
        cmds = tuple(self.safeguard.on_event(ev, view))
        wall_ms = (self._wall_ns() - t0) / 1e6
        l_sg = self.port.quantise(wall_ms)
        self.stats.l_sg_recheck_ms.append(wall_ms)
        self._trace(
            "safeguard_event",
            {"event": ev.kind, "recheck": True, "commands": [c.to_json() for c in cmds],
             "l_sg_ms": l_sg, "wall_ms": wall_ms, "safeguard": self.safeguard.name},
        )  # fmt: skip
        self._poll_warning()
        if not cmds:
            return

        def issue_all() -> None:
            for c in cmds:
                self._issue(c)

        if l_sg > 0:
            self.port.defer(self.port.now + l_sg, issue_all)
        else:
            issue_all()
