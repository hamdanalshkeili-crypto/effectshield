"""Simulated clock in integer milliseconds (00 C2). Never moves backwards."""

from __future__ import annotations

from effectshield.core.types import SimMs

QUANTUM_MS = 10
"""Quantisation of measured wall latencies (L_llm, L_sg) before they advance the clock (00 C3)."""


def quantise_latency_ms(wall_ms: float, quantum: int = QUANTUM_MS) -> SimMs:
    """Quantise a measured latency down to the quantum (1,234 ms -> 1,230 ms; test S10)."""
    if wall_ms < 0:
        raise ValueError("latency must be >= 0")
    return int(wall_ms // quantum) * quantum


class Clock:
    """Monotonic simulated clock."""

    __slots__ = ("_now",)

    def __init__(self, start: SimMs = 0) -> None:
        if isinstance(start, bool) or not isinstance(start, int):
            raise TypeError("clock time must be int ms")
        self._now = start

    @property
    def now(self) -> SimMs:
        return self._now

    def advance_to(self, t: SimMs) -> None:
        if isinstance(t, bool) or not isinstance(t, int):
            raise TypeError("clock time must be int ms")
        if t < self._now:
            raise ValueError(f"clock cannot move backwards ({t} < {self._now})")
        self._now = t
