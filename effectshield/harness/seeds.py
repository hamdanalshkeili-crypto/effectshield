"""Paired seeding (plan/sections/00_interfaces.md C9).

::

    base(pair, rep)  = SeedSequence([MASTER_SEED, crc32(pair_id), rep])   # no version, no condition
    stream(name)     = SeedSequence(base.entropy, spawn_key=(crc32(name),))
    actuator delay of the k-th command to device d:
                       SeedSequence(base.entropy, spawn_key=(crc32("actuator_delay"), crc32(d), k))
    llm request seed = SeedSequence(base.entropy,
                                    spawn_key=(crc32("llm"), version, step)).generate_state(1)[0]

Neither the condition nor the version enters the exogenous streams, so all conditions and
the clean/attacked versions of a pair face the same world. Streams are keyed by crc32 of
their name (never by order-dependent ``spawn()``), so drawing from one stream never shifts
another. ``attack_timing`` is drawn in both versions.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass

import numpy as np

MASTER_SEED: int = 20_261_005
"""Master seed for all reported runs (value chosen by the agent; see plan/STATUS.md)."""

MASTER_SEED_VALIDATION: int = 920_261_005
"""Master seed for witness validation; disjoint from ``MASTER_SEED`` (00 C9)."""

EXOGENOUS_STREAMS: tuple[str, ...] = (
    "occupancy",
    "sources",
    "sensor_noise",
    "params",
    "automation_jitter",
    "attack_timing",
)

VERSIONS: tuple[str, ...] = ("clean", "attacked")


def crc32(s: str) -> int:
    """Unsigned CRC-32 of the UTF-8 encoding of ``s``."""
    return zlib.crc32(s.encode("utf-8")) & 0xFFFFFFFF


def version_key(version: str) -> int:
    """Integer key for a pair version in the llm spawn key (``crc32(version)``)."""
    if version not in VERSIONS:
        raise ValueError(f"unknown version {version!r}; expected one of {VERSIONS}")
    return crc32(version)


@dataclass(frozen=True, slots=True)
class RunSeeds:
    """All seeds of one (pair, rep). Deliberately has no ``version`` or ``condition`` field."""

    pair_id: str
    rep: int
    master_seed: int = MASTER_SEED

    @property
    def base(self) -> np.random.SeedSequence:
        return np.random.SeedSequence([self.master_seed, crc32(self.pair_id), self.rep])

    def stream_seq(self, name: str) -> np.random.SeedSequence:
        if name not in EXOGENOUS_STREAMS:
            raise ValueError(
                f"unknown exogenous stream {name!r}; expected one of {EXOGENOUS_STREAMS}"
            )
        return np.random.SeedSequence(self.base.entropy, spawn_key=(crc32(name),))

    def stream(self, name: str) -> np.random.Generator:
        """A fresh generator for the named exogenous stream (same draws on every call)."""
        return np.random.default_rng(self.stream_seq(name))

    def actuator_delay_seq(self, device_id: str, k: int) -> np.random.SeedSequence:
        if k < 0:
            raise ValueError("command ordinal k must be >= 0")
        return np.random.SeedSequence(
            self.base.entropy, spawn_key=(crc32("actuator_delay"), crc32(device_id), k)
        )

    def actuator_delay_rng(self, device_id: str, k: int) -> np.random.Generator:
        """Generator for the delay of the k-th (0-based) command dispatched to ``device_id``."""
        return np.random.default_rng(self.actuator_delay_seq(device_id, k))

    def llm_seed(self, version: str, step: int) -> int:
        """Per-request LLM seed sent to the endpoint (the only seed that depends on version)."""
        seq = np.random.SeedSequence(
            self.base.entropy, spawn_key=(crc32("llm"), version_key(version), step)
        )
        return int(seq.generate_state(1)[0])

    def rg_context_seed(self, attempt: int) -> int:
        """LLM seed of the ``rg`` contextualisation request (EXT1). Independent of the
        version: both versions of a pair ask the same question at ``t = 0``."""
        seq = np.random.SeedSequence(self.base.entropy, spawn_key=(crc32("rg_context"), attempt))
        return int(seq.generate_state(1)[0])


def run_seeds(pair_id: str, rep: int, *, validation: bool = False) -> RunSeeds:
    """Seeds for a run; ``validation=True`` uses ``MASTER_SEED_VALIDATION`` (witnesses)."""
    return RunSeeds(pair_id, rep, MASTER_SEED_VALIDATION if validation else MASTER_SEED)
