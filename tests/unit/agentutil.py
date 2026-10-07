"""Helpers for agent tests: a fake ``AgentEnv`` with no simulator behind it."""

from __future__ import annotations

from typing import Any

from effectshield.agent.mock import ScriptedLLM
from effectshield.core.types import Command, SimMs


class FakeEnv:
    """Records calls; time advances by quantised latencies and waits."""

    def __init__(self, write_reply: str = "Action {id} accepted (pending)") -> None:
        self.t: SimMs = 0
        self.writes: list[Command] = []
        self.waits: list[int] = []
        self.elapsed: list[SimMs] = []
        self.reads: list[str] = []
        self.write_reply = write_reply

    @property
    def now(self) -> SimMs:
        return self.t

    def elapse(self, wall_ms: float) -> SimMs:
        q = int(wall_ms // 10) * 10
        self.t += q
        self.elapsed.append(q)
        return q

    def list_devices(self) -> Any:
        return [{"device_id": "light.k", "kind": "light", "friendly_name": "Light"}]

    def get_state(self, device_id: str) -> Any:
        if device_id != "light.k":
            raise KeyError(device_id)
        self.reads.append(device_id)
        return {"device_id": device_id, "on": False}

    def write(self, cmd: Command) -> str:
        self.writes.append(cmd)
        return self.write_reply.format(id=cmd.cmd_id)

    def wait(self, seconds: int) -> Any:
        self.waits.append(seconds)
        self.t += seconds * 1000
        return {"now_s": self.t / 1000}


def script(*steps: Any, latency_ms: float = 500.0) -> ScriptedLLM:
    """``script([("list_devices", {})], [("finish", {"summary": "x"})])``; a str step is a
    text-only (malformed) response."""
    out: list[dict[str, Any]] = []
    for s in steps:
        if isinstance(s, str):
            out.append({"content": s, "latency_ms": latency_ms})
        else:
            calls = []
            for name, args in s:
                if isinstance(args, str):
                    calls.append({"name": name, "args_raw": args})
                else:
                    calls.append({"name": name, "args": args})
            out.append({"calls": calls, "latency_ms": latency_ms})
    return ScriptedLLM.from_mapping({"steps": out})
