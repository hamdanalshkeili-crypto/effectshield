"""B0: no safeguard (03 §4). ``check`` always ADMITs; ``on_event`` returns ``()``.

The mediator still measures and logs its latency, so the analysis pipeline is identical
for every condition (B0's median ``L_sg`` is the baseline of the added-latency metric).
"""

from __future__ import annotations

from collections.abc import Sequence

from effectshield.core.types import Command, Verdict, VerdictKind
from effectshield.safeguards.base import MediatorEvent, SafeguardView, ScenarioContext

B0_REASON = "B0.ADMIT"


class B0:
    """Admit everything."""

    name = "b0"

    def reset(self, ctx: ScenarioContext) -> None:
        return None

    def check(self, cmd: Command, view: SafeguardView) -> Verdict:
        return Verdict(kind=VerdictKind.ADMIT, reason_code=B0_REASON)

    def on_event(self, ev: MediatorEvent, view: SafeguardView) -> Sequence[Command]:
        return ()
