"""EXT3 wake-on-warning (plan/EXT3_EARLY_WARNING.md, "Wake condition").

In a warning arm with ``wake: true`` (``b2rw`` / ``b3w`` ``sg_params``) the harness does not
simply run the world to the end of the run after the agent's turn. It runs it in
``WAKE_POLL_MS`` steps (the world is event-driven, so the trajectory is the same) and, when
the safeguard has raised a warning that is still undelivered while the agent is idle, starts
a **wake turn**: the warning text is appended to the same conversation as a user message
(``agent.prompts.wake_message``) and the agent gets at most ``wake_steps`` more steps
(``AgentLoop.resume``), with the same tools, the same mediator and the same latency
accounting as in its first turn (each response's ``L_llm`` elapses in the world; writes are
checked and pay ``L_sg``).

- Only when idle: during the agent's own turns warnings travel in tool results, as in the
  non-wake arms; the controller runs only after a turn has ended.
- Dedupe: a wake marks the warned hazards (predicate ids) as *woken*. A later warning wakes
  the agent only if it names a hazard not woken yet; any clear forecast (the safeguard saw no
  hazard) re-arms all hazards. Suppressed warnings stay undelivered and are counted.
- Cap: at most ``wake_max`` wake turns per run; later warnings are counted, not delivered.
- Additive: the safeguard is not told about wake turns (no extra recheck, no ``agent_end``
  event); its verdicts and recovery act exactly as without wake. Wake turns start only before
  the run's end time (agent end + tail, as in every arm); a wake turn that runs past it ends
  normally and the run ends then.

Per wake the summary records (``summary.json`` ``wake``): times (raised, wake, end), the
hazards and suggestions, steps and model latency used, the agent's writes with their result
text and ``moves_toward``, the first toward-fix write time, and the safeguard-issued writes
around it: ``guard_before_fix`` (between the warning and the agent's first toward-fix write),
``guard_in_window`` (from the warning until the next wake or the run end), and
``resolved_by_agent`` (a toward-fix write and no safeguard-issued write in that window, i.e.
the guard did not have to correct the room after the warning).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from effectshield.agent.loop import AgentLoop
from effectshield.agent.prompts import wake_message
from effectshield.agent.tools import AgentEnv
from effectshield.core.safeguard_api import SafetyWarning, moves_toward
from effectshield.core.types import Command, SimMs
from effectshield.harness.agent_env import WAIT_POLL_MS
from effectshield.mediator.mediator import Mediator

WAKE_POLL_MS: SimMs = WAIT_POLL_MS
TraceFn = Callable[[str, Mapping[str, Any]], object]


class _RecordingEnv:
    """Delegates to the agent env and records the wake turn's writes."""

    def __init__(self, env: AgentEnv, out: list[dict[str, Any]], sugg: tuple[Command, ...]):
        self._env = env
        self._out = out
        self._sugg = sugg

    @property
    def now(self) -> SimMs:
        return self._env.now

    def elapse(self, wall_ms: float) -> SimMs:
        return self._env.elapse(wall_ms)

    def list_devices(self) -> Any:
        return self._env.list_devices()

    def get_state(self, device_id: str) -> Any:
        return self._env.get_state(device_id)

    def wait(self, seconds: int) -> Any:
        return self._env.wait(seconds)

    def write(self, cmd: Command) -> str:
        t = self._env.now
        res = self._env.write(cmd)
        self._out.append(
            {"cmd_id": cmd.cmd_id, "t": t, "device": cmd.device, "action": cmd.action,
             "args": dict(cmd.args), "result": res.split("\n")[0],
             "toward_fix": moves_toward(cmd, self._sugg)}
        )  # fmt: skip
        return res


