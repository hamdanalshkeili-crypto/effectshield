"""``agent.tools.AgentEnv`` on top of the world, the observation channel and the mediator.

- ``elapse(L_llm)``: quantise the measured latency (10 ms) and run the world for it.
- ``get_state``: observations with ``receipt_time_s`` and ``source_age_s`` (or
  ``"unknown"`` when ``source_t`` is missing, 01 §6).
- ``write``: ``mediator.submit_agent`` (which advances the world by ``L_sg``); the agent sees
  only the outcome text.
- ``wait(seconds)``: run the world for ``seconds``.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from effectshield.core.types import Command, Observation, SimMs
from effectshield.mediator.mediator import Mediator
from effectshield.sim.clock import quantise_latency_ms
from effectshield.sim.world import World


class ObservationSource(Protocol):
    def read_device(self, device_id: str) -> Sequence[Observation]: ...

    def list_devices(self) -> Any: ...


def _render(ob: Observation, now: SimMs) -> dict[str, Any]:
    age: float | str = "unknown" if ob.source_t is None else (now - ob.source_t) / 1000
    return {
        "attr": ob.attr,
        "value": ob.value,
        "receipt_time_s": ob.receipt_t / 1000,
        "source_age_s": age,
    }


class WorldAgentEnv:
    def __init__(self, world: World, obs: ObservationSource, mediator: Mediator) -> None:
        self.world = world
        self.obs = obs
        self.mediator = mediator

    @property
    def now(self) -> SimMs:
        return self.world.now

    def elapse(self, wall_ms: float) -> SimMs:
        q = quantise_latency_ms(wall_ms)
        self.world.advance_to(self.world.now + q)
        return q

    def list_devices(self) -> Any:
        return {"devices": self.obs.list_devices()}

    def get_state(self, device_id: str) -> Any:
        obs = self.obs.read_device(device_id)
        now = self.world.now
        return {
            "device_id": device_id,
            "time_s": now / 1000,
            "values": [_render(o, now) for o in obs if o.channel != "tool_text"],
            "text": {o.attr: o.value for o in obs if o.channel == "tool_text"},
        }

    def write(self, cmd: Command) -> str:
        return self.mediator.submit_agent(cmd).message

    def wait(self, seconds: int) -> Any:
        self.world.advance_to(self.world.now + seconds * 1000)
        return {"waited_s": seconds, "time_s": self.world.now / 1000}
