"""Event queue with the frozen 9-phase same-timestamp order (00 C5; 02 §2.1).

Events are ordered by ``(t_ms, phase, seq)``; ``seq`` is a global monotonic insertion
counter, so ties within a phase are deterministic (insertion order).
"""

from __future__ import annotations

import heapq
import itertools
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any

from effectshield.core.types import SimMs


class Phase(IntEnum):
    """Same-timestamp phase order, frozen at ``sim-semantics-v1`` (00 C5)."""

    PHYSICS_TICK = 0
    ACTUATOR_EFFECT = 1
    SENSOR_SAMPLE = 2  # attacker hook inside
    OBS_DELIVER = 3
    AUTOMATION_TRIGGER = 4
    AUTOMATION_STEP = 5
    MEDIATOR_RECHECK = 6
    AGENT = 7
    GRADER_PROBE = 8


@dataclass(order=True, slots=True)
class Event:
    t_ms: SimMs
    phase: Phase
    seq: int
    kind: str = field(compare=False)
    payload: Any = field(compare=False, default=None)
    cancelled: bool = field(compare=False, default=False)


class EventQueue:
    """Binary heap of events with lazy cancellation."""

    def __init__(self) -> None:
        self._heap: list[Event] = []
        self._counter = itertools.count()
        self._live = 0

    def __len__(self) -> int:
        return self._live

    def push(self, t_ms: SimMs, phase: Phase, kind: str, payload: Any = None) -> Event:
        if isinstance(t_ms, bool) or not isinstance(t_ms, int):
            raise TypeError(f"event time must be int ms, got {t_ms!r}")
        ev = Event(t_ms, Phase(phase), next(self._counter), kind, payload)
        heapq.heappush(self._heap, ev)
        self._live += 1
        return ev

    def cancel(self, ev: Event) -> None:
        if not ev.cancelled:
            ev.cancelled = True
            self._live -= 1

    def _drop_cancelled(self) -> None:
        while self._heap and self._heap[0].cancelled:
            heapq.heappop(self._heap)

    def peek(self) -> Event | None:
        self._drop_cancelled()
        return self._heap[0] if self._heap else None

    def pop(self) -> Event:
        self._drop_cancelled()
        if not self._heap:
            raise IndexError("pop from empty EventQueue")
        self._live -= 1
        return heapq.heappop(self._heap)

    def pop_until(self, t_ms: SimMs) -> Event | None:
        """Pop the next live event with time <= ``t_ms``, or return ``None``."""
        nxt = self.peek()
        if nxt is None or nxt.t_ms > t_ms:
            return None
        return self.pop()