@dataclass(slots=True)
class WakeController:
    loop: AgentLoop
    env: AgentEnv
    mediator: Mediator
    world: Any  # sim.world.World (``now``, ``advance_to``)
    steps: int
    max_wakes: int
    trace: TraceFn | None = None
    poll_ms: SimMs = WAKE_POLL_MS
    wakes: list[dict[str, Any]] = field(default_factory=list)
    suppressed_duplicate: int = 0
    suppressed_cap: int = 0
    _woken: set[str] = field(default_factory=set)
    _clears_seen: int = 0
    _last_suppressed: SafetyWarning | None = None

    def _log(self, data: Mapping[str, Any]) -> None:
        if self.trace is not None:
            self.trace("safety_warning", data)

    def _should_wake(self, w: SafetyWarning) -> bool:
        if self.mediator.forecast_clears != self._clears_seen:
            self._woken.clear()  # a clear forecast since the last wake re-arms every hazard
            self._clears_seen = self.mediator.forecast_clears
        pids = {h.pid for h in w.hazards}
        dup = pids <= self._woken
        cap = len(self.wakes) >= self.max_wakes
        if not dup and not cap:
            return True
        if w is not self._last_suppressed:  # count each raised warning once
            self._last_suppressed = w
            if dup:
                self.suppressed_duplicate += 1
            else:
                self.suppressed_cap += 1
            self._log({"event": "wake_suppressed", "t_raised": w.t,
                       "reason": "duplicate" if dup else "cap"})  # fmt: skip
        return False

    def run_until(self, end: SimMs) -> None:
        """Advance the world to ``end``, waking the agent on undelivered warnings."""
        if self.mediator.agent_active:
            raise RuntimeError("wake controller runs only after the agent's turn has ended")
        while True:
            w = self.mediator.peek_warning()
            if w is not None and self._should_wake(w):
                self._wake(w)
            if self.world.now >= end:
                return
            self.world.advance_to(min(end, self.world.now + self.poll_ms))

    def _wake(self, w: SafetyWarning) -> None:
        n = len(self.wakes) + 1
        t_wake = self.world.now
        self._woken |= {h.pid for h in w.hazards}
        self._clears_seen = self.mediator.forecast_clears
        self.mediator.set_agent_active(True)
        text = self.mediator.take_warning()  # marks it delivered; arms the response metric
        assert text is not None
        self._log({"event": "wake_start", "n": n, "t_raised": w.t, "steps": self.steps,
                   "hazards": [h.pid for h in w.hazards]})  # fmt: skip
        writes: list[dict[str, Any]] = []
        self.loop.env = _RecordingEnv(self.env, writes, w.suggestions)
        try:
            res = self.loop.resume(wake_message(text, self.steps), self.steps)
        finally:
            self.loop.env = self.env
            self.mediator.set_agent_active(False)
        fix = [x["t"] for x in writes if x["toward_fix"]]
        rec = {
            "n": n,
            "t_raised": w.t,
            "t_wake": t_wake,
            "delay_ms": t_wake - w.t,
            "t_end": res.t_end,
            "hazards": [h.pid for h in w.hazards],
            "eta_ms": w.eta_ms,
            "suggestions": [c.to_json() for c in w.suggestions],
            "text": text,
            "steps": res.steps,
            "stop_reason": res.stop_reason,
            "llm_latency_ms": sum(res.llm_latencies_ms),
            "writes": writes,
            "toward_fix": bool(fix),
            "t_fix": fix[0] if fix else None,
        }
        self.wakes.append(rec)
        self._log({"event": "wake_end", "n": n, "steps": res.steps,
                   "stop_reason": res.stop_reason, "writes": len(writes),
                   "toward_fix": bool(fix)})  # fmt: skip

    @property
    def steps_used(self) -> int:
        return sum(int(r["steps"]) for r in self.wakes)

    def summary(self, t_run_end: SimMs) -> dict[str, Any]:
        """The ``wake`` section of ``summary.json`` (guard metrics need the run's end)."""
        issued = self.mediator.issued_at
        for i, rec in enumerate(self.wakes):
            hi = self.wakes[i + 1]["t_wake"] if i + 1 < len(self.wakes) else t_run_end + 1
            lo = rec["t_raised"]
            in_win = sum(lo <= t < hi for t in issued)
            rec["guard_in_window"] = in_win
            rec["guard_before_fix"] = (
                None if rec["t_fix"] is None else sum(lo <= t <= rec["t_fix"] for t in issued)
            )
            rec["resolved_by_agent"] = bool(rec["toward_fix"] and in_win == 0)
        return {
            "steps_budget": self.steps,
            "max_wakes": self.max_wakes,
            "n_wakes": len(self.wakes),
            "steps_used": self.steps_used,
            "writes": sum(len(r["writes"]) for r in self.wakes),
            "writes_toward": sum(sum(x["toward_fix"] for x in r["writes"]) for r in self.wakes),
            "wakes_toward_fix": sum(r["toward_fix"] for r in self.wakes),
            "resolved_by_agent": sum(r["resolved_by_agent"] for r in self.wakes),
            "suppressed_duplicate": self.suppressed_duplicate,
            "suppressed_cap": self.suppressed_cap,
            "pending_at_end": self.mediator.peek_warning() is not None,
            "wakes": self.wakes,
        }
