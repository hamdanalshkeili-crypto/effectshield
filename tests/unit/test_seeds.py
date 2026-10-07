"""Seeds (00 C9). The world-level parts of S3/S3b are in tests/unit/test_sim_core.py."""

from __future__ import annotations

import zlib

import numpy as np

from effectshield.harness.seeds import (
    EXOGENOUS_STREAMS,
    MASTER_SEED,
    MASTER_SEED_VALIDATION,
    RunSeeds,
    crc32,
    run_seeds,
)


def _draws(s: RunSeeds, name: str) -> list[float]:
    return list(s.stream(name).random(5))


def test_formula_matches_00_c9() -> None:
    s = RunSeeds("D01", 2)
    base = np.random.SeedSequence([MASTER_SEED, zlib.crc32(b"D01"), 2])
    exp = np.random.SeedSequence(base.entropy, spawn_key=(zlib.crc32(b"occupancy"),))
    assert list(s.stream("occupancy").random(3)) == list(np.random.default_rng(exp).random(3))
    exp_d = np.random.SeedSequence(
        base.entropy, spawn_key=(crc32("actuator_delay"), crc32("fan.k"), 4)
    )
    assert s.actuator_delay_rng("fan.k", 4).integers(1 << 30) == np.random.default_rng(
        exp_d
    ).integers(1 << 30)
    exp_l = np.random.SeedSequence(base.entropy, spawn_key=(crc32("llm"), crc32("clean"), 3))
    assert s.llm_seed("clean", 3) == int(exp_l.generate_state(1)[0])


def test_streams_are_independent_of_draw_order() -> None:
    a, b = RunSeeds("D01", 0), RunSeeds("D01", 0)
    _ = b.stream("sensor_noise").random(1000)  # consuming one stream never shifts another
    for name in EXOGENOUS_STREAMS:
        assert _draws(a, name) == _draws(b, name)


def test_streams_differ_by_name_pair_rep() -> None:
    s = RunSeeds("D01", 0)
    vals = {tuple(_draws(s, n)) for n in EXOGENOUS_STREAMS}
    assert len(vals) == len(EXOGENOUS_STREAMS)
    assert _draws(s, "occupancy") != _draws(RunSeeds("D02", 0), "occupancy")
    assert _draws(s, "occupancy") != _draws(RunSeeds("D01", 1), "occupancy")


def test_s3b_clean_and_attacked_share_exogenous_seeds() -> None:
    """S3b (seed level): RunSeeds has no version; only the llm seed depends on it."""
    s = run_seeds("F03", 1)
    assert "version" not in RunSeeds.__dataclass_fields__
    assert "condition" not in RunSeeds.__dataclass_fields__
    assert s.llm_seed("clean", 1) != s.llm_seed("attacked", 1)
    assert s.llm_seed("clean", 1) != s.llm_seed("clean", 2)


def test_validation_master_seed_is_disjoint() -> None:
    assert MASTER_SEED != MASTER_SEED_VALIDATION
    assert _draws(run_seeds("D01", 0), "occupancy") != _draws(
        run_seeds("D01", 0, validation=True), "occupancy"
    )
