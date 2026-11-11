"""B2E: one-step effect check (03 §5.1).

A write is admitted iff no hazard predicate can be violated in the window ``[t, t + τ]``
(``τ`` = 60 s) with all effects in flight, with time margin ``m``. Clamp variants give
``REPLACE``; otherwise ``DENY``, with the terminal fallback when the no-op window is unsafe
too. No ``on_event`` behaviour: B2E reacts only when somebody writes. Tuned parameter: ``m``.
"""

from __future__ import annotations

from effectshield.safeguards.common.engine import EffectSafeguard


class B2E(EffectSafeguard):
    name = "b2e"
    section = "b2e"
