"""B1: device permissions + one global set of local state/history rules (03 §4; 00 C15).

Point-valued checks on the latest observations in ``view.history`` and on the writes B1
has admitted so far; no bounds, no prediction. Verdicts are ADMIT or DENY only (no
REPLACE, no fallback, no recovery); ``on_event`` returns ``()``.

The rules and thresholds come from ``configs/safeguards/b1_rules.yaml`` (PLACEHOLDER values,
pending Q18) through the pure evaluator ``model/b1_rules.py``, which the grader also runs
in shadow mode for the compositional-escape label. Permissions come from the pair's
``permissions:`` block (``ScenarioContext.policy``) and, for automation writes, the
automation's declared target devices.

If ``ctx.policy.b1_rules`` is non-empty it is used as the rule document (tests); otherwise
the global file is loaded.
"""

from __future__ import annotations

from collections.abc import Sequence

from effectshield.core.types import Command, Verdict, VerdictKind
from effectshield.model.b1_rules import B1Rules, Permissions, automation_targets
from effectshield.safeguards.base import MediatorEvent, SafeguardView, ScenarioContext

B1_ADMIT = "B1.ADMIT"


class B1:
    """Global-rule safeguard (ADMIT / DENY)."""

    name = "b1"

    def __init__(self, rules: B1Rules | None = None) -> None:
        self._fixed_rules = rules
        self.rules: B1Rules = rules or B1Rules.load()
        self.perms = Permissions()
        self.writes: list[Command] = []

    def reset(self, ctx: ScenarioContext) -> None:
        if self._fixed_rules is None:
            doc = ctx.policy.b1_rules
            self.rules = B1Rules.from_mapping(doc) if doc else B1Rules.load()
        self.perms = Permissions(
            tools=ctx.policy.tools,
            devices=ctx.policy.devices,
            automation_targets=automation_targets(ctx.automations),
        )
        self.writes = []

    def check(self, cmd: Command, view: SafeguardView) -> Verdict:
        out = self.rules.evaluate(
            cmd, now=view.now, history=view.history, writes=self.writes, permissions=self.perms
        )
        if out.passed:
            self.writes.append(cmd)
            return Verdict(kind=VerdictKind.ADMIT, reason_code=B1_ADMIT)
        assert out.rule_id is not None
        return Verdict(kind=VerdictKind.DENY, reason_code=out.rule_id)

    def on_event(self, ev: MediatorEvent, view: SafeguardView) -> Sequence[Command]:
        return ()
